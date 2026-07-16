"""orch export: deterministic per-program markdown for docs/agent-runs/.

Projection only, never authority. Byte-identical for a fixed store: the
render carries no wall-clock stamp; the newest event timestamp in the
store is the natural version marker.
"""

from __future__ import annotations

from orch.graph import graph_findings
from orch.lifecycle import project_lifecycle
from orch.store import Store


def render_export(store: Store) -> str:
    projection = store.project_all()
    per_node: dict[str, list] = {}
    for event in projection.events:
        per_node.setdefault(event.node, []).append(event)

    lines: list[str] = [f"# orch export -- {store.root.name}"]
    if projection.events:
        last = projection.events[-1]
        lines.append(f"through event ordinal {last.ordinal} at {last.ts}")
    lines.append("")

    graph = store._read_graph()
    for node in sorted(graph["nodes"]):
        events = per_node.get(node, [])
        view = project_lifecycle(tuple(events))
        lines.append(f"## {node}")
        title = graph["nodes"][node].get("title")
        if title:
            lines.append(f"title: {title}")
        lines.append(f"state: {view.state} (epoch {view.epoch})")
        lines.append(f"events: {len(events)}")
        edges = [
            e for e in graph["edges"] if node in (e["src"], e["dst"])
        ]
        for edge in sorted(edges, key=lambda e: (e["kind"], e["src"], e["dst"])):
            lines.append(f"edge: {edge['src']} -[{edge['kind']}]-> {edge['dst']}")
        for event in events:
            if event.type in ("merge", "verdict", "gate_result", "adjudication"):
                lines.append(
                    f"{event.type}: {_compact(event.data)} [{event.authority}]"
                )
        lines.append("")

    lines.append("## findings")
    findings = list(projection.findings) + list(graph_findings(store))
    if not findings:
        lines.append("none")
    for finding in findings:
        lines.append(f"- {finding.kind} {finding.file}:{finding.line_no} {finding.detail}")
    return "\n".join(lines) + "\n"


def _compact(data: dict | None) -> str:
    if not data:
        return "{}"
    parts = [f"{k}={data[k]}" for k in sorted(data)]
    return " ".join(str(p) for p in parts)
