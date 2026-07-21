"""Node lifecycle: the P6 state machine projected from lifecycle events.

States and transitions mirror the plan's state diagram exactly. Reopen
(backward transition into ``in-stage`` from ``in-acceptance``/``held``/
``solved``) bumps the lifecycle epoch so completion never double-counts.
A node with no lifecycle events projects as the pseudo-state
``unknown/incomplete`` (projection-only, never a transition target).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Iterable

from orch.producers import has_trusted_producer
from orch.schema import Authority, Event, OrchError

UNKNOWN_INCOMPLETE = "unknown/incomplete"


class IllegalTransitionError(OrchError):
    pass


class NodeState(StrEnum):
    DRAFT = "draft"
    BACKLOG = "backlog"
    DISPATCHABLE = "dispatchable"
    IN_STAGE = "in-stage"
    BLOCKED = "blocked"
    IN_ACCEPTANCE = "in-acceptance"
    HELD = "held"
    SOLVED = "solved"  # the master's completion judgment (was "merged"; git-decoupled)
    SUPERSEDED = "superseded"
    TRANSFERRED = "transferred"
    ABANDONED = "abandoned"
    CANCELLED = "cancelled"


LEGAL_TRANSITIONS: dict[NodeState, frozenset[NodeState]] = {
    NodeState.DRAFT: frozenset({NodeState.BACKLOG, NodeState.DISPATCHABLE}),
    NodeState.BACKLOG: frozenset({NodeState.DISPATCHABLE, NodeState.ABANDONED}),
    NodeState.DISPATCHABLE: frozenset({NodeState.IN_STAGE, NodeState.SUPERSEDED}),
    NodeState.IN_STAGE: frozenset(
        {
            NodeState.BLOCKED,
            NodeState.IN_ACCEPTANCE,
            NodeState.TRANSFERRED,
            NodeState.CANCELLED,
        }
    ),
    NodeState.BLOCKED: frozenset({NodeState.DISPATCHABLE}),
    NodeState.IN_ACCEPTANCE: frozenset(
        {NodeState.HELD, NodeState.SOLVED, NodeState.IN_STAGE}
    ),
    NodeState.HELD: frozenset({NodeState.SOLVED, NodeState.IN_STAGE}),
    NodeState.SOLVED: frozenset({NodeState.IN_STAGE}),
    NodeState.SUPERSEDED: frozenset(),
    NodeState.TRANSFERRED: frozenset(),
    NodeState.ABANDONED: frozenset(),
    NodeState.CANCELLED: frozenset(),
}

SPAWN_STATES = frozenset(
    {NodeState.DRAFT, NodeState.BACKLOG, NodeState.DISPATCHABLE}
)

_REOPEN_SOURCES = frozenset(
    {NodeState.IN_ACCEPTANCE, NodeState.HELD, NodeState.SOLVED}
)

# Terminal, non-solved states a node can never leave. A blocker in one of
# these can never satisfy the solved-AND-on-main gate, so a successor
# blocked by it is dead-ended and must be surfaced for a decision, never
# silently unblocked or cascade-cancelled.
DEAD_STATES = frozenset(
    {
        NodeState.SUPERSEDED,
        NodeState.TRANSFERRED,
        NodeState.ABANDONED,
        NodeState.CANCELLED,
    }
)


def validate_transition(src: NodeState, dst: NodeState) -> None:
    if dst not in LEGAL_TRANSITIONS[src]:
        raise IllegalTransitionError(
            f"{src.value} -> {dst.value} is not a legal lifecycle transition"
        )


@dataclass(frozen=True)
class Transition:
    ts: str
    to: NodeState
    reason: str | None


@dataclass(frozen=True)
class LifecycleView:
    state: NodeState | str  # NodeState, or UNKNOWN_INCOMPLETE pseudo-state
    epoch: int
    transitions: tuple[Transition, ...]


def is_legacy_lifecycle_history(event: Event) -> bool:
    """Whether ``event`` is an exact pre-producer-policy lifecycle envelope.

    Older stores wrote lifecycle facts as emitterless CLAIM events.  They are
    still part of the durable audit history, but this narrow shape is only a
    read compatibility contract: the current Store boundary cannot append it,
    and privileged evidence consumers still require their dedicated producer.
    """
    return (
        event.type in {"spawned", "state"}
        and event.authority is Authority.CLAIM
        and event.emitter_verb is None
    )


def _accept_lifecycle_event(event: Event, *, legacy_prefix: bool) -> bool:
    """Accept a trusted event, or an emitterless CLAIM in the legacy prefix."""
    return has_trusted_producer(event) or (
        legacy_prefix and is_legacy_lifecycle_history(event)
    )


def project_lifecycle(events: Iterable[Event]) -> LifecycleView:
    """Fold lifecycle events; non-lifecycle event types are ignored.

    Fails closed on any illegal sequence: a lifecycle log that cannot be
    replayed legally is corruption, never something to paper over.
    """
    state: NodeState | None = None
    epoch = 0
    transitions: list[Transition] = []
    legacy_prefix = True
    for event in events:
        if event.type == "spawned":
            if not _accept_lifecycle_event(event, legacy_prefix=legacy_prefix):
                raise IllegalTransitionError(
                    f"{event.node}: spawned event is not from its trusted producer"
                    " or the legacy lifecycle prefix"
                )
            if has_trusted_producer(event):
                legacy_prefix = False
            if state is not None:
                raise IllegalTransitionError(
                    f"{event.node}: spawned event after lifecycle already started"
                )
            data = event.data or {}
            if "initial_state" not in data:
                raise IllegalTransitionError(
                    f"{event.node}: spawned event without initial_state"
                )
            to = _parse_state(event, data["initial_state"])
            if to not in SPAWN_STATES:
                raise IllegalTransitionError(
                    f"{event.node}: cannot spawn into {to.value};"
                    f" spawn states are {sorted(s.value for s in SPAWN_STATES)}"
                )
            state = to
            transitions.append(Transition(ts=event.ts, to=to, reason="spawned"))
        elif event.type == "state":
            if not _accept_lifecycle_event(event, legacy_prefix=legacy_prefix):
                raise IllegalTransitionError(
                    f"{event.node}: state event is not from its trusted producer"
                    " or the legacy lifecycle prefix"
                )
            if has_trusted_producer(event):
                legacy_prefix = False
            if state is None:
                raise IllegalTransitionError(
                    f"{event.node}: state event before any spawned event"
                )
            if event.data is None or "to" not in event.data:
                raise IllegalTransitionError(
                    f"{event.node}: state event without a target state"
                )
            to = _parse_state(event, event.data["to"])
            validate_transition(state, to)
            if to is NodeState.IN_STAGE and state in _REOPEN_SOURCES:
                epoch += 1
            state = to
            # reason is genuinely optional metadata; absence gates nothing
            transitions.append(
                Transition(ts=event.ts, to=to, reason=event.data.get("reason"))
            )
    if state is None:
        return LifecycleView(state=UNKNOWN_INCOMPLETE, epoch=0, transitions=())
    return LifecycleView(state=state, epoch=epoch, transitions=tuple(transitions))


def _safe_state(raw: object) -> NodeState | None:
    if raw == "merged":
        return NodeState.SOLVED  # legacy read-alias
    try:
        return NodeState(raw)
    except (ValueError, TypeError):
        return None


def current_epoch_events(events: Iterable[Event]) -> tuple[Event, ...]:
    """The events belonging to the current (latest) lifecycle epoch.

    The epoch bumps on a reopen (a transition into ``in-stage`` from a
    reopen source). This returns the events from the most recent reopen
    onward; before any reopen it returns all events. Evidence scoped to
    this slice cannot be satisfied by stale pre-reopen facts, so reworked
    work must be re-reviewed rather than re-certified on old evidence.
    """
    events = tuple(events)
    state: NodeState | None = None
    start = 0
    legacy_prefix = True
    for index, event in enumerate(events):
        if event.type == "spawned":
            if not _accept_lifecycle_event(event, legacy_prefix=legacy_prefix):
                raise IllegalTransitionError(
                    f"{event.node}: spawned event is not from its trusted producer"
                    " or the legacy lifecycle prefix"
                )
            if has_trusted_producer(event):
                legacy_prefix = False
            state = _safe_state((event.data or {}).get("initial_state"))
        elif event.type == "state":
            if not _accept_lifecycle_event(event, legacy_prefix=legacy_prefix):
                raise IllegalTransitionError(
                    f"{event.node}: state event is not from its trusted producer"
                    " or the legacy lifecycle prefix"
                )
            if has_trusted_producer(event):
                legacy_prefix = False
            to = _safe_state((event.data or {}).get("to"))
            if to is NodeState.IN_STAGE and state in _REOPEN_SOURCES:
                start = index
            if to is not None:
                state = to
    return events[start:]


def _parse_state(event: Event, raw: object) -> NodeState:
    if raw == "merged":
        # Legacy read-alias: the terminal state was renamed merged -> solved.
        # Pre-rename stores recorded "merged"; project it as SOLVED so the live
        # store's historical completions still read (no store rewrite).
        return NodeState.SOLVED
    try:
        return NodeState(raw)
    except ValueError as exc:
        raise IllegalTransitionError(
            f"{event.node}: unknown lifecycle state {raw!r}"
        ) from exc
