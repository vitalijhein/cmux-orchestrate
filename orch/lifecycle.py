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

from orch.schema import Event, OrchError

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


def project_lifecycle(events: Iterable[Event]) -> LifecycleView:
    """Fold lifecycle events; non-lifecycle event types are ignored.

    Fails closed on any illegal sequence: a lifecycle log that cannot be
    replayed legally is corruption, never something to paper over.
    """
    state: NodeState | None = None
    epoch = 0
    transitions: list[Transition] = []
    for event in events:
        if event.type == "spawned":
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
