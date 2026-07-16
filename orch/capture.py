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


def reconcile_observed(
    store: Store, *, idle_lanes: Iterable[str], author: str = "cmux-fleet-sweep"
) -> list[tuple[str, str]]:
    """Close open dispatches of lanes observed IDLE by a sweep.

    A sweep saw these panes not working, so their lane slots are free --
    ground truth that beats the wall-clock staleness heuristic. Each open
    dispatch on an idle lane is reconciled RELEASED (frees the slot; a node
    with no completion claim re-enters the liveness set for retry). Returns
    the (node, lane) pairs released.
    """
    idle = set(idle_lanes)
    released: list[tuple[str, str]] = []
    for node in sorted(store.registered_nodes()):
        for dispatch in logical_dispatches(store.project_node(node).events):
            if dispatch.lane in idle and dispatch.latest_outcome in _OPEN_OUTCOMES:
                reconcile_dispatch(
                    store, node=node, lane=dispatch.lane,
                    attempt=dispatch.attempts, outcome="RELEASED", author=author,
                )
                released.append((node, dispatch.lane))
    return released


def logical_dispatches(events: Iterable[Event]) -> tuple[LogicalDispatch, ...]:
    """Group dispatch events by (node, lane): retries collapse into one."""
    attempts: dict[tuple[str, str], int] = {}
    outcomes: dict[tuple[str, str], str] = {}
    for event in events:
        data = event.data or {}
        if "lane" not in data:
            continue
        key = (event.node, data["lane"])
        if event.type == "dispatch_attempted" and isinstance(data.get("attempt"), int):
            attempts[key] = max(attempts.get(key, 0), data["attempt"])
        elif event.type == "dispatch_result" and "outcome" in data:
            outcomes[key] = data["outcome"]
    return tuple(
        LogicalDispatch(
            node=node, lane=lane, attempts=count,
            latest_outcome=outcomes.get((node, lane)),
        )
        for (node, lane), count in sorted(attempts.items())
    )
