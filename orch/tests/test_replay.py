"""Replay: point-in-time projection, the four trap regressions, proof report."""

import pytest

from orch.capture import capture_dispatch_attempted
from orch.evidence import EvidenceStatus, evaluate_stage, record_adjudication
from orch.graph import add_edge, record_transition, spawn
from orch.lifecycle import NodeState
from orch.producers import has_trusted_producer
from orch.reconstruct.ledger import ingest_reconstructed
from orch.replay import (
    ReportError,
    emit_held_out_candidates,
    events_at,
    render_proof_report,
    stale_anchor_findings,
    startable_at,
    views_at,
)
from orch.schema import Authority
from orch.store import Store


@pytest.fixture
def store(tmp_path) -> Store:
    return Store.init("proj", root_base=tmp_path / "orchestrate")


class TestPointInTime:
    def test_cut_before_spawn_excludes_children_and_ranks_leaf(self, store):
        spawn(store, "cu8", initial_state=NodeState.DISPATCHABLE)
        cut = store.project_node("cu8").events[-1].ts
        spawn(store, "cu8-child1", parent="cu8", initial_state=NodeState.DISPATCHABLE)
        spawn(store, "cu8-child2", parent="cu8", initial_state=NodeState.DISPATCHABLE)
        add_edge(store, kind="hard-blocker", src="cu8", dst="cu8-child1")

        events = events_at(store, ts=cut)
        views = views_at(events)
        assert set(views) == {"cu8"}
        startable = startable_at(events)
        assert startable == ["startable: cu8"]

    def test_startable_uses_two_part_gate(self, store):
        from orch.integration import record_integration

        far = "2027-01-01T00:00:00.000000Z"
        spawn(store, "a", initial_state=NodeState.DISPATCHABLE)
        spawn(store, "b", initial_state=NodeState.DISPATCHABLE)
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        for to in (NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE, NodeState.SOLVED):
            record_transition(store, "a", to=to, reason="x")
        # solved but not on main -> b still excluded at the cut
        out1 = startable_at(events_at(store, ts=far))
        assert any("excluded: b" in s for s in out1)
        # observed on main -> b becomes startable
        record_integration(store, "a", on_main=True)
        out2 = startable_at(events_at(store, ts=far))
        assert "startable: b" in out2

    def test_tie_dense_window_is_deterministic_by_ordinal(self, store):
        spawn(store, "n1", initial_state=NodeState.DISPATCHABLE)
        same_ts = "2026-07-14T05:00:00.000000Z"
        for i in range(5):
            store.append(
                node="n1", event_type="note", author="o",
                authority=Authority.CLAIM, ts=same_ts, data={"i": i},
            )
        first = [e.ordinal for e in events_at(store, ts=same_ts)]
        second = [e.ordinal for e in events_at(store, ts=same_ts)]
        assert first == second == sorted(first)

    def test_cut_with_ordinal_splits_inside_a_timestamp(self, store):
        spawn(store, "n1", initial_state=NodeState.DISPATCHABLE)
        same_ts = "2026-07-14T05:00:00.000000Z"
        events = [
            store.append(
                node="n1", event_type="note", author="o",
                authority=Authority.CLAIM, ts=same_ts, data={"i": i},
            )
            for i in range(3)
        ]
        visible = events_at(store, ts=same_ts, ordinal=events[1].ordinal)
        assert [e.data["i"] for e in visible if e.type == "note"] == [0, 1]


class TestTraps:
    def test_censored_timing_trap_caught(self, store):
        spawn(store, "probe", initial_state=NodeState.DISPATCHABLE)
        store.append(
            node="probe", event_type="measurement", author="wrapper",
            authority=Authority.CLAIM,
            data={"stage": "measure", "wall_seconds": 180.0,
                  "ceiling_seconds": 180, "kill_fired": True},
        )
        result = evaluate_stage(
            {"type": "measurement"}, events_at(store, ts="2099-01-01T00:00:00.000000Z"),
            node="probe", stage="measure", reader=None,
        )
        assert result.status is EvidenceStatus.CENSORED

    def test_done_sentinel_trap_caught(self, store):
        spawn(store, "gate-node", initial_state=NodeState.DISPATCHABLE)
        store.append(
            node="gate-node", event_type="job_submitted", author="wrapper",
            authority=Authority.CLAIM, data={"job_id": "j1", "stage": "gate"},
        )

        class HistoricalReader:
            def state(self, job_id):
                return {"state": "done"}

            def log_tail(self, job_id, lines=400):
                return "CU8_CANON_UNITS_END rc=4\nDONE\n"

        result = evaluate_stage(
            {"type": "job_gate", "sentinel_exact": "22 passed, 1 skipped"},
            events_at(store, ts="2099-01-01T00:00:00.000000Z"),
            node="gate-node", stage="gate", reader=HistoricalReader(),
        )
        assert result.status is EvidenceStatus.FAILED

    def test_stale_anchor_trap_caught(self, store):
        spawn(store, "review-node", initial_state=NodeState.DISPATCHABLE)
        store.append(
            node="review-node", event_type="review_anchor", author="orchestrator",
            authority=Authority.CLAIM,
            data={"anchor_sha": "cdc832c5c", "purpose": "bounded-delta review scope"},
        )
        assert stale_anchor_findings(events_at(store, ts="2099-01-01T00:00:00.000000Z")) == ()
        store.append(
            node="review-node", event_type="rebase", author="orchestrator",
            authority=Authority.CLAIM,
            data={"note": "branch rebased onto canon; sha lineage renewed"},
        )
        findings = stale_anchor_findings(
            events_at(store, ts="2099-01-01T00:00:00.000000Z")
        )
        assert len(findings) == 1
        assert "cdc832c5c" in findings[0].detail

    def test_reconstructed_draft_merge_never_reads_as_complete(self, store):
        spawn(store, "pr-node", initial_state=NodeState.DISPATCHABLE)
        events, findings = ingest_reconstructed(
            store,
            [
                {
                    "node": "pr-node",
                    "type": "merge",
                    "ts": "2026-07-10T00:00:00.000000Z",
                    "data": {
                        "tip_sha": "e" * 40,
                        "base": "master",
                        "commits_ahead": 2,
                        "draft": True,
                    },
                }
            ],
        )
        assert findings == []
        assert len(events) == 1
        assert events[0].reconstructed is True
        assert has_trusted_producer(events[0]) is False
        result = evaluate_stage(
            {"type": "merge_recorded"},
            events_at(store, ts="2099-01-01T00:00:00.000000Z"),
            node="pr-node", stage="merge", reader=None,
        )
        assert result.status is EvidenceStatus.FAILED
        assert "no verified merge" in result.reason


class TestProofReport:
    def test_report_refuses_unclassified_divergences(self):
        with pytest.raises(ReportError, match="unclassified"):
            render_proof_report(
                traps={"done-sentinel": "caught"},
                divergences=[{"decision": "dispatch X", "class": None}],
                quality={"held_out": "pending-user-pin"},
            )
        with pytest.raises(ReportError, match="unclassified"):
            render_proof_report(
                traps={"done-sentinel": "caught"},
                divergences=[{"decision": "dispatch X"}],
                quality={"held_out": "pending-user-pin"},
            )

    def test_report_renders_coverage_separate_from_quality(self):
        text = render_proof_report(
            traps={
                "censored-timing": "caught", "done-sentinel": "caught",
                "stale-anchor": "caught", "draft-re-adjudication": "caught",
            },
            divergences=[
                {"decision": "dispatch X", "class": "new-information"},
                {"decision": "hold Y", "class": "re-adjudication-of-standing-evidence"},
            ],
            quality={"held_out": "pending-user-pin"},
        )
        assert "## coverage" in text and "## quality" in text and "## traps" in text
        assert "2/2 classified" in text
        assert "pending-user-pin" in text

    def test_unknown_divergence_class_refused(self):
        with pytest.raises(ReportError, match="vibes"):
            render_proof_report(
                traps={}, divergences=[{"decision": "z", "class": "vibes"}],
                quality={},
            )


class TestHeldOut:
    def test_candidates_emitted_for_user_pinning(self, store):
        spawn(store, "n1", initial_state=NodeState.DISPATCHABLE)
        capture_dispatch_attempted(
            store, node="n1", lane="241", prompt="p"
        )
        record_adjudication(
            store,
            "n1",
            subject="COW round 1",
            verdict="dead-zone",
            reason="r",
        )
        candidates = emit_held_out_candidates(store)
        kinds = {c["type"] for c in candidates}
        assert kinds == {"dispatch_attempted", "adjudication"}
        assert all("ts" in c and "node" in c for c in candidates)
