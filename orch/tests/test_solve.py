"""orch solve: fail-closed evidence gate (passing verdict + green gate)."""

import pytest

from orch.evidence import record_verdict
from orch.graph import record_transition, spawn
from orch.lifecycle import NodeState, project_lifecycle
from orch.schema import Authority, OrchError
from orch.solve import SolveError, auto_solve_ready, solve
from orch.store import Store


@pytest.fixture
def store(tmp_path) -> Store:
    return Store.init("proj", root_base=tmp_path / "orchestrate")


def _to_in_acceptance(store: Store, node: str) -> None:
    spawn(store, node, initial_state=NodeState.DISPATCHABLE)
    for to in (NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE):
        record_transition(store, node, to=to, reason="go")


def _record_gate(
    store: Store, node: str, outcome: str = "satisfied", stage: str = "gate"
) -> None:
    store.append(
        node=node,
        event_type="gate_result",
        author="orchestrator",
        authority=Authority.VERIFIED,
        emitter_verb="orch gate",
        data={"stage": stage, "outcome": outcome},
    )


def _state(store: Store, node: str) -> NodeState | str:
    return project_lifecycle(store.project_node(node).events).state


class TestGate:
    def test_refuses_without_evidence(self, store):
        _to_in_acceptance(store, "n")
        with pytest.raises(SolveError):
            solve(store, "n")
        assert _state(store, "n") == NodeState.IN_ACCEPTANCE  # not solved

    def test_solves_with_passing_verdict_and_green_gate(self, store):
        _to_in_acceptance(store, "n")
        record_verdict(store, "n", stage="review", verdict="approve", reason="LGTM")
        _record_gate(store, "n", outcome="satisfied")
        solve(store, "n")
        assert _state(store, "n") == NodeState.SOLVED

    def test_refuses_verdict_only(self, store):
        _to_in_acceptance(store, "n")
        record_verdict(store, "n", stage="review", verdict="approve", reason="ok")
        with pytest.raises(SolveError):
            solve(store, "n")

    def test_refuses_gate_only(self, store):
        _to_in_acceptance(store, "n")
        _record_gate(store, "n", outcome="satisfied")
        with pytest.raises(SolveError):
            solve(store, "n")

    def test_refuses_non_passing_verdict(self, store):
        _to_in_acceptance(store, "n")
        record_verdict(store, "n", stage="review", verdict="reject", reason="no")
        _record_gate(store, "n", outcome="satisfied")
        with pytest.raises(SolveError):
            solve(store, "n")

    def test_refuses_non_green_gate(self, store):
        _to_in_acceptance(store, "n")
        record_verdict(store, "n", stage="review", verdict="approve", reason="ok")
        _record_gate(store, "n", outcome="failed")
        with pytest.raises(SolveError):
            solve(store, "n")

    def test_verdict_for_wrong_stage_does_not_count(self, store):
        # an approve for an EARLY stage (not "review") is not the review.
        _to_in_acceptance(store, "n")
        record_verdict(store, "n", stage="impl", verdict="approve", reason="ok")
        _record_gate(store, "n", outcome="satisfied", stage="gate")
        with pytest.raises(SolveError):
            solve(store, "n")

    def test_gate_for_wrong_stage_does_not_count(self, store):
        # a green result for the review stage is not the gate stage.
        _to_in_acceptance(store, "n")
        record_verdict(store, "n", stage="review", verdict="approve", reason="ok")
        _record_gate(store, "n", outcome="satisfied", stage="review")
        with pytest.raises(SolveError):
            solve(store, "n")

    def test_refuses_illegal_source_state(self, store):
        # full evidence but node is dispatchable (not in-acceptance).
        spawn(store, "n", initial_state=NodeState.DISPATCHABLE)
        record_verdict(store, "n", stage="review", verdict="approve", reason="ok")
        _record_gate(store, "n", outcome="satisfied")
        with pytest.raises(OrchError):  # illegal transition, refused
            solve(store, "n")
        assert _state(store, "n") == NodeState.DISPATCHABLE


class TestCli:
    def _run(self, store, capsys, *args):
        from orch import cli

        rc = cli.main([*args, "--store", str(store.root)])
        return rc, capsys.readouterr()

    def test_cli_solve_succeeds_with_evidence(self, store, capsys):
        _to_in_acceptance(store, "n")
        record_verdict(store, "n", stage="review", verdict="approve", reason="ok")
        _record_gate(store, "n", outcome="satisfied")
        rc, _out = self._run(store, capsys, "solve", "n")
        assert rc == 0
        assert _state(store, "n") == NodeState.SOLVED

    def test_cli_solve_fails_closed_without_evidence(self, store, capsys):
        _to_in_acceptance(store, "n")
        rc, _out = self._run(store, capsys, "solve", "n")
        assert rc == 2  # OrchError -> non-zero, no solve
        assert _state(store, "n") == NodeState.IN_ACCEPTANCE

    def test_cli_state_refuses_solved(self, store, capsys):
        # P2: `orch state --to solved` must not bypass the evidence gate.
        _to_in_acceptance(store, "n")
        rc, _out = self._run(store, capsys, "state", "n", "--to", "solved",
                             "--reason", "cheat")
        assert rc == 2
        assert _state(store, "n") == NodeState.IN_ACCEPTANCE

    def test_cli_solve_regenerates_ledger(self, store, capsys):
        _to_in_acceptance(store, "n")
        record_verdict(store, "n", stage="review", verdict="approve", reason="ok")
        _record_gate(store, "n", outcome="satisfied")
        self._run(store, capsys, "solve", "n")
        assert (store.root / "ledger.md").exists()


class TestAutoSolve:
    def test_auto_solves_ready_node(self, store):
        _to_in_acceptance(store, "n")
        record_verdict(store, "n", stage="review", verdict="approve", reason="ok")
        _record_gate(store, "n", outcome="satisfied")
        assert auto_solve_ready(store) == ["n"]
        assert _state(store, "n") == NodeState.SOLVED

    def test_auto_skips_node_without_evidence(self, store):
        _to_in_acceptance(store, "n")
        assert auto_solve_ready(store) == []  # no green evidence -> untouched
        assert _state(store, "n") == NodeState.IN_ACCEPTANCE

    def test_auto_skips_non_in_acceptance(self, store):
        spawn(store, "n", initial_state=NodeState.DISPATCHABLE)
        record_verdict(store, "n", stage="review", verdict="approve", reason="ok")
        _record_gate(store, "n", outcome="satisfied")
        assert auto_solve_ready(store) == []  # dispatchable, not in-acceptance


class TestSolveTip:
    def test_solve_with_tip_seeds_integration_for_detection(self, store):
        from orch.integration import (
            latest_tip,
            project_integration,
            reconcile_integration,
        )

        _to_in_acceptance(store, "n")
        record_verdict(store, "n", stage="review", verdict="approve", reason="ok")
        _record_gate(store, "n", outcome="satisfied")
        tip = "b" * 40
        solve(store, "n", tip=tip)
        assert latest_tip(store.project_node("n").events) == tip
        assert project_integration(store.project_node("n").events).on_main is False

        class FakeGit:
            def commits_ahead(self, base: str, tip: str) -> int:
                return 0  # tip is contained in main

        reconcile_integration(store, FakeGit())
        assert project_integration(store.project_node("n").events).on_main is True

    def test_solve_rejects_bad_tip_before_solving(self, store):
        _to_in_acceptance(store, "n")
        record_verdict(store, "n", stage="review", verdict="approve", reason="ok")
        _record_gate(store, "n", outcome="satisfied")
        with pytest.raises(SolveError):
            solve(store, "n", tip="not-a-sha")
        assert _state(store, "n") == NodeState.IN_ACCEPTANCE  # not solved


class TestReopenEvidence:
    def test_stale_pre_reopen_evidence_does_not_solve(self, store):
        # DEFECT B: solve at epoch 0 with real evidence, then reopen and
        # rework with NO fresh evidence. The stale epoch-0 evidence must not
        # re-certify the reworked node (solve refuses, sweep skips it).
        _to_in_acceptance(store, "n")
        record_verdict(store, "n", stage="review", verdict="approve", reason="ok")
        _record_gate(store, "n", outcome="satisfied")
        solve(store, "n")
        for to in (NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE):
            record_transition(store, "n", to=to, reason="rework")
        with pytest.raises(SolveError):
            solve(store, "n")
        assert auto_solve_ready(store) == []

    def test_fresh_evidence_in_new_epoch_solves(self, store):
        _to_in_acceptance(store, "n")
        record_verdict(store, "n", stage="review", verdict="approve", reason="ok")
        _record_gate(store, "n", outcome="satisfied")
        solve(store, "n")
        for to in (NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE):
            record_transition(store, "n", to=to, reason="rework")
        record_verdict(store, "n", stage="review", verdict="approve", reason="reok")
        _record_gate(store, "n", outcome="satisfied")
        solve(store, "n")
        assert _state(store, "n") == NodeState.SOLVED
