"""Brief: five blocks from projections, historical cuts, monitor registry."""

import pytest

from orch.brief import (
    list_monitors,
    register_monitor,
    remove_monitor,
    render_brief,
)
from orch.evidence import merge_record
from orch.graph import add_edge, record_transition, spawn
from orch.lifecycle import NodeState
from orch.schema import Authority
from orch.store import Store


class StubGit:
    def commits_ahead(self, base, tip):
        return 3


@pytest.fixture
def store(tmp_path) -> Store:
    return Store.init("proj", root_base=tmp_path / "orchestrate")


def populate(store):
    spawn(store, "done-node", initial_state=NodeState.DISPATCHABLE)
    spawn(store, "next-node", initial_state=NodeState.DISPATCHABLE)
    add_edge(store, kind="hard-blocker", src="next-node", dst="done-node")
    for to in (NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE, NodeState.MERGED):
        record_transition(store, "done-node", to=to, reason="walk")
    merge_record(store, "done-node", tip="c" * 40, base="master", git=StubGit())
    store.append(
        node="done-node", event_type="baseline", author="orchestrator",
        authority=Authority.CLAIM,
        data={"recall": "22 passed, 1 skipped", "smoke_pin": "180s"},
    )
    store.append(
        node="next-node", event_type="dispatch_attempted", author="cmux-fleet",
        authority=Authority.CLAIM,
        data={"lane": "241", "attempt": 1, "prompt": "do it"},
    )
    store.append(
        node="next-node", event_type="dispatch_result", author="cmux-fleet",
        authority=Authority.CLAIM,
        data={"lane": "241", "attempt": 1, "outcome": "WORKING"},
    )
    store.append(
        node="done-node", event_type="trap", author="orchestrator",
        authority=Authority.CLAIM,
        data={"note": "DONE sentinel is terminality, never pass evidence"},
    )


class TestBrief:
    def test_five_blocks_with_content_or_explicit_none(self, store):
        populate(store)
        brief = render_brief(store)
        for header in ("baseline", "lanes", "settled", "queue", "traps"):
            assert f"## {header}" in brief
        assert "recall: 22 passed, 1 skipped" in brief
        assert "241 -> next-node" in brief and "WORKING" in brief
        assert "done-node" in brief and "merged" in brief
        assert "next-node" in brief  # startable after blocker merged
        assert "DONE sentinel" in brief

    def test_empty_store_renders_explicit_none_blocks(self, store):
        brief = render_brief(store)
        assert brief.count("none") >= 4

    def test_historical_cut_excludes_later_events(self, store):
        spawn(store, "early", initial_state=NodeState.DISPATCHABLE)
        store.append(
            node="early", event_type="baseline", author="o",
            authority=Authority.CLAIM, data={"metric": "old-value"},
            ts="2026-07-10T10:00:00.000000Z",
        )
        cut = "2026-07-12T00:00:00.000000Z"
        store.append(
            node="early", event_type="baseline", author="o",
            authority=Authority.CLAIM, data={"metric": "new-value"},
            ts="2026-07-14T10:00:00.000000Z",
        )
        brief = render_brief(store, at=cut)
        assert "old-value" in brief
        assert "new-value" not in brief

    def test_historical_cut_hides_later_spawned_nodes(self, store):
        spawn(store, "early", initial_state=NodeState.DISPATCHABLE)
        cut = store.project_node("early").events[-1].ts
        spawn(store, "late", initial_state=NodeState.DISPATCHABLE)
        brief = render_brief(store, at=cut)
        assert "early" in brief
        assert "late" not in brief


class TestMonitors:
    def test_register_list_remove_round_trip(self, store):
        register_monitor(store, monitor_id="cu8-gate", note="poll job j42 gate")
        register_monitor(store, monitor_id="lane-258", note="watch lane 258")
        monitors = list_monitors(store)
        assert {m["id"] for m in monitors} == {"cu8-gate", "lane-258"}
        remove_monitor(store, monitor_id="cu8-gate")
        assert [m["id"] for m in list_monitors(store)] == ["lane-258"]

    def test_duplicate_register_updates_note(self, store):
        register_monitor(store, monitor_id="m1", note="v1")
        register_monitor(store, monitor_id="m1", note="v2")
        monitors = list_monitors(store)
        assert len(monitors) == 1
        assert monitors[0]["note"] == "v2"


class TestEdgeEvents:
    def test_add_edge_records_discovery_event_on_src(self, store):
        spawn(store, "a")
        spawn(store, "b")
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        events = store.project_node("a").events
        edge_events = [e for e in events if e.type == "edge_added"]
        assert len(edge_events) == 1
        assert edge_events[0].data == {
            "kind": "hard-blocker", "src": "a", "dst": "b",
        }
