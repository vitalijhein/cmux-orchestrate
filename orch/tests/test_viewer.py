"""orch watch viewer: mount, live refresh, mtime short-circuit, --once, errors."""

import asyncio

import pytest

from orch import cli
from orch.capture import capture_dispatch_attempted
from orch.graph import add_edge, pause, spawn
from orch.lifecycle import NodeState
from orch.snapshot import build_snapshot, node_view
from orch.store import Store
from orch.viewer.app import OrchWatchApp
from orch.viewer.detail import render_detail
from orch.viewer.header import render_header
from orch.viewer.plain import render_plain
from orch.viewer.tree import dependency_forest, render_label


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


class TestForest:
    def test_structure_roots_and_children(self, store):
        dispatchable(store, "a", "b", "c", "d", "e")
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        add_edge(store, kind="hard-blocker", src="a", dst="c")
        add_edge(store, kind="hard-blocker", src="d", dst="e")
        forest = dependency_forest(build_snapshot(store))
        roots = {f.id: f for f in forest}
        assert set(roots) == {"a", "d"}
        assert {c.id for c in roots["a"].children} == {"b", "c"}
        assert {c.id for c in roots["d"].children} == {"e"}

    def test_multi_parent_edge_is_ref_not_hidden(self, store):
        dispatchable(store, "a", "b", "c")
        add_edge(store, kind="hard-blocker", src="a", dst="c")
        add_edge(store, kind="hard-blocker", src="b", dst="c")
        forest = dependency_forest(build_snapshot(store))
        # c appears under both a and b: once full, once as a ref stub.
        occurrences = []
        for root in forest:
            for child in root.children:
                if child.id == "c":
                    occurrences.append(child)
        assert len(occurrences) == 2
        assert sorted(o.is_ref for o in occurrences) == [False, True]

    def test_isolated_node_is_a_root(self, store):
        dispatchable(store, "solo")
        forest = dependency_forest(build_snapshot(store))
        assert [f.id for f in forest] == ["solo"]
        assert forest[0].children == ()

    def test_empty_graph_is_empty_forest(self, store):
        assert dependency_forest(build_snapshot(store)) == ()

    def test_label_carries_state_and_id(self, store):
        dispatchable(store, "n")
        forest = dependency_forest(build_snapshot(store))
        label = render_label(forest[0])
        assert "n" in label and "dispatchable" in label


class TestTreeWidget:
    def test_tree_mounts_with_expected_roots(self, store):
        dispatchable(store, "a", "b", "d", "e")
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        add_edge(store, kind="hard-blocker", src="d", dst="e")

        async def scenario():
            from textual.widgets import Tree

            app = OrchWatchApp(store, interval=1000)
            async with app.run_test():
                tree = app.query_one("#graph", Tree)
                assert {c.data for c in tree.root.children} == {"a", "d"}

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
        assert "blocked-by: a" in text
        assert "blocks: (none)" in text
        assert "spawned" in text  # recent events carry the spawn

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
