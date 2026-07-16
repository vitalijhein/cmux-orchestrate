"""Graph mutations: crash-safe spawn, typed edges, ingestion, findings."""

import json
import subprocess
import sys
import time

import pytest

from orch import cli
from orch.graph import (
    EdgeValidationError,
    PauseError,
    GraphCycleError,
    add_edge,
    apply_ingest,
    diff_ingest,
    graph_findings,
    is_paused,
    pause,
    record_transition,
    resume,
    spawn,
)
from orch.lifecycle import IllegalTransitionError, NodeState
from orch.schema import UnregisteredNodeError
from orch.store import Store


@pytest.fixture
def store(tmp_path) -> Store:
    return Store.init("proj", root_base=tmp_path / "orchestrate")


class TestSpawn:
    def test_spawn_registers_node_and_parent_edge(self, store):
        spawn(store, "parent", title="Parent")
        spawn(store, "child", parent="parent", title="Child")
        graph = json.loads(store.graph_path.read_text())
        assert {"parent", "child"} <= set(graph["nodes"])
        assert {"kind": "spawned-from", "src": "child", "dst": "parent"} in graph["edges"]
        proj = store.project_node("child")
        assert [e.type for e in proj.events] == ["spawned"]
        assert proj.events[0].data["initial_state"] == "draft"

    def test_spawn_is_idempotent(self, store):
        spawn(store, "n1")
        spawn(store, "n1")
        assert [e.type for e in store.project_node("n1").events] == ["spawned"]

    def test_spawn_with_unregistered_parent_fails_closed(self, store):
        with pytest.raises(UnregisteredNodeError):
            spawn(store, "child", parent="ghost")
        assert not (store.nodes_dir / "child.jsonl").exists()

    def test_crash_between_node_file_and_graph_commit_leaves_detectable_orphan(
        self, store, monkeypatch
    ):
        def boom(_graph):
            raise RuntimeError("simulated crash before graph commit")

        monkeypatch.setattr(store, "_write_graph", boom)
        with pytest.raises(RuntimeError):
            spawn(store, "orphaned")
        monkeypatch.undo()

        assert (store.nodes_dir / "orphaned.jsonl").exists()
        assert "orphaned" not in store.registered_nodes()
        findings = graph_findings(store)
        assert any(
            f.kind == "orphan-node-file" and "orphaned" in f.file for f in findings
        )

        spawn(store, "orphaned")  # retry heals
        assert "orphaned" in store.registered_nodes()
        assert [e.type for e in store.project_node("orphaned").events] == ["spawned"]
        assert not any(f.kind == "orphan-node-file" for f in graph_findings(store))


class TestLockRobustness:
    def test_lock_auto_releases_when_holder_dies(self, store):
        holder_src = (
            "import fcntl, sys, time\n"
            "fd = open(sys.argv[1], 'a+')\n"
            "fcntl.flock(fd.fileno(), fcntl.LOCK_EX)\n"
            "print('locked', flush=True)\n"
            "time.sleep(30)\n"
        )
        holder = subprocess.Popen(
            [sys.executable, "-c", holder_src, str(store.root / ".orch.lock")],
            stdout=subprocess.PIPE,
        )
        try:
            assert holder.stdout.readline().strip() == b"locked"
            holder.kill()
            holder.wait(timeout=10)
            start = time.monotonic()
            store.register_node("after-crash")
            assert time.monotonic() - start < 5
            assert "after-crash" in store.registered_nodes()
        finally:
            if holder.poll() is None:
                holder.kill()


class TestEdges:
    def test_block_edge_and_duplicate_noop(self, store):
        spawn(store, "a")
        spawn(store, "b")
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        edges = json.loads(store.graph_path.read_text())["edges"]
        assert edges.count({"kind": "hard-blocker", "src": "a", "dst": "b"}) == 1

    def test_unknown_kind_refused(self, store):
        spawn(store, "a")
        spawn(store, "b")
        with pytest.raises(EdgeValidationError):
            add_edge(store, kind="vibes", src="a", dst="b")

    def test_unregistered_endpoint_refused(self, store):
        spawn(store, "a")
        with pytest.raises(UnregisteredNodeError):
            add_edge(store, kind="hard-blocker", src="a", dst="ghost")

    def test_self_edge_refused(self, store):
        spawn(store, "a")
        with pytest.raises(EdgeValidationError):
            add_edge(store, kind="hard-blocker", src="a", dst="a")

    def test_blocking_cycle_refused_with_path_and_no_partial_mutation(self, store):
        for n in ("a", "b", "c"):
            spawn(store, n)
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        add_edge(store, kind="soft-ordering", src="b", dst="c")
        before = store.graph_path.read_text()
        with pytest.raises(GraphCycleError) as exc:
            add_edge(store, kind="hard-blocker", src="c", dst="a")
        assert "a" in str(exc.value) and "c" in str(exc.value)
        assert store.graph_path.read_text() == before


class TestTransitions:
    def test_record_transition_walks_the_state_machine(self, store):
        spawn(store, "n1", initial_state=NodeState.DISPATCHABLE)
        record_transition(store, "n1", to=NodeState.IN_STAGE, reason="dispatched")
        with pytest.raises(IllegalTransitionError):
            record_transition(store, "n1", to=NodeState.SOLVED, reason="skip stages")
        events = store.project_node("n1").events
        assert [e.type for e in events] == ["spawned", "state"]
        assert events[1].data["reason"] == "dispatched"


class TestIngest:
    DOC = {
        "nodes": [
            {"id": "u1", "title": "U1"},
            {"id": "u2", "title": "U2", "state": "backlog"},
        ],
        "edges": [{"kind": "hard-blocker", "src": "u1", "dst": "u2"}],
    }

    def test_apply_then_diff_is_empty(self, store):
        apply_ingest(store, self.DOC)
        diff = diff_ingest(store, self.DOC)
        assert diff.is_empty
        assert "u1" in store.registered_nodes()

    def test_cycle_in_doc_refused_without_partial_mutation(self, store):
        doc = {
            "nodes": [{"id": "x"}, {"id": "y"}],
            "edges": [
                {"kind": "hard-blocker", "src": "x", "dst": "y"},
                {"kind": "hard-blocker", "src": "y", "dst": "x"},
            ],
        }
        with pytest.raises(GraphCycleError):
            apply_ingest(store, doc)
        assert store.registered_nodes() == frozenset()

    def test_dangling_edge_ref_refused(self, store):
        doc = {
            "nodes": [{"id": "x"}],
            "edges": [{"kind": "hard-blocker", "src": "x", "dst": "ghost"}],
        }
        with pytest.raises(EdgeValidationError):
            apply_ingest(store, doc)

    def test_reingest_diff_reports_added_and_removed_exactly(self, store):
        apply_ingest(store, self.DOC)
        doc2 = {
            "nodes": [{"id": "u1", "title": "U1"}, {"id": "u3", "title": "U3"}],
            "edges": [{"kind": "soft-ordering", "src": "u1", "dst": "u3"}],
        }
        diff = diff_ingest(store, doc2)
        assert diff.added_nodes == ("u3",)
        assert diff.removed_nodes == ("u2",)
        assert diff.added_edges == (
            {"kind": "soft-ordering", "src": "u1", "dst": "u3"},
        )
        assert diff.removed_edges == (
            {"kind": "hard-blocker", "src": "u1", "dst": "u2"},
        )

    def test_apply_is_grow_only(self, store):
        apply_ingest(store, self.DOC)
        doc2 = {"nodes": [{"id": "u3"}], "edges": []}
        apply_ingest(store, doc2)
        assert {"u1", "u2", "u3"} <= store.registered_nodes()


class TestFindings:
    def test_dangling_edge_surfaces_as_finding(self, store):
        spawn(store, "a")
        graph = json.loads(store.graph_path.read_text())
        graph["edges"].append({"kind": "hard-blocker", "src": "a", "dst": "ghost"})
        store.graph_path.write_text(json.dumps(graph, sort_keys=True))
        assert any(f.kind == "dangling-edge" for f in graph_findings(store))

    def test_reopen_reactivates_blockers_as_finding(self, store):
        spawn(store, "a", initial_state=NodeState.DISPATCHABLE)
        spawn(store, "b", initial_state=NodeState.DISPATCHABLE)
        add_edge(store, kind="hard-blocker", src="a", dst="b")
        for to in (NodeState.IN_STAGE, NodeState.IN_ACCEPTANCE, NodeState.SOLVED):
            record_transition(store, "a", to=to, reason="progress")
        assert not any(f.kind == "reactivated-blocker" for f in graph_findings(store))

        record_transition(store, "a", to=NodeState.IN_STAGE, reason="regression")
        findings = [f for f in graph_findings(store) if f.kind == "reactivated-blocker"]
        assert len(findings) == 1
        assert "b" in findings[0].detail

        for to in (NodeState.IN_ACCEPTANCE, NodeState.SOLVED):
            record_transition(store, "a", to=to, reason="re-fixed")
        assert not any(f.kind == "reactivated-blocker" for f in graph_findings(store))


class TestCliVerbs:
    def test_spawn_block_state_findings_round_trip(self, tmp_path, capsys):
        root_base = tmp_path / "orchestrate"
        cli.main(["init", "proj", "--root-base", str(root_base)])
        s = ["--store", str(root_base / "proj")]
        assert cli.main(["spawn", "a", "--state", "dispatchable", *s]) == 0
        assert cli.main(["spawn", "b", "--state", "dispatchable", *s]) == 0
        assert cli.main(["block", "b", "--on", "a", *s]) == 0
        assert cli.main(["state", "a", "--to", "in-stage", "--reason", "go", *s]) == 0
        rc = cli.main(["state", "a", "--to", "solved", "--reason", "cheat", *s])
        assert rc == 2
        capsys.readouterr()
        assert cli.main(["findings", *s]) == 0
        assert "none" in capsys.readouterr().out

    def test_ingest_cycle_refused_via_cli(self, tmp_path, capsys):
        root_base = tmp_path / "orchestrate"
        cli.main(["init", "proj", "--root-base", str(root_base)])
        doc = {
            "nodes": [{"id": "x"}, {"id": "y"}],
            "edges": [
                {"kind": "hard-blocker", "src": "x", "dst": "y"},
                {"kind": "hard-blocker", "src": "y", "dst": "x"},
            ],
        }
        doc_path = tmp_path / "doc.json"
        doc_path.write_text(json.dumps(doc))
        rc = cli.main(
            ["ingest", str(doc_path), "--apply", "--store", str(root_base / "proj")]
        )
        assert rc == 2
        assert "cycle" in capsys.readouterr().err.lower()


class TestPause:
    """Store-scoped enforcement suspension (self-steering U2)."""

    def test_absent_pause_section_is_not_paused(self, store):
        # fail-closed toward enforcement: no pause fact means enforcement is ON
        assert is_paused(store) is False

    def test_pause_requires_reason(self, store):
        with pytest.raises(PauseError):
            pause(store, reason="   ")
        assert is_paused(store) is False

    def test_pause_then_resume_round_trip_with_event_trail(self, store):
        pause(store, reason="U10 proof in progress")
        assert is_paused(store) is True
        resume(store)
        assert is_paused(store) is False
        events = store.project_node("orch-pause").events
        assert [e.type for e in events] == ["pause", "pause"]
        assert events[0].data["action"] == "pause"
        assert events[0].data["reason"] == "U10 proof in progress"
        assert events[0].emitter_verb == "orch pause"
        assert events[1].data["action"] == "resume"
        assert events[1].emitter_verb == "orch resume"

    def test_cli_pause_and_resume_verbs(self, store):
        rc = cli.main(["pause", "--reason", "manual gate", "--store", str(store.root)])
        assert rc == 0
        assert is_paused(store) is True
        rc = cli.main(["resume", "--store", str(store.root)])
        assert rc == 0
        assert is_paused(store) is False

    def test_cli_pause_without_reason_refuses(self, store):
        rc = cli.main(["pause", "--reason", "", "--store", str(store.root)])
        assert rc != 0
        assert is_paused(store) is False
