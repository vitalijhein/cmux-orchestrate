"""Ledger extractor: H2/H3 sections, both observed date formats, tokens.

Observed conventions (characterized against real excerpts in tests/fixtures):
- ``## Title — YYYY-MM-DD`` (trailing date, date-only precision)
- ``### YYYY-MM-DD HH:MM [CEST.] Title`` (leading wall-clock datetime)
- undated structural headings (``## Ledger contract``)

Ledger wall-clock times are CEST (UTC+2); date-only headings become
midnight UTC and are flagged ``date_only``. Every ingested event is
marked ``reconstructed`` with ``ledger-transcribed`` provenance and a
source pointer; unknown facts stay absent. Anything unrepresentable
surfaces as an explicit finding, never a dropped line.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from orch.graph import add_edge, record_transition
from orch.lifecycle import (
    UNKNOWN_INCOMPLETE,
    IllegalTransitionError,
    NodeState,
    project_lifecycle,
)
from orch.schema import (
    Authority,
    Event,
    Finding,
    InvalidNodeIdError,
    OrchError,
    Provenance,
    validate_node_id,
)
from orch.store import Store

_CEST_OFFSET = timedelta(hours=2)  # observed ledger convention

_HEADING_RE = re.compile(r"^(#{2,3}) (.+)$")
_LEADING_DT_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2}) (~?)(\d{2}):(\d{2}|\dx)(?: CEST)?\.?\s*(.*)$"
)
_TRAILING_DT_RE = re.compile(r"^(.*?)\s+(?:—|--)\s+(\d{4}-\d{2}-\d{2})$")
# third observed format: "Wake 2026-07-13 07:49 CEST (post-compact) — title",
# "MERGE 2026-07-13 08:42 CEST — ...", including approximate "~13:40" times
# and minute-masked "03:5x" times from self-compacted entries
_EMBEDDED_DT_RE = re.compile(
    r"^([A-Za-z][\w-]*) (\d{4}-\d{2}-\d{2}) (~?)(\d{2}):(\d{2}|\dx)(?: CEST)?\s*(.*)$"
)

MERGED_RE = re.compile(r"\bMERGED ([0-9a-f]{7,40})\b")
SATISFIED_RE = re.compile(r"\bSATISFIED_BY\(([^)]+)\)")
SUPERSEDED_RE = re.compile(r"\bSUPERSEDED_BY\(([^)]+)\)")
JOB_ID_RE = re.compile(r"\b[a-z0-9_]+_\d{8}T\d{6}_[0-9a-f]{4}\b")

VALID_CORRECTION_CLASSES = frozenset(
    {"new-information", "re-adjudication-of-standing-evidence"}
)


class LedgerParseError(OrchError):
    pass


@dataclass(frozen=True)
class LedgerSection:
    title: str
    ts: str | None  # None for undated structural sections; never fabricated
    date_only: bool
    approximate: bool  # "~13:40" operator-estimated times stay marked
    body: str
    source_ref: str


def _utc_z(dt: datetime) -> str:
    return (
        dt.astimezone(timezone.utc)
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )


def parse_ledger(text: str, *, source: str) -> tuple[LedgerSection, ...]:
    sections: list[LedgerSection] = []
    heading: tuple[int, str] | None = None
    body_lines: list[str] = []

    def flush() -> None:
        if heading is None:
            return
        line_no, raw_title = heading
        title, ts, date_only, approximate = _parse_heading(raw_title)
        sections.append(
            LedgerSection(
                title=title,
                ts=ts,
                date_only=date_only,
                approximate=approximate,
                body="\n".join(body_lines).strip(),
                source_ref=f"{source}#L{line_no}",
            )
        )

    for line_no, line in enumerate(text.splitlines(), 1):
        match = _HEADING_RE.match(line)
        if match:
            flush()
            heading = (line_no, match.group(2).strip())
            body_lines = []
        elif heading is not None:
            body_lines.append(line)
    flush()
    return tuple(sections)


def _minute(raw: str) -> tuple[str, bool]:
    # "5x" (self-compacted coarse time) floors to "50", marked approximate
    if raw.endswith("x"):
        return f"{raw[0]}0", True
    return raw, False


def _parse_heading(raw_title: str) -> tuple[str, str | None, bool, bool]:
    leading = _LEADING_DT_RE.match(raw_title)
    if leading:
        date, approx, hour, raw_minute, title = leading.groups()
        minute, masked = _minute(raw_minute)
        naive = datetime.fromisoformat(f"{date}T{hour}:{minute}:00")
        ts = _utc_z(naive.replace(tzinfo=timezone(_CEST_OFFSET)))
        return title.strip(), ts, False, approx == "~" or masked
    trailing = _TRAILING_DT_RE.match(raw_title)
    if trailing:
        title, date = trailing.groups()
        ts = f"{date}T00:00:00.000000Z"  # date-only precision, midnight UTC
        return title.strip(), ts, True, False
    embedded = _EMBEDDED_DT_RE.match(raw_title)
    if embedded:
        prefix, date, approx, hour, raw_minute, rest = embedded.groups()
        minute, masked = _minute(raw_minute)
        naive = datetime.fromisoformat(f"{date}T{hour}:{minute}:00")
        ts = _utc_z(naive.replace(tzinfo=timezone(_CEST_OFFSET)))
        title = f"{prefix} {rest.lstrip('—-. ')}".strip()
        return title, ts, False, approx == "~" or masked
    return raw_title, None, False, False


# ---- machine tokens ----------------------------------------------------------


@dataclass(frozen=True)
class HarvestedTokens:
    merged_shas: tuple[str, ...]
    satisfied_by: tuple[str, ...]
    superseded_by: tuple[str, ...]
    job_ids: tuple[str, ...]


def _dedup(values: list[str]) -> tuple[str, ...]:
    seen: dict[str, None] = {}
    for value in values:
        seen.setdefault(value)
    return tuple(seen)


def harvest_tokens(body: str) -> HarvestedTokens:
    return HarvestedTokens(
        merged_shas=_dedup(MERGED_RE.findall(body)),
        satisfied_by=_dedup(SATISFIED_RE.findall(body)),
        superseded_by=_dedup(SUPERSEDED_RE.findall(body)),
        job_ids=_dedup(JOB_ID_RE.findall(body)),
    )


def section_candidates(sections: tuple[LedgerSection, ...]) -> list[dict[str, Any]]:
    """LLM-facing candidate list: the LLM maps these to nodes, the CLI validates."""
    candidates: list[dict[str, Any]] = []
    for section in sections:
        tokens = harvest_tokens(section.body)
        item: dict[str, Any] = {
            "type": "ledger_entry",
            "data": {"title": section.title},
            "source_refs": [section.source_ref],
        }
        if section.ts is not None:
            item["ts"] = section.ts
            if section.date_only:
                item["data"]["date_only"] = True
            if section.approximate:
                item["data"]["ts_approximate"] = True
        token_map = {
            "merged_shas": tokens.merged_shas,
            "satisfied_by": tokens.satisfied_by,
            "superseded_by": tokens.superseded_by,
            "job_ids": tokens.job_ids,
        }
        for key, values in token_map.items():
            if values:
                item["data"][key] = list(values)
        candidates.append(item)
    return candidates


# ---- token application --------------------------------------------------------


def apply_tokens(
    store: Store, node: str, tokens: HarvestedTokens, *, author: str = "reconstructor"
) -> tuple[tuple[Event, ...], tuple[Finding, ...]]:
    """Turn harvested tokens into lifecycle events and edges, fail-closed.

    Free-text SUPERSEDED_BY targets that are not registered node ids
    surface as findings; they are never guessed into edges.
    """
    events: list[Event] = []
    findings: list[Finding] = []
    with store._lock():
        registered = store.registered_nodes()
        for target in tokens.superseded_by:
            try:
                validate_node_id(target)
            except InvalidNodeIdError:
                findings.append(
                    Finding(
                        kind="unrepresentable-target",
                        file=node,
                        line_no=0,
                        detail=f"SUPERSEDED_BY target {target!r} is not a node id",
                    )
                )
                continue
            if target not in registered:
                findings.append(
                    Finding(
                        kind="unrepresentable-target",
                        file=node,
                        line_no=0,
                        detail=f"SUPERSEDED_BY target {target!r} is not registered",
                    )
                )
                continue
            add_edge(store, kind="superseded-by", src=node, dst=target, author=author)
            view = project_lifecycle(store.project_node(node).events)
            if view.state == UNKNOWN_INCOMPLETE:
                findings.append(
                    Finding(
                        kind="lifecycle-gap",
                        file=node,
                        line_no=0,
                        detail=f"{node!r} has no lifecycle; cannot mark superseded",
                    )
                )
                continue
            try:
                record_transition(
                    store,
                    node,
                    to=NodeState.SUPERSEDED,
                    reason=f"SUPERSEDED_BY({target})",
                    author=author,
                )
            except IllegalTransitionError as exc:
                findings.append(
                    Finding(kind="lifecycle-gap", file=node, line_no=0, detail=str(exc))
                )
        for sha in tokens.merged_shas + tokens.satisfied_by:
            events.append(
                store.append(
                    node=node,
                    event_type="merge_candidate",
                    author=author,
                    authority=Authority.CLAIM,
                    data={"sha": sha},
                    reconstructed=True,
                    provenance=Provenance.LEDGER_TRANSCRIBED,
                )
            )
    return tuple(events), tuple(findings)


# ---- reconstructed ingest ------------------------------------------------------


def ingest_reconstructed(
    store: Store, items: list[dict[str, Any]], *, author: str = "reconstructor"
) -> tuple[list[Event], list[Finding]]:
    """Validate and append LLM-mapped reconstructed events.

    Every appended event carries reconstructed + inferred_ordinal markers
    and ledger-transcribed provenance. Invalid items become explicit
    schema findings; valid siblings still land (loud partial progress).
    """
    events: list[Event] = []
    findings: list[Finding] = []
    prior_by_node: dict[str, list[dict[str, Any]]] = {}
    for node_id in store._read_graph().get("nodes", {}):
        prior_by_node[node_id] = [
            event.data or {} for event in store.project_node(node_id).events
        ]
    for index, item in enumerate(items):

        def refuse(detail: str) -> None:
            findings.append(
                Finding(
                    kind="schema-unrepresentable",
                    file=f"<ingest item {index}>",
                    line_no=index,
                    detail=detail,
                )
            )

        if not isinstance(item, dict) or "node" not in item or "type" not in item:
            refuse(f"item needs node and type: {item!r}")
            continue
        if "ts" not in item:
            refuse(
                "item carries no ts; a reconstructed event without a historical"
                " timestamp would need a fabricated one (refused)"
            )
            continue
        if (
            "correction_class" in item
            and item["correction_class"] not in VALID_CORRECTION_CLASSES
        ):
            refuse(
                f"unknown correction_class {item['correction_class']!r};"
                f" known: {sorted(VALID_CORRECTION_CLASSES)}"
            )
            continue
        data = dict(item.get("data") or {})
        if item["type"] == "state" and data.get("to") == "solved":
            evidence = json.dumps(
                prior_by_node.get(item["node"], []) + [data],
                sort_keys=True,
            ).lower()
            conflicts = [
                marker
                for marker in ("blocking", "parked", "fail-open", "fail_open")
                if marker in evidence
            ]
            if conflicts and not data.get("blocking_conflict_adjudication"):
                refuse(
                    "reconstructed solved state conflicts with historic "
                    + "/".join(conflicts)
                    + " evidence; provide explicit blocking_conflict_adjudication"
                )
                continue
        if "correction_class" in item:
            data["correction_class"] = item["correction_class"]
        source_refs = item.get("source_refs")
        try:
            event = store.append(
                node=item["node"],
                event_type=item["type"],
                author=author,
                authority=Authority.CLAIM,
                ts=item["ts"],
                data=data or None,
                source_refs=tuple(source_refs) if source_refs else None,
                reconstructed=True,
                inferred_ordinal=True,
                provenance=Provenance.LEDGER_TRANSCRIBED,
                emitter_verb="orch reconstruct ingest",
            )
            events.append(event)
            prior_by_node.setdefault(item["node"], []).append(event.data or {})
        except (OrchError, ValueError) as exc:
            refuse(str(exc))
    return events, findings
