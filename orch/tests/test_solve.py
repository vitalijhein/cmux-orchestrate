"""orch solve: fail-closed evidence gate (passing verdict + green gate)."""

from pathlib import Path
import shlex
import subprocess
import sys

import pytest
import orch.variant_analysis as variant_analysis

from orch.dispatch_policy import DispatchPolicy
from orch.evidence import record_verdict
from orch.graph import record_transition, spawn
from orch.leases import LeaseError, prepare_execution_lease, record_worker_claim
from orch.lifecycle import NodeState, project_lifecycle
from orch.schema import SCHEMA_VERSION, Authority, Event, OrchError
from orch.solve import (
    SolveError,
    accept_and_solve,
    auto_solve_ready,
    next_admissible_action,
    solve,
    solve_evidence,
)
from orch.store import Store
from orch.serena_mcp_proxy import lease_nonce, lease_receipt_path, record_tool_receipt
from orch.stages import assign_template, gate_record, stage_complete
from orch.tests.test_evidence import StubReader


@pytest.fixture
def store(tmp_path) -> Store:
    repo = tmp_path / "repository"
    repo.mkdir()
    subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.email", "test@example.com"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.name", "Test"], check=True
    )
    (repo / "README.md").write_text("base\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-m", "base"],
        check=True,
        capture_output=True,
    )
    result = Store.init("proj", root_base=tmp_path / "orchestrate")
    result._test_repo = repo
    result._test_root = tmp_path
    return result


def _worker(store: Store, node: str, *, stage: str, mode: str = "writable") -> dict:
    epoch = project_lifecycle(store.project_node(node).events).epoch
    identity = f"{stage}-{epoch}-{len(store.project_node(node).events)}"
    return {
        "workspace": f"workspace:{identity}",
        "surface": f"surface:{identity}",
        "pane": "",
        "role": "worker",
        "session": {"id": identity, "launch_id": f"launch-{identity}"},
        "execution": {
            "repository_root": str(store._test_repo),
            "worktree_root": str(store._test_root / f"worktrees-{identity}"),
            "orch_executable": str(Path(sys.executable).resolve()),
            "mode": mode,
        },
    }


def _record_impl(store: Store, node: str):
    if not any(
        event.type == "template_assigned"
        for event in store.project_node(node).events
    ):
        assign_template(store, node, "tier1-impl")
    entry = _worker(store, node, stage="impl")
    base = subprocess.run(
        ["git", "-C", str(store._test_repo), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    lane = entry["session"]["id"]
    lease = prepare_execution_lease(
        store,
        node=node,
        lane=lane,
        lane_entry=entry,
        stage="impl",
        base_revision=base,
        policy=DispatchPolicy(source_file_ceiling=10),
    )
    environ = {
        "ORCH_STORE": str(store.root),
        "ORCH_LEASE_ID": lease.lease_id,
        "ORCH_LANE": lease.lane,
        "ORCH_SESSION_ID": lease.session_id,
        "CMUX_WORKSPACE_ID": lease.workspace,
        "CMUX_SURFACE_ID": lease.surface,
    }
    record_worker_claim(
        store,
        node=node,
        event_type="work_done",
        data={"stage": "impl"},
        environ=environ,
    )
    completion = stage_complete(store, node, "impl")
    assert completion is not None
    return lease, completion


def _prepare_review(store: Store, node: str, *, stage: str = "review"):
    implementation = next(
        event
        for event in reversed(store.project_node(node).events)
        if event.type == "stage_completed"
        and (event.data or {}).get("stage") == "impl"
    )
    implementation_data = implementation.data or {}
    entry = _worker(store, node, stage=stage, mode="read-only")
    lane = entry["session"]["id"]
    lease = prepare_execution_lease(
        store,
        node=node,
        lane=lane,
        lane_entry=entry,
        stage=stage,
        base_revision=implementation_data["subject_revision"],
        policy=DispatchPolicy(source_file_ceiling=0),
        reviewed_lease_id=implementation_data["lease_id"],
    )
    if stage == "variant-analysis":
        receipt = lease_receipt_path(store.root, lease.lease_id)
        record_tool_receipt("find_symbol", {
            "ORCH_LEASE_ID": lease.lease_id,
            "ORCH_SERENA_NONCE": lease_nonce(lease.lease_id, lease.launch_id),
            "ORCH_SUBJECT_REVISION": implementation_data["subject_revision"],
            "ORCH_ANALYSIS_ROOT": str(lease.checkout_path),
            "ORCH_SERENA_REGISTRATION_GENERATION": "1",
            "ORCH_SERENA_RECEIPT": str(receipt),
        })
    return lease, implementation


def _record_review(
    store: Store,
    node: str,
    *,
    stage: str = "review",
    verdict: str = "approve",
    reason: str = "ok",
):
    reviewer, implementation = _prepare_review(store, node, stage=stage)
    data = implementation.data or {}
    report_args = {}
    if stage == "variant-analysis":
        raw_root = store._test_root / "variant-raw" / reviewer.lease_id
        raw_root.mkdir(parents=True)
        runs = {}
        for tool in variant_analysis._TOOLS:
            raw = raw_root / tool
            raw.write_text(tool, encoding="utf-8")
            runs[tool] = {
                "status": "complete", "raw_path": str(raw),
                "raw_sha256": variant_analysis._sha_bytes(tool.encode()),
            }
        inventory, inventory_sha = variant_analysis._inventory(reviewer.checkout_path)
        draft = {
            "schema_version": 1, "state": "ran", "status": "draft", "node": node,
            "lease_id": reviewer.lease_id, "reviewer_lease_id": reviewer.lease_id,
            "implementation_lease_id": data["lease_id"],
            "launch_id": reviewer.launch_id, "epoch": reviewer.epoch,
            "revision": data["subject_revision"], "root": str(reviewer.checkout_path),
            "inventory": inventory, "inventory_sha256": inventory_sha,
            "corpus_sha256": "c", "rule_tests": {}, "toolchain_fingerprint": "t",
            "tool_paths": {}, "registration_generation": 1, "runs": runs,
            "findings": {}, "dispositions": {},
            "serena_query": {"status": "complete", "query": "find references"},
            "errors": [],
            "skips": [],
            "coverage": {
                "complete": True,
                "tracked_inventory_total": len(inventory),
                "scanned_inventory_total": len(inventory),
                "skipped": [],
                "unsupported": [],
            },
        }
        variant_analysis._write(
            variant_analysis._draft_path(store, reviewer.lease_id), draft
        )
        report = variant_analysis.seal(store, lease_id=reviewer.lease_id)
        report_args = {
            "report_locator": report["evidence_path"],
            "report_sha256": report["report_sha256"],
        }
    return record_verdict(
        store,
        node,
        stage=stage,
        verdict=verdict,
        reason=reason,
        reviewer_lease_id=reviewer.lease_id,
        implementation_lease_id=data["lease_id"],
        subject_revision=data["subject_revision"],
        **report_args,
    )


def _record_variant_analysis(
    store: Store, node: str, *, verdict: str = "approve", reason: str = "sweep clean"
):
    return _record_review(
        store,
        node,
        stage="variant-analysis",
        verdict=verdict,
        reason=reason,
    )


def _to_in_acceptance(store: Store, node: str) -> None:
    spawn(store, node, initial_state=NodeState.DISPATCHABLE)
    _record_impl(store, node)
    for to in (NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE):
        record_transition(store, node, to=to, reason="go")


def _record_gate(
    store: Store, node: str, outcome: str = "satisfied", stage: str = "gate"
) -> None:
    if not any(event.type == "template_assigned" for event in store.project_node(node).events):
        assign_template(store, node, "tier1-impl")
    store.append(
        node=node,
        event_type="job_submitted",
        author="wrapper",
        authority=Authority.CLAIM,
        data={"job_id": f"job-{stage}-{outcome}", "stage": stage},
    )
    sentinel = "22 passed, 1 skipped" if outcome == "satisfied" else ""
    state = "done" if outcome == "satisfied" else "failed"
    gate_record(
        store,
        node,
        stage,
        reader=StubReader({"state": state}, sentinel),
    )


def _state(store: Store, node: str) -> NodeState | str:
    return project_lifecycle(store.project_node(node).events).state


class TestGate:
    def test_refuses_without_evidence(self, store):
        _to_in_acceptance(store, "n")
        with pytest.raises(SolveError):
            solve(store, "n")
        assert _state(store, "n") == NodeState.IN_ACCEPTANCE  # not solved

    def test_claim_authority_gate_result_does_not_satisfy_solve(self):
        variant = Event(
            v=SCHEMA_VERSION,
            ts="2026-07-19T11:59:59.000000Z",
            ordinal=0,
            node="n",
            type="verdict",
            author="reviewer",
            authority=Authority.VERIFIED,
            emitter_verb="orch verdict",
            data={"stage": "variant-analysis", "verdict": "approve"},
        )
        verdict = Event(
            v=SCHEMA_VERSION,
            ts="2026-07-19T11:59:59.500000Z",
            ordinal=1,
            node="n",
            type="verdict",
            author="reviewer",
            authority=Authority.VERIFIED,
            emitter_verb="orch verdict",
            data={"stage": "review", "verdict": "approve"},
        )
        forged = Event(
            v=SCHEMA_VERSION,
            ts="2026-07-19T12:00:00.000000Z",
            ordinal=2,
            node="n",
            type="gate_result",
            author="worker",
            authority=Authority.CLAIM,
            emitter_verb="orch claim",
            data={"stage": "gate", "outcome": "satisfied"},
        )
        ok, why = solve_evidence((variant, verdict, forged))
        assert ok is False
        assert "no 'gate' result" in why

    def test_solves_with_passing_verdict_and_green_gate(self, store):
        _to_in_acceptance(store, "n")
        _record_variant_analysis(store, "n")
        _record_review(store, "n", reason="LGTM")
        _record_gate(store, "n", outcome="satisfied")
        solve(store, "n")
        assert _state(store, "n") == NodeState.SOLVED

    def test_refuses_without_passing_variant_analysis(self, store):
        _to_in_acceptance(store, "n")
        with pytest.raises(LeaseError, match="sealed variant-analysis"):
            _record_review(store, "n", reason="ordinary diff review passed")

    def test_variant_analysis_must_precede_ordinary_review(self, store):
        _to_in_acceptance(store, "n")
        with pytest.raises(LeaseError, match="sealed variant-analysis"):
            _record_review(store, "n", reason="premature ordinary diff review")
        _record_variant_analysis(store, "n", reason="class sweep")
        _record_review(store, "n", reason="ordinary diff review")
        _record_gate(store, "n", outcome="satisfied")

        solve(store, "n")

        assert _state(store, "n") == NodeState.SOLVED

    def test_repeated_variant_analysis_does_not_void_same_tip_evidence(self, store):
        _to_in_acceptance(store, "n")
        _record_variant_analysis(store, "n")
        _record_review(store, "n")
        _record_gate(store, "n", outcome="satisfied")
        _record_variant_analysis(store, "n", reason="second clean sweep")

        solve(store, "n")

        assert _state(store, "n") == NodeState.SOLVED

    def test_refuses_verdict_only(self, store):
        _to_in_acceptance(store, "n")
        _record_variant_analysis(store, "n")
        _record_review(store, "n")
        with pytest.raises(SolveError):
            solve(store, "n")

    def test_refuses_gate_only(self, store):
        _to_in_acceptance(store, "n")
        _record_gate(store, "n", outcome="satisfied")
        with pytest.raises(SolveError):
            solve(store, "n")

    def test_refuses_non_passing_verdict(self, store):
        _to_in_acceptance(store, "n")
        _record_variant_analysis(store, "n")
        _record_review(store, "n", verdict="reject", reason="no")
        _record_gate(store, "n", outcome="satisfied")
        with pytest.raises(SolveError):
            solve(store, "n")

    def test_non_passing_review_value_cannot_misroute_variant_analysis(self, store):
        _to_in_acceptance(store, "n")
        _record_variant_analysis(store, "n")
        _record_review(
            store,
            "n",
            verdict="variant-analysis-recheck",
            reason="ordinary review still has findings",
        )
        _record_gate(store, "n", outcome="satisfied")

        result = accept_and_solve(store, "n")

        command = shlex.split(result.next_command)
        assert command[:3] == ["orch", "verdict", "n"]
        assert command[command.index("--stage") + 1] == "review"

    def test_refuses_non_green_gate(self, store):
        _to_in_acceptance(store, "n")
        _record_variant_analysis(store, "n")
        _record_review(store, "n")
        _record_gate(store, "n", outcome="failed")
        with pytest.raises(SolveError):
            solve(store, "n")

    def test_verdict_for_wrong_stage_does_not_count(self, store):
        # an approve for an EARLY stage (not "review") is not the review.
        _to_in_acceptance(store, "n")
        _record_variant_analysis(store, "n")
        record_verdict(store, "n", stage="impl", verdict="approve", reason="ok")
        _record_gate(store, "n", outcome="satisfied", stage="gate")
        with pytest.raises(SolveError):
            solve(store, "n")

    def test_gate_for_wrong_stage_does_not_count(self, store):
        # a green result for the review stage is not the gate stage.
        _to_in_acceptance(store, "n")
        _record_variant_analysis(store, "n")
        _record_review(store, "n")
        _record_gate(store, "n", outcome="satisfied", stage="review")
        with pytest.raises(SolveError):
            solve(store, "n")

    def test_refuses_illegal_source_state(self, store):
        # full evidence but node is dispatchable (not in-acceptance).
        spawn(store, "n", initial_state=NodeState.DISPATCHABLE)
        _record_impl(store, "n")
        _record_variant_analysis(store, "n")
        _record_review(store, "n")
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
        _record_variant_analysis(store, "n")
        _record_review(store, "n")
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
        _record_variant_analysis(store, "n")
        _record_review(store, "n")
        _record_gate(store, "n", outcome="satisfied")
        self._run(store, capsys, "solve", "n")
        assert (store.root / "ledger.md").exists()


class TestAutoSolve:
    def test_auto_solves_ready_node(self, store):
        _to_in_acceptance(store, "n")
        _record_variant_analysis(store, "n")
        _record_review(store, "n")
        _record_gate(store, "n", outcome="satisfied")
        assert auto_solve_ready(store) == ["n"]
        assert _state(store, "n") == NodeState.SOLVED

    def test_auto_skips_node_without_evidence(self, store):
        _to_in_acceptance(store, "n")
        assert auto_solve_ready(store) == []  # no green evidence -> untouched
        assert _state(store, "n") == NodeState.IN_ACCEPTANCE

    def test_auto_skips_non_in_acceptance(self, store):
        spawn(store, "n", initial_state=NodeState.DISPATCHABLE)
        _record_impl(store, "n")
        _record_variant_analysis(store, "n")
        _record_review(store, "n")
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
        _record_variant_analysis(store, "n")
        _record_review(store, "n")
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
        _record_variant_analysis(store, "n")
        _record_review(store, "n")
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
        _record_variant_analysis(store, "n")
        _record_review(store, "n")
        _record_gate(store, "n", outcome="satisfied")
        solve(store, "n")
        for to in (NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE):
            record_transition(store, "n", to=to, reason="rework")
        with pytest.raises(SolveError):
            solve(store, "n")
        assert auto_solve_ready(store) == []

    def test_fresh_evidence_in_new_epoch_solves(self, store):
        _to_in_acceptance(store, "n")
        _record_variant_analysis(store, "n")
        _record_review(store, "n")
        _record_gate(store, "n", outcome="satisfied")
        solve(store, "n")
        record_transition(store, "n", to=NodeState.IN_STAGE, reason="rework")
        _record_impl(store, "n")
        record_transition(store, "n", to=NodeState.IN_ACCEPTANCE, reason="rework")
        _record_variant_analysis(store, "n", reason="resweep clean")
        _record_review(store, "n", reason="reok")
        _record_gate(store, "n", outcome="satisfied")
        solve(store, "n")
        assert _state(store, "n") == NodeState.SOLVED


class TestAcceptAndSolve:
    def test_missing_implementation_stops_without_transition(self, store):
        spawn(store, "n", initial_state=NodeState.DISPATCHABLE)
        result = accept_and_solve(store, "n")
        assert result.advanced == ()
        assert "orch claim n --type work_done" in result.next_command
        assert _state(store, "n") == NodeState.DISPATCHABLE

    def test_raw_work_done_does_not_admit_implementation(self, store):
        spawn(store, "n", initial_state=NodeState.DISPATCHABLE)
        assign_template(store, "n", "tier1-impl")
        entry = _worker(store, "n", stage="impl")
        base = subprocess.run(
            ["git", "-C", str(store._test_repo), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        lease = prepare_execution_lease(
            store,
            node="n",
            lane=entry["session"]["id"],
            lane_entry=entry,
            stage="impl",
            base_revision=base,
            policy=DispatchPolicy(source_file_ceiling=10),
        )
        record_worker_claim(
            store,
            node="n",
            event_type="work_done",
            data={"stage": "impl"},
            environ={
                "ORCH_STORE": str(store.root),
                "ORCH_LEASE_ID": lease.lease_id,
                "ORCH_LANE": lease.lane,
                "ORCH_SESSION_ID": lease.session_id,
                "CMUX_WORKSPACE_ID": lease.workspace,
                "CMUX_SURFACE_ID": lease.surface,
            },
        )

        result = accept_and_solve(store, "n")

        assert result.advanced == ()
        assert "implementation completion is missing" in result.reason
        assert shlex.split(result.next_command)[:5] == [
            "orch",
            "stage",
            "complete",
            "n",
            "impl",
        ]
        assert _state(store, "n") == NodeState.DISPATCHABLE

    def test_acceptance_names_variant_analysis_before_diff_review(self, store):
        spawn(store, "n", initial_state=NodeState.DISPATCHABLE)
        implementation, completion = _record_impl(store, "n")
        result = accept_and_solve(store, "n")
        assert result.advanced == (NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE)
        command = shlex.split(result.next_command)
        assert command[:2] == ["cmux-fleet", "send"]
        assert command[command.index("--stage") + 1] == "variant-analysis"
        assert command[command.index("--reviewed-lease") + 1] == implementation.lease_id
        assert command[command.index("--base-revision") + 1] == completion.data[
            "subject_revision"
        ]
        assert _state(store, "n") == NodeState.IN_ACCEPTANCE

        reviewer, _ = _prepare_review(store, "n", stage="variant-analysis")
        bound = accept_and_solve(store, "n")
        bound_command = shlex.split(bound.next_command)
        assert bound_command[:3] == ["orch", "variant-analysis", "prepare"]
        assert bound_command[bound_command.index("--reviewer-lease") + 1] == (
            reviewer.lease_id
        )
        assert bound_command[bound_command.index("--implementation-lease") + 1] == (
            implementation.lease_id
        )
        assert bound_command[bound_command.index("--subject-revision") + 1] == (
            completion.data["subject_revision"]
        )

        _record_variant_analysis(store, "n")
        review_next = accept_and_solve(store, "n")
        review_command = shlex.split(review_next.next_command)
        assert review_command[review_command.index("--stage") + 1] == "review"

    def test_complete_evidence_solves_once_and_retry_is_idempotent(self, store):
        spawn(store, "n", initial_state=NodeState.DISPATCHABLE)
        _record_impl(store, "n")
        _record_variant_analysis(store, "n")
        _record_review(store, "n")
        _record_gate(store, "n")
        result = accept_and_solve(store, "n")
        assert result.advanced == (
            NodeState.IN_STAGE,
            NodeState.IN_ACCEPTANCE,
            NodeState.SOLVED,
        )
        assert next_admissible_action(
            store.project_node("n").events, node="n", store=store
        ).done
        retry = accept_and_solve(store, "n")
        assert retry.advanced == ()
        assert retry.done is True
