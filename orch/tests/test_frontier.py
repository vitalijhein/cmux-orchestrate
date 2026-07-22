"""Frontier oracle: ranked, explained, snapshot-bound, deterministic."""

import pytest

from orch import cli
from orch.capture import (
    capture_dispatch_attempted,
    logical_dispatches,
    reconcile_dispatch,
)
from orch.frontier import (
    _dispatch_state,
    FrontierSnapshotError,
    NextError,
    compute_frontier,
    liveness_candidates,
    next_for_lane,
    was_conformant,
)
from orch.graph import add_edge, pause, record_transition, spawn
from orch.schema import Authority, Event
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

    def test_solved_and_on_main_frees_the_successor(self, store):
        # Two-part gate: solved alone does not free; on_main is also required.
        from orch.integration import record_integration

        dispatchable(store, "a", "b")
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        for to in (NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE, NodeState.SOLVED):
            record_transition(store, "a", to=to, reason="walk")
        # solved but not on main -> b stays blocked (excluded, not a candidate)
        v1 = compute_frontier(store)
        assert "b" not in [c.node for c in v1.candidates]
        assert any(e.node == "b" for e in v1.excluded)
        # observed on main -> b becomes a candidate
        record_integration(store, "a", on_main=True)
        v2 = compute_frontier(store)
        assert [c.node for c in v2.candidates] == ["b"]

    def test_backlog_needs_positive_pin(self, store):
        spawn(store, "later", initial_state=NodeState.BACKLOG)
        view = compute_frontier(store)
        assert view.candidates == ()
        assert any(e.node == "later" and "backlog" in e.reason for e in view.excluded)

    def test_dead_blocker_surfaced_in_exclusion(self, store):
        # a is cancelled (dead); b's exclusion flags it loudly for a decision.
        dispatchable(store, "a", "b")
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        record_transition(store, "a", to=NodeState.IN_STAGE, reason="go")
        record_transition(store, "a", to=NodeState.CANCELLED, reason="dropped")
        view = compute_frontier(store)
        assert "b" not in [c.node for c in view.candidates]
        b_excl = next(e for e in view.excluded if e.node == "b")
        assert "DEAD" in b_excl.reason and "a" in b_excl.reason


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


class TestInFlightAndWip:
    """Liveness subtracts in-flight nodes; WIP counts justified lanes (U3)."""

    def test_open_dispatch_marks_in_flight_and_leaves_liveness(self, store):
        dispatchable(store, "a", "b")
        capture_dispatch_attempted(store, node="a", lane="cm", prompt="p")
        view = compute_frontier(store, persist=False)
        flags = {c.node: c.in_flight for c in view.candidates}
        assert flags == {"a": True, "b": False}
        assert [c.node for c in liveness_candidates(view)] == ["b"]

    def test_non_string_lane_metadata_cannot_crash_frontier(self, store):
        dispatchable(store, "a")
        capture_dispatch_attempted(store, node="a", lane="cm", prompt="p")
        store.append(
            node="a",
            event_type="diagnostic",
            author="probe",
            authority=Authority.CLAIM,
            data={"lane": {"unexpected": "mapping"}},
        )

        view = compute_frontier(store, persist=False)

        assert view.occupied_lanes == 1

    def test_not_working_reconcile_returns_node_to_liveness(self, store):
        dispatchable(store, "a")
        capture_dispatch_attempted(store, node="a", lane="cm", prompt="p")
        reconcile_dispatch(store, node="a", lane="cm", attempt=1, outcome="NOT-WORKING")
        view = compute_frontier(store, persist=False)
        assert [c.node for c in liveness_candidates(view)] == ["a"]

    def test_late_old_attempt_result_does_not_close_latest_projection(self):
        def event(ordinal, event_type, data):
            return Event(
                v=1,
                ts=f"2026-07-19T00:00:0{ordinal}.000000Z",
                ordinal=ordinal,
                node="a",
                type=event_type,
                author="cmux-fleet",
                authority=Authority.VERIFIED,
                emitter_verb=(
                    "orch capture dispatch"
                    if event_type == "dispatch_attempted"
                    else "orch capture result"
                ),
                data=data,
            )

        events = (
            event(1, "dispatch_attempted", {"lane": "cm", "attempt": 1}),
            event(
                2,
                "dispatch_result",
                {"lane": "cm", "attempt": 1, "outcome": "worker_terminal"},
            ),
            event(3, "dispatch_attempted", {"lane": "cm", "attempt": 2}),
            event(
                4,
                "dispatch_result",
                {"lane": "cm", "attempt": 1, "outcome": "worker_terminal"},
            ),
        )

        assert logical_dispatches(events)[0].latest_outcome is None
        occupying, _stale = _dispatch_state(events, "2026-07-19T00:00:05.000000Z", 60)
        assert occupying == frozenset({"cm"})

    def test_unsent_retry_does_not_free_older_delivered_attempt(self):
        def event(ordinal, event_type, attempt, outcome=None):
            data = {"lane": "cm", "attempt": attempt}
            if outcome is not None:
                data["outcome"] = outcome
            return Event(
                v=1,
                ts=f"2026-07-19T00:00:0{ordinal}.000000Z",
                ordinal=ordinal,
                node="a",
                type=event_type,
                author="cmux-fleet",
                authority=Authority.VERIFIED,
                emitter_verb=(
                    "orch capture dispatch"
                    if event_type == "dispatch_attempted"
                    else "orch capture result"
                ),
                data=data,
            )

        events = (
            event(1, "dispatch_attempted", 1),
            event(2, "dispatch_result", 1, "dispatch_delivered"),
            event(3, "dispatch_attempted", 2),
            event(4, "dispatch_result", 2, "positively_unsent"),
        )
        projected = logical_dispatches(events)[0]
        assert projected.attempts == 1
        assert projected.latest_outcome == "dispatch_delivered"
        occupying, _stale = _dispatch_state(events, "2026-07-19T00:00:05.000000Z", 60)
        assert occupying == frozenset({"cm"})

    def test_wip_caps_at_five(self, store):
        dispatchable(store, *[f"n{i}" for i in range(7)])
        view = compute_frontier(store, persist=False)
        assert view.wip == 5

    def test_wip_is_one_on_single_chain_bottleneck(self, store):
        dispatchable(store, "a", "b", "c")
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        add_edge(store, kind="hard-blocker", src="b", dst="c")
        view = compute_frontier(store, persist=False)
        assert view.wip == 1

    def test_wip_excludes_in_flight(self, store):
        dispatchable(store, "a", "b")
        capture_dispatch_attempted(store, node="a", lane="cm", prompt="p")
        view = compute_frontier(store, persist=False)
        assert view.wip == 1


class TestNextForLane:
    """Same-slice pull: a lane drains its own slice, never another plan (U3)."""

    def _dispatch_slice(self, store, lane, nodes):
        for node in nodes:
            capture_dispatch_attempted(
                store, node=node, lane=lane, prompt="p", slice_nodes=list(nodes)
            )

    def test_pull_serves_own_slice_despite_own_open_dispatch(self, store):
        dispatchable(store, "u13", "u14", "z")
        self._dispatch_slice(store, "cm", ["u13", "u14"])
        result = next_for_lane(store, lane="cm")
        assert result.node == "u13"
        assert set(result.slice) == {"u13", "u14"}

    def test_pull_skips_claimed_node_and_advances(self, store):
        dispatchable(store, "u13", "u14")
        self._dispatch_slice(store, "cm", ["u13", "u14"])
        store.append(
            node="u13",
            event_type="progress",
            author="lane-cm",
            authority=Authority.CLAIM,
            data={"stage": "impl"},
        )
        result = next_for_lane(store, lane="cm")
        assert result.node == "u14"

    def test_exhausted_slice_returns_none_not_cross_plan(self, store):
        dispatchable(store, "u13", "z")
        self._dispatch_slice(store, "cm", ["u13"])
        store.append(
            node="u13",
            event_type="progress",
            author="lane-cm",
            authority=Authority.CLAIM,
            data={"stage": "impl"},
        )
        result = next_for_lane(store, lane="cm")
        assert result.node is None
        assert "z" not in result.slice

    def test_node_held_by_another_lane_not_served(self, store):
        dispatchable(store, "u13", "u14")
        self._dispatch_slice(store, "cm", ["u13", "u14"])
        capture_dispatch_attempted(store, node="u13", lane="cy", prompt="p2")
        result = next_for_lane(store, lane="cm")
        assert result.node == "u14"

    def test_lane_without_dispatch_history_refused(self, store):
        dispatchable(store, "a")
        with pytest.raises(NextError):
            next_for_lane(store, lane="ghost")

    def test_paused_store_still_answers_next(self, store):
        dispatchable(store, "u13")
        self._dispatch_slice(store, "cm", ["u13"])
        pause(store, reason="pull is bookkeeping, pause gates enforcement")
        result = next_for_lane(store, lane="cm")
        assert result.node == "u13"

    def test_legacy_singleton_dispatch_falls_back_to_own_node(self, store):
        dispatchable(store, "u13")
        capture_dispatch_attempted(store, node="u13", lane="cm", prompt="p")
        result = next_for_lane(store, lane="cm")
        assert result.slice == ("u13",)


class TestNextCli:
    def test_next_verb_prints_node(self, store, capsys):
        dispatchable(store, "u13")
        capture_dispatch_attempted(
            store, node="u13", lane="cm", prompt="p", slice_nodes=["u13"]
        )
        rc = cli.main(["next", "--lane", "cm", "--store", str(store.root)])
        assert rc == 0
        assert "u13" in capsys.readouterr().out

    def test_next_verb_json_round_trips_slice(self, store, capsys):
        import json

        dispatchable(store, "u13", "u14")
        for n in ("u13", "u14"):
            capture_dispatch_attempted(
                store, node=n, lane="cm", prompt="p", slice_nodes=["u13", "u14"]
            )
        rc = cli.main(["next", "--lane", "cm", "--json", "--store", str(store.root)])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["node"] == "u13"
        assert payload["slice"] == ["u13", "u14"]

    def test_next_verb_unknown_lane_refuses_nonzero(self, store):
        dispatchable(store, "u13")
        rc = cli.main(["next", "--lane", "ghost", "--store", str(store.root)])
        assert rc == 2

    def test_working_reconcile_does_not_mark_node_claimed(self, store):
        # the automatic WORKING reconcile is a dispatch_result, not a claim;
        # next_for_lane must still serve the node (it is the assignment)
        dispatchable(store, "u13")
        capture_dispatch_attempted(
            store, node="u13", lane="cm", prompt="p", slice_nodes=["u13"]
        )
        reconcile_dispatch(store, node="u13", lane="cm", attempt=1, outcome="WORKING")
        result = next_for_lane(store, lane="cm")
        assert result.node == "u13"


OLD_TS = "2020-01-01T00:00:00.000000Z"


class TestCapacityAndStaleness:
    """Occupied-lane capacity and stranded-dispatch handling (config-driven)."""

    def _set_max(self, store, n):
        from orch.config import set_config_value

        set_config_value(store, "max_lanes", str(n))

    def test_occupied_counts_distinct_lanes_free_from_config(self, store):
        self._set_max(store, 2)
        dispatchable(store, "a", "b", "c")
        capture_dispatch_attempted(store, node="a", lane="cm", prompt="p")
        capture_dispatch_attempted(store, node="b", lane="cy", prompt="p")
        view = compute_frontier(store, persist=False)
        assert view.max_lanes == 2
        assert view.occupied_lanes == 2
        assert view.free_lanes == 0
        assert view.wip == 0  # no free lane despite 'c' being queued

    def test_capture_refuses_overflow_but_corrupt_history_remains_readable(self, store):
        from orch.frontier import CapacityInvariantError

        self._set_max(store, 2)
        dispatchable(store, "a", "b")
        capture_dispatch_attempted(store, node="a", lane="cm", prompt="p")
        capture_dispatch_attempted(store, node="b", lane="cy", prompt="p")
        self._set_max(store, 1)  # simulates legacy/corrupt over-capacity history
        view = compute_frontier(store, persist=False)
        assert view.occupied_lanes == 2
        assert view.free_lanes == 0
        assert view.wip == 0
        dispatchable(store, "c")
        with pytest.raises(CapacityInvariantError, match="capacity is full"):
            capture_dispatch_attempted(store, node="c", lane="cz", prompt="p")

    def test_stale_dispatch_still_occupies_but_is_surfaced(self, store):
        # staleness is a surfacing signal only, never a capacity decision:
        # the slot is held until a real terminal outcome (never the clock),
        # so the wall-clock guess can never double-dispatch a live lane
        dispatchable(store, "a")
        from unittest.mock import patch

        with patch("orch.store.now_ts", return_value=OLD_TS):
            capture_dispatch_attempted(store, node="a", lane="cm", prompt="p")
        view = compute_frontier(store, persist=False)
        cand = next(c for c in view.candidates if c.node == "a")
        assert cand.in_flight is True
        assert view.occupied_lanes == 1
        assert view.stale_lanes == 1

    def test_released_dispatch_frees_slot_and_resurfaces(self, store):
        # a sweep RELEASE (observed idle) is terminal: lane free, node back
        dispatchable(store, "a")
        capture_dispatch_attempted(store, node="a", lane="cm", prompt="p")
        reconcile_dispatch(store, node="a", lane="cm", attempt=1, outcome="RELEASED")
        view = compute_frontier(store, persist=False)
        assert view.occupied_lanes == 0
        assert [c.node for c in liveness_candidates(view)] == ["a"]

    def test_fresh_unconfirmed_dispatch_occupies(self, store):
        dispatchable(store, "a")
        capture_dispatch_attempted(store, node="a", lane="cm", prompt="p")
        view = compute_frontier(store, persist=False)
        cand = next(c for c in view.candidates if c.node == "a")
        assert cand.in_flight is True
        assert view.occupied_lanes == 1
        assert view.stale_lanes == 0

    def test_stale_working_dispatch_stays_occupied_but_surfaced(self, store):
        # a confirmed-WORKING lane gone quiet is NOT auto-freed (may be
        # mid-work) but is flagged stale so the Stop hook can surface it
        dispatchable(store, "a")
        from unittest.mock import patch

        with patch("orch.store.now_ts", return_value=OLD_TS):
            capture_dispatch_attempted(store, node="a", lane="cm", prompt="p")
            reconcile_dispatch(store, node="a", lane="cm", attempt=1, outcome="WORKING")
        view = compute_frontier(store, persist=False)
        assert view.occupied_lanes == 1  # still holds the slot
        assert view.stale_lanes == 1  # but surfaced


class TestOrphanUnion:
    def test_re_dispatch_does_not_orphan_earlier_slice_node(self, store):
        dispatchable(store, "u13", "u14", "u20", "u21")
        for n in ("u13", "u14"):
            capture_dispatch_attempted(
                store, node=n, lane="cm", prompt="p", slice_nodes=["u13", "u14"]
            )
        store.append(
            node="u13",
            event_type="progress",
            author="lane-cm",
            authority=Authority.CLAIM,
            data={"stage": "impl"},
        )
        # cm re-dispatched to a new slice; u14 must not be orphaned
        for n in ("u20", "u21"):
            capture_dispatch_attempted(
                store, node=n, lane="cm", prompt="p", slice_nodes=["u20", "u21"]
            )
        result = next_for_lane(store, lane="cm")
        assert result.node == "u14"
        assert set(result.slice) == {"u13", "u14", "u20", "u21"}
