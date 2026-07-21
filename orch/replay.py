"""Point-in-time replay and the proof report (P20).

The total order is ``(timestamp, ordinal)``; a cut renders exactly the
events visible at that instant, so the oracle never sees the future
(AE7). Coverage (every divergence classified) is reported separately
from quality (user-pinned held-out agreement); the report refuses to
render with unclassified divergences.
"""

from __future__ import annotations

from typing import Any

from orch.lifecycle import (
    LifecycleView,
    NodeState,
    project_lifecycle,
)
from orch.schema import Event, Finding, OrchError
from orch.store import Store

VALID_DIVERGENCE_CLASSES = frozenset(
    {
        "new-information",
        "re-adjudication-of-standing-evidence",
        "equivalent",
        "oracle-better",
        "oracle-worse",
    }
)

_HELD_OUT_TYPES = frozenset(
    {"dispatch_attempted", "adjudication", "verdict", "override"}
)


class ReportError(OrchError):
    pass


# ---- point-in-time projection --------------------------------------------------


def events_at(store: Store, *, ts: str, ordinal: int | None = None) -> tuple[Event, ...]:
    visible: list[Event] = []
    for event in store.project_all().events:  # already sorted by (ts, ordinal)
        if event.ts < ts or (
            event.ts == ts and (ordinal is None or event.ordinal <= ordinal)
        ):
            visible.append(event)
    return tuple(visible)


def _per_node(events: tuple[Event, ...]) -> dict[str, list[Event]]:
    grouped: dict[str, list[Event]] = {}
    for event in events:
        grouped.setdefault(event.node, []).append(event)
    return grouped


def views_at(events: tuple[Event, ...]) -> dict[str, LifecycleView]:
    return {
        node: project_lifecycle(tuple(evs))
        for node, evs in _per_node(events).items()
    }


def edges_at(events: tuple[Event, ...]) -> set[tuple[str, str, str]]:
    """Edges known at the cut: edge_added events plus spawned parents."""
    edges: set[tuple[str, str, str]] = set()
    for event in events:
        data = event.data or {}
        if event.type == "edge_added" and {"kind", "src", "dst"} <= set(data):
            edges.add((data["kind"], data["src"], data["dst"]))
        elif event.type == "spawned" and "parent" in data:
            edges.add(("spawned-from", event.node, data["parent"]))
    return edges


def startable_at(events: tuple[Event, ...]) -> list[str]:
    """Startability recomputed purely from events visible at the cut.

    Uses the same two-part gate as the live frontier: a blocker is
    satisfied only when it is solved AND (effectively) on main.
    """
    from orch.integration import effective_on_main

    views = views_at(events)
    edges = edges_at(events)
    per_node = _per_node(events)
    out: list[str] = []
    for node in sorted(views):
        if views[node].state != NodeState.DISPATCHABLE:
            continue
        open_blockers = [
            src
            for kind, src, dst in edges
            if kind == "hard-blocker" and dst == node
            and views.get(src) is not None
            and not (
                views[src].state == NodeState.SOLVED
                and effective_on_main(per_node.get(src, []))
            )
        ]
        if open_blockers:
            out.append(f"excluded: {node} -- blocked by {sorted(open_blockers)}")
        else:
            out.append(f"startable: {node}")
    return out


# ---- trap projections -----------------------------------------------------------


def stale_anchor_findings(events: tuple[Event, ...]) -> tuple[Finding, ...]:
    """A review-scope anchor is stale once a later rebase renews the lineage."""
    findings: list[Finding] = []
    for node, node_events in _per_node(events).items():
        for index, event in enumerate(node_events):
            if event.type != "review_anchor":
                continue
            data = event.data or {}
            if "anchor_sha" not in data:
                findings.append(
                    Finding(
                        kind="stale-anchor", file=node, line_no=0,
                        detail="review_anchor event without anchor_sha (malformed)",
                    )
                )
                continue
            if any(e.type == "rebase" for e in node_events[index + 1:]):
                findings.append(
                    Finding(
                        kind="stale-anchor", file=node, line_no=0,
                        detail=(
                            f"anchor {data['anchor_sha']} predates a rebase;"
                            " recompute the review scope at dispatch time"
                        ),
                    )
                )
    return tuple(findings)


# ---- proof report ---------------------------------------------------------------


def render_proof_report(
    *,
    traps: dict[str, str],
    divergences: list[dict[str, Any]],
    quality: dict[str, Any],
) -> str:
    classified: dict[str, int] = {}
    for divergence in divergences:
        cls = divergence.get("class")
        if cls is None:
            raise ReportError(
                f"unclassified divergence {divergence.get('decision')!r};"
                " the report refuses to render until every divergence carries"
                " exactly one class"
            )
        if cls not in VALID_DIVERGENCE_CLASSES:
            raise ReportError(
                f"unknown divergence class {cls!r};"
                f" known: {sorted(VALID_DIVERGENCE_CLASSES)}"
            )
        classified[cls] = classified.get(cls, 0) + 1

    lines = ["# orch proof report", "## traps"]
    if not traps:
        lines.append("none evaluated")
    for name in sorted(traps):
        lines.append(f"{name}: {traps[name]}")
    lines.append("## coverage")
    lines.append(f"{len(divergences)}/{len(divergences)} classified")
    for cls in sorted(classified):
        lines.append(f"{cls}: {classified[cls]}")
    lines.append("## quality")
    if not quality:
        lines.append("none")
    for key in sorted(quality):
        lines.append(f"{key}: {quality[key]}")
    return "\n".join(lines) + "\n"


def emit_held_out_candidates(store: Store) -> list[dict[str, Any]]:
    """Decision points for the user to pin expected actions against (P20)."""
    candidates: list[dict[str, Any]] = []
    for event in store.project_all().events:
        if event.type not in _HELD_OUT_TYPES:
            continue
        candidates.append(
            {
                "node": event.node,
                "type": event.type,
                "ts": event.ts,
                "ordinal": event.ordinal,
                "data": event.data,
            }
        )
    return candidates
