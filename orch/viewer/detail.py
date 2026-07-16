"""Node-detail panel: everything known about the selected node.

Pure render of one NodeView, so it is unit-testable without a running
app. RULE 1 on the display side: an absent fact renders the literal
``unknown``/``(none)``, never a blank that reads as a valid value.
"""

from __future__ import annotations

from orch.snapshot import NodeView


def render_detail(view: NodeView) -> str:
    lines: list[str] = [f"[b]{view.id}[/]", view.title or "[dim](no title)[/]", ""]

    epoch = f" (epoch {view.epoch})" if view.epoch else ""
    lines.append(f"state: {view.state}{epoch}")
    lines.append(f"template: {view.template or 'unknown'}")
    lines.append(f"stage: {view.stage or 'unknown'}")
    if view.lane:
        lines.append(f"lane: {view.lane} ({view.dispatch_outcome or 'open'})")
    else:
        lines.append("lane: unknown")
    lines.append("")

    lines.append(f"blocked-by: {', '.join(view.blocked_by) or '(none)'}")
    lines.append(f"blocks: {', '.join(view.blocks) or '(none)'}")
    if view.spawned_from:
        lines.append(f"spawned-from: {view.spawned_from}")
    lines.append("")

    lines.append("recent events:")
    if not view.recent_events:
        lines.append("  (none)")
    for event in view.recent_events:
        detail = f" {event.detail}" if event.detail else ""
        lines.append(f"  {event.ts} [{event.authority}] {event.type}{detail}")

    if view.findings:
        lines.append("")
        lines.append("[red]findings:[/]")
        lines.extend(f"  - {detail}" for detail in view.findings)

    return "\n".join(lines)
