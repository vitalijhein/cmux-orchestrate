"""Stage templates and the stage-complete verb (idempotent, fail-closed)."""

import subprocess
import sys

import pytest

from orch.evidence import record_verdict
from orch.graph import record_transition, spawn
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
    s = Store.init("proj", root_base=tmp_path / "orchestrate")
    spawn(s, "n1", initial_state=NodeState.DISPATCHABLE)
    return s


def claim_work_done(store, stage="impl"):
    store.append(
        node="n1", event_type="work_done", author="lane",
        authority=Authority.CLAIM, data={"stage": stage, "commits": ["deadbeef"]},
    )


class TestTemplates:
    def test_all_default_templates_load(self):
        assert set(DEFAULT_TEMPLATES) == {
            "tier1-impl", "tier2-impl", "measurement", "docs", "gate-only",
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


class TestAssignAndComplete:
    def test_stage_complete_without_template_fails_closed(self, store):
        with pytest.raises(TemplateError, match="template"):
            stage_complete(store, "n1", "impl")

    def test_stage_complete_unknown_stage_refused(self, store):
        assign_template(store, "n1", "tier2-impl")
        with pytest.raises(TemplateError, match="unknown stage"):
            stage_complete(store, "n1", "gate")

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
            NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE, NodeState.MERGED,
            NodeState.IN_STAGE,  # reopen -> epoch 1
        ):
            record_transition(store, "n1", to=to, reason="walk")
        completed = stage_complete(store, "n1", "impl")
        assert completed is not None
        assert completed.data["epoch"] == 1

    def test_template_override_reaches_the_predicate(self, store):
        from orch.tests.test_evidence import StubReader

        assign_template(
            store, "n1", "gate-only",
            overrides={"gate": {"sentinel_exact": "5 passed"}},
        )
        store.append(
            node="n1", event_type="job_submitted", author="wrapper",
            authority=Authority.CLAIM, data={"job_id": "j1", "stage": "gate"},
        )
        reader = StubReader({"state": "done"}, "5 passed\nDONE\n")
        assert stage_complete(store, "n1", "gate", reader=reader) is not None

    def test_waived_completion_records_unmet_but_waived(self, store):
        from orch.evidence import record_override
        from orch.tests.test_evidence import StubReader

        assign_template(store, "n1", "gate-only")
        store.append(
            node="n1", event_type="job_submitted", author="wrapper",
            authority=Authority.CLAIM, data={"job_id": "j1", "stage": "gate"},
        )
        record_override(
            store, "n1", stage="gate", override_class="evidence-waiver",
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
