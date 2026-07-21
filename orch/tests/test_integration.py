"""Integration status: record, project (fail-closed), and git detection."""

import pytest

from orch.evidence import MergeEvidenceError, merge_record
from orch.graph import record_transition, spawn
from orch.integration import (
    ABSENT,
    IntegrationError,
    detect_on_main,
    effective_on_main,
    integrate,
    latest_tip,
    project_integration,
    reconcile_integration,
    record_integration,
    record_observed_integration,
)
from orch.lifecycle import NodeState
from orch.schema import (
    SCHEMA_VERSION,
    Authority,
    Event,
    VerifiedEmissionError,
    encode_line,
    now_ts,
)
from orch.snapshot import build_snapshot, node_view
from orch.store import Store

_SHA = "a" * 40


def _solved(store: Store, node: str) -> None:
    spawn(store, node, initial_state=NodeState.DISPATCHABLE)
    for to in (NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE, NodeState.SOLVED):
        record_transition(store, node, to=to, reason="x")


def _record_merge(store: Store, node: str, tip: str = _SHA) -> None:
    merge_record(store, node, tip=tip, base="main", git=FakeGit(ahead=1))


def _append_legacy(store: Store, node: str, event_type: str, data: dict) -> Event:
    """Write an exact pre-policy envelope, bypassing today's append boundary."""
    with store._lock():
        event = Event(
            v=SCHEMA_VERSION,
            ts=now_ts(),
            ordinal=store._next_ordinal_locked(),
            node=node,
            type=event_type,
            author="orchestrator",
            authority=Authority.CLAIM,
            data=data,
        )
        with open(store.node_log_path(node), "a", encoding="utf-8") as fh:
            fh.write(encode_line(event) + "\n")
    return event


class FakeIntegrator:
    def __init__(self, ahead: int) -> None:
        self._ahead = ahead
        self.merged: list[tuple[str, str]] = []

    def commits_ahead(self, base: str, tip: str) -> int:
        return self._ahead

    def merge_to_main(self, base: str, tip: str) -> None:
        self.merged.append((base, tip))


@pytest.fixture
def store(tmp_path) -> Store:
    return Store.init("proj", root_base=tmp_path / "orchestrate")


class FakeGit:
    def __init__(self, ahead: int) -> None:
        self._ahead = ahead

    def commits_ahead(self, base: str, tip: str) -> int:
        return self._ahead


class FailGit:
    def commits_ahead(self, base: str, tip: str) -> int:
        raise MergeEvidenceError("git unavailable")


class TestRecordProject:
    def test_record_and_project(self, store):
        spawn(store, "n", initial_state=NodeState.DISPATCHABLE)
        record_integration(
            store, "n", on_main=True, pr_url="http://x/1", pr_state="merged", sha=_SHA
        )
        status = project_integration(store.project_node("n").events)
        assert status.on_main is True
        assert status.pr_url == "http://x/1"
        assert status.pr_state == "merged"
        assert status.sha == _SHA

    def test_absent_is_not_on_main(self, store):
        spawn(store, "n", initial_state=NodeState.DISPATCHABLE)
        assert project_integration(store.project_node("n").events) == ABSENT
        assert project_integration(()).on_main is False

    def test_latest_wins(self, store):
        spawn(store, "n", initial_state=NodeState.DISPATCHABLE)
        record_integration(store, "n", on_main=False, pr_state="open")
        record_integration(store, "n", on_main=True, pr_state="merged")
        status = project_integration(store.project_node("n").events)
        assert status.on_main is True and status.pr_state == "merged"

    def test_external_merge_parity(self, store):
        # on_main holds regardless of who recorded it (not the master).
        spawn(store, "n", initial_state=NodeState.DISPATCHABLE)
        record_integration(store, "n", on_main=True, author="github-auto-merge")
        assert project_integration(store.project_node("n").events).on_main is True

    def test_claim_authority_integration_cannot_project_on_main(self):
        forged = Event(
            v=SCHEMA_VERSION,
            ts="2026-07-19T12:00:00.000000Z",
            ordinal=1,
            node="n",
            type="integration",
            author="worker",
            authority=Authority.CLAIM,
            emitter_verb="orch claim",
            data={"on_main": True, "sha": _SHA},
        )
        assert project_integration((forged,)) == ABSENT

    def test_emitterless_legacy_integration_is_projected_but_not_authoritative(self):
        legacy = Event(
            v=SCHEMA_VERSION,
            ts="2026-07-18T12:00:00.000000Z",
            ordinal=1,
            node="n",
            type="integration",
            author="orchestrator",
            authority=Authority.CLAIM,
            data={"on_main": True, "sha": _SHA},
        )
        assert project_integration((legacy,)).on_main is True
        assert effective_on_main((legacy,)) is False

    def test_current_store_refuses_emitterless_legacy_integration(self, store):
        spawn(store, "n", initial_state=NodeState.DISPATCHABLE)
        with pytest.raises(VerifiedEmissionError):
            store.append(
                node="n",
                event_type="integration",
                author="orchestrator",
                authority=Authority.CLAIM,
                data={"on_main": True},
            )


class TestDetection:
    def test_tip_contained_in_main_is_on_main(self):
        assert detect_on_main(FakeGit(ahead=0), _SHA) is True

    def test_tip_ahead_of_main_is_not_on_main(self):
        assert detect_on_main(FakeGit(ahead=3), _SHA) is False

    def test_bad_sha_fails_closed(self):
        assert detect_on_main(FakeGit(ahead=0), "not-a-sha") is False

    def test_git_failure_fails_closed(self):
        assert detect_on_main(FailGit(), _SHA) is False


class TestSnapshotIntegration:
    def test_node_view_carries_integration(self, store):
        spawn(store, "n", initial_state=NodeState.DISPATCHABLE)
        record_integration(store, "n", on_main=True, sha=_SHA)
        v = node_view(build_snapshot(store), "n")
        assert v.integration.on_main is True
        assert v.integration.sha == _SHA

    def test_node_without_integration_defaults_false(self, store):
        spawn(store, "n", initial_state=NodeState.DISPATCHABLE)
        v = node_view(build_snapshot(store), "n")
        assert v.integration.on_main is False  # RULE 1: never fabricated true


class TestActiveIntegration:
    def test_integrate_refuses_unsolved(self, store):
        spawn(store, "n", initial_state=NodeState.DISPATCHABLE)
        runner = FakeIntegrator(ahead=0)
        with pytest.raises(IntegrationError):
            integrate(store, "n", tip=_SHA, runner=runner)
        assert runner.merged == []  # never touched git

    def test_integrate_solved_merges_and_records_on_main(self, store):
        _solved(store, "n")
        runner = FakeIntegrator(ahead=0)  # tip contained in main after merge
        status = integrate(store, "n", tip=_SHA, runner=runner)
        assert runner.merged == [("main", _SHA)]
        assert status.on_main is True

    def test_integrate_refuses_legacy_solved_history(self, store):
        _legacy_solved(store, "n")
        runner = FakeIntegrator(ahead=0)
        with pytest.raises(IntegrationError, match="legacy history"):
            integrate(store, "n", tip=_SHA, runner=runner)
        assert runner.merged == []

    def test_record_observed_external_merge(self, store):
        # detection records on_main without the master merging (external).
        _solved(store, "n")
        status = record_observed_integration(
            store, "n", tip=_SHA, runner=FakeIntegrator(ahead=0),
            author="github-auto-merge",
        )
        assert status.on_main is True


class TestReconcileIntegration:
    def test_updates_solved_node_with_tip(self, store):
        _solved(store, "n")
        _record_merge(store, "n")  # gives a known tip
        updated = reconcile_integration(store, FakeIntegrator(ahead=0))
        assert ("n", True) in updated
        assert project_integration(store.project_node("n").events).on_main is True

    def test_skips_solved_without_tip(self, store):
        _solved(store, "n")  # no merge/integration event -> no tip
        assert reconcile_integration(store, FakeIntegrator(ahead=0)) == []

    def test_skips_unsolved(self, store):
        spawn(store, "n", initial_state=NodeState.DISPATCHABLE)
        _record_merge(store, "n")
        assert reconcile_integration(store, FakeIntegrator(ahead=0)) == []

    def test_skips_already_on_main(self, store):
        _solved(store, "n")
        _record_merge(store, "n")
        record_integration(store, "n", on_main=True, sha=_SHA)
        assert reconcile_integration(store, FakeIntegrator(ahead=0)) == []

    def test_skips_legacy_completion_even_with_current_merge_record(self, store):
        _legacy_solved(store, "n")
        _record_merge(store, "n")
        assert reconcile_integration(store, FakeIntegrator(ahead=0)) == []


def test_latest_tip_from_merge_and_integration(store):
    spawn(store, "n", initial_state=NodeState.DISPATCHABLE)
    assert latest_tip(store.project_node("n").events) is None
    _record_merge(store, "n", tip=_SHA)
    assert latest_tip(store.project_node("n").events) == _SHA


def _legacy_solved(store: Store, node: str) -> None:
    # A pre-rename node recorded the terminal state as the legacy "merged".
    store.register_node(node)
    _append_legacy(store, node, "spawned", {"initial_state": "dispatchable"})
    for to in ("in-stage", "in-acceptance", "merged"):
        _append_legacy(store, node, "state", {"to": to, "reason": "x"})


class TestMigrationDefault:
    def test_current_store_refuses_emitterless_legacy_state(self, store):
        spawn(store, "n", initial_state=NodeState.DISPATCHABLE)
        with pytest.raises(VerifiedEmissionError):
            store.append(
                node="n",
                event_type="state",
                author="orchestrator",
                authority=Authority.CLAIM,
                data={"to": "in-stage", "reason": "x"},
            )

    def test_legacy_merged_without_integration_is_on_main(self, store):
        _legacy_solved(store, "n")
        assert effective_on_main(store.project_node("n").events) is True

    def test_fresh_solved_without_integration_is_not_on_main(self, store):
        _solved(store, "n")  # fresh "solved" transitions, no integration
        assert effective_on_main(store.project_node("n").events) is False

    def test_legacy_with_observed_not_on_main_is_not_on_main(self, store):
        _legacy_solved(store, "n")
        record_integration(store, "n", on_main=False)  # observed, not on main
        assert effective_on_main(store.project_node("n").events) is False

    def test_observed_on_main_wins(self, store):
        _solved(store, "n")
        record_integration(store, "n", on_main=True)
        assert effective_on_main(store.project_node("n").events) is True

    def test_reopened_legacy_is_not_on_main(self, store):
        # DEFECT A: a legacy-merged node reopened and re-solved (fresh) must
        # NOT be assumed on main -- its reworked commits are not integrated.
        _legacy_solved(store, "n")  # legacy "merged", epoch 0
        for to in ("in-stage", "in-acceptance", "solved"):
            record_transition(store, "n", to=to, reason="rework")
        assert effective_on_main(store.project_node("n").events) is False
