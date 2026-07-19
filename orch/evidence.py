"""Evidence engine: predicates that re-read primary sources, fail closed.

The two-step poll is a hard primitive (P9): terminality comes from the
job's ``state``; pass evidence comes only from the gate's own sentinel
with exact counts. ``state=done``, exit codes, and wrapper DONE lines
are terminality, never pass evidence.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Iterable, Protocol

from orch.schema import Authority, Event, OrchError
from orch.producers import has_trusted_producer
from orch.store import Store

# Mirrors the repo's TERMINAL_STATES (tools/backtest/chunked_year_submit.py).
TERMINAL_STATES = frozenset(
    {"done", "failed", "timed_out", "crashed", "oom_killed", "stalled", "cancelled"}
)
NON_TERMINAL_STATES = frozenset({"queued", "pending", "running"})

# Wall time this close to the ceiling means the timing is censored, not measured.
CENSOR_PROXIMITY_FRACTION = 0.95

OVERRIDE_CLASSES = frozenset({"rule-defect", "evidence-waiver"})


class EvidenceStatus(StrEnum):
    SATISFIED = "satisfied"
    FAILED = "failed"
    UNKNOWN = "unknown/could-not-evaluate"
    CENSORED = "censored/unknown"
    UNMET_BUT_WAIVED = "unmet-but-waived"


class PredicateSpecError(OrchError):
    pass


class OverrideError(OrchError):
    pass


class VerdictError(OrchError):
    pass


class MergeEvidenceError(OrchError):
    pass


class JobReader(Protocol):
    """Primary-source reader; U5's HTTP client implements this."""

    def state(self, job_id: str) -> dict[str, Any]: ...

    def log_tail(self, job_id: str, lines: int = 400) -> str: ...


class GitRunner(Protocol):
    def commits_ahead(self, base: str, tip: str) -> int: ...


@dataclass(frozen=True)
class EvidenceResult:
    status: EvidenceStatus
    reason: str
    predicate: str


# ---- predicate evaluators ---------------------------------------------------


def _eval_verdict_recorded(
    spec: dict[str, Any], events: tuple[Event, ...], *, stage: str, reader: JobReader | None
) -> EvidenceResult:
    for event in reversed(events):
        if (
            event.type != "verdict"
            or event.authority is not Authority.VERIFIED
            or not has_trusted_producer(event)
        ):
            continue
        data = event.data or {}
        # stage acts as a match filter: an unmatched event routes to FAILED below
        if data.get("stage") == stage:
            return EvidenceResult(
                EvidenceStatus.SATISFIED,
                f"verified verdict {data.get('verdict')!r} recorded at {event.ts}",
                "verdict_recorded",
            )
    return EvidenceResult(
        EvidenceStatus.FAILED,
        f"no verified verdict event for stage {stage!r} (run `orch verdict`)",
        "verdict_recorded",
    )


def _eval_claim_present(
    spec: dict[str, Any], events: tuple[Event, ...], *, stage: str, reader: JobReader | None
) -> EvidenceResult:
    if "event_type" not in spec:
        raise PredicateSpecError("claim_present predicate needs 'event_type'")
    wanted = spec["event_type"]
    for event in reversed(events):
        if event.type == wanted and (event.data or {}).get("stage") == stage:
            return EvidenceResult(
                EvidenceStatus.SATISFIED,
                f"{wanted!r} claim recorded at {event.ts}",
                "claim_present",
            )
    return EvidenceResult(
        EvidenceStatus.FAILED,
        f"no {wanted!r} claim event for stage {stage!r}",
        "claim_present",
    )


def _latest_bound_job(events: tuple[Event, ...], stage: str) -> str | None:
    for event in reversed(events):
        if event.type not in ("job_submitted", "job_finished"):
            continue
        data = event.data or {}
        if data.get("stage") == stage and "job_id" in data:
            return data["job_id"]
    return None


def _eval_job_gate(
    spec: dict[str, Any], events: tuple[Event, ...], *, stage: str, reader: JobReader | None
) -> EvidenceResult:
    if "sentinel_exact" not in spec:
        raise PredicateSpecError("job_gate predicate needs 'sentinel_exact'")
    sentinel = spec["sentinel_exact"]
    predicate = "job_gate"

    job_id = _latest_bound_job(events, stage)
    if job_id is None:
        return EvidenceResult(
            EvidenceStatus.FAILED,
            f"no job bound to stage {stage!r} (result summaries are"
            " non-authoritative; a job_submitted event is required)",
            predicate,
        )
    if reader is None:
        return EvidenceResult(
            EvidenceStatus.UNKNOWN,
            "no job reader available; cannot re-read primary sources",
            predicate,
        )
    try:
        raw = reader.state(job_id)
    except Exception as exc:  # transport failure is could-not-evaluate, never fabricated
        return EvidenceResult(
            EvidenceStatus.UNKNOWN,
            f"could not re-read state of job {job_id}: {exc}",
            predicate,
        )
    if not isinstance(raw, dict) or "state" not in raw:
        return EvidenceResult(
            EvidenceStatus.UNKNOWN,
            f"job {job_id} state record carries no 'state' field; cannot evaluate",
            predicate,
        )
    state = raw["state"]
    if state in NON_TERMINAL_STATES:
        return EvidenceResult(
            EvidenceStatus.UNKNOWN,
            f"job {job_id} state {state!r} is not terminal yet",
            predicate,
        )
    if state not in TERMINAL_STATES:
        return EvidenceResult(
            EvidenceStatus.FAILED,
            f"job {job_id} reports unmodeled state {state!r}; failing closed",
            predicate,
        )
    if state != "done":
        return EvidenceResult(
            EvidenceStatus.FAILED,
            f"job {job_id} terminal state {state!r} cannot satisfy a gate",
            predicate,
        )
    try:
        log = reader.log_tail(job_id)
    except Exception as exc:
        return EvidenceResult(
            EvidenceStatus.UNKNOWN,
            f"could not re-read log of job {job_id}: {exc}",
            predicate,
        )
    if any(line.strip() == sentinel for line in log.splitlines()):
        return EvidenceResult(
            EvidenceStatus.SATISFIED,
            f"job {job_id} done with exact sentinel {sentinel!r} (primary-reread)",
            predicate,
        )
    return EvidenceResult(
        EvidenceStatus.FAILED,
        f"job {job_id} state=done but exact sentinel line {sentinel!r} not found"
        " in the log tail (DONE is terminality, never pass evidence)",
        predicate,
    )


def _eval_measurement(
    spec: dict[str, Any], events: tuple[Event, ...], *, stage: str, reader: JobReader | None
) -> EvidenceResult:
    predicate = "measurement"
    data: dict[str, Any] | None = None
    for event in reversed(events):
        if event.type == "measurement" and (event.data or {}).get("stage") == stage:
            data = event.data
            break
    if data is None:
        return EvidenceResult(
            EvidenceStatus.FAILED,
            f"no measurement event for stage {stage!r}",
            predicate,
        )
    if "censored_by_state" in data:
        # e.g. timed_out: censoring derived from the terminal state itself (P10)
        return EvidenceResult(
            EvidenceStatus.CENSORED,
            f"censored by terminal state {data['censored_by_state']!r};"
            " no duration was measured",
            predicate,
        )
    for fact in ("wall_seconds", "ceiling_seconds", "kill_fired"):
        if fact not in data:
            return EvidenceResult(
                EvidenceStatus.UNKNOWN,
                f"measurement is missing required fact {fact!r};"
                " cannot certify timing (fail closed)",
                predicate,
            )
    wall, ceiling, kill = data["wall_seconds"], data["ceiling_seconds"], data["kill_fired"]
    if kill:
        return EvidenceResult(
            EvidenceStatus.CENSORED,
            f"kill fired at {wall}s; the timing is censored, not a measurement",
            predicate,
        )
    if not isinstance(ceiling, (int, float)) or ceiling <= 0:
        return EvidenceResult(
            EvidenceStatus.UNKNOWN,
            f"ceiling_seconds {ceiling!r} is not a positive number",
            predicate,
        )
    if wall >= CENSOR_PROXIMITY_FRACTION * ceiling:
        return EvidenceResult(
            EvidenceStatus.CENSORED,
            f"wall {wall}s is within {int((1 - CENSOR_PROXIMITY_FRACTION) * 100)}%"
            f" of the {ceiling}s ceiling; censored, not a measurement",
            predicate,
        )
    return EvidenceResult(
        EvidenceStatus.SATISFIED,
        f"measured {wall}s against a {ceiling}s ceiling, no kill",
        predicate,
    )


def _eval_merge_recorded(
    spec: dict[str, Any], events: tuple[Event, ...], *, stage: str, reader: JobReader | None
) -> EvidenceResult:
    for event in reversed(events):
        if event.type == "merge" and event.authority is Authority.VERIFIED:
            data = event.data or {}
            # the DRAFT-merge trap: a draft merge is standing evidence of
            # NON-completion; the latest merge record decides
            if data.get("draft") is True:
                return EvidenceResult(
                    EvidenceStatus.FAILED,
                    f"latest merge record at {event.ts} is a draft merge;"
                    " draft state is standing evidence of non-completion",
                    "merge_recorded",
                )
            return EvidenceResult(
                EvidenceStatus.SATISFIED,
                f"verified merge {data['tip_sha']} recorded at {event.ts}",
                "merge_recorded",
            )
    return EvidenceResult(
        EvidenceStatus.FAILED,
        "no verified merge event (run `orch merge-record`)",
        "merge_recorded",
    )


_EVALUATORS = {
    "verdict_recorded": _eval_verdict_recorded,
    "claim_present": _eval_claim_present,
    "job_gate": _eval_job_gate,
    "measurement": _eval_measurement,
    "merge_recorded": _eval_merge_recorded,
}

KNOWN_PREDICATE_TYPES = frozenset(_EVALUATORS)


def evaluate_stage(
    spec: dict[str, Any],
    events: Iterable[Event],
    *,
    node: str,
    stage: str,
    reader: JobReader | None,
) -> EvidenceResult:
    if "type" not in spec:
        raise PredicateSpecError(f"predicate spec without type: {spec!r}")
    if spec["type"] not in _EVALUATORS:
        raise PredicateSpecError(f"unknown predicate type {spec['type']!r}")
    return _EVALUATORS[spec["type"]](spec, tuple(events), stage=stage, reader=reader)


def effective_stage_status(
    spec: dict[str, Any],
    events: Iterable[Event],
    *,
    node: str,
    stage: str,
    reader: JobReader | None,
) -> EvidenceResult:
    """Base evaluation folded with waivers.

    An evidence-waiver turns FAILED/UNKNOWN into unmet-but-waived, never
    into satisfied. A rule-defect override never changes evidence status.
    """
    events = tuple(events)
    base = evaluate_stage(spec, events, node=node, stage=stage, reader=reader)
    if base.status is EvidenceStatus.SATISFIED:
        return base
    for event in reversed(events):
        if event.type != "override":
            continue
        if (
            event.authority is not Authority.VERIFIED
            or not has_trusted_producer(event)
        ):
            continue
        data = event.data or {}
        if data.get("stage") == stage and data.get("class") == "evidence-waiver":
            return EvidenceResult(
                EvidenceStatus.UNMET_BUT_WAIVED,
                f"waived: {data['reason']} (base evidence: {base.reason})",
                base.predicate,
            )
    return base


# ---- verifying and override verbs -------------------------------------------


def record_verdict(
    store: Store,
    node: str,
    *,
    stage: str,
    verdict: str,
    reason: str,
    author: str = "orchestrator",
    reviewer_lease_id: str | None = None,
    implementation_lease_id: str | None = None,
    subject_revision: str | None = None,
) -> Event:
    if not reason.strip():
        raise VerdictError("a verdict requires a non-empty reason")
    data: dict[str, object] = {
        "stage": stage,
        "verdict": verdict,
        "reason": reason,
    }
    bindings = (reviewer_lease_id, implementation_lease_id, subject_revision)
    if any(value is not None for value in bindings):
        if not all(value is not None for value in bindings):
            raise VerdictError(
                "a lease-bound verdict requires reviewer lease, implementation"
                " lease, and subject revision"
            )
        from orch.leases import LeaseError, validate_independent_review

        try:
            reviewer, implementation = validate_independent_review(
                store,
                reviewer_lease_id=reviewer_lease_id,
                implementation_lease_id=implementation_lease_id,
                subject_revision=subject_revision,
                review_stage=stage,
            )
        except LeaseError as exc:
            raise VerdictError(str(exc)) from exc
        author = reviewer.actor
        data.update(
            {
                "reviewer_lease_id": reviewer.lease_id,
                "implementation_lease_id": implementation.lease_id,
                "actor": reviewer.actor,
                "lane": reviewer.lane,
                "session_id": reviewer.session_id,
                "launch_id": reviewer.launch_id,
                "project": reviewer.project,
                "attempt": reviewer.attempt,
                "epoch": reviewer.epoch,
                "subject_revision": subject_revision.lower(),
            }
        )
    return store.append(
        node=node,
        event_type="verdict",
        author=author,
        authority=Authority.VERIFIED,
        emitter_verb="orch verdict",
        data=data,
    )


def record_adjudication(
    store: Store,
    node: str,
    *,
    subject: str,
    verdict: str,
    reason: str,
    author: str = "orchestrator",
) -> Event:
    if not reason.strip():
        raise VerdictError("an adjudication requires a non-empty reason")
    return store.append(
        node=node,
        event_type="adjudication",
        author=author,
        authority=Authority.VERIFIED,
        emitter_verb="orch adjudicate",
        data={"subject": subject, "verdict": verdict, "reason": reason},
    )


def record_override(
    store: Store,
    node: str,
    *,
    stage: str,
    override_class: str,
    reason: str,
    author: str = "orchestrator",
    approval_nonce: str | None = None,
) -> Event:
    if override_class not in OVERRIDE_CLASSES:
        raise OverrideError(
            f"unknown override class {override_class!r}; known: {sorted(OVERRIDE_CLASSES)}"
        )
    if not reason or not reason.strip():
        raise OverrideError("an override requires a non-empty reason")
    if not approval_nonce:
        raise OverrideError(
            "an override requires an interactive operator approval nonce;"
            " create an operator request first"
        )
    from orch.operator_actions import (
        OperatorActionError,
        require_operator_approval,
    )

    try:
        request, approval = require_operator_approval(
            store,
            nonce=approval_nonce,
            action="override",
            node=node,
        )
    except OperatorActionError as exc:
        raise OverrideError(str(exc)) from exc
    request_data = request.data or {}
    requested_payload = request_data.get("payload") or {}
    expected = {
        "stage": stage,
        "class": override_class,
        "reason": reason,
        "author": author,
    }
    approved = {
        "stage": requested_payload.get("stage"),
        "class": requested_payload.get("class"),
        "reason": request_data.get("reason"),
        "author": approval.author,
    }
    mismatches = [
        field for field, value in expected.items() if approved.get(field) != value
    ]
    if mismatches:
        raise OverrideError(
            f"operator approval {approval_nonce!r} does not authorize altered "
            + ", ".join(mismatches)
        )
    existing = [
        event
        for event in store.project_node(node).events
        if event.type == "override"
        and (event.data or {}).get("approval_nonce") == approval_nonce
    ]
    if existing:
        if len(existing) != 1 or not has_trusted_producer(existing[0]):
            raise OverrideError(
                f"operator approval {approval_nonce!r} has an invalid override history"
            )
        recorded = existing[0]
        recorded_data = recorded.data or {}
        if recorded.author != approval.author or any(
            recorded_data.get(field) != approved[field]
            for field in ("stage", "class", "reason")
        ):
            raise OverrideError(
                f"operator approval {approval_nonce!r} was already consumed by a"
                " different override"
            )
        return recorded
    return store.append(
        node=node,
        event_type="override",
        author=author,
        authority=Authority.VERIFIED,
        emitter_verb="orch operator approve",
        data={
            "class": override_class,
            "stage": stage,
            "reason": reason,
            "approval_nonce": approval_nonce,
        },
    )


# ---- merge record (P13) ------------------------------------------------------

_SHA40_HEX_RE = re.compile(r"^[0-9a-fA-F]{40}$")


def validate_tip_sha(tip: str) -> str:
    # Width first, then the hex class (exact-length-hex learning).
    if len(tip) != 40:
        raise MergeEvidenceError(
            f"tip SHA must be exactly 40 chars, got {len(tip)} ({tip!r})"
        )
    if not _SHA40_HEX_RE.match(tip):
        raise MergeEvidenceError(f"tip SHA is 40 chars but not hex: {tip!r}")
    return tip.lower()


class SubprocessGit:
    def __init__(self, repo: Path | None = None) -> None:
        self.repo = repo

    def commits_ahead(self, base: str, tip: str) -> int:
        cmd = ["git"]
        if self.repo is not None:
            cmd += ["-C", str(self.repo)]
        cmd += ["rev-list", "--count", f"{base}..{tip}"]
        try:
            out = subprocess.run(
                cmd, capture_output=True, text=True, check=True, timeout=30
            )
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as exc:
            raise MergeEvidenceError(f"git ancestry check failed: {exc}") from exc
        return int(out.stdout.strip())


def merge_record(
    store: Store,
    node: str,
    *,
    tip: str,
    base: str,
    git: GitRunner | None = None,
    repo: Path | None = None,
    author: str = "orchestrator",
) -> Event:
    tip = validate_tip_sha(tip)
    runner = git if git is not None else SubprocessGit(repo)
    ahead = runner.commits_ahead(base, tip)
    if ahead <= 0:
        raise MergeEvidenceError(
            f"ancestry check failed: base..tip ({base}..{tip}) is empty;"
            " refusing to record a merge without commits"
        )
    return store.append(
        node=node,
        event_type="merge",
        author=author,
        authority=Authority.VERIFIED,
        emitter_verb="orch merge-record",
        data={"tip_sha": tip, "base": base, "commits_ahead": ahead},
    )
