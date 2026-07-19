"""Graph mutations: crash-safe spawn, typed edges, ingestion, findings.

All mutations run under the store lock; ``graph.json`` registration is
the single atomic commit point (P4). Spawn is node-file-first, so a
crash between the two writes leaves a detectable orphan node file,
never a dangling edge.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from orch.lifecycle import (
    UNKNOWN_INCOMPLETE,
    IllegalTransitionError,
    NodeState,
    SPAWN_STATES,
    project_lifecycle,
    validate_transition,
)
from orch.schema import (
    Authority,
    Finding,
    OrchError,
    UnregisteredNodeError,
    now_ts,
    validate_node_id,
)
from orch.store import Store

EDGE_KINDS = frozenset(
    {"hard-blocker", "soft-ordering", "file-collision", "spawned-from", "superseded-by"}
)
# Kinds that impose an ordering; a cycle among them makes the program unschedulable.
ORDERING_KINDS = frozenset({"hard-blocker", "soft-ordering"})


class EdgeValidationError(OrchError):
    pass


class GraphCycleError(OrchError):
    pass


class IngestValidationError(OrchError):
    pass


# ---- spawn ----------------------------------------------------------------


def spawn(
    store: Store,
    node_id: str,
    *,
    parent: str | None = None,
    title: str | None = None,
    initial_state: NodeState | str = NodeState.DRAFT,
    author: str = "orchestrator",
) -> None:
    validate_node_id(node_id)
    initial_state = NodeState(initial_state)
    if initial_state not in SPAWN_STATES:
        raise IllegalTransitionError(
            f"cannot spawn {node_id!r} into {initial_state.value};"
            f" spawn states are {sorted(s.value for s in SPAWN_STATES)}"
        )
    with store._lock():
        graph = store._read_graph()
        if parent is not None and parent not in graph["nodes"]:
            raise UnregisteredNodeError(f"spawn parent {parent!r} is not registered")
        node_file = store.node_log_path(node_id)
        if node_id in graph["nodes"] and node_file.exists():
            return  # already fully spawned; idempotent
        if not node_file.exists():
            data: dict[str, Any] = {"initial_state": initial_state.value}
            if title is not None:
                data["title"] = title
            if parent is not None:
                data["parent"] = parent
            store._write_event_locked(
                node=node_id,
                event_type="spawned",
                author=author,
                authority=Authority.VERIFIED,
                data=data,
                emitter_verb="orch spawn",
            )
        if node_id not in graph["nodes"]:
            entry: dict[str, Any] = {"registered_at": now_ts()}
            if title is not None:
                entry["title"] = title
            graph["nodes"][node_id] = entry
        if parent is not None:
            edge = {"kind": "spawned-from", "src": node_id, "dst": parent}
            if edge not in graph["edges"]:
                graph["edges"].append(edge)
        store._write_graph(graph)


# ---- edges ----------------------------------------------------------------


def add_edge(
    store: Store, *, kind: str, src: str, dst: str, author: str = "orchestrator"
) -> None:
    if kind not in EDGE_KINDS:
        raise EdgeValidationError(
            f"unknown edge kind {kind!r}; known kinds: {sorted(EDGE_KINDS)}"
        )
    if src == dst:
        raise EdgeValidationError(f"self-edge on {src!r} refused")
    with store._lock():
        graph = store._read_graph()
        for endpoint in (src, dst):
            if endpoint not in graph["nodes"]:
                raise UnregisteredNodeError(
                    f"edge endpoint {endpoint!r} is not registered"
                )
        edge = {"kind": kind, "src": src, "dst": dst}
        if edge in graph["edges"]:
            return
        if kind in ORDERING_KINDS:
            cycle = _find_ordering_cycle(graph["edges"] + [edge])
            if cycle is not None:
                raise GraphCycleError(
                    "blocking cycle refused: " + " -> ".join(cycle)
                )
        # event-first (discovery timestamp for point-in-time replay), then the
        # graph.json commit point; a crash in between leaves a replayable event
        # and a missing edge, healed by retrying (dedup is by edge identity)
        store._write_event_locked(
            node=src,
            event_type="edge_added",
            author=author,
            authority=Authority.CLAIM,
            data=dict(edge),
        )
        graph["edges"].append(edge)
        store._write_graph(graph)


def _find_ordering_cycle(edges: list[dict[str, Any]]) -> list[str] | None:
    adjacency: dict[str, list[str]] = {}
    for edge in edges:
        if edge["kind"] in ORDERING_KINDS:
            adjacency.setdefault(edge["src"], []).append(edge["dst"])

    WHITE, GRAY, BLACK = 0, 1, 2
    color: dict[str, int] = {}
    path: list[str] = []

    def dfs(u: str) -> list[str] | None:
        color[u] = GRAY
        path.append(u)
        for v in adjacency.get(u, []):
            if color.get(v, WHITE) == GRAY:
                return path[path.index(v):] + [v]
            if color.get(v, WHITE) == WHITE:
                found = dfs(v)
                if found is not None:
                    return found
        color[u] = BLACK
        path.pop()
        return None

    for start in list(adjacency):
        if color.get(start, WHITE) == WHITE:
            found = dfs(start)
            if found is not None:
                return found
    return None


# ---- transitions -----------------------------------------------------------


def record_transition(
    store: Store,
    node: str,
    *,
    to: NodeState | str,
    reason: str,
    author: str = "orchestrator",
    emitter_verb: str = "orch state",
) -> None:
    to = NodeState(to)
    with store._lock():
        view = project_lifecycle(store.project_node(node).events)
        if view.state == UNKNOWN_INCOMPLETE:
            raise IllegalTransitionError(
                f"node {node!r} has no lifecycle yet; spawn it first"
            )
        validate_transition(view.state, to)
        store.append(
            node=node,
            event_type="state",
            author=author,
            authority=Authority.VERIFIED,
            data={"to": to.value, "reason": reason},
            emitter_verb=emitter_verb,
        )


# ---- ingestion --------------------------------------------------------------


@dataclass(frozen=True)
class GraphDiff:
    added_nodes: tuple[str, ...]
    removed_nodes: tuple[str, ...]
    added_edges: tuple[dict[str, Any], ...]
    removed_edges: tuple[dict[str, Any], ...]

    @property
    def is_empty(self) -> bool:
        return not (
            self.added_nodes
            or self.removed_nodes
            or self.added_edges
            or self.removed_edges
        )


def _validated_doc(
    store: Store, doc: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if not isinstance(doc, dict) or "nodes" not in doc:
        raise IngestValidationError("ingest doc must be an object with 'nodes'")
    nodes = doc["nodes"]
    edges = doc.get("edges", [])
    seen: set[str] = set()
    for item in nodes:
        if not isinstance(item, dict) or "id" not in item:
            raise IngestValidationError(f"node entry without id: {item!r}")
        validate_node_id(item["id"])
        if item["id"] in seen:
            raise IngestValidationError(f"duplicate node id {item['id']!r}")
        seen.add(item["id"])
        if "state" in item and NodeState(item["state"]) not in SPAWN_STATES:
            raise IngestValidationError(
                f"node {item['id']!r}: ingest state must be a spawn state"
            )
    graph = store._read_graph()
    known = seen | set(graph["nodes"])
    for edge in edges:
        if edge.get("kind") not in EDGE_KINDS:
            raise EdgeValidationError(f"edge with unknown kind: {edge!r}")
        for endpoint_key in ("src", "dst"):
            if edge.get(endpoint_key) not in known:
                raise EdgeValidationError(
                    f"edge references unknown node {edge.get(endpoint_key)!r}: {edge!r}"
                )
        if edge["src"] == edge["dst"]:
            raise EdgeValidationError(f"self-edge refused: {edge!r}")
    cycle = _find_ordering_cycle(graph["edges"] + list(edges))
    if cycle is not None:
        raise GraphCycleError("blocking cycle refused: " + " -> ".join(cycle))
    return nodes, edges


def diff_ingest(store: Store, doc: dict[str, Any]) -> GraphDiff:
    nodes, edges = _validated_doc(store, doc)
    graph = store._read_graph()
    doc_ids = {n["id"] for n in nodes}
    graph_ids = set(graph["nodes"])
    normalized = [{"kind": e["kind"], "src": e["src"], "dst": e["dst"]} for e in edges]
    edge_key = lambda e: (e["kind"], e["src"], e["dst"])  # noqa: E731
    doc_edges = {edge_key(e): e for e in normalized}
    graph_edges = {edge_key(e): e for e in graph["edges"]}
    return GraphDiff(
        added_nodes=tuple(sorted(doc_ids - graph_ids)),
        removed_nodes=tuple(sorted(graph_ids - doc_ids)),
        added_edges=tuple(
            doc_edges[k] for k in sorted(doc_edges.keys() - graph_edges.keys())
        ),
        removed_edges=tuple(
            graph_edges[k] for k in sorted(graph_edges.keys() - doc_edges.keys())
        ),
    )


def apply_ingest(store: Store, doc: dict[str, Any]) -> GraphDiff:
    """Validate the whole doc, then apply additions (grow-only).

    Removals are reported by the diff but never applied implicitly;
    retiring a node takes an explicit lifecycle verb.
    """
    with store._lock():
        nodes, edges = _validated_doc(store, doc)
        diff = diff_ingest(store, doc)
        by_id = {n["id"]: n for n in nodes}
        for node_id in diff.added_nodes:
            item = by_id[node_id]
            spawn(
                store,
                node_id,
                title=item.get("title"),
                initial_state=item.get("state", NodeState.DRAFT),
            )
        for edge in diff.added_edges:
            add_edge(store, kind=edge["kind"], src=edge["src"], dst=edge["dst"])
        return diff


# ---- authority ---------------------------------------------------------------


def is_binding(store: Store) -> bool:
    """Shadow by default: absent authority section never fabricates a bind."""
    graph = store._read_graph()
    authority = graph.get("authority")
    if authority is None:
        return False
    return authority.get("binding") is True


# ---- pause (enforcement suspension) ------------------------------------------

_PAUSE_NODE = "orch-pause"


class PauseError(OrchError):
    pass


def _record_pause_event(
    store: Store, data: dict[str, Any], *, emitter_verb: str
) -> None:
    if _PAUSE_NODE not in store.registered_nodes():
        store.register_node(_PAUSE_NODE, title="enforcement pause trail")
    store.append(
        node=_PAUSE_NODE,
        event_type="pause",
        author="orchestrator",
        authority=Authority.CLAIM,
        data=data,
        emitter_verb=emitter_verb,
    )


def pause(store: Store, *, reason: str) -> None:
    """Suspend enforcement loudly; the reason is mandatory and recorded."""
    if not reason or not reason.strip():
        raise PauseError(
            "pause requires a non-empty reason; enforcement is suspended only"
            " by a logged, reasoned verb, never silently"
        )
    with store._lock():
        graph = store._read_graph()
        graph["pause"] = {"active": True, "reason": reason, "paused_at": now_ts()}
        store._write_graph(graph)
        _record_pause_event(
            store, {"action": "pause", "reason": reason}, emitter_verb="orch pause"
        )


def resume(store: Store) -> None:
    with store._lock():
        graph = store._read_graph()
        graph["pause"] = {"active": False, "resumed_at": now_ts()}
        store._write_graph(graph)
        _record_pause_event(store, {"action": "resume"}, emitter_verb="orch resume")


def is_paused(store: Store) -> bool:
    """Absent pause section never fabricates a pause: enforcement stays ON."""
    pause_state = store._read_graph().get("pause")
    if pause_state is None:
        return False
    return pause_state.get("active") is True


# ---- findings ---------------------------------------------------------------


def graph_findings(store: Store) -> tuple[Finding, ...]:
    """Surface structural problems: orphans, dangling edges, reactivated blockers."""
    findings: list[Finding] = []
    graph = store._read_graph()
    registered = set(graph["nodes"])

    for path in sorted(store.nodes_dir.glob("*.jsonl")):
        if path.stem not in registered:
            findings.append(
                Finding(
                    kind="orphan-node-file",
                    file=str(path),
                    line_no=0,
                    detail=f"node file without graph registration: {path.stem!r}"
                    " (crash between spawn's node-file write and graph commit;"
                    " retry the spawn to heal)",
                )
            )

    for edge in graph["edges"]:
        for endpoint in (edge["src"], edge["dst"]):
            if endpoint not in registered:
                findings.append(
                    Finding(
                        kind="dangling-edge",
                        file=str(store.graph_path),
                        line_no=0,
                        detail=f"edge {edge} references unregistered node {endpoint!r}",
                    )
                )

    views = {
        node: project_lifecycle(store.project_node(node).events)
        for node in registered
    }
    for edge in graph["edges"]:
        if edge["kind"] != "hard-blocker":
            continue
        # dangling endpoints are surfaced above; no view means exactly that
        view = views.get(edge["src"])
        if view is None:
            continue
        if view.epoch > 0 and view.state != NodeState.SOLVED:
            findings.append(
                Finding(
                    kind="reactivated-blocker",
                    file=str(store.graph_path),
                    line_no=0,
                    detail=(
                        f"reopened blocker {edge['src']!r} (epoch {view.epoch},"
                        f" state {view.state}) re-blocks successor {edge['dst']!r}"
                    ),
                )
            )
    return tuple(findings)


def load_ingest_doc(path: Path) -> dict[str, Any]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise IngestValidationError(f"cannot read ingest doc {path}: {exc}") from exc
    if not isinstance(doc, dict):
        raise IngestValidationError("ingest doc must be a JSON object")
    return doc
