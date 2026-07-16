"""Export: deterministic per-program markdown from projections."""

import pytest

from orch.export import render_export
from orch.graph import add_edge, record_transition, spawn
from orch.lifecycle import NodeState
from orch.schema import Authority
from orch.store import Store


@pytest.fixture
def store(tmp_path) -> Store:
    s = Store.init("proj", root_base=tmp_path / "orchestrate")
    spawn(s, "u1", initial_state=NodeState.DISPATCHABLE, title="First unit")
    spawn(s, "u2", initial_state=NodeState.BACKLOG, title="Second unit")
    add_edge(s, kind="hard-blocker", src="u1", dst="u2")
    record_transition(s, "u1", to=NodeState.IN_STAGE, reason="dispatched")
    s.append(
        node="u1", event_type="work_done", author="lane-241",
        authority=Authority.CLAIM, data={"stage": "impl", "commits": ["d" * 40]},
    )
    return s


class TestExport:
    def test_rerender_is_byte_identical(self, store):
        assert render_export(store) == render_export(store)

    def test_contains_nodes_states_and_event_counts(self, store):
        text = render_export(store)
        assert "# orch export -- proj" in text
        assert "## u1" in text and "## u2" in text
        assert "state: in-stage" in text
        assert "state: backlog" in text
        assert "hard-blocker" in text
        # u1 carries: spawned, edge_added, state, work_done
        assert "events: 4" in text

    def test_findings_section_present(self, store):
        text = render_export(store)
        assert "## findings" in text
