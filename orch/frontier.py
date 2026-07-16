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
from typing import Any

from orch.graph import ORDERING_KINDS, is_binding
from orch.lifecycle import (
    UNKNOWN_INCOMPLETE,
    LifecycleView,
    NodeState,
    project_lifecycle,
)
from orch.schema import OrchError, now_ts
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
    candidates: tuple[Candidate, ...]
    excluded: tuple[Excluded, ...]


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
    views: dict[str, LifecycleView] = {
        node: project_lifecycle(store.project_node(node).events)
        for node in graph["nodes"]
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
        candidates.append(
            Candidate(
                node=node,
                fan_out=fan_out,
                critical_path=depth,
                tier_rank=_tier_rank(store, node),
                warmth=warmth.get(node, 0.0),
                why=(
                    f"unblocks {fan_out} transitive successors"
                    f" (fan-out over known edges only), critical path {depth}"
                ),
            )
        )

    candidates.sort(
        key=lambda c: (-c.fan_out, -c.critical_path, c.tier_rank, -c.warmth, c.node)
    )
    view = FrontierView(
        snapshot_id=_snapshot_id(graph, views),
        computed_at=now_ts(),
        binding=is_binding(store),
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
