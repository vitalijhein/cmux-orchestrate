"""Evidence engine: predicates re-read primaries, fail closed on absence.

Every predicate lands with a fires-on-present AND fails-closed-on-absent
pair (RULE 1 seam discipline).
"""

import pytest

from orch.evidence import (
    EvidenceStatus,
    MergeEvidenceError,
    OverrideError,
    VerdictError,
    effective_stage_status,
    evaluate_stage,
    merge_record,
    record_adjudication,
    record_override,
    record_verdict,
)
from orch.tests.operator_helpers import approve_override
from orch.graph import spawn
from orch.lifecycle import NodeState
from orch.schema import Authority, Event, Provenance
from orch.store import Store, VerifiedEmissionError

RECALL_SENTINEL = "22 passed, 1 skipped"
GATE_SPEC = {"type": "job_gate", "sentinel_exact": RECALL_SENTINEL}


@pytest.fixture
def store(tmp_path) -> Store:
    s = Store.init("proj", root_base=tmp_path / "orchestrate")
    spawn(s, "n1", initial_state=NodeState.DISPATCHABLE)
    return s


class StubReader:
    """Injectable primary-source reader (U5 provides the HTTP one)."""

    def __init__(self, state=None, log="", fail=False):
        self._state = state
        self._log = log
        self._fail = fail
        self.calls = []

    def state(self, job_id):
        self.calls.append(("state", job_id))
        if self._fail:
            raise OSError("connection refused")
        return self._state

    def log_tail(self, job_id, lines=400):
        self.calls.append(("logs", job_id))
        if self._fail:
            raise OSError("connection refused")
        return self._log


class StubGit:
    def __init__(self, ahead: int):
        self._ahead = ahead
        self.calls = []

    def commits_ahead(self, base, tip):
        self.calls.append((base, tip))
        return self._ahead


def bind_job(store, job_id="j1", stage="gate"):
    store.append(
        node="n1", event_type="job_submitted", author="wrapper",
        authority=Authority.CLAIM, data={"job_id": job_id, "stage": stage},
    )


def eval_gate(store, reader, spec=GATE_SPEC):
    return evaluate_stage(
        spec, store.project_node("n1").events, node="n1", stage="gate", reader=reader
    )


class TestVerdictPredicate:
    SPEC = {"type": "verdict_recorded"}

    def eval(self, store):
        return evaluate_stage(
            self.SPEC, store.project_node("n1").events,
            node="n1", stage="review", reader=None,
        )

    def test_fails_closed_without_verdict_naming_the_predicate(self, store):
        result = self.eval(store)
        assert result.status is EvidenceStatus.FAILED
        assert "verdict" in result.reason

    def test_passes_after_the_verdict_verb(self, store):
        record_verdict(store, "n1", stage="review", verdict="approve", reason="LGTM")
        result = self.eval(store)
        assert result.status is EvidenceStatus.SATISFIED

    def test_claim_authority_verdict_event_never_satisfies(self, store):
        with pytest.raises(VerifiedEmissionError, match="reserved event type"):
            store.append(
                node="n1", event_type="verdict", author="lane",
                authority=Authority.CLAIM,
                data={"stage": "review", "verdict": "approve"},
            )
        assert self.eval(store).status is EvidenceStatus.FAILED

    def test_historical_reportless_variant_verdict_is_readable_but_insufficient(
        self, store
    ):
        historical = Event(
            v=1, ts="2026-01-01T00:00:00.000000Z", ordinal=1, node="n1",
            type="verdict", author="orchestrator", authority=Authority.VERIFIED,
            emitter_verb="orch verdict",
            data={"stage": "variant-analysis", "verdict": "approve"},
        )
        assert historical.data["verdict"] == "approve"
        result = evaluate_stage(
            self.SPEC, (historical,),
            node="n1", stage="variant-analysis", reader=None,
        )
        assert result.status is EvidenceStatus.FAILED


class TestJobGatePredicate:
    def test_done_with_exact_sentinel_satisfies(self, store):
        bind_job(store)
        reader = StubReader({"state": "done"}, f"...\n{RECALL_SENTINEL}\nDONE\n")
        result = eval_gate(store, reader)
        assert result.status is EvidenceStatus.SATISFIED

    def test_done_sentinel_trap_state_done_without_sentinel_fails(self, store):
        bind_job(store)
        reader = StubReader({"state": "done"}, "all good\nDONE\n")
        result = eval_gate(store, reader)
        assert result.status is EvidenceStatus.FAILED
        assert "sentinel" in result.reason

    def test_wrong_skip_count_is_no_go_despite_green_exit(self, store):
        bind_job(store)
        reader = StubReader({"state": "done"}, "17 passed, 6 skipped\nDONE\n")
        assert eval_gate(store, reader).status is EvidenceStatus.FAILED

    @pytest.mark.parametrize(
        "state",
        ["failed", "timed_out", "crashed", "oom_killed", "stalled", "cancelled"],
    )
    def test_every_non_done_terminal_state_fails_with_reason(self, store, state):
        bind_job(store)
        reader = StubReader({"state": state}, RECALL_SENTINEL)
        result = eval_gate(store, reader)
        assert result.status is EvidenceStatus.FAILED
        assert state in result.reason

    def test_unmodeled_state_hits_fail_closed_catch_all(self, store):
        bind_job(store)
        reader = StubReader({"state": "exploded"}, RECALL_SENTINEL)
        result = eval_gate(store, reader)
        assert result.status is EvidenceStatus.FAILED
        assert "exploded" in result.reason

    def test_running_job_is_unknown_not_failed(self, store):
        bind_job(store)
        reader = StubReader({"state": "running"}, "")
        assert eval_gate(store, reader).status is EvidenceStatus.UNKNOWN

    def test_reader_error_is_could_not_evaluate_never_fabricated(self, store):
        bind_job(store)
        result = eval_gate(store, StubReader(fail=True))
        assert result.status is EvidenceStatus.UNKNOWN

    def test_state_record_without_state_field_is_unknown(self, store):
        bind_job(store)
        result = eval_gate(store, StubReader({"status": "done"}, RECALL_SENTINEL))
        assert result.status is EvidenceStatus.UNKNOWN

    def test_no_job_bound_fails_closed(self, store):
        result = eval_gate(store, StubReader({"state": "done"}, RECALL_SENTINEL))
        assert result.status is EvidenceStatus.FAILED
        assert "no job" in result.reason

    def test_missing_reader_is_unknown(self, store):
        bind_job(store)
        assert eval_gate(store, None).status is EvidenceStatus.UNKNOWN

    def test_result_summary_event_alone_never_satisfies(self, store):
        store.append(
            node="n1", event_type="result_summary", author="orchestrator",
            authority=Authority.CLAIM,
            data={"stage": "gate", "outcome": "pass", "detail": RECALL_SENTINEL},
        )
        result = eval_gate(store, StubReader({"state": "done"}, RECALL_SENTINEL))
        assert result.status is EvidenceStatus.FAILED
        assert "no job" in result.reason


class TestMeasurementPredicate:
    SPEC = {"type": "measurement"}

    def eval(self, store):
        return evaluate_stage(
            self.SPEC, store.project_node("n1").events,
            node="n1", stage="measure", reader=None,
        )

    def record(self, store, **data):
        store.append(
            node="n1", event_type="measurement", author="wrapper",
            authority=Authority.CLAIM, data={"stage": "measure", **data},
        )

    def test_clean_measurement_satisfies(self, store):
        self.record(store, wall_seconds=42.0, ceiling_seconds=180, kill_fired=False)
        assert self.eval(store).status is EvidenceStatus.SATISFIED

    def test_kill_flag_is_censored_never_a_pass(self, store):
        self.record(store, wall_seconds=180.0, ceiling_seconds=180, kill_fired=True)
        result = self.eval(store)
        assert result.status is EvidenceStatus.CENSORED
        assert result.status is not EvidenceStatus.SATISFIED

    def test_ceiling_proximity_is_censored(self, store):
        self.record(store, wall_seconds=176.0, ceiling_seconds=180, kill_fired=False)
        assert self.eval(store).status is EvidenceStatus.CENSORED

    def test_missing_kill_flag_is_unknown_not_defaulted(self, store):
        self.record(store, wall_seconds=42.0, ceiling_seconds=180)
        result = self.eval(store)
        assert result.status is EvidenceStatus.UNKNOWN
        assert "kill_fired" in result.reason

    def test_no_measurement_event_fails_closed(self, store):
        assert self.eval(store).status is EvidenceStatus.FAILED


class TestOverrides:
    def test_evidence_waiver_marks_unmet_but_waived_never_satisfied(self, store):
        bind_job(store)
        approve_override(
            store, "n1", stage="gate", override_class="evidence-waiver",
            reason="manually verified on the box; gate host was down",
        )
        result = effective_stage_status(
            GATE_SPEC, store.project_node("n1").events,
            node="n1", stage="gate", reader=StubReader({"state": "failed"}, ""),
        )
        assert result.status is EvidenceStatus.UNMET_BUT_WAIVED

    def test_rule_defect_override_leaves_evidence_status_untouched(self, store):
        bind_job(store)
        approve_override(
            store, "n1", stage="gate", override_class="rule-defect",
            reason="sentinel spec targets the wrong suite",
        )
        result = effective_stage_status(
            GATE_SPEC, store.project_node("n1").events,
            node="n1", stage="gate", reader=StubReader({"state": "failed"}, ""),
        )
        assert result.status is EvidenceStatus.FAILED

    def test_waiver_never_upgrades_a_satisfied_gate(self, store):
        bind_job(store)
        approve_override(
            store, "n1", stage="gate", override_class="evidence-waiver",
            reason="belt and braces",
        )
        result = effective_stage_status(
            GATE_SPEC, store.project_node("n1").events,
            node="n1", stage="gate",
            reader=StubReader({"state": "done"}, RECALL_SENTINEL),
        )
        assert result.status is EvidenceStatus.SATISFIED

    def test_override_requires_reason(self, store):
        with pytest.raises(OverrideError):
            record_override(
                store, "n1", stage="gate",
                override_class="evidence-waiver", reason="",
            )

    def test_unknown_override_class_refused(self, store):
        with pytest.raises(OverrideError):
            record_override(
                store, "n1", stage="gate", override_class="vibes", reason="x",
            )


class TestMergeRecord:
    def test_sha_width_checked_before_hex_and_before_git(self, store):
        git = StubGit(ahead=3)
        with pytest.raises(MergeEvidenceError, match="40"):
            merge_record(store, "n1", tip="a" * 39, base="master", git=git)
        with pytest.raises(MergeEvidenceError, match="hex"):
            merge_record(store, "n1", tip="z" * 40, base="master", git=git)
        assert git.calls == []

    def test_empty_ancestry_refused(self, store):
        with pytest.raises(MergeEvidenceError, match="base..tip"):
            merge_record(store, "n1", tip="a" * 40, base="master", git=StubGit(0))

    def test_valid_merge_records_verified_event(self, store):
        merge_record(store, "n1", tip="a" * 40, base="master", git=StubGit(3))
        events = store.project_node("n1").events
        merge = [e for e in events if e.type == "merge"][-1]
        assert merge.authority is Authority.VERIFIED
        assert merge.emitter_verb == "orch merge-record"
        assert merge.data["tip_sha"] == "a" * 40
        assert merge.data["commits_ahead"] == 3

    def test_merge_recorded_predicate_pair(self, store):
        spec = {"type": "merge_recorded"}

        def eval_now():
            return evaluate_stage(
                spec, store.project_node("n1").events,
                node="n1", stage="merge", reader=None,
            )

        assert eval_now().status is EvidenceStatus.FAILED
        merge_record(store, "n1", tip="b" * 40, base="master", git=StubGit(1))
        assert eval_now().status is EvidenceStatus.SATISFIED


class TestVerifiedEmitterGuards:
    """The verified-event emitters and the append-time verified guards (P16/P18)."""

    def test_record_adjudication_emits_verified_with_emitter_verb(self, store):
        event = record_adjudication(
            store, "n1", subject="COW round 1", verdict="upheld", reason="checked"
        )
        assert event.authority is Authority.VERIFIED
        assert event.emitter_verb == "orch adjudicate"
        assert event.data["verdict"] == "upheld"

    def test_record_adjudication_rejects_empty_reason(self, store):
        with pytest.raises(VerdictError):
            record_adjudication(store, "n1", subject="s", verdict="v", reason="  ")

    def test_record_verdict_rejects_empty_reason(self, store):
        with pytest.raises(VerdictError):
            record_verdict(store, "n1", stage="review", verdict="accept", reason="")

    def test_variant_verdict_requires_report_and_uses_lane_outcome_for_blocked(self, store):
        with pytest.raises(VerdictError, match="requires --report"):
            record_verdict(
                store, "n1", stage="variant-analysis", verdict="approve", reason="clean"
            )
        with pytest.raises(VerdictError, match="lane-outcome"):
            record_verdict(
                store, "n1", stage="variant-analysis", verdict="analysis-blocked",
                reason="tool unavailable", report_locator="evidence/report.json",
                report_sha256="0" * 64,
            )

    def test_append_refuses_verified_ledger_transcribed(self, store):
        # P18: a ledger-transcribed fact is a claim about the past, never a
        # primary re-read, so it can never be minted as a verified event.
        with pytest.raises(VerifiedEmissionError):
            store.append(
                node="n1",
                event_type="merge",
                author="reconstructor",
                authority=Authority.VERIFIED,
                emitter_verb="orch merge-record",
                provenance=Provenance.LEDGER_TRANSCRIBED,
                data={"tip_sha": "c" * 40},
            )

    def test_append_allows_verified_primary_reread(self, store):
        # The P18 asymmetry: a primary re-read MAY be verified (reread_job).
        event = store.append(
            node="n1",
            event_type="job_finished",
            author="reconstructor",
            authority=Authority.VERIFIED,
            emitter_verb="orch job poll",
            provenance=Provenance.PRIMARY_REREAD,
            data={"job_id": "j1", "state": "done"},
        )
        assert event.authority is Authority.VERIFIED
