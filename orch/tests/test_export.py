"""Export: deterministic per-program markdown from projections."""

import pytest

from orch import cli
from orch.export import render_export
from orch.graph import add_edge, record_transition, spawn
from orch.lifecycle import NodeState
from orch.store import Store
from orch.tests.reserved_producer_helpers import WorkerHarness


@pytest.fixture
def store(tmp_path) -> Store:
    s = Store.init("proj", root_base=tmp_path / "orchestrate")
    spawn(s, "u1", initial_state=NodeState.DISPATCHABLE, title="First unit")
    spawn(s, "u2", initial_state=NodeState.BACKLOG, title="Second unit")
    add_edge(s, kind="hard-blocker", src="u1", dst="u2")
    record_transition(s, "u1", to=NodeState.IN_STAGE, reason="dispatched")
    workers = WorkerHarness.create(s, tmp_path)
    lease = workers.dispatch(node="u1", lane="lane-241", prompt="implement")
    workers.claim_work_done(node="u1", lease=lease)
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
        # u1 carries the graph events plus a leased dispatch and worker claim.
        assert "events: 6" in text

    def test_findings_section_present(self, store):
        text = render_export(store)
        assert "## findings" in text


class TestAutoExport:
    """Mutating verbs regenerate the store-side ledger; hot-path capture
    verbs and read-only verbs never do (self-steering U6)."""

    def _ledger(self, store: Store):
        return store.root / "ledger.md"

    def test_mutating_verb_regenerates_store_ledger(self, tmp_path):
        root_base = tmp_path / "orchestrate"
        assert cli.main(["init", "proj2", "--root-base", str(root_base)]) == 0
        store_root = root_base / "proj2"
        rc = cli.main(
            ["spawn", "auto1", "--state", "dispatchable",
             "--store", str(store_root)]
        )
        assert rc == 0
        ledger = store_root / "ledger.md"
        assert ledger.is_file()
        assert "auto1" in ledger.read_text()

    def test_claim_verb_regenerates(self, store):
        rc = cli.main(
            ["claim", "u1", "--type", "warm_up", "--author", "lane-x",
             "--store", str(store.root)]
        )
        assert rc == 0
        assert self._ledger(store).is_file()

    def test_capture_verbs_do_not_regenerate(self, store, monkeypatch):
        import io

        cli.main(
            ["claim", "u1", "--type", "warm_up", "--author", "lane-x",
             "--store", str(store.root)]
        )
        before = self._ledger(store).read_text()
        monkeypatch.setattr("sys.stdin", io.StringIO("prompt text"))
        rc = cli.main(
            ["capture", "dispatch", "--node", "u1", "--lane", "cm",
             "--store", str(store.root)]
        )
        assert rc == 0
        assert self._ledger(store).read_text() == before

    def test_read_only_verb_does_not_create_ledger(self, store):
        assert not self._ledger(store).exists()
        assert cli.main(["frontier", "--store", str(store.root)]) == 0
        assert not self._ledger(store).exists()

    def test_export_failure_warns_but_verb_succeeds(self, store, capsys):
        # a directory squatting on ledger.md makes the atomic replace fail
        self._ledger(store).mkdir()
        rc = cli.main(
            ["claim", "u1", "--type", "warm_up", "--author", "lane-x",
             "--store", str(store.root)]
        )
        assert rc == 0
        assert "auto-export" in capsys.readouterr().err
