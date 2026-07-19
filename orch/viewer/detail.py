"""Node-detail panel: everything known about the selected node.

Pure render of one NodeView, so it is unit-testable without a running
app. RULE 1 on the display side: an absent fact renders the literal
``unknown``/``(none)``, never a blank that reads as a valid value.
"""

from __future__ import annotations

from orch.snapshot import NodeView


def _integration_line(view: NodeView) -> str:
    """Integration status: on main / solved-awaiting-merge / not on main."""
    if view.effective_on_main:
        base = "[green]integration: on main[/]"
    elif view.state == "solved":
        base = "[yellow]integration: solved, awaiting merge[/]"
    else:
        base = "integration: not on main"
    intg = view.integration
    if intg.pr_url or intg.pr_state:
        base += f" (PR {intg.pr_state or '?'}: {intg.pr_url or '?'})"
    return base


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
    lines.append(_integration_line(view))
    lines.append("")

    # A blocker is satisfied only when solved AND on main; a dead blocker
    # (terminal, never solves) is surfaced loudly for a decision (R6).
    if view.open_blocked_by:
        lines.append(f"[red]blocked by: {', '.join(view.open_blocked_by)}[/]")
    else:
        lines.append("blocked by: (none, ready)")
    if view.dead_blocked_by:
        lines.append(
            f"[b white on red] blocked by DEAD node(s):"
            f" {', '.join(view.dead_blocked_by)} [/] -- needs a decision"
        )
    if view.blocked_by:
        lines.append(f"depends on: {', '.join(view.blocked_by)}")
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
