"""orch brief: the five-block state-recovery payload, plus monitor registry.

Replaces hand-written compaction payloads: baseline numbers, lane map,
settled nodes, the ranked queue, and standing traps, all rendered from
projections. A historical cut (``at``) renders only events visible at
that timestamp; the queue is then recomputed from the event log alone
(edge_added / spawned events), the point-in-time primitive U10 extends.
"""

from __future__ import annotations

import json
from typing import Any

from orch.capture import logical_dispatches
from orch.frontier import compute_frontier
from orch.graph import graph_findings
from orch.lifecycle import NodeState, project_lifecycle
from orch.replay import startable_at
from orch.schema import Event, OrchError
from orch.store import Store, _atomic_write_text

_SETTLED_STATES = {
    NodeState.SOLVED,
    NodeState.SUPERSEDED,
    NodeState.TRANSFERRED,
    NodeState.ABANDONED,
    NodeState.CANCELLED,
}


def _events_until(events: tuple[Event, ...], at: str | None) -> tuple[Event, ...]:
    if at is None:
        return events
    return tuple(e for e in events if e.ts <= at)


def _by_node(events: tuple[Event, ...]) -> dict[str, list[Event]]:
    grouped: dict[str, list[Event]] = {}
    for event in events:
        grouped.setdefault(event.node, []).append(event)
    return grouped


def render_brief(store: Store, *, at: str | None = None) -> str:
    all_events = _events_until(store.project_all().events, at)
    per_node = _by_node(all_events)
    lines: list[str] = [f"# orch brief -- {store.root.name}"]
    if at is not None:
        lines.append(f"(historical cut at {at})")

    # baseline: the latest baseline event wins
    lines.append("## baseline")
    baseline = None
    for event in all_events:
        if event.type == "baseline":
            baseline = event
    if baseline is None or not baseline.data:
        lines.append("none")
    else:
        for key in sorted(baseline.data):
            lines.append(f"{key}: {baseline.data[key]}")

    # lanes: logical dispatches, retries collapsed
    lines.append("## lanes")
    dispatches = logical_dispatches(all_events)
    if not dispatches:
        lines.append("none")
    for d in dispatches:
        outcome = d.latest_outcome if d.latest_outcome is not None else "unreconciled"
        lines.append(f"{d.lane} -> {d.node} attempt {d.attempts} {outcome}")

    # settled nodes
    lines.append("## settled")
    settled_lines: list[str] = []
    views = {node: project_lifecycle(tuple(evs)) for node, evs in per_node.items()}
    for node in sorted(views):
        view = views[node]
        if view.state in _SETTLED_STATES:
            merge_sha = ""
            for event in reversed(per_node[node]):
                if event.type == "merge" and event.data and "tip_sha" in event.data:
                    merge_sha = f" tip {event.data['tip_sha'][:12]}"
                    break
            settled_lines.append(f"{node} ({view.state}, epoch {view.epoch}){merge_sha}")
    lines.extend(settled_lines or ["none"])

    # queue: live frontier, or the event-log recomputation at a cut
    lines.append("## queue")
    if at is None:
        frontier = compute_frontier(store, persist=False)
        if not frontier.candidates:
            lines.append("none startable")
        for i, c in enumerate(frontier.candidates, 1):
            lines.append(f"{i}. {c.node} -- {c.why}")
        for e in frontier.excluded:
            lines.append(f"excluded: {e.node} -- {e.reason}")
    else:
        lines.extend(startable_at(all_events) or ["none startable"])

    # traps: standing trap notes + every store finding
    lines.append("## traps")
    trap_lines: list[str] = []
    for event in all_events:
        if event.type == "trap" and event.data is not None and "note" in event.data:
            trap_lines.append(f"trap: {event.data['note']}")
    for finding in store.project_all().findings:
        trap_lines.append(f"finding: {finding.kind} {finding.file}:{finding.line_no}")
    for finding in graph_findings(store):
        trap_lines.append(f"finding: {finding.kind} -- {finding.detail}")
    lines.extend(trap_lines or ["none"])

    return "\n".join(lines) + "\n"


# ---- monitor registry (post-compaction re-arm, R25/R27) ----------------------


class MonitorError(OrchError):
    pass


def _monitors_path(store: Store):
    return store.root / "monitors.json"


def _read_monitors(store: Store) -> list[dict[str, Any]]:
    path = _monitors_path(store)
    if not path.is_file():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def register_monitor(store: Store, *, monitor_id: str, note: str) -> None:
    with store._lock():
        monitors = [m for m in _read_monitors(store) if m["id"] != monitor_id]
        monitors.append({"id": monitor_id, "note": note})
        _atomic_write_text(
            _monitors_path(store),
            json.dumps(sorted(monitors, key=lambda m: m["id"]), indent=2) + "\n",
        )


def list_monitors(store: Store) -> list[dict[str, Any]]:
    return _read_monitors(store)


def remove_monitor(store: Store, *, monitor_id: str) -> None:
    with store._lock():
        monitors = _read_monitors(store)
        remaining = [m for m in monitors if m["id"] != monitor_id]
        if len(remaining) == len(monitors):
            raise MonitorError(f"no monitor registered under {monitor_id!r}")
        _atomic_write_text(
            _monitors_path(store), json.dumps(remaining, indent=2) + "\n"
        )
