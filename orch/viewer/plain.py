"""Dependency-free text render of a Snapshot.

Backs ``orch watch --once`` (a non-TTY glance and a CI smoke) and never
imports textual, so it works even where the TUI cannot run.
"""

from __future__ import annotations

from collections import defaultdict

from orch.snapshot import Snapshot


def summary_line(snapshot: Snapshot) -> str:
    fr = snapshot.frontier
    mode = "BINDING" if snapshot.binding else "shadow"
    line = (
        f"orch {snapshot.program} -- {mode}, wip {fr.wip}, "
        f"lanes {fr.occupied_lanes}/{fr.max_lanes} busy, {fr.free_lanes} free"
    )
    if fr.stale_lanes:
        line += f", {fr.stale_lanes} stale"
    return line


def render_plain(snapshot: Snapshot) -> str:
    lines: list[str] = [summary_line(snapshot)]
    if snapshot.paused:
        lines.append(f"PAUSED: {snapshot.pause_reason or 'no reason recorded'}")
    lines.append("")

    by_state: dict[str, list] = defaultdict(list)
    for node in snapshot.nodes:
        by_state[node.state].append(node)
    for state in sorted(by_state):
        group = by_state[state]
        lines.append(f"{state} ({len(group)})")
        for node in group:
            if node.blocked_by:
                suffix = f"   blocked-by: {', '.join(node.blocked_by)}"
            elif node.blocks:
                suffix = f"   blocks: {', '.join(node.blocks)}"
            else:
                suffix = ""
            title = f" -- {node.title}" if node.title else ""
            lines.append(f"  {node.id}{title}{suffix}")

    if snapshot.read_findings:
        lines.append("")
        lines.append(f"findings ({len(snapshot.read_findings)}):")
        lines.extend(f"  - {detail}" for detail in snapshot.read_findings)

    return "\n".join(lines)
