"""orch watch viewer: mount, live refresh, mtime short-circuit, --once, errors."""

import asyncio

import pytest

from orch import cli
from orch.graph import add_edge, spawn
from orch.lifecycle import NodeState
from orch.snapshot import build_snapshot
from orch.store import Store
from orch.viewer.app import OrchWatchApp
from orch.viewer.plain import render_plain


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
