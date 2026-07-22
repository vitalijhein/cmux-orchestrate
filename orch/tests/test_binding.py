"""Go-live flip: bind gated on the proof, deviations surfaced, rollback."""

import pytest

from orch.capture import capture_dispatch_attempted
from orch.frontier import (
    AuthorityError,
    authority_bind,
    authority_unbind,
    compute_frontier,
    conformance_report,
)
from orch.graph import add_edge, is_binding, spawn
from orch.lifecycle import NodeState
from orch.store import Store
from orch.tests.operator_helpers import approve_authority_bind, approve_override


@pytest.fixture
def store(tmp_path) -> Store:
    s = Store.init("proj", root_base=tmp_path / "orchestrate")
    spawn(s, "a", initial_state=NodeState.DISPATCHABLE)
    spawn(s, "b", initial_state=NodeState.DISPATCHABLE)
    add_edge(s, kind="hard-blocker", src="a", dst="b")
    return s


class TestBindFlip:
    def test_bind_refused_without_proof_report(self, store):
        with pytest.raises(AuthorityError, match="proof"):
            authority_bind(store, proof_report=None)
        with pytest.raises(AuthorityError, match="proof"):
            authority_bind(store, proof_report="")
        assert is_binding(store) is False

    def test_bind_flips_and_records_the_event(self, store):
        approve_authority_bind(
            store, proof_report="proof-report-2026-07-16.md"
        )
        assert is_binding(store) is True
        assert compute_frontier(store).binding is True
        events = store.project_node("orch-authority").events
        assert events[-1].data["action"] == "bind"
        assert events[-1].data["proof_report"] == "proof-report-2026-07-16.md"

    def test_unbind_requires_reason_and_restores_shadow(self, store):
        approve_authority_bind(store, proof_report="proof.md")
        with pytest.raises(AuthorityError, match="reason"):
            authority_unbind(store, reason="")
        authority_unbind(store, reason="frontier misranked the hotfix; back to shadow")
        assert is_binding(store) is False
        events = store.project_node("orch-authority").events
        assert events[-1].data["action"] == "unbind"
        assert "misranked" in events[-1].data["reason"]


class TestConformance:
    def bind_and_snapshot(self, store):
        approve_authority_bind(store, proof_report="proof.md")
        return compute_frontier(store)  # candidates: [a]; b is blocked

    def test_frontier_dispatch_is_conformant(self, store):
        view = self.bind_and_snapshot(store)
        capture_dispatch_attempted(
            store, node="a", lane="241", prompt="p", snapshot_ref=view.snapshot_id
        )
        report = conformance_report(store)
        assert report.deviations == ()
        assert report.conformant == 1

    def test_non_frontier_dispatch_without_override_is_a_deviation(self, store):
        view = self.bind_and_snapshot(store)
        capture_dispatch_attempted(
            store, node="b", lane="242", prompt="p", snapshot_ref=view.snapshot_id
        )
        report = conformance_report(store)
        assert len(report.deviations) == 1
        assert report.deviations[0].kind == "non-frontier-dispatch"
        assert "b" in report.deviations[0].detail

    def test_override_excuses_the_deviation(self, store):
        view = self.bind_and_snapshot(store)
        approve_override(
            store, "b", stage="dispatch", override_class="rule-defect",
            reason="hotfix ahead of frontier; ranking spec lags reality",
        )
        capture_dispatch_attempted(
            store, node="b", lane="242", prompt="p", snapshot_ref=view.snapshot_id
        )
        report = conformance_report(store)
        assert report.deviations == ()
        assert report.overridden == 1

    def test_missing_snapshot_ref_is_a_deviation_in_binding(self, store):
        self.bind_and_snapshot(store)
        capture_dispatch_attempted(store, node="a", lane="241", prompt="p")
        report = conformance_report(store)
        assert any(d.kind == "no-snapshot-ref" for d in report.deviations)

    def test_unattributed_lane_activity_surfaces(self, store):
        view = self.bind_and_snapshot(store)
        capture_dispatch_attempted(
            store, node="a", lane="241", prompt="p", snapshot_ref=view.snapshot_id
        )
        report = conformance_report(store, observed_working_lanes=["241", "999"])
        assert any(
            d.kind == "unattributed-activity" and "999" in d.detail
            for d in report.deviations
        )

    def test_shadow_mode_reports_without_enforcing(self, store):
        capture_dispatch_attempted(store, node="b", lane="242", prompt="p")
        report = conformance_report(store, observed_working_lanes=["999"])
        assert any(d.kind == "no-snapshot-ref" for d in report.deviations)
        assert any(d.kind == "unattributed-activity" for d in report.deviations)
        assert report.binding is False
