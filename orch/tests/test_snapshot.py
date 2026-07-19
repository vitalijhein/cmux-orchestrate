"""Snapshot read-model: assembly, fail-closed unknowns, no side effects."""

import os

import pytest

from orch.capture import capture_dispatch_attempted
from orch.graph import add_edge, pause, record_transition, spawn
from orch.lifecycle import UNKNOWN_INCOMPLETE, NodeState
from orch.schema import SCHEMA_VERSION, Authority, Event, encode_line, now_ts
from orch.snapshot import build_snapshot, node_view, snapshot_to_json
from orch.stages import assign_template
from orch.store import Store


@pytest.fixture
def store(tmp_path) -> Store:
    return Store.init("proj", root_base=tmp_path / "orchestrate")


def dispatchable(store, *nodes):
    for node in nodes:
        spawn(store, node, initial_state=NodeState.DISPATCHABLE)


def _append_legacy_lifecycle(
    store: Store, node: str, event_type: str, data: dict
) -> None:
    """Append an exact pre-policy lifecycle envelope for migration tests."""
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


def _legacy_solved(store: Store, node: str) -> None:
    store.register_node(node)
    _append_legacy_lifecycle(
        store, node, "spawned", {"initial_state": "dispatchable"}
    )
    for to in ("in-stage", "in-acceptance", "merged"):
        _append_legacy_lifecycle(
            store, node, "state", {"to": to, "reason": "x"}
        )


def _tree_state(root) -> dict[str, tuple[int, int]]:
    """relpath -> (size, mtime_ns) for every file under root."""
    state: dict[str, tuple[int, int]] = {}
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            full = os.path.join(dirpath, name)
            st = os.stat(full)
            state[os.path.relpath(full, root)] = (st.st_size, st.st_mtime_ns)
    return state


class TestAssembly:
    def test_states_edges_and_adjacency(self, store):
        dispatchable(store, "a", "b")
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        snap = build_snapshot(store)
        assert snap.program.startswith("proj")
        assert [n.id for n in snap.nodes] == ["a", "b"]
        a = node_view(snap, "a")
        b = node_view(snap, "b")
        assert a.state == NodeState.DISPATCHABLE.value and a.known
        assert a.blocks == ("b",) and a.blocked_by == ()
        assert b.blocked_by == ("a",) and b.blocks == ()

    def test_adjacency_direction_not_swapped(self, store):
        # edge hard-blocker src=A dst=B means A blocks B / B blocked-by A.
        dispatchable(store, "A", "B")
        add_edge(store, kind="hard-blocker", src="A", dst="B")
        snap = build_snapshot(store)
        assert node_view(snap, "A").blocks == ("B",)
        assert node_view(snap, "A").blocked_by == ()
        assert node_view(snap, "B").blocked_by == ("A",)

    def test_multi_parent_dag_lists_both_blockers(self, store):
        dispatchable(store, "a", "b", "c")
        add_edge(store, kind="hard-blocker", src="a", dst="c")
        add_edge(store, kind="hard-blocker", src="b", dst="c")
        snap = build_snapshot(store)
        assert node_view(snap, "c").blocked_by == ("a", "b")

    def test_solved_blocker_needs_on_main_to_free_successor(self, store):
        # Two-part gate: solved alone does not free u9; on_main is required.
        from orch.integration import record_integration

        spawn(store, "u8", initial_state=NodeState.DISPATCHABLE)
        spawn(store, "u9", initial_state=NodeState.DISPATCHABLE)
        add_edge(store, kind="hard-blocker", src="u8", dst="u9")
        for to in (NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE, NodeState.SOLVED):
            record_transition(store, "u8", to=to, reason="done")
        # solved but not on main -> u9 still open-blocked
        assert node_view(build_snapshot(store), "u9").open_blocked_by == ("u8",)
        # observed on main -> the dependency is satisfied
        record_integration(store, "u8", on_main=True)
        u9 = node_view(build_snapshot(store), "u9")
        assert u9.blocked_by == ("u8",)  # dependency stays in history
        assert u9.open_blocked_by == ()  # no longer an open block

    def test_unsolved_predecessor_stays_open(self, store):
        dispatchable(store, "a", "b")
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        b = node_view(build_snapshot(store), "b")
        assert b.open_blocked_by == ("a",)  # a not solved -> still blocking

    def test_dead_blocker_surfaced_not_auto_cleared_or_cascaded(self, store):
        # a is cancelled (dead); it can never solve+merge. b must be surfaced,
        # neither auto-unblocked nor cascade-cancelled (R6).
        spawn(store, "a", initial_state=NodeState.DISPATCHABLE)
        spawn(store, "b", initial_state=NodeState.DISPATCHABLE)
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        record_transition(store, "a", to=NodeState.IN_STAGE, reason="go")
        record_transition(store, "a", to=NodeState.CANCELLED, reason="dropped")
        b = node_view(build_snapshot(store), "b")
        assert b.open_blocked_by == ("a",)  # NOT auto-cleared
        assert b.dead_blocked_by == ("a",)  # surfaced as dead
        assert b.state == NodeState.DISPATCHABLE.value  # NOT cascade-cancelled

    def test_live_blocker_is_not_dead(self, store):
        dispatchable(store, "a", "b")
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        b = node_view(build_snapshot(store), "b")
        assert b.open_blocked_by == ("a",) and b.dead_blocked_by == ()

    def test_superseded_blocker_is_dead(self, store):
        dispatchable(store, "a", "b")
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        record_transition(store, "a", to=NodeState.SUPERSEDED, reason="replaced")
        b = node_view(build_snapshot(store), "b")
        assert b.dead_blocked_by == ("a",)

    def test_legacy_solved_blocker_does_not_reblock_successor(self, store):
        # AE4: a historical "merged" node reads as solved AND is treated as
        # on_main (migration default), so its running successor is not
        # re-blocked by the new two-part gate.
        _legacy_solved(store, "a")
        spawn(store, "b", initial_state=NodeState.DISPATCHABLE)
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        b = node_view(build_snapshot(store), "b")
        assert b.open_blocked_by == ()  # migration default frees the successor

    def test_fresh_solved_blocker_without_integration_stays_blocking(self, store):
        # a fresh solve (no legacy "merged", no integration) must NOT free b.
        spawn(store, "a", initial_state=NodeState.DISPATCHABLE)
        spawn(store, "b", initial_state=NodeState.DISPATCHABLE)
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        for to in (NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE, NodeState.SOLVED):
            record_transition(store, "a", to=to, reason="x")
        b = node_view(build_snapshot(store), "b")
        assert b.open_blocked_by == ("a",)  # fail-closed until observed on main

    def test_template_and_lane_surfaced(self, store):
        dispatchable(store, "u1")
        assign_template(store, "u1", "tier1-impl")
        capture_dispatch_attempted(store, node="u1", lane="cy", prompt="go")
        v = node_view(snap := build_snapshot(store), "u1")
        assert v.template == "tier1-impl"
        assert v.lane == "cy"
        assert v.dispatch_outcome is None  # no result recorded yet
        assert snap.frontier.max_lanes >= 1

    def test_spawned_from_lineage(self, store):
        spawn(store, "parent", initial_state=NodeState.DISPATCHABLE)
        spawn(store, "child", parent="parent", initial_state=NodeState.DRAFT)
        snap = build_snapshot(store)
        assert node_view(snap, "child").spawned_from == "parent"

    def test_recent_events_carry_transition(self, store):
        spawn(store, "n", initial_state=NodeState.DISPATCHABLE)
        record_transition(store, "n", to=NodeState.IN_STAGE, reason="claimed")
        v = node_view(build_snapshot(store), "n")
        assert v.state == NodeState.IN_STAGE.value
        assert any(e.type == "state" for e in v.recent_events)


class TestFailClosed:
    def test_unknown_lifecycle_is_not_defaulted(self, store):
        # A registered-but-unspawned node has no lifecycle events; it must
        # surface as unknown, never a fabricated draft/dispatchable (RULE 1).
        store.register_node("ghost", title="no lifecycle")
        snap = build_snapshot(store)
        ghost = node_view(snap, "ghost")
        assert ghost.state == UNKNOWN_INCOMPLETE
        assert ghost.known is False

    def test_absent_template_is_none_not_empty(self, store):
        dispatchable(store, "n")
        v = node_view(build_snapshot(store), "n")
        assert v.template is None
        assert v.stage is None
        assert v.lane is None


class TestPauseAndAuthority:
    def test_pause_surfaced_with_reason(self, store):
        dispatchable(store, "n")
        pause(store, reason="operator halt")
        snap = build_snapshot(store)
        assert snap.paused is True
        assert snap.pause_reason == "operator halt"

    def test_fresh_store_not_paused_not_binding(self, store):
        dispatchable(store, "n")
        snap = build_snapshot(store)
        assert snap.paused is False
        assert snap.pause_reason is None
        assert snap.binding is False


class TestNoSideEffects:
    def test_build_snapshot_writes_nothing(self, store):
        dispatchable(store, "a", "b")
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        before = _tree_state(store.root)
        build_snapshot(store)
        after = _tree_state(store.root)
        assert before == after, "build_snapshot must not touch the store"
        assert not (store.root / "frontier").exists(), "no frontier snapshot persisted"

    def test_determinism(self, store):
        dispatchable(store, "zeta", "alpha")
        add_edge(store, kind="hard-blocker", src="alpha", dst="zeta")
        assert build_snapshot(store) == build_snapshot(store)


class TestTornRead:
    def test_corrupt_line_becomes_finding_not_crash(self, store):
        spawn(store, "x", initial_state=NodeState.DISPATCHABLE)
        with store.node_log_path("x").open("a", encoding="utf-8") as fh:
            fh.write("this is not a valid json envelope\n")
        snap = build_snapshot(store)  # must not raise
        assert any("torn-write" in f or "unparseable" in f for f in snap.read_findings)
        assert node_view(snap, "x") is not None


def test_snapshot_to_json_round_trips(store):
    import json

    dispatchable(store, "a")
    payload = json.loads(snapshot_to_json(build_snapshot(store)))
    assert payload["program"].startswith("proj")
    assert payload["nodes"][0]["id"] == "a"


class TestCliSnapshot:
    def _run(self, store, capsys, *extra):
        from orch import cli

        rc = cli.main(["snapshot", "--store", str(store.root), *extra])
        return rc, capsys.readouterr().out

    def test_json_shape(self, store, capsys):
        import json

        dispatchable(store, "a", "b")
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        rc, out = self._run(store, capsys, "--json")
        assert rc == 0
        payload = json.loads(out)
        assert set(payload) >= {
            "program", "nodes", "edges", "frontier", "paused", "binding",
        }
        assert {n["id"] for n in payload["nodes"]} == {"a", "b"}

    def test_node_focus(self, store, capsys):
        import json

        dispatchable(store, "a", "b")
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        rc, out = self._run(store, capsys, "--node", "b")
        assert rc == 0
        node = json.loads(out)
        assert node["id"] == "b"
        assert node["blocked_by"] == ["a"]

    def test_unknown_node_fails_closed(self, store, capsys):
        dispatchable(store, "a")
        rc, _out = self._run(store, capsys, "--node", "ghost")
        assert rc == 2  # typed error, not a fabricated empty node

    def test_bytes_deterministic(self, store, capsys):
        dispatchable(store, "zeta", "alpha")
        _rc1, out1 = self._run(store, capsys, "--json")
        _rc2, out2 = self._run(store, capsys, "--json")
        assert out1 == out2

    def test_snapshot_does_not_write_ledger(self, store, capsys):
        dispatchable(store, "a")
        self._run(store, capsys, "--json")
        assert not (store.root / "ledger.md").exists()
