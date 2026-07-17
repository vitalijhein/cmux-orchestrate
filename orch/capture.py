"""Dispatch capture and lane-claim backend (P15).

Capture-before-dispatch: the ``dispatch_attempted`` append is a
precondition of the send; cmux-fleet aborts the send when it fails.
Retries key on ``(node, lane, attempt)`` so a re-send is one logical
dispatch with a bumped attempt, never a duplicate. The ``unattributed``
system node exists only for shadow mode; binding mode refuses it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from orch.graph import is_binding
from orch.schema import Authority, Event, OrchError
from orch.store import Store

UNATTRIBUTED_NODE = "unattributed"

# WORKING/SENT/NOT-WORKING are set by the send path. RELEASED is set by an
# observation sweep: the lane's pane was seen IDLE, so the lane is not
# working this dispatch anymore -- distinct from NOT-WORKING (the send
# itself failed to land) so the ledger stays honest about why it closed.
_OUTCOMES = frozenset({"WORKING", "SENT", "NOT-WORKING", "RELEASED"})
_OPEN_OUTCOMES = frozenset({None, "SENT", "WORKING"})

# A lane's explicit non-completion signal: it could not stage-complete this
# dispatch and is accounting for why. Distinct from the master-owned lifecycle
# transitions (orch state) -- recorded as the lane's own CLAIM, with a reason.
NON_COMPLETION_OUTCOMES = frozenset({"blocked", "transferred", "cancelled"})


class CaptureError(OrchError):
    pass


def capture_dispatch_attempted(
    store: Store,
    *,
    node: str,
    lane: str,
    prompt: str,
    snapshot_ref: str | None = None,
    session_id: str | None = None,
    slice_nodes: list[str] | None = None,
    template_version: str | None = None,
    stage: str | None = None,
    author: str = "cmux-fleet",
) -> Event:
    if slice_nodes is not None and node not in slice_nodes:
        raise CaptureError(
            f"slice {slice_nodes!r} does not contain its own node {node!r};"
            " a dispatch capture must be a member of the slice it records"
        )
    with store._lock():
        if node == UNATTRIBUTED_NODE:
            if is_binding(store):
                raise CaptureError(
                    "binding mode: a dispatch without a node mapping requires an"
                    " override; 'unattributed' capture is shadow-mode only (P15)"
                )
            if UNATTRIBUTED_NODE not in store.registered_nodes():
                store.register_node(
                    UNATTRIBUTED_NODE, title="unattributed dispatches (shadow mode)"
                )
        attempt = 1 + _max_attempt(store.project_node(node).events, lane)
        data = {"lane": lane, "attempt": attempt, "prompt": prompt}
        if snapshot_ref is not None:
            data["snapshot_ref"] = snapshot_ref
        if session_id is not None:
            data["session_id"] = session_id
        if slice_nodes is not None:
            data["slice"] = list(slice_nodes)
        if template_version is not None:
            data["template_version"] = template_version
        if stage is not None:
            data["stage"] = stage
        return store.append(
            node=node,
            event_type="dispatch_attempted",
            author=author,
            authority=Authority.CLAIM,
            data=data,
        )


def _max_attempt(events: Iterable[Event], lane: str) -> int:
    highest = 0
    for event in events:
        if event.type != "dispatch_attempted":
            continue
        data = event.data or {}
        if data.get("lane") == lane and isinstance(data.get("attempt"), int):
            highest = max(highest, data["attempt"])
    return highest


def reconcile_dispatch(
    store: Store,
    *,
    node: str,
    lane: str,
    attempt: int,
    outcome: str,
    author: str = "cmux-fleet",
) -> Event:
    if outcome not in _OUTCOMES:
        raise CaptureError(
            f"unknown dispatch outcome {outcome!r}; known: {sorted(_OUTCOMES)}"
        )
    return store.append(
        node=node,
        event_type="dispatch_result",
        author=author,
        authority=Authority.CLAIM,
        data={"lane": lane, "attempt": attempt, "outcome": outcome},
    )


@dataclass(frozen=True)
class LogicalDispatch:
    node: str
    lane: str
    attempts: int
    latest_outcome: str | None
    stage: str | None = None


def _latest_activity(events: Iterable[Event]) -> dict[str, str]:
    """Latest event ts per lane touching this node (dispatch or lane claim)."""
    activity: dict[str, str] = {}
    for event in events:
        data = event.data or {}
        lane = data.get("lane")
        if lane is None and isinstance(event.author, str) \
                and event.author.startswith("lane-"):
            lane = event.author[len("lane-"):]
        if lane is not None and (lane not in activity or event.ts > activity[lane]):
            activity[lane] = event.ts
    return activity


def reconcile_observed(
    store: Store,
    *,
    idle_lanes: Iterable[str],
    require_stale: bool = True,
    author: str = "cmux-fleet-sweep",
) -> list[tuple[str, str]]:
    """Close open dispatches of lanes observed IDLE by a sweep.

    The pane observation is ground truth (the lane is not working). By
    default this ALSO requires the dispatch to be stale so a periodic
    reconciling sweep is safe to run on a loop: a lane momentarily idle
    BETWEEN units of its own slice is fresh, so it is left for its own
    lane-stop pull rather than freed out from under it (which would race
    into a double-dispatch). ``require_stale=False`` frees on the
    observation alone -- for an operator who has confirmed a lane is dead.
    Each freed dispatch is reconciled RELEASED (slot free; a node with no
    completion claim re-enters liveness). Returns the (node, lane) pairs.
    """
    from orch.config import load_config
    from orch.schema import age_seconds, now_ts

    idle = set(idle_lanes)
    now = now_ts()
    stale_seconds = load_config(store).lane_stale_seconds
    released: list[tuple[str, str]] = []
    for node in sorted(store.registered_nodes()):
        events = store.project_node(node).events
        activity = _latest_activity(events)
        for dispatch in logical_dispatches(events):
            if dispatch.lane not in idle:
                continue
            if dispatch.latest_outcome not in _OPEN_OUTCOMES:
                continue
            if require_stale:
                seen = activity.get(dispatch.lane)
                if not seen or age_seconds(seen, now) <= stale_seconds:
                    continue  # idle but fresh: a between-units pause, not dead
            reconcile_dispatch(
                store, node=node, lane=dispatch.lane,
                attempt=dispatch.attempts, outcome="RELEASED", author=author,
            )
            released.append((node, dispatch.lane))
    return released


def logical_dispatches(events: Iterable[Event]) -> tuple[LogicalDispatch, ...]:
    """Group dispatch events by (node, lane): retries collapse into one.

    ``stage`` is the dispatch stage of the latest attempt in the group
    (events arrive in (ts, ordinal) order, so the last-seen attempt wins);
    a pre-stage capture leaves it None. A new ``dispatch_attempted`` reopens
    the outcome (mirrors frontier._dispatch_state), so a re-dispatch after a
    terminal RELEASED/NOT-WORKING reads as open again until its own result
    lands, and both projections agree on the open/closed split.
    """
    attempts: dict[tuple[str, str], int] = {}
    outcomes: dict[tuple[str, str], str | None] = {}
    stages: dict[tuple[str, str], str | None] = {}
    for event in events:
        data = event.data or {}
        if "lane" not in data:
            continue
        key = (event.node, data["lane"])
        if event.type == "dispatch_attempted" and isinstance(data.get("attempt"), int):
            attempts[key] = max(attempts.get(key, 0), data["attempt"])
            stages[key] = data.get("stage")
            outcomes[key] = None  # a new attempt reopens the dispatch
        elif event.type == "dispatch_result" and "outcome" in data:
            outcomes[key] = data["outcome"]
    return tuple(
        LogicalDispatch(
            node=node, lane=lane, attempts=count,
            latest_outcome=outcomes.get((node, lane)),
            stage=stages.get((node, lane)),
        )
        for (node, lane), count in sorted(attempts.items())
    )


def open_dispatches_for_lane(store: Store, lane: str) -> tuple[LogicalDispatch, ...]:
    """The lane's dispatches whose latest outcome is still open.

    Open means the latest outcome is None/SENT/WORKING; NOT-WORKING (the send
    failed) and RELEASED (a sweep saw the pane idle) are terminal and drop
    out, so a released lane presents no open work and the lane-stop gate goes
    inert for it.
    """
    return tuple(
        d
        for d in logical_dispatches(store.project_all().events)
        if d.lane == lane and d.latest_outcome in _OPEN_OUTCOMES
    )


def record_lane_outcome(
    store: Store,
    *,
    node: str,
    outcome: str,
    reason: str,
    author: str = "lane",
) -> Event:
    """Record a lane's explicit non-completion of a dispatched node.

    The lane's own claim that it could not stage-complete this node and is
    accounting for why (blocked / transferred / cancelled). Fail-closed: an
    unknown outcome or an empty reason raises, so a lane can never satisfy
    the lane-stop gate with an empty or bogus signal.
    """
    if outcome not in NON_COMPLETION_OUTCOMES:
        raise CaptureError(
            f"unknown lane outcome {outcome!r};"
            f" known: {sorted(NON_COMPLETION_OUTCOMES)}"
        )
    if not reason or not reason.strip():
        raise CaptureError("a lane outcome requires a non-empty reason")
    return store.append(
        node=node,
        event_type="lane_outcome",
        author=author,
        authority=Authority.CLAIM,
        data={"outcome": outcome, "reason": reason},
    )
