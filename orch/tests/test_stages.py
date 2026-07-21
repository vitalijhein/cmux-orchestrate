"""Stage templates and the stage-complete verb (idempotent, fail-closed)."""

import subprocess
import sys
from pathlib import Path

import pytest

from orch.capture import capture_dispatch_attempted, reconcile_dispatch
from orch.evidence import record_verdict
from orch.dispatch_policy import DispatchPolicy
from orch.graph import record_transition, spawn
from orch.leases import prepare_execution_lease, record_worker_claim
from orch.lifecycle import NodeState
from orch.schema import Authority
from orch.stages import (
    DEFAULT_TEMPLATES,
    StageEvidenceError,
    TemplateError,
    assign_template,
    load_template,
    stage_complete,
)
from orch.store import Store


@pytest.fixture
def store(tmp_path) -> Store:
    repo = tmp_path / "repository"
    repo.mkdir()
    subprocess.run(
        ["git", "init", "-b", "main", str(repo)], check=True, capture_output=True
    )
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.email", "test@example.com"],
        check=True,
    )
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    (repo / "README.md").write_text("base\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-m", "base"],
        check=True,
        capture_output=True,
    )
    s = Store.init("proj", root_base=tmp_path / "orchestrate")
    spawn(s, "n1", initial_state=NodeState.DISPATCHABLE)
    s._test_repo = repo
    s._test_root = tmp_path
    return s


def _prepare_stage_lease(store, stage="impl"):
    epoch = len(
        [
            event
            for event in store.project_node("n1").events
            if event.type == "execution_lease"
            and (event.data or {}).get("stage") == stage
        ]
    )
    identity = f"{stage}-{epoch}"
    entry = {
        "workspace": f"workspace:{identity}",
        "surface": f"surface:{identity}",
        "pane": "",
        "role": "worker",
        "session": {"id": identity, "launch_id": f"launch-{identity}"},
        "execution": {
            "repository_root": str(store._test_repo),
            "worktree_root": str(store._test_root / f"worktrees-{identity}"),
            "orch_executable": str(Path(sys.executable).resolve()),
            "mode": "writable",
        },
    }
    base = subprocess.run(
        ["git", "-C", str(store._test_repo), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    lease = prepare_execution_lease(
        store,
        node="n1",
        lane=identity,
        lane_entry=entry,
        stage=stage,
        base_revision=base,
        policy=DispatchPolicy(source_file_ceiling=10),
    )
    return lease


def claim_work_done(store, stage="impl"):
    lease = _prepare_stage_lease(store, stage)
    return record_worker_claim(
        store,
        node="n1",
        event_type="work_done",
        data={"stage": stage, "commits": [lease.base_revision]},
        environ={
            "ORCH_STORE": str(store.root),
            "ORCH_LEASE_ID": lease.lease_id,
            "ORCH_LANE": lease.lane,
            "ORCH_SESSION_ID": lease.session_id,
            "CMUX_WORKSPACE_ID": lease.workspace,
            "CMUX_SURFACE_ID": lease.surface,
        },
    )


class TestTemplates:
    def test_all_default_templates_load(self):
        assert set(DEFAULT_TEMPLATES) == {
            "tier1-impl",
            "tier2-impl",
            "measurement",
            "docs",
            "gate-only",
        }
        for name in DEFAULT_TEMPLATES:
            template = load_template(name)
            assert template.stages, name

    def test_unknown_template_refused(self):
        with pytest.raises(TemplateError):
            load_template("vibes")

    def test_tier1_has_gate_and_merge_tier2_does_not_gate(self):
        tier1 = [s.name for s in load_template("tier1-impl").stages]
        tier2 = [s.name for s in load_template("tier2-impl").stages]
        assert "gate" in tier1 and "merge" in tier1
        assert "gate" not in tier2

    @pytest.mark.parametrize("template", ["tier1-impl", "tier2-impl"])
    def test_variant_analysis_precedes_diff_review(self, template):
        stages = [stage.name for stage in load_template(template).stages]

        assert stages.index("impl") < stages.index("variant-analysis")
        assert stages.index("variant-analysis") < stages.index("review")


class TestAssignAndComplete:
    def test_stage_complete_without_template_fails_closed(self, store):
        with pytest.raises(TemplateError, match="template"):
            stage_complete(store, "n1", "impl")

    def test_stage_complete_unknown_stage_refused(self, store):
        assign_template(store, "n1", "tier2-impl")
        with pytest.raises(TemplateError, match="unknown stage"):
            stage_complete(store, "n1", "gate")

    def test_stage_with_lease_rejects_unbound_completion_evidence(self, store):
        assign_template(
            store,
            "n1",
            "tier2-impl",
            overrides={
                "impl": {"type": "claim_present", "event_type": "required_fact"}
            },
        )
        _prepare_stage_lease(store, "impl")
        store.append(
            node="n1",
            event_type="required_fact",
            author="worker",
            authority=Authority.CLAIM,
            data={"stage": "impl"},
        )

        with pytest.raises(StageEvidenceError, match="execution lease"):
            stage_complete(store, "n1", "impl")

    def test_prepared_unbound_lease_does_not_supersede_verified_completion(self, store):
        assign_template(store, "n1", "tier2-impl")
        claim_work_done(store)
        _prepare_stage_lease(store, "impl")

        completed = stage_complete(store, "n1", "impl")
        assert completed is not None
        assert stage_complete(store, "n1", "impl") is None

    def test_started_new_lease_supersedes_older_completion(self, store):
        assign_template(store, "n1", "tier2-impl")
        claim_work_done(store)
        replacement = _prepare_stage_lease(store, "impl")
        captured = capture_dispatch_attempted(
            store,
            node="n1",
            lane=replacement.lane,
            prompt="replacement",
            lease_id=replacement.lease_id,
        )
        reconcile_dispatch(
            store,
            node="n1",
            lane=replacement.lane,
            attempt=captured.data["attempt"],
            outcome="worker_started",
        )

        with pytest.raises(StageEvidenceError, match="latest exact-stage"):
            stage_complete(store, "n1", "impl")

    def test_refuses_then_passes_then_idempotent(self, store):
        assign_template(store, "n1", "tier2-impl")
        with pytest.raises(StageEvidenceError, match="work_done"):
            stage_complete(store, "n1", "impl")

        claim_work_done(store)
        completed = stage_complete(store, "n1", "impl")
        assert completed is not None
        assert completed.data["stage"] == "impl"
        assert completed.data["epoch"] == 0

        assert stage_complete(store, "n1", "impl") is None
        events = store.project_node("n1").events
        assert [e.type for e in events].count("stage_completed") == 1

    def test_review_stage_uses_verdict_verb(self, store):
        assign_template(store, "n1", "tier2-impl")
        with pytest.raises(StageEvidenceError):
            stage_complete(store, "n1", "review")
        record_verdict(store, "n1", stage="review", verdict="approve", reason="ok")
        assert stage_complete(store, "n1", "review") is not None

    def test_new_epoch_requires_new_completion(self, store):
        assign_template(store, "n1", "tier2-impl")
        claim_work_done(store)
        stage_complete(store, "n1", "impl")
        for to in (
            NodeState.IN_STAGE,
            NodeState.IN_ACCEPTANCE,
            NodeState.SOLVED,
            NodeState.IN_STAGE,  # reopen -> epoch 1
        ):
            record_transition(store, "n1", to=to, reason="walk")
        with pytest.raises(StageEvidenceError, match="trusted lease-bound"):
            stage_complete(store, "n1", "impl")
        claim_work_done(store)
        completed = stage_complete(store, "n1", "impl")
        assert completed is not None
        assert completed.data["epoch"] == 1

    def test_template_override_reaches_the_predicate(self, store):
        from orch.tests.test_evidence import StubReader

        assign_template(
            store,
            "n1",
            "gate-only",
            overrides={"gate": {"sentinel_exact": "5 passed"}},
        )
        store.append(
            node="n1",
            event_type="job_submitted",
            author="wrapper",
            authority=Authority.CLAIM,
            data={"job_id": "j1", "stage": "gate"},
        )
        reader = StubReader({"state": "done"}, "5 passed\nDONE\n")
        assert stage_complete(store, "n1", "gate", reader=reader) is not None

    def test_waived_completion_records_unmet_but_waived(self, store):
        from orch.tests.operator_helpers import approve_override
        from orch.tests.test_evidence import StubReader

        assign_template(store, "n1", "gate-only")
        store.append(
            node="n1",
            event_type="job_submitted",
            author="wrapper",
            authority=Authority.CLAIM,
            data={"job_id": "j1", "stage": "gate"},
        )
        approve_override(
            store,
            "n1",
            stage="gate",
            override_class="evidence-waiver",
            reason="gate host down; verified manually",
        )
        completed = stage_complete(
            store, "n1", "gate", reader=StubReader({"state": "failed"}, "")
        )
        assert completed.data["evidence_status"] == "unmet-but-waived"

    def test_concurrent_stage_complete_converges_to_one_completion(self, store):
        assign_template(store, "n1", "tier2-impl")
        claim_work_done(store)
        worker = (
            "import sys\n"
            "from pathlib import Path\n"
            "from orch.store import Store\n"
            "from orch.stages import stage_complete\n"
            "store = Store.open(Path(sys.argv[1]))\n"
            "stage_complete(store, 'n1', 'impl')\n"
        )
        procs = [
            subprocess.Popen(
                [sys.executable, "-c", worker, str(store.root)],
                stderr=subprocess.PIPE,
            )
            for _ in range(2)
        ]
        for p in procs:
            _, err = p.communicate(timeout=60)
            assert p.returncode == 0, err.decode()
        events = store.project_node("n1").events
        assert [e.type for e in events].count("stage_completed") == 1
