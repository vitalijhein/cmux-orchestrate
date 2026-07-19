"""Lane-stop evidence gate: allow / block / inert, epoch-scoped, fail-safe.

The pure core of the lane Stop hook. Uses the real dispatch, lease-bound worker
claim, stage-completion, and lane-outcome producers; the full stage_complete ->
hook seam is exercised in test_hooks.py (U4).
"""

import pytest

from orch.capture import capture_dispatch_attempted, record_lane_outcome, reconcile_dispatch
from orch.graph import record_transition, spawn
from orch.lane_stop import lane_stop_evidence
from orch.leases import execution_leases
from orch.lifecycle import NodeState, project_lifecycle
from orch.store import Store
from orch.tests.reserved_producer_helpers import WorkerHarness


_WORKERS: dict[object, WorkerHarness] = {}


@pytest.fixture
def store(tmp_path) -> Store:
    s = Store.init("proj", root_base=tmp_path / "orchestrate")
    spawn(s, "n1", initial_state=NodeState.DISPATCHABLE)
    _WORKERS[s.root] = WorkerHarness.create(s, tmp_path)
    return s


def _capture_dispatch(
    store: Store,
    *,
    node: str,
    lane: str,
    prompt: str,
    stage: str | None = None,
    slice_nodes: list[str] | None = None,
):
    if stage == "impl":
        return _WORKERS[store.root].dispatch(
            node=node,
            lane=lane,
            prompt=prompt,
            stage=stage,
            slice_nodes=slice_nodes,
        )
    return capture_dispatch_attempted(
        store,
        node=node,
        lane=lane,
        prompt=prompt,
        stage=stage,
        slice_nodes=slice_nodes,
    )


def _mark_stage_complete(store: Store, node: str, stage: str) -> None:
    epoch = project_lifecycle(store.project_node(node).events).epoch
    leases = [
        lease
        for lease in execution_leases(store.project_node(node).events)
        if lease.stage == stage and lease.epoch == epoch
    ]
    lease = leases[-1] if leases else None
    _WORKERS[store.root].complete_impl(node=node, lease=lease)


def _reopen(store: Store, node: str) -> None:
    """Drive a node through a completion and back to in-stage (epoch bump)."""
    for to in (NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE, NodeState.SOLVED,
               NodeState.IN_STAGE):
        record_transition(store, node, to=to, reason="x")


class TestInert:
    def test_no_dispatch_for_lane_is_inert(self, store):
        assert lane_stop_evidence(store, lane="cm").verdict == "inert"

    def test_released_dispatch_is_inert(self, store):
        _capture_dispatch(store, node="n1", lane="cm", prompt="p", stage="impl")
        reconcile_dispatch(store, node="n1", lane="cm", attempt=1, outcome="RELEASED")
        assert lane_stop_evidence(store, lane="cm").verdict == "inert"


class TestAllow:
    def test_stage_complete_allows(self, store):
        _capture_dispatch(store, node="n1", lane="cm", prompt="p", stage="impl")
        _mark_stage_complete(store, "n1", "impl")
        assert lane_stop_evidence(store, lane="cm").verdict == "allow"

    def test_non_completion_allows(self, store):
        _capture_dispatch(store, node="n1", lane="cm", prompt="p", stage="review")
        record_lane_outcome(store, node="n1", outcome="blocked", reason="waiting")
        assert lane_stop_evidence(store, lane="cm").verdict == "allow"

    def test_pre_change_dispatch_without_stage_allows(self, store):
        # AE7: a dispatch captured before this change carries no stage; the
        # gate cannot enforce an unknown requirement -> fail-safe allow.
        _capture_dispatch(store, node="n1", lane="cm", prompt="p")
        assert lane_stop_evidence(store, lane="cm").verdict == "allow"


class TestBlock:
    def test_silent_walk_away_blocks_naming_node_and_stage(self, store):
        _capture_dispatch(store, node="n1", lane="cm", prompt="p", stage="impl")
        result = lane_stop_evidence(store, lane="cm")
        assert result.verdict == "block"
        assert [(m.node, m.stage) for m in result.missing] == [("n1", "impl")]
        assert "n1" in result.reason and "impl" in result.reason
        assert "lane-outcome" in result.reason and "stage complete" in result.reason

    def test_wrong_stage_completion_does_not_satisfy(self, store):
        # dispatched for review, only an impl stage_completed present -> block
        _capture_dispatch(store, node="n1", lane="cm", prompt="p", stage="review")
        _mark_stage_complete(store, "n1", "impl")
        result = lane_stop_evidence(store, lane="cm")
        assert result.verdict == "block"
        assert result.missing[0].stage == "review"

    def test_multi_node_blocks_only_the_unaccounted_node(self, store):
        spawn(store, "n2", initial_state=NodeState.DISPATCHABLE)
        _capture_dispatch(
            store, node="n1", lane="cm", prompt="p", stage="impl",
            slice_nodes=["n1", "n2"],
        )
        _capture_dispatch(
            store, node="n2", lane="cm", prompt="p", stage="impl",
            slice_nodes=["n1", "n2"],
        )
        _mark_stage_complete(store, "n1", "impl")  # n1 done, n2 silent
        result = lane_stop_evidence(store, lane="cm")
        assert result.verdict == "block"
        assert [m.node for m in result.missing] == ["n2"]


class TestEpochScoping:
    def test_stale_pre_reopen_stage_complete_does_not_satisfy(self, store):
        # R6: stage-complete at epoch 0, then reopen (epoch 1), then a fresh
        # dispatch. The epoch-0 completion must not satisfy the epoch-1 work.
        _capture_dispatch(store, node="n1", lane="cm", prompt="p", stage="impl")
        _mark_stage_complete(store, "n1", "impl")
        assert lane_stop_evidence(store, lane="cm").verdict == "allow"
        _reopen(store, "n1")  # epoch -> 1
        _capture_dispatch(store, node="n1", lane="cm", prompt="p2", stage="impl")
        result = lane_stop_evidence(store, lane="cm")
        assert result.verdict == "block"  # stale epoch-0 evidence excluded

    def test_fresh_evidence_in_new_epoch_allows(self, store):
        _capture_dispatch(store, node="n1", lane="cm", prompt="p", stage="impl")
        _mark_stage_complete(store, "n1", "impl")
        _reopen(store, "n1")
        _capture_dispatch(store, node="n1", lane="cm", prompt="p2", stage="impl")
        _mark_stage_complete(store, "n1", "impl")  # fresh, epoch 1
        assert lane_stop_evidence(store, lane="cm").verdict == "allow"


class TestAttemptScoping:
    """Evidence is scoped to the current dispatch attempt, not just the epoch.

    A re-dispatch does not bump the lifecycle epoch, so epoch scoping alone
    would let a prior attempt's evidence satisfy a fresh dispatch (P2 fail-open).
    """

    def test_stale_non_completion_does_not_satisfy_same_epoch_redispatch(self, store):
        _capture_dispatch(store, node="n1", lane="cm", prompt="p", stage="plan")
        record_lane_outcome(store, node="n1", outcome="blocked", reason="waiting")
        assert lane_stop_evidence(store, lane="cm").verdict == "allow"
        # master resolves the blocker and re-dispatches -- no reopen, same epoch
        _capture_dispatch(store, node="n1", lane="cm", prompt="p2", stage="impl")
        result = lane_stop_evidence(store, lane="cm")
        assert result.verdict == "block"
        assert [(m.node, m.stage) for m in result.missing] == [("n1", "impl")]

    def test_stale_stage_completion_does_not_satisfy_same_epoch_redispatch(self, store):
        _capture_dispatch(store, node="n1", lane="cm", prompt="p", stage="impl")
        _mark_stage_complete(store, "n1", "impl")
        assert lane_stop_evidence(store, lane="cm").verdict == "allow"
        _capture_dispatch(store, node="n1", lane="cm", prompt="p2", stage="impl")
        assert lane_stop_evidence(store, lane="cm").verdict == "block"  # redo needs redo evidence

    def test_evidence_after_redispatch_allows(self, store):
        _capture_dispatch(store, node="n1", lane="cm", prompt="p", stage="impl")
        _capture_dispatch(store, node="n1", lane="cm", prompt="p2", stage="impl")
        _mark_stage_complete(store, "n1", "impl")  # recorded after the latest attempt
        assert lane_stop_evidence(store, lane="cm").verdict == "allow"

    def test_completed_then_reopened_without_redispatch_allows(self, store):
        # A completed dispatch stays open; if the master reopens the node
        # (epoch bump) without re-dispatching to this lane, the lane's own
        # completion predates any new dispatch of its own -> not trapped.
        _capture_dispatch(store, node="n1", lane="cm", prompt="p", stage="impl")
        _mark_stage_complete(store, "n1", "impl")
        _reopen(store, "n1")  # epoch -> 1, no new cm dispatch
        assert lane_stop_evidence(store, lane="cm").verdict == "allow"


class TestStageless:
    def test_stageless_open_dispatch_reported_and_allowed(self, store):
        _capture_dispatch(store, node="n1", lane="cm", prompt="p")  # no stage
        result = lane_stop_evidence(store, lane="cm")
        assert result.verdict == "allow"
        assert result.stageless == ("n1",)

    def test_staged_dispatch_has_empty_stageless(self, store):
        _capture_dispatch(store, node="n1", lane="cm", prompt="p", stage="impl")
        _mark_stage_complete(store, "n1", "impl")
        assert lane_stop_evidence(store, lane="cm").stageless == ()
