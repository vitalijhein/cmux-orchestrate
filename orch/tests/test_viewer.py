"""orch watch viewer: mount, live refresh, mtime short-circuit, --once, errors."""

import asyncio

import pytest

from orch import cli
from orch.capture import capture_dispatch_attempted
from orch.graph import add_edge, pause, record_transition, spawn
from orch.lifecycle import NodeState
from orch.snapshot import build_snapshot, node_view
from orch.store import Store
from orch.viewer.app import OrchWatchApp
from orch.viewer.detail import render_detail
from orch.viewer.header import render_header
from orch.viewer.plain import render_plain
from orch.viewer.tree import (
    containment_forest,
    execution_forest,
    render_label,
)


@pytest.fixture
def store(tmp_path) -> Store:
    return Store.init("proj", root_base=tmp_path / "orchestrate")


def dispatchable(store, *nodes):
    for node in nodes:
        spawn(store, node, initial_state=NodeState.DISPATCHABLE)


def _ids(app) -> set[str]:
    return {n.id for n in app.snapshot.nodes}


class TestPlainAndOnce:
    def test_render_plain_shows_states_and_blockers(self, store):
        dispatchable(store, "a", "b")
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        text = render_plain(build_snapshot(store))
        assert "orch" in text and "proj" in text
        assert "a" in text and "b" in text
        assert "blocked-by: a" in text

    def test_watch_once_cli_exits_zero_without_tty(self, store, capsys):
        dispatchable(store, "a")
        rc = cli.main(["watch", "--once", "--store", str(store.root)])
        out = capsys.readouterr().out
        assert rc == 0
        assert "proj" in out and "a" in out


class TestApp:
    def test_mounts_and_loads_first_frame(self, store):
        dispatchable(store, "a")

        async def scenario():
            app = OrchWatchApp(store, interval=1000)
            async with app.run_test():
                assert app.snapshot is not None
                assert _ids(app) == {"a"}

        asyncio.run(scenario())

    def test_reload_picks_up_a_store_change(self, store):
        dispatchable(store, "a")

        async def scenario():
            app = OrchWatchApp(store, interval=1000)
            async with app.run_test():
                assert _ids(app) == {"a"}
                dispatchable(store, "b")
                app.load_now()
                assert _ids(app) == {"a", "b"}

        asyncio.run(scenario())

    def test_mtime_short_circuit_skips_rebuild(self, store):
        dispatchable(store, "a")

        async def scenario():
            app = OrchWatchApp(store, interval=1000)
            async with app.run_test():
                before = app.skipped_polls
                app.load_now()  # store unchanged -> skip
                assert app.skipped_polls == before + 1

        asyncio.run(scenario())

    def test_threaded_worker_refreshes(self, store):
        dispatchable(store, "a")

        async def scenario():
            app = OrchWatchApp(store, interval=1000)
            async with app.run_test() as pilot:
                dispatchable(store, "b")
                app._poll()  # fire the real threaded worker
                for _ in range(100):
                    await pilot.pause()
                    if app.snapshot and "b" in _ids(app):
                        break
                assert "b" in _ids(app)

        asyncio.run(scenario())

    def test_store_read_failure_shows_error_not_crash(self, store):
        dispatchable(store, "a")
        store.graph_path.write_text("{ this is not json", encoding="utf-8")

        async def scenario():
            app = OrchWatchApp(store, interval=1000)
            async with app.run_test():
                assert app._error is not None  # surfaced, app still mounted

        asyncio.run(scenario())


class TestContainment:
    def test_program_plan_unit_hierarchy(self, store):
        spawn(store, "prog", initial_state=NodeState.DISPATCHABLE)
        spawn(store, "planA", parent="prog", initial_state=NodeState.DISPATCHABLE)
        spawn(store, "planA-u1", parent="planA", initial_state=NodeState.DISPATCHABLE)
        spawn(store, "planA-u2", parent="planA", initial_state=NodeState.DISPATCHABLE)
        forest = containment_forest(build_snapshot(store))
        assert [f.id for f in forest] == ["prog"]
        prog = forest[0]
        assert [c.id for c in prog.children] == ["planA"]
        assert {c.id for c in prog.children[0].children} == {"planA-u1", "planA-u2"}

    def test_node_without_parent_is_root(self, store):
        dispatchable(store, "solo")
        forest = containment_forest(build_snapshot(store))
        assert [f.id for f in forest] == ["solo"]
        assert forest[0].children == ()

    def test_empty_graph_is_empty_forest(self, store):
        assert containment_forest(build_snapshot(store)) == ()

    def test_blocker_shown_as_inline_annotation_not_nesting(self, store):
        # a hard-blocker edge must NOT restructure the tree; it annotates.
        dispatchable(store, "a", "b")
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        forest = containment_forest(build_snapshot(store))
        # a and b stay independent roots (neither is spawned from the other).
        assert {f.id for f in forest} == {"a", "b"}
        b = next(f for f in forest if f.id == "b")
        assert b.children == ()  # no phantom nesting
        assert "blocked by a" in render_label(b)

    def test_soft_ordering_does_not_nest(self, store):
        dispatchable(store, "a", "b")
        add_edge(store, kind="soft-ordering", src="a", dst="b")
        forest = containment_forest(build_snapshot(store))
        assert {f.id for f in forest} == {"a", "b"}  # flat, not a staircase

    def test_label_carries_state_and_id(self, store):
        dispatchable(store, "n")
        label = render_label(containment_forest(build_snapshot(store))[0])
        assert "n" in label and "dispatchable" in label

    def test_retired_node_suppresses_blocker_annotation(self, store):
        spawn(store, "blk", initial_state=NodeState.DISPATCHABLE)
        spawn(store, "m", initial_state=NodeState.DISPATCHABLE)
        add_edge(store, kind="hard-blocker", src="blk", dst="m")
        for to in (NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE, NodeState.SOLVED):
            record_transition(store, "m", to=to, reason="x")
        forest = containment_forest(build_snapshot(store))
        merged = next(f for f in forest if f.id == "m")
        assert merged.annotation == ""  # retired: no blocker noise

    def test_dead_blocker_annotated_distinctly(self, store):
        spawn(store, "a", initial_state=NodeState.DISPATCHABLE)
        spawn(store, "b", initial_state=NodeState.DISPATCHABLE)
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        record_transition(store, "a", to=NodeState.SUPERSEDED, reason="dropped")
        forest = containment_forest(build_snapshot(store))
        b = next(f for f in forest if f.id == "b")
        assert "DEAD" in render_label(b)


class TestExecution:
    def test_chain_is_run_order(self, store):
        # a unblocks b unblocks c -> a -> b -> c
        dispatchable(store, "a", "b", "c")
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        add_edge(store, kind="hard-blocker", src="b", dst="c")
        forest = execution_forest(build_snapshot(store))
        assert [f.id for f in forest] == ["a"]  # only startable head
        a = forest[0]
        assert [c.id for c in a.children] == ["b"]
        assert [c.id for c in a.children[0].children] == ["c"]

    def test_extra_blocker_annotated_not_dropped(self, store):
        # c blocked by both a and b: rooted under one, other annotated.
        dispatchable(store, "a", "b", "c")
        add_edge(store, kind="hard-blocker", src="a", dst="c")
        add_edge(store, kind="hard-blocker", src="b", dst="c")
        forest = execution_forest(build_snapshot(store))
        cs = [ch for root in forest for ch in root.children if ch.id == "c"]
        assert len(cs) == 2  # once full, once as a (shown above) stub
        anns = [ch.annotation for ch in cs]
        assert any("shown above" in a for a in anns)
        assert any("also blocked by" in a for a in anns)

    def test_soft_ordering_not_in_execution(self, store):
        dispatchable(store, "a", "b")
        add_edge(store, kind="soft-ordering", src="a", dst="b")
        forest = execution_forest(build_snapshot(store))
        assert {f.id for f in forest} == {"a", "b"}  # both roots, no nesting

    def test_children_sorted_naturally_not_lexically(self, store):
        # u1, u2, u10 must order numerically, not u1, u10, u2.
        dispatchable(store, "root", "root-u1", "root-u2", "root-u10")
        for unit in ("root-u1", "root-u2", "root-u10"):
            add_edge(store, kind="hard-blocker", src="root", dst=unit)
        forest = execution_forest(build_snapshot(store))
        root = next(f for f in forest if f.id == "root")
        assert [c.id for c in root.children] == ["root-u1", "root-u2", "root-u10"]


class TestTreeWidget:
    def test_execution_tree_mounts_with_startable_root(self, store):
        dispatchable(store, "a", "b")
        add_edge(store, kind="hard-blocker", src="a", dst="b")

        async def scenario():
            from textual.widgets import Tree

            app = OrchWatchApp(store, interval=1000)
            async with app.run_test():
                tree = app.query_one("#graph", Tree)
                # execution default: a is the startable root, b nests under it
                assert {c.data for c in tree.root.children} == {"a"}

        asyncio.run(scenario())

    def test_toggle_switches_to_containment(self, store):
        spawn(store, "prog", initial_state=NodeState.DISPATCHABLE)
        spawn(store, "u1", parent="prog", initial_state=NodeState.DISPATCHABLE)

        async def scenario():
            from textual.widgets import Tree

            app = OrchWatchApp(store, interval=1000)
            async with app.run_test() as pilot:
                tree = app.query_one("#graph", Tree)
                # execution (no hard-blockers) -> both are roots
                assert {c.data for c in tree.root.children} == {"prog", "u1"}
                app.action_toggle_view()
                await pilot.pause()
                # containment -> u1 nests under prog
                assert {c.data for c in tree.root.children} == {"prog"}

        asyncio.run(scenario())

    def test_copy_node_puts_id_on_clipboard(self, store):
        dispatchable(store, "a")

        async def scenario():
            app = OrchWatchApp(store, interval=1000)
            async with app.run_test():
                app.selected_node_id = "a"
                copied: list[str] = []
                app.copy_to_clipboard = lambda text: copied.append(text)
                app.action_copy_node()
                assert copied == ["a"]

        asyncio.run(scenario())

    def test_copy_line_includes_state_and_id(self, store):
        dispatchable(store, "a")

        async def scenario():
            app = OrchWatchApp(store, interval=1000)
            async with app.run_test():
                app.selected_node_id = "a"
                copied: list[str] = []
                app.copy_to_clipboard = lambda text: copied.append(text)
                app.action_copy_line()
                assert copied and "a" in copied[0] and "dispatchable" in copied[0]

        asyncio.run(scenario())

    def test_highlight_sets_selected_node(self, store):
        dispatchable(store, "a")

        async def scenario():
            app = OrchWatchApp(store, interval=1000)
            async with app.run_test() as pilot:
                await pilot.pause()
                assert app.selected_node_id == "a"

        asyncio.run(scenario())


class TestDetail:
    def test_shows_adjacency_state_and_events(self, store):
        dispatchable(store, "a", "b")
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        view = node_view(build_snapshot(store), "b")
        text = render_detail(view)
        assert "state: dispatchable" in text
        assert "blocked by: a" in text  # a is unmerged, so a real open block
        assert "blocks: (none)" in text
        assert "spawned" in text  # recent events carry the spawn

    def test_solved_and_on_main_blocker_is_satisfied_not_blocking(self, store):
        # the u8/u9 case: u8 blocks u9; u8 solved AND on main -> u9 ready.
        from orch.integration import record_integration

        spawn(store, "u8", initial_state=NodeState.DISPATCHABLE)
        spawn(store, "u9", initial_state=NodeState.DISPATCHABLE)
        add_edge(store, kind="hard-blocker", src="u8", dst="u9")
        for to in (NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE, NodeState.SOLVED):
            record_transition(store, "u8", to=to, reason="done")
        record_integration(store, "u8", on_main=True)  # both parts of the gate
        text = render_detail(node_view(build_snapshot(store), "u9"))
        assert "blocked by: (none, ready)" in text  # u8 solved + on main
        assert "depends on: u8" in text  # still shown as satisfied upstream

    def test_detail_shows_on_main(self, store):
        from orch.integration import record_integration

        spawn(store, "n", initial_state=NodeState.DISPATCHABLE)
        for to in (NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE, NodeState.SOLVED):
            record_transition(store, "n", to=to, reason="x")
        record_integration(store, "n", on_main=True)
        text = render_detail(node_view(build_snapshot(store), "n"))
        assert "integration: on main" in text

    def test_detail_shows_solved_awaiting_merge(self, store):
        # solved but not observed on main (fresh solve, no integration).
        spawn(store, "n", initial_state=NodeState.DISPATCHABLE)
        for to in (NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE, NodeState.SOLVED):
            record_transition(store, "n", to=to, reason="x")
        text = render_detail(node_view(build_snapshot(store), "n"))
        assert "solved, awaiting merge" in text

    def test_detail_surfaces_dead_blocker(self, store):
        spawn(store, "a", initial_state=NodeState.DISPATCHABLE)
        spawn(store, "b", initial_state=NodeState.DISPATCHABLE)
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        record_transition(store, "a", to=NodeState.SUPERSEDED, reason="dropped")
        text = render_detail(node_view(build_snapshot(store), "b"))
        assert "DEAD" in text and "a" in text

    def test_absent_fields_render_unknown(self, store):
        dispatchable(store, "n")
        text = render_detail(node_view(build_snapshot(store), "n"))
        assert "template: unknown" in text
        assert "stage: unknown" in text
        assert "lane: unknown" in text

    def test_detail_follows_selection_in_app(self, store):
        dispatchable(store, "a")

        async def scenario():
            from textual.widgets import Static

            app = OrchWatchApp(store, interval=1000)
            async with app.run_test():
                rendered = str(app.query_one("#detail", Static).render())
                assert "state:" in rendered and "a" in rendered

        asyncio.run(scenario())

    def test_stale_selection_reports_absence(self, store):
        dispatchable(store, "a")

        async def scenario():
            from textual.widgets import Static

            app = OrchWatchApp(store, interval=1000)
            async with app.run_test():
                app.selected_node_id = "ghost"
                app._render_detail()
                rendered = str(app.query_one("#detail", Static).render())
                assert "no longer present" in rendered

        asyncio.run(scenario())


class TestHeader:
    def test_frontier_capacity_fields(self, store):
        dispatchable(store, "a")
        capture_dispatch_attempted(store, node="a", lane="cy", prompt="go")
        header = render_header(build_snapshot(store))
        assert "lanes 1/" in header  # one occupied lane
        assert "wip" in header and "free" in header

    def test_shadow_mode_shown(self, store):
        dispatchable(store, "a")
        assert "shadow" in render_header(build_snapshot(store))

    def test_pause_banner_with_reason(self, store):
        dispatchable(store, "a")
        pause(store, reason="operator halt")
        header = render_header(build_snapshot(store))
        assert "PAUSED" in header and "operator halt" in header

    def test_no_pause_no_banner(self, store):
        dispatchable(store, "a")
        assert "PAUSED" not in render_header(build_snapshot(store))

    def test_read_findings_warning(self, store):
        spawn(store, "x", initial_state=NodeState.DISPATCHABLE)
        with store.node_log_path("x").open("a", encoding="utf-8") as fh:
            fh.write("torn line not json\n")
        assert "store finding" in render_header(build_snapshot(store))

    def test_pause_banner_in_app(self, store):
        dispatchable(store, "a")
        pause(store, reason="halt")

        async def scenario():
            from textual.widgets import Static

            app = OrchWatchApp(store, interval=1000)
            async with app.run_test():
                rendered = str(app.query_one("#summary", Static).render())
                assert "PAUSED" in rendered

        asyncio.run(scenario())
