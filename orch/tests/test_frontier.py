"""Frontier oracle: ranked, explained, snapshot-bound, deterministic."""

import pytest

from orch.frontier import (
    FrontierSnapshotError,
    compute_frontier,
    was_conformant,
)
from orch.graph import add_edge, record_transition, spawn
from orch.lifecycle import NodeState
from orch.store import Store


@pytest.fixture
def store(tmp_path) -> Store:
    return Store.init("proj", root_base=tmp_path / "orchestrate")


def dispatchable(store, *nodes):
    for node in nodes:
        spawn(store, node, initial_state=NodeState.DISPATCHABLE)


class TestRanking:
    def test_higher_transitive_fanout_ranks_first(self, store):
        # a unblocks 5 transitively; x unblocks 1.
        dispatchable(store, "a", "b", "c", "d", "e", "f", "x", "y")
        for src, dst in [("a", "b"), ("b", "c"), ("c", "d"), ("d", "e"), ("e", "f")]:
            add_edge(store, kind="hard-blocker", src=src, dst=dst)
        add_edge(store, kind="hard-blocker", src="x", dst="y")
        view = compute_frontier(store)
        names = [c.node for c in view.candidates]
        assert names.index("a") < names.index("x")
        a = next(c for c in view.candidates if c.node == "a")
        assert a.fan_out == 5

    def test_ranking_is_deterministic_with_id_tiebreak(self, store):
        dispatchable(store, "zeta", "alpha")
        v1 = compute_frontier(store)
        v2 = compute_frontier(store)
        assert [c.node for c in v1.candidates] == ["alpha", "zeta"]
        assert v1.snapshot_id == v2.snapshot_id
        assert [c.node for c in v1.candidates] == [c.node for c in v2.candidates]

    def test_leaf_node_degrades_gracefully_with_known_edges_explanation(self, store):
        dispatchable(store, "solo")
        view = compute_frontier(store)
        solo = next(c for c in view.candidates if c.node == "solo")
        assert solo.fan_out == 0
        assert "known edges" in solo.why


class TestExclusions:
    def test_blocked_node_absent_with_blocking_edge_named(self, store):
        dispatchable(store, "a", "b")
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        view = compute_frontier(store)
        assert [c.node for c in view.candidates] == ["a"]
        excluded = {e.node: e.reason for e in view.excluded}
        assert "a" in excluded["b"]
        assert "hard-blocker" in excluded["b"]

    def test_merged_blocker_frees_the_successor(self, store):
        dispatchable(store, "a", "b")
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        for to in (NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE, NodeState.MERGED):
            record_transition(store, "a", to=to, reason="walk")
        view = compute_frontier(store)
        assert [c.node for c in view.candidates] == ["b"]

    def test_backlog_needs_positive_pin(self, store):
        spawn(store, "later", initial_state=NodeState.BACKLOG)
        view = compute_frontier(store)
        assert view.candidates == ()
        assert any(
            e.node == "later" and "backlog" in e.reason for e in view.excluded
        )


class TestSnapshots:
    def test_edge_add_changes_snapshot_and_old_stays_evaluable(self, store):
        dispatchable(store, "a", "z")
        v1 = compute_frontier(store)
        assert was_conformant(store, v1.snapshot_id, "a") is True

        add_edge(store, kind="hard-blocker", src="z", dst="a")
        v2 = compute_frontier(store)
        assert v2.snapshot_id != v1.snapshot_id
        assert was_conformant(store, v2.snapshot_id, "a") is False
        # the dispatch that carried v1 stays conformant-at-its-time
        assert was_conformant(store, v1.snapshot_id, "a") is True

    def test_unknown_snapshot_fails_closed(self, store):
        with pytest.raises(FrontierSnapshotError):
            was_conformant(store, "deadbeefdeadbeef", "a")

    def test_binding_defaults_to_shadow(self, store):
        assert compute_frontier(store).binding is False
