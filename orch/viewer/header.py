"""Header: dispatch capacity and program mode, always visible.

Pure render of the snapshot's frontier summary plus pause/authority
state and any store-read findings, so store trouble is never silent.
"""

from __future__ import annotations

from orch.snapshot import Snapshot


_VIEW_LABEL = {
    "execution": "view: execution-chain (t: tree)",
    "containment": "view: plan-tree (t: exec)",
}


def render_header(snapshot: Snapshot, view_mode: str = "execution") -> str:
    fr = snapshot.frontier
    mode = "[b green]BINDING[/]" if snapshot.binding else "[dim]shadow[/]"
    parts = [
        f"[b]{snapshot.program}[/]",
        mode,
        f"wip {fr.wip}",
        f"lanes {fr.occupied_lanes}/{fr.max_lanes} busy",
        f"{fr.free_lanes} free",
        f"[cyan]{_VIEW_LABEL.get(view_mode, view_mode)}[/]",
    ]
    if fr.stale_lanes:
        parts.append(f"[yellow]{fr.stale_lanes} stale[/]")
    lines = ["  |  ".join(parts)]

    if snapshot.paused:
        reason = snapshot.pause_reason or "no reason recorded"
        lines.append(f"[b white on red] PAUSED [/] {reason}")

    if snapshot.read_findings:
        lines.append(
            f"[yellow]! {len(snapshot.read_findings)} store finding(s)"
            " -- see a node's detail[/]"
        )

    return "\n".join(lines)
