"""Read-model: one side-effect-free assembly of a store's viewable state.

This is the single seam behind both ``orch snapshot --json`` and the
``orch watch`` viewer, so the JSON contract and the TUI can never drift.

Read-only by construction: it projects events, derives adjacency from
the graph, and calls ``compute_frontier(store, persist=False)`` so that
*watching never persists a frontier snapshot* and never appends an
event. RULE 1 on the read side: an absent fact (no lifecycle, no
template, no dispatch) surfaces as an explicit ``None``/unknown, never a
fabricated valid-looking value. A torn or unreadable log is caught and
recorded in ``read_findings``, never raised past the boundary.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from orch.frontier import compute_frontier
from orch.graph import graph_findings
from orch.integration import (
    ABSENT,
    IntegrationStatus,
    effective_on_main,
    project_integration,
)
from orch.lifecycle import (
    DEAD_STATES,
    UNKNOWN_INCOMPLETE,
    NodeState,
    project_lifecycle,
)
from orch.producers import has_trusted_producer
from orch.schema import Event, Projection
from orch.store import Store


@dataclass(frozen=True)
class EventLine:
    ts: str
    type: str
    authority: str
    detail: str  # compact one-line render of event.data, "" when absent


@dataclass(frozen=True)
class EdgeView:
    kind: str
    src: str
    dst: str


@dataclass(frozen=True)
class NodeView:
    id: str
    title: str | None
    state: str  # NodeState value, or the UNKNOWN_INCOMPLETE sentinel
    epoch: int
    known: bool  # False when the lifecycle is unknown/incomplete (fail-closed)
    template: str | None  # assigned template name, None when never assigned
    stage: str | None  # latest completed stage, None when none completed
    lane: str | None  # latest dispatch lane, None when never dispatched
    dispatch_outcome: str | None  # latest dispatch outcome for that lane
    blocks: tuple[str, ...]  # nodes this node hard-blocks (successors)
    blocked_by: tuple[str, ...]  # all hard-blocker predecessors (the full deps)
    open_blocked_by: tuple[str, ...]  # predecessors NOT yet solved+on_main (real blockers)
    dead_blocked_by: tuple[str, ...]  # open blockers in a terminal dead state
    spawned_from: str | None  # parent via spawned-from lineage
    integration: IntegrationStatus  # observed git integration (on_main + PR meta)
    effective_on_main: bool  # what the unblock gate uses (observed OR migration)
    recent_events: tuple[EventLine, ...]
    findings: tuple[str, ...]  # node-scoped integrity findings (detail strings)


@dataclass(frozen=True)
class CandidateLine:
    node: str
    why: str
    in_flight: bool


@dataclass(frozen=True)
class ExcludedLine:
    node: str
    reason: str


@dataclass(frozen=True)
class FrontierSummary:
    snapshot_id: str
    wip: int
    max_lanes: int
    occupied_lanes: int
    free_lanes: int
    stale_lanes: int
    candidates: tuple[CandidateLine, ...]
    excluded: tuple[ExcludedLine, ...]


@dataclass(frozen=True)
class Snapshot:
    program: str
    nodes: tuple[NodeView, ...]
    edges: tuple[EdgeView, ...]
    frontier: FrontierSummary
    paused: bool
    pause_reason: str | None
    binding: bool
    read_findings: tuple[str, ...]


_RECENT_EVENT_TAIL = 8


def _compact(data: dict | None) -> str:
    if not data:
        return ""
    parts = [f"{k}={data[k]}" for k in sorted(data)]
    return " ".join(str(p) for p in parts)


def _event_line(event: Event) -> EventLine:
    return EventLine(
        ts=event.ts,
        type=event.type,
        authority=str(event.authority),
        detail=_compact(event.data),
    )


def _latest_by_type(events: tuple[Event, ...], event_type: str, key: str) -> str | None:
    """Latest value of ``data[key]`` across events of ``event_type``.

    None when no such event exists: an absent fact stays absent (RULE 1),
    it is never coerced into a passing default.
    """
    value: str | None = None
    for event in events:
        if event.type != event_type:
            continue
        data = event.data or {}
        if key in data:
            value = data[key]
    return value


def _latest_dispatch(events: tuple[Event, ...]) -> tuple[str | None, str | None]:
    """(lane, outcome) of the most recent dispatch, or (None, None)."""
    lane: str | None = None
    for event in events:
        if event.type == "dispatch_attempted" and has_trusted_producer(event):
            data = event.data or {}
            if "lane" in data:
                lane = data["lane"]
    if lane is None:
        return None, None
    outcome: str | None = None
    for event in events:
        if event.type == "dispatch_result" and has_trusted_producer(event):
            data = event.data or {}
            if data.get("lane") == lane and "outcome" in data:
                outcome = data["outcome"]
    return lane, outcome


def store_fingerprint(store: Store) -> tuple[int, int]:
    """Cheap change key: (max mtime_ns, file count) over graph + node logs.

    The poll worker compares this before rebuilding; an unchanged
    fingerprint means the store has not moved and the rebuild is skipped.
    The file count guards the edge where a new node log lands with the
    same mtime as ``graph.json``.
    """
    paths: list[Path] = [store.graph_path]
    try:
        paths.extend(sorted(store.nodes_dir.glob("*.jsonl")))
    except OSError:
        pass
    mtime = 0
    count = 0
    for path in paths:
        try:
            mtime = max(mtime, path.stat().st_mtime_ns)
            count += 1
        except OSError:
            continue
    return mtime, count


def _build_node_view(
    node: str,
    *,
    proj: Projection | None,
    title: str | None,
    blocks: tuple[str, ...],
    blocked_by: tuple[str, ...],
    open_blocked_by: tuple[str, ...],
    dead_blocked_by: tuple[str, ...],
    spawned_from: str | None,
    effective_on_main: bool,
) -> NodeView:
    if proj is None:  # unreadable log: fail closed to an unknown view
        return NodeView(
            id=node,
            title=title,
            state=UNKNOWN_INCOMPLETE,
            epoch=0,
            known=False,
            template=None,
            stage=None,
            lane=None,
            dispatch_outcome=None,
            blocks=blocks,
            blocked_by=blocked_by,
            open_blocked_by=open_blocked_by,
            dead_blocked_by=dead_blocked_by,
            spawned_from=spawned_from,
            integration=ABSENT,
            effective_on_main=effective_on_main,
            recent_events=(),
            findings=("unreadable node log",),
        )
    events = proj.events
    view = project_lifecycle(events)
    known = view.state != UNKNOWN_INCOMPLETE
    state = view.state.value if isinstance(view.state, NodeState) else str(view.state)
    lane, outcome = _latest_dispatch(events)
    return NodeView(
        id=node,
        title=title,
        state=state,
        epoch=view.epoch,
        known=known,
        template=_latest_by_type(events, "template_assigned", "template"),
        stage=_latest_by_type(events, "stage_completed", "stage"),
        lane=lane,
        dispatch_outcome=outcome,
        blocks=blocks,
        blocked_by=blocked_by,
        open_blocked_by=open_blocked_by,
        dead_blocked_by=dead_blocked_by,
        spawned_from=spawned_from,
        integration=project_integration(events),
        effective_on_main=effective_on_main,
        recent_events=tuple(_event_line(e) for e in events[-_RECENT_EVENT_TAIL:]),
        findings=tuple(f.detail for f in proj.findings),
    )


def _node_state(proj: Projection | None) -> str:
    if proj is None:
        return UNKNOWN_INCOMPLETE
    state = project_lifecycle(proj.events).state
    return state.value if isinstance(state, NodeState) else str(state)


def build_snapshot(store: Store) -> Snapshot:
    """Assemble the full viewable state of ``store``. Never writes."""
    graph = store._read_graph()
    nodes: dict[str, dict] = graph["nodes"]
    edges: list[dict] = graph["edges"]

    blocks: dict[str, list[str]] = {}
    blocked_by: dict[str, list[str]] = {}
    spawned_from: dict[str, str] = {}
    for edge in edges:
        kind, src, dst = edge["kind"], edge["src"], edge["dst"]
        if kind == "hard-blocker":
            blocks.setdefault(src, []).append(dst)
            blocked_by.setdefault(dst, []).append(src)
        elif kind == "spawned-from":
            spawned_from[src] = dst

    # Project each node once; reuse for state, integration, and the views.
    # Two-part gate (mirrors the frontier): a blocker is satisfied only when
    # it is solved AND observed on main. Anything else stays an open block;
    # unknown integration is not-on-main (RULE 1, fail-closed).
    projections: dict[str, Projection | None] = {}
    for node in nodes:
        try:
            projections[node] = store.project_node(node)
        except Exception:  # noqa: BLE001 - a torn log must not crash the read
            projections[node] = None
    state_by_id = {node: _node_state(proj) for node, proj in projections.items()}
    on_main_by_id = {
        node: (effective_on_main(proj.events) if proj is not None else False)
        for node, proj in projections.items()
    }
    solved = NodeState.SOLVED.value
    dead_values = {s.value for s in DEAD_STATES}

    def _satisfied(blocker: str) -> bool:
        return state_by_id.get(blocker) == solved and on_main_by_id.get(blocker, False)

    def _open(node: str) -> tuple[str, ...]:
        return tuple(b for b in sorted(blocked_by.get(node, ())) if not _satisfied(b))

    node_views = tuple(
        _build_node_view(
            node,
            proj=projections[node],
            title=nodes[node].get("title"),
            blocks=tuple(sorted(blocks.get(node, ()))),
            blocked_by=tuple(sorted(blocked_by.get(node, ()))),
            open_blocked_by=_open(node),
            dead_blocked_by=tuple(
                b for b in _open(node) if state_by_id.get(b) in dead_values
            ),
            spawned_from=spawned_from.get(node),
            effective_on_main=on_main_by_id.get(node, False),
        )
        for node in sorted(nodes)
    )

    fv = compute_frontier(store, persist=False)
    frontier = FrontierSummary(
        snapshot_id=fv.snapshot_id,
        wip=fv.wip,
        max_lanes=fv.max_lanes,
        occupied_lanes=fv.occupied_lanes,
        free_lanes=fv.free_lanes,
        stale_lanes=fv.stale_lanes,
        candidates=tuple(
            CandidateLine(node=c.node, why=c.why, in_flight=c.in_flight)
            for c in fv.candidates
        ),
        excluded=tuple(ExcludedLine(node=e.node, reason=e.reason) for e in fv.excluded),
    )

    # Derive pause/authority from the same graph read as nodes/edges, so the
    # snapshot is one atomic view (no re-read that could straddle a live write).
    # Absent sections stay fail-closed: no pause section -> not paused, no
    # authority section -> shadow (never fabricated).
    pause_state = graph.get("pause")
    paused = isinstance(pause_state, dict) and pause_state.get("active") is True
    pause_reason = pause_state.get("reason") if paused else None
    authority = graph.get("authority")
    binding = isinstance(authority, dict) and authority.get("binding") is True

    read_findings = tuple(
        f.detail for f in (store.project_all().findings + graph_findings(store))
    )

    return Snapshot(
        program=store.root.name,
        nodes=node_views,
        edges=tuple(
            EdgeView(kind=e["kind"], src=e["src"], dst=e["dst"]) for e in edges
        ),
        frontier=frontier,
        paused=paused,
        pause_reason=pause_reason,
        binding=binding,
        read_findings=read_findings,
    )


def node_view(snapshot: Snapshot, node_id: str) -> NodeView | None:
    for view in snapshot.nodes:
        if view.id == node_id:
            return view
    return None


def snapshot_to_json(snapshot: Snapshot) -> str:
    from dataclasses import asdict

    return json.dumps(asdict(snapshot), indent=2, sort_keys=True)
