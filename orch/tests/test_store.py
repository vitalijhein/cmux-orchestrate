"""Store primitives: fail-closed init, validated append, projection integrity."""

import json
import subprocess
import sys
import zlib

import pytest

from orch import cli
from orch.producers import has_trusted_producer
from orch.schema import (
    SCHEMA_VERSION,
    Authority,
    Event,
    InvalidEventError,
    StoreIntegrityError,
    StoreNotInitializedError,
    SyncedFilesystemError,
    UnknownSchemaVersionError,
    UnregisteredNodeError,
    VerifiedEmissionError,
)
from orch.store import Store


@pytest.fixture
def store(tmp_path) -> Store:
    s = Store.init("proj", root_base=tmp_path / "orchestrate")
    s.register_node("n1")
    return s


def append_note(store: Store, i: int, node: str = "n1"):
    return store.append(
        node=node,
        event_type="note",
        author="orchestrator",
        authority=Authority.CLAIM,
        data={"i": i},
    )


class TestInit:
    def test_init_creates_layout(self, tmp_path):
        s = Store.init("proj", root_base=tmp_path / "orchestrate")
        assert (s.root / "meta.json").is_file()
        assert (s.root / "graph.json").is_file()
        assert (s.root / "nodes").is_dir()
        meta = json.loads((s.root / "meta.json").read_text())
        assert meta["schema_version"] == SCHEMA_VERSION
        assert meta["project"] == "proj"

    def test_reinit_is_idempotent(self, tmp_path):
        Store.init("proj", root_base=tmp_path / "orchestrate")
        s2 = Store.init("proj", root_base=tmp_path / "orchestrate")
        assert json.loads((s2.root / "meta.json").read_text())["project"] == "proj"

    def test_init_refuses_synced_filesystem_marker(self, tmp_path):
        with pytest.raises(SyncedFilesystemError, match="Dropbox"):
            Store.init("proj", root_base=tmp_path / "Dropbox" / "orchestrate")

    def test_open_refuses_missing_store(self, tmp_path):
        with pytest.raises(StoreNotInitializedError):
            Store.open(tmp_path / "nope")

    def test_open_refuses_unknown_schema_version(self, tmp_path):
        s = Store.init("proj", root_base=tmp_path / "orchestrate")
        meta = json.loads((s.root / "meta.json").read_text())
        meta["schema_version"] = 999
        (s.root / "meta.json").write_text(json.dumps(meta))
        with pytest.raises(UnknownSchemaVersionError):
            Store.open(s.root)


class TestAppend:
    def test_append_then_project_round_trips_all_fields(self, store):
        written = store.append(
            node="n1",
            event_type="finding_note",
            author="orchestrator",
            authority=Authority.CLAIM,
            data={"verdict": "dead-zone", "detail": {"r": 1.5}},
            source_refs=("docs/agent-runs/x.md#L10",),
        )
        proj = store.project_node("n1")
        assert proj.findings == ()
        assert proj.events == (written,)
        event = proj.events[0]
        assert event.data == {"verdict": "dead-zone", "detail": {"r": 1.5}}
        assert event.source_refs == ("docs/agent-runs/x.md#L10",)
        assert event.provenance is None

    def test_append_to_unregistered_node_fails_closed(self, store):
        with pytest.raises(UnregisteredNodeError, match="ghost"):
            append_note(store, 0, node="ghost")
        assert not (store.root / "nodes" / "ghost.jsonl").exists()

    def test_reserved_verified_requires_internal_producer_boundary(self, store):
        with pytest.raises(VerifiedEmissionError):
            store.append(
                node="n1",
                event_type="gate_result",
                author="orchestrator",
                authority=Authority.VERIFIED,
            )
        with pytest.raises(VerifiedEmissionError, match="producer_module"):
            store.append(
                node="n1",
                event_type="gate_result",
                author="orchestrator",
                authority=Authority.VERIFIED,
                emitter_verb="orch gate",
            )

    @pytest.mark.parametrize(
        "event_type",
        [
            "dispatch_attempted",
            "dispatch_result",
            "state",
            "work_done",
            "stage_completed",
            "gate_result",
            "integration",
            "operator_request",
        ],
    )
    def test_reserved_event_type_refuses_generic_claim(self, store, event_type):
        with pytest.raises(VerifiedEmissionError, match="reserved event type"):
            store.append(
                node="n1",
                event_type=event_type,
                author="worker",
                authority=Authority.CLAIM,
                data={"outcome": "satisfied", "on_main": True, "to": "solved"},
            )

    def test_reserved_event_type_refuses_wrong_verifying_verb(self, store):
        with pytest.raises(VerifiedEmissionError, match="orch gate"):
            store.append(
                node="n1",
                event_type="gate_result",
                author="worker",
                authority=Authority.VERIFIED,
                emitter_verb="orch claim",
                data={"stage": "gate", "outcome": "satisfied"},
            )

    @pytest.mark.parametrize(
        ("event_type", "authority", "emitter_verb"),
        [
            ("work_done", Authority.CLAIM, "orch claim worker"),
            ("stage_completed", Authority.VERIFIED, "orch stage complete"),
            ("override", Authority.VERIFIED, "orch operator approve"),
        ],
    )
    def test_direct_append_cannot_copy_exact_reserved_producer_identity(
        self, store, event_type, authority, emitter_verb
    ):
        with pytest.raises(VerifiedEmissionError, match="producer_module"):
            store.append(
                node="n1",
                event_type=event_type,
                author="worker",
                authority=authority,
                emitter_verb=emitter_verb,
                data={"stage": "impl"},
            )

    def test_historical_completion_claim_is_readable_but_never_trusted(self):
        historical = Event(
            v=SCHEMA_VERSION,
            ts="2026-07-19T00:00:00.000000Z",
            ordinal=1,
            node="n1",
            type="work_done",
            author="legacy-worker",
            authority=Authority.CLAIM,
            data={"stage": "impl"},
        )

        assert historical.type == "work_done"
        assert has_trusted_producer(historical) is False

    def test_claim_cli_cannot_forge_reserved_event(self, store, capsys):
        rc = cli.main(
            [
                "claim",
                "n1",
                "--type",
                "integration",
                "--author",
                "worker",
                "--data",
                '{"on_main": true}',
                "--store",
                str(store.root),
            ]
        )
        captured = capsys.readouterr()
        assert rc == 2
        assert "reserved event type" in captured.err
        assert store.project_node("n1").events == ()

    def test_ordinals_are_monotonic_within_process(self, store):
        events = [append_note(store, i) for i in range(5)]
        ordinals = [e.ordinal for e in events]
        assert ordinals == sorted(ordinals)
        assert len(set(ordinals)) == 5

    def test_ordinals_are_unique_across_processes(self, store):
        worker = (
            "import sys\n"
            "from pathlib import Path\n"
            "from orch.store import Store\n"
            "from orch.schema import Authority\n"
            "store = Store.open(Path(sys.argv[1]))\n"
            "for i in range(40):\n"
            "    store.append(node='n1', event_type='note', author=sys.argv[2],\n"
            "                 authority=Authority.CLAIM, data={'i': i})\n"
        )
        procs = [
            subprocess.Popen(
                [sys.executable, "-c", worker, str(store.root), f"w{k}"],
                stderr=subprocess.PIPE,
            )
            for k in (1, 2)
        ]
        for p in procs:
            _, err = p.communicate(timeout=60)
            assert p.returncode == 0, err.decode()
        proj = store.project_node("n1")
        assert proj.findings == ()
        assert len(proj.events) == 80
        ordinals = [e.ordinal for e in proj.events]
        assert len(set(ordinals)) == 80


class TestProjectionIntegrity:
    def test_torn_write_surfaces_as_finding_and_later_lines_survive(self, store):
        for i in range(3):
            append_note(store, i)
        path = store.node_log_path("n1")
        lines = path.read_text().splitlines()
        lines[1] = lines[1][: len(lines[1]) // 2]
        path.write_text("\n".join(lines) + "\n")

        proj = store.project_node("n1")
        assert [e.data["i"] for e in proj.events] == [0, 2]
        assert len(proj.findings) == 1
        finding = proj.findings[0]
        assert finding.kind == "torn-write"
        assert finding.line_no == 2

    def test_crc_mismatch_surfaces_as_finding(self, store):
        append_note(store, 0)
        path = store.node_log_path("n1")
        envelope = json.loads(path.read_text())
        envelope["event"]["author"] = "tampered"
        path.write_text(
            json.dumps(envelope, sort_keys=True, separators=(",", ":")) + "\n"
        )
        proj = store.project_node("n1")
        assert proj.events == ()
        assert proj.findings[0].kind == "torn-write"
        assert "crc32" in proj.findings[0].detail

    def test_unknown_line_schema_version_hard_refuses(self, store):
        append_note(store, 0)
        path = store.node_log_path("n1")
        envelope = json.loads(path.read_text())
        envelope["event"]["v"] = 999
        body = json.dumps(envelope["event"], sort_keys=True, separators=(",", ":"))
        envelope["crc32"] = zlib.crc32(body.encode()) & 0xFFFFFFFF
        path.write_text(
            json.dumps(envelope, sort_keys=True, separators=(",", ":")) + "\n"
        )
        with pytest.raises(UnknownSchemaVersionError):
            store.project_node("n1")

    def test_crc_valid_but_invalid_event_hard_refuses(self, store):
        append_note(store, 0)
        path = store.node_log_path("n1")
        envelope = json.loads(path.read_text())
        del envelope["event"]["author"]
        body = json.dumps(envelope["event"], sort_keys=True, separators=(",", ":"))
        envelope["crc32"] = zlib.crc32(body.encode()) & 0xFFFFFFFF
        path.write_text(
            json.dumps(envelope, sort_keys=True, separators=(",", ":")) + "\n"
        )
        with pytest.raises(InvalidEventError):
            store.project_node("n1")

    def test_missing_ordinal_counter_is_integrity_error_not_default(self, store):
        (store.root / "ordinal").unlink()
        with pytest.raises(StoreIntegrityError):
            append_note(store, 0)

    def test_project_all_orders_by_ts_then_ordinal(self, store):
        store.register_node("n2")
        e1 = store.append(
            node="n1", event_type="note", author="a", authority=Authority.CLAIM,
            ts="2026-07-16T12:00:00.000000Z",
        )
        e2 = store.append(
            node="n2", event_type="note", author="a", authority=Authority.CLAIM,
            ts="2026-07-16T11:00:00.000000Z",
        )
        e3 = store.append(
            node="n2", event_type="note", author="a", authority=Authority.CLAIM,
            ts="2026-07-16T12:00:00.000000Z",
        )
        proj = store.project_all()
        assert proj.events == (e2, e1, e3)


class TestCli:
    def test_full_round_trip_from_other_cwd(self, tmp_path, capsys, monkeypatch):
        root_base = tmp_path / "orchestrate"
        assert cli.main(["init", "proj", "--root-base", str(root_base)]) == 0
        store_dir = str(root_base / "proj")
        assert cli.main(["node", "register", "n1", "--store", store_dir]) == 0
        assert (
            cli.main(
                [
                    "event", "append", "--store", store_dir,
                    "--node", "n1", "--type", "note", "--author", "orchestrator",
                    "--data", '{"msg": "hi"}',
                ]
            )
            == 0
        )
        monkeypatch.chdir(tmp_path)
        capsys.readouterr()
        assert cli.main(["show", "n1", "--store", store_dir, "--json"]) == 0
        out = json.loads(capsys.readouterr().out)
        assert out["findings"] == []
        assert len(out["events"]) == 1
        assert out["events"][0]["data"] == {"msg": "hi"}

    def test_cli_append_refuses_verified_authority(self, tmp_path, capsys):
        root_base = tmp_path / "orchestrate"
        cli.main(["init", "proj", "--root-base", str(root_base)])
        store_dir = str(root_base / "proj")
        cli.main(["node", "register", "n1", "--store", store_dir])
        rc = cli.main(
            [
                "event", "append", "--store", store_dir,
                "--node", "n1", "--type", "gate_result", "--author", "x",
                "--authority", "verified",
            ]
        )
        assert rc == 2
        assert "verifying verb" in capsys.readouterr().err

    def test_cli_init_refuses_synced_path(self, tmp_path, capsys):
        rc = cli.main(
            ["init", "proj", "--root-base", str(tmp_path / "Dropbox" / "o")]
        )
        assert rc == 2
        assert "Dropbox" in capsys.readouterr().err

    def test_cli_append_to_unregistered_node_fails(self, tmp_path, capsys):
        root_base = tmp_path / "orchestrate"
        cli.main(["init", "proj", "--root-base", str(root_base)])
        rc = cli.main(
            [
                "event", "append", "--store", str(root_base / "proj"),
                "--node", "ghost", "--type", "note", "--author", "x",
            ]
        )
        assert rc == 2
