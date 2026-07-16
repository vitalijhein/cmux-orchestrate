"""Frontier oracle: ranked startable nodes with explanations and snapshots.

Every computation is content-addressed: the snapshot id hashes the graph
state and node lifecycles, and the full frontier is persisted under
``frontier/<snapshot_id>.json`` so a ``dispatched`` event carrying an old
snapshot ref stays evaluable as conformant-at-its-time (G9).

Binding mode defaults to off (shadow, P21); U11 flips it via
``orch authority bind``.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Any, Iterable

from orch.capture import logical_dispatches
from orch.graph import ORDERING_KINDS, is_binding
from orch.lifecycle import (
    UNKNOWN_INCOMPLETE,
    LifecycleView,
    NodeState,
    project_lifecycle,
)
from orch.schema import Authority, Event, OrchError, now_ts
from orch.store import Store, _atomic_write_text

_TIER_RANK = {"tier1-impl": 0, "tier2-impl": 1}
_TIER_RANK_UNKNOWN_TEMPLATE = 2
_TIER_RANK_NO_TEMPLATE = 3


class FrontierSnapshotError(OrchError):
    pass


class AuthorityError(OrchError):
    pass


@dataclass(frozen=True)
class Candidate:
    node: str
    fan_out: int
    critical_path: int
    tier_rank: int
    warmth: float
    in_flight: bool
    why: str


@dataclass(frozen=True)
class Excluded:
    node: str
    reason: str


@dataclass(frozen=True)
class FrontierView:
    snapshot_id: str
    computed_at: str
    binding: bool
    wip: int
    candidates: tuple[Candidate, ...]
    excluded: tuple[Excluded, ...]


def liveness_candidates(view: FrontierView) -> tuple[Candidate, ...]:
    """The action set for the Stop hook: startable and NOT already in flight.

    An in-flight node (open dispatch) is being handled; re-injecting it
    would recreate the micro-dispatch loop. It stays visible in
    ``candidates`` marked ``in_flight`` for the human view.
    """
    return tuple(c for c in view.candidates if not c.in_flight)


def _open_dispatch_lanes(events: Iterable[Event]) -> set[str]:
    """Lanes holding an open dispatch on this node.

    Open = latest outcome None/SENT/WORKING. NOT-WORKING is terminal
    failure: the node returns to the liveness set.
    """
    lanes: set[str] = set()
    for dispatch in logical_dispatches(events):
        if dispatch.latest_outcome in (None, "SENT", "WORKING"):
            lanes.add(dispatch.lane)
    return lanes


def _successors(edges: list[dict[str, Any]]) -> dict[str, list[str]]:
    adjacency: dict[str, list[str]] = {}
    for edge in edges:
        if edge["kind"] in ORDERING_KINDS:
            adjacency.setdefault(edge["src"], []).append(edge["dst"])
    return adjacency


def _transitive_fan_out(node: str, adjacency: dict[str, list[str]]) -> int:
    seen: set[str] = set()
    stack = list(adjacency.get(node, []))
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        stack.extend(adjacency.get(current, []))
    return len(seen)


def _critical_path(node: str, adjacency: dict[str, list[str]], memo: dict[str, int]) -> int:
    if node in memo:
        return memo[node]
    successors = adjacency.get(node, [])
    depth = 0 if not successors else 1 + max(
        _critical_path(s, adjacency, memo) for s in successors
    )
    memo[node] = depth
    return depth


def _tier_rank(store: Store, node: str) -> int:
    for event in reversed(store.project_node(node).events):
        if event.type == "template_assigned":
            data = event.data or {}
            if "template" not in data:
                return _TIER_RANK_UNKNOWN_TEMPLATE
            return _TIER_RANK.get(data["template"], _TIER_RANK_UNKNOWN_TEMPLATE)
    return _TIER_RANK_NO_TEMPLATE


def compute_frontier(
    store: Store,
    *,
    lane_warmth: dict[str, float] | None = None,
    persist: bool = True,
) -> FrontierView:
    graph = store._read_graph()
    warmth = lane_warmth or {}
    events_by_node = {
        node: store.project_node(node).events for node in graph["nodes"]
    }
    views: dict[str, LifecycleView] = {
        node: project_lifecycle(events)
        for node, events in events_by_node.items()
    }
    adjacency = _successors(graph["edges"])
    open_blockers: dict[str, list[str]] = {}
    for edge in graph["edges"]:
        if edge["kind"] != "hard-blocker":
            continue
        src_view = views.get(edge["src"])
        if src_view is None:
            continue  # dangling edge; surfaced by graph findings
        if src_view.state != NodeState.MERGED:
            open_blockers.setdefault(edge["dst"], []).append(edge["src"])

    candidates: list[Candidate] = []
    excluded: list[Excluded] = []
    memo: dict[str, int] = {}
    for node, view in sorted(views.items()):
        state = view.state
        if state == UNKNOWN_INCOMPLETE:
            excluded.append(Excluded(node, "unknown/incomplete: no lifecycle events"))
            continue
        if state is NodeState.BACKLOG:
            excluded.append(Excluded(node, "backlog: needs a positive pin"))
            continue
        if state is NodeState.DRAFT:
            excluded.append(Excluded(node, "draft: not yet dispatchable"))
            continue
        if state is NodeState.BLOCKED:
            excluded.append(Excluded(node, "state blocked (blocker discovered in-stage)"))
            continue
        if state is not NodeState.DISPATCHABLE:
            continue  # running, in acceptance, or retired: not frontier material
        blockers = open_blockers.get(node)
        if blockers:
            named = ", ".join(
                f"hard-blocker {src} -> {node} (src state"
                f" {views[src].state})"
                for src in sorted(blockers)
            )
            excluded.append(Excluded(node, f"blocked by {named}"))
            continue
        fan_out = _transitive_fan_out(node, adjacency)
        depth = _critical_path(node, adjacency, memo)
        in_flight = bool(_open_dispatch_lanes(events_by_node[node]))
        candidates.append(
            Candidate(
                node=node,
                fan_out=fan_out,
                critical_path=depth,
                tier_rank=_tier_rank(store, node),
                warmth=warmth.get(node, 0.0),
                in_flight=in_flight,
                why=(
                    f"unblocks {fan_out} transitive successors"
                    f" (fan-out over known edges only), critical path {depth}"
                    + (" [in flight]" if in_flight else "")
                ),
            )
        )

    candidates.sort(
        key=lambda c: (-c.fan_out, -c.critical_path, c.tier_rank, -c.warmth, c.node)
    )
    # WIP: startable non-in-flight width, capped at the fleet limit. A
    # critical-path bottleneck degrades to 1 naturally: its successors are
    # blocked, so exactly one node is startable.
    startable_now = sum(1 for c in candidates if not c.in_flight)
    view = FrontierView(
        snapshot_id=_snapshot_id(graph, views),
        computed_at=now_ts(),
        binding=is_binding(store),
        wip=min(5, startable_now),
        candidates=tuple(candidates),
        excluded=tuple(sorted(excluded, key=lambda e: e.node)),
    )
    if persist:
        _persist_snapshot(store, view)
    return view


def _snapshot_id(graph: dict[str, Any], views: dict[str, LifecycleView]) -> str:
    content = {
        "nodes": {
            node: {"state": str(view.state), "epoch": view.epoch}
            for node, view in views.items()
        },
        "edges": sorted(
            graph["edges"], key=lambda e: (e["kind"], e["src"], e["dst"])
        ),
    }
    canonical = json.dumps(content, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _persist_snapshot(store: Store, view: FrontierView) -> None:
    directory = store.root / "frontier"
    directory.mkdir(exist_ok=True)
    path = directory / f"{view.snapshot_id}.json"
    if path.exists():
        return  # content-addressed: same id means same frontier
    _atomic_write_text(path, json.dumps(asdict(view), sort_keys=True, indent=2) + "\n")


def load_snapshot(store: Store, snapshot_id: str) -> dict[str, Any]:
    path = store.root / "frontier" / f"{snapshot_id}.json"
    if not path.is_file():
        raise FrontierSnapshotError(
            f"frontier snapshot {snapshot_id!r} is not persisted; cannot evaluate"
            " conformance (fail closed)"
        )
    return json.loads(path.read_text(encoding="utf-8"))


def was_conformant(store: Store, snapshot_id: str, node: str) -> bool:
    """Was dispatching ``node`` conformant with the given frontier snapshot?"""
    snapshot = load_snapshot(store, snapshot_id)
    return any(c["node"] == node for c in snapshot["candidates"])


# ---- same-slice pull (self-steering U3) ------------------------------------------


class NextError(OrchError):
    pass


@dataclass(frozen=True)
class NextResult:
    lane: str
    node: str | None
    slice: tuple[str, ...]
    reason: str


def _claimed_after_dispatch(events: tuple[Event, ...], lane: str) -> bool:
    """Has the node seen lane progress since this lane's latest dispatch?

    Any claim-authority event other than the dispatch pair after the
    dispatch means the lane already started (or finished) it; serving it
    again would double-work the node.
    """
    latest_index = -1
    for index, event in enumerate(events):
        if event.type == "dispatch_attempted" and (event.data or {}).get("lane") == lane:
            latest_index = index
    if latest_index < 0:
        return False
    for event in events[latest_index + 1:]:
        if event.type in ("dispatch_attempted", "dispatch_result"):
            continue
        if event.authority is Authority.CLAIM:
            return True
    return False


def next_for_lane(store: Store, *, lane: str) -> NextResult:
    """The lane's next startable node within its own dispatched slice.

    The lane's own open slice dispatch does not exclude a node (that
    dispatch IS the assignment); an open dispatch from another lane or a
    claim already recorded does. Nodes outside the slice are never
    returned: cross-plan pull is structurally impossible here.
    """
    latest_dispatch: Event | None = None
    for event in store.project_all().events:  # sorted by (ts, ordinal)
        if event.type != "dispatch_attempted":
            continue
        if (event.data or {}).get("lane") != lane:
            continue
        latest_dispatch = event
    if latest_dispatch is None:
        raise NextError(
            f"lane {lane!r} has no dispatch capture in this store; nothing to"
            " pull -- dispatch through cmux-fleet first"
        )
    data = latest_dispatch.data or {}
    # legacy singleton dispatches carry no slice; their slice is the node
    # itself (the smaller slice is the fail-closed direction for pull scope)
    slice_nodes = tuple(data.get("slice") or (latest_dispatch.node,))
    view = compute_frontier(store, persist=False)
    for candidate in view.candidates:  # ranked order
        if candidate.node not in slice_nodes:
            continue
        events = store.project_node(candidate.node).events
        if _open_dispatch_lanes(events) - {lane}:
            continue  # another lane holds it
        if _claimed_after_dispatch(events, lane):
            continue  # already started or finished by this lane
        return NextResult(
            lane=lane,
            node=candidate.node,
            slice=slice_nodes,
            reason="next startable node in this lane's slice",
        )
    return NextResult(
        lane=lane,
        node=None,
        slice=slice_nodes,
        reason="slice exhausted: no startable unclaimed node remains",
    )


# ---- authority flip (U11) -------------------------------------------------------

_AUTHORITY_NODE = "orch-authority"


def _record_authority_event(store: Store, data: dict[str, Any]) -> None:
    if _AUTHORITY_NODE not in store.registered_nodes():
        store.register_node(_AUTHORITY_NODE, title="authority flip trail")
    store.append(
        node=_AUTHORITY_NODE,
        event_type="authority",
        author="orchestrator",
        authority="claim",
        data=data,
    )


def authority_bind(store: Store, *, proof_report: str | None) -> None:
    """Flip the frontier to binding; refused without the proof-report ref."""
    if not proof_report or not proof_report.strip():
        raise AuthorityError(
            "binding requires the proof-report ref (U10); shadow stays in"
            " force until the reconstruction proof passed"
        )
    with store._lock():
        graph = store._read_graph()
        graph["authority"] = {
            "binding": True,
            "proof_report": proof_report,
            "bound_at": now_ts(),
        }
        store._write_graph(graph)
        _record_authority_event(
            store, {"action": "bind", "proof_report": proof_report}
        )


def authority_unbind(store: Store, *, reason: str) -> None:
    """Rollback to shadow; the reason is mandatory and recorded."""
    if not reason or not reason.strip():
        raise AuthorityError("unbind requires a non-empty reason")
    with store._lock():
        graph = store._read_graph()
        graph["authority"] = {"binding": False, "unbound_at": now_ts()}
        store._write_graph(graph)
        _record_authority_event(store, {"action": "unbind", "reason": reason})


# ---- conformance (binding mode) --------------------------------------------------


@dataclass(frozen=True)
class Deviation:
    kind: str
    detail: str


@dataclass(frozen=True)
class ConformanceReport:
    binding: bool
    conformant: int
    overridden: int
    deviations: tuple[Deviation, ...]


def conformance_report(
    store: Store, *, observed_working_lanes: list[str] | None = None
) -> ConformanceReport:
    """Deviations of instrumented dispatches from the binding frontier.

    Scoped honestly to instrumented dispatches (P14/U11); the blind spot
    gets a compensating detector: observed WORKING lanes with no
    dispatch_attempted event surface as unattributed activity.
    """
    binding = is_binding(store)
    if not binding:
        return ConformanceReport(
            binding=False, conformant=0, overridden=0, deviations=()
        )
    events = store.project_all().events
    dispatch_override_nodes = {
        e.node
        for e in events
        if e.type == "override"
        and e.data is not None
        and e.data.get("stage") == "dispatch"
    }
    deviations: list[Deviation] = []
    conformant = 0
    overridden = 0
    seen_lanes: set[str] = set()
    for event in events:
        if event.type != "dispatch_attempted":
            continue
        data = event.data or {}
        if "lane" in data:
            seen_lanes.add(data["lane"])
        if event.node == "unattributed":
            deviations.append(
                Deviation(
                    kind="unattributed-dispatch",
                    detail=f"lane {data.get('lane')!r} dispatched without a node"
                    " mapping in binding mode (deviation-by-default, needs override)",
                )
            )
            continue
        if event.node in dispatch_override_nodes:
            overridden += 1
            continue
        if "snapshot_ref" not in data:
            deviations.append(
                Deviation(
                    kind="no-snapshot-ref",
                    detail=f"dispatch of {event.node!r} (lane {data.get('lane')!r})"
                    " carries no frontier snapshot ref",
                )
            )
            continue
        if was_conformant(store, data["snapshot_ref"], event.node):
            conformant += 1
        else:
            deviations.append(
                Deviation(
                    kind="non-frontier-dispatch",
                    detail=f"dispatch of {event.node!r} was not in frontier"
                    f" snapshot {data['snapshot_ref']} and carries no override",
                )
            )
    for lane in observed_working_lanes or []:
        if lane not in seen_lanes:
            deviations.append(
                Deviation(
                    kind="unattributed-activity",
                    detail=f"lane {lane!r} observed WORKING with no"
                    " dispatch_attempted event (uninstrumented dispatch path)",
                )
            )
    return ConformanceReport(
        binding=True,
        conformant=conformant,
        overridden=overridden,
        deviations=tuple(deviations),
    )
