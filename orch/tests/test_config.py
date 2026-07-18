"""Per-program operator config in <store>/.orchestration/ (self-steering).

Config is operator tuning, not event-sourced state: absent config uses
safe defaults that keep enforcement active; a present-but-malformed
config refuses (fail-closed on corruption, default on absence).
"""

import fcntl
import json
from pathlib import Path
import subprocess
import sys
import time

import pytest

from orch import cli
from orch.config import (
    DEFAULT_MAX_LANES,
    ConfigError,
    OrchConfig,
    config_path,
    load_config,
    set_config_value,
)
from orch.store import Store


ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def store(tmp_path) -> Store:
    return Store.init("proj", root_base=tmp_path / "orchestrate")


class TestLoad:
    def test_absent_config_uses_safe_defaults(self, store):
        # absent routes to the enforcement-active side: a real cap, not 0
        assert not config_path(store).exists()
        cfg = load_config(store)
        assert cfg == OrchConfig(max_lanes=DEFAULT_MAX_LANES)
        assert cfg.max_lanes >= 1

    def test_present_config_is_parsed(self, store):
        set_config_value(store, "max_lanes", "3")
        assert load_config(store).max_lanes == 3

    def test_malformed_json_refuses(self, store):
        path = config_path(store)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{not json")
        with pytest.raises(ConfigError, match="unreadable"):
            load_config(store)

    @pytest.mark.parametrize("kind", ["directory", "dangling-symlink"])
    def test_wrong_kind_config_refuses_instead_of_defaulting(self, store, kind):
        path = config_path(store)
        path.parent.mkdir(parents=True, exist_ok=True)
        if kind == "directory":
            path.mkdir()
        else:
            path.symlink_to(path.with_name("missing-target"))

        with pytest.raises(ConfigError, match="regular, non-symlink"):
            load_config(store)

    def test_non_positive_max_lanes_refuses(self, store):
        path = config_path(store)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"max_lanes": 0}))
        with pytest.raises(ConfigError, match="positive integer"):
            load_config(store)

    def test_bool_max_lanes_refuses(self, store):
        # bool is an int subclass; True must not slip through as max_lanes=1
        path = config_path(store)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"max_lanes": True}))
        with pytest.raises(ConfigError, match="positive integer"):
            load_config(store)

    def test_absent_key_falls_back_to_default(self, store):
        path = config_path(store)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"job_api": "http://jobs:9100"}))
        assert load_config(store).max_lanes == DEFAULT_MAX_LANES

    def test_unknown_key_refuses_with_artifact_path(self, store):
        path = config_path(store)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"mystery": 1}))
        with pytest.raises(ConfigError, match=str(path)):
            load_config(store)

    def test_combined_binding_job_and_tuning_document_is_valid(self, store):
        path = config_path(store)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "store": str(store.root),
                    "job_api": "http://jobs:9100",
                    "max_lanes": 7,
                    "lane_stale_seconds": 90,
                }
            )
        )
        assert load_config(store) == OrchConfig(
            max_lanes=7, lane_stale_seconds=90
        )


class TestSet:
    def test_set_persists_and_validates(self, store):
        cfg = set_config_value(store, "max_lanes", "8")
        assert cfg.max_lanes == 8
        on_disk = json.loads(config_path(store).read_text())
        assert on_disk["max_lanes"] == 8

    def test_set_preserves_other_keys(self, store):
        path = config_path(store)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "store": str(store.root),
                    "job_api": "http://jobs:9100",
                    "lane_stale_seconds": 99,
                }
            )
        )
        set_config_value(store, "max_lanes", "4")
        on_disk = json.loads(path.read_text())
        assert on_disk["schema_version"] == 1
        assert on_disk["store"] == str(store.root)
        assert on_disk["job_api"] == "http://jobs:9100"
        assert on_disk["lane_stale_seconds"] == 99
        assert on_disk["max_lanes"] == 4

    @pytest.mark.parametrize(
        "existing",
        [
            b"{torn json",
            b'{"unknown": "must not be erased"}',
            b'{"max_lanes": "\xff"}',
        ],
    )
    def test_set_rejects_invalid_existing_bytes_without_repair(self, store, existing):
        path = config_path(store)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(existing)
        with pytest.raises(ConfigError):
            set_config_value(store, "max_lanes", "4")
        assert path.read_bytes() == existing

    @pytest.mark.parametrize("kind", ["directory", "dangling-symlink"])
    def test_set_preserves_wrong_kind_config_artifact(self, store, kind):
        path = config_path(store)
        path.parent.mkdir(parents=True, exist_ok=True)
        if kind == "directory":
            path.mkdir()
        else:
            target = path.with_name("missing-target")
            path.symlink_to(target)

        with pytest.raises(ConfigError, match="regular, non-symlink"):
            set_config_value(store, "max_lanes", "4")

        if kind == "directory":
            assert path.is_dir()
        else:
            assert path.is_symlink()
            assert path.readlink() == target

    def test_binding_and_tuning_writers_preserve_concurrent_peer_updates(
        self, store
    ):
        path = config_path(store)
        path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = path.with_name(f".{path.name}.lock")
        with lock_path.open("a+b") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            tuning = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    (
                        "import sys; from pathlib import Path; "
                        "from orch.config import set_config_value; "
                        "from orch.store import Store; "
                        "set_config_value(Store(Path(sys.argv[1])), "
                        "'max_lanes', '8')"
                    ),
                    str(store.root),
                ],
                cwd=ROOT,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            binding = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    (
                        "import sys; from pathlib import Path; "
                        "from orch.store_resolve import write_store_binding; "
                        "write_store_binding(Path(sys.argv[1]), '/stores/project')"
                    ),
                    str(path),
                ],
                cwd=ROOT,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            time.sleep(0.2)
            assert tuning.poll() is None
            assert binding.poll() is None
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

        for process in (tuning, binding):
            stdout, stderr = process.communicate(timeout=10)
            assert process.returncode == 0, (stdout, stderr)
        assert json.loads(path.read_text(encoding="utf-8")) == {
            "schema_version": 1,
            "store": "/stores/project",
            "max_lanes": 8,
        }

    def test_unknown_key_refused(self, store):
        with pytest.raises(ConfigError, match="unknown config key"):
            set_config_value(store, "bogus", "1")

    def test_non_integer_value_refused(self, store):
        with pytest.raises(ConfigError, match="integer"):
            set_config_value(store, "max_lanes", "lots")


class TestCli:
    def test_config_set_then_show(self, store, capsys):
        rc = cli.main(["config", "set", "max_lanes", "6", "--store", str(store.root)])
        assert rc == 0
        capsys.readouterr()
        rc = cli.main(["config", "show", "--json", "--store", str(store.root)])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["max_lanes"] == 6

    def test_config_set_does_not_regenerate_ledger(self, store):
        # config is operator tuning, not store state: no auto-export
        cli.main(["config", "set", "max_lanes", "2", "--store", str(store.root)])
        assert not (store.root / "ledger.md").exists()

    def test_config_check_reports_every_invalid_field_without_writing(
        self, tmp_path, monkeypatch, capsys
    ):
        project = tmp_path / "project"
        path = project / ".orchestration" / "config.json"
        path.parent.mkdir(parents=True)
        path.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "max_lanes": True,
                    "lane_stale_seconds": 0,
                    "mystery": 1,
                }
            ),
            encoding="utf-8",
        )
        before = path.read_bytes()
        monkeypatch.chdir(project)
        monkeypatch.setenv("HOME", str(tmp_path / "home"))

        rc = cli.main(["config", "check", "--json"])

        assert rc == 2
        payload = json.loads(capsys.readouterr().out)
        assert payload["ok"] is False
        fields = {issue["field"] for issue in payload["errors"]}
        assert {"max_lanes", "lane_stale_seconds", "mystery"} <= fields
        assert all(issue["path"] == str(path) for issue in payload["errors"])
        assert all(issue["repair_hint"] for issue in payload["errors"])
        assert path.read_bytes() == before

    def test_config_check_deduplicates_combined_project_and_store_artifact(
        self, store, tmp_path, monkeypatch, capsys
    ):
        path = config_path(store)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "store": str(store.root),
                    "job_api": "http://jobs:9100",
                    "max_lanes": 3,
                    "lane_stale_seconds": 60,
                }
            ),
            encoding="utf-8",
        )
        before = path.read_bytes()
        monkeypatch.chdir(store.root)
        monkeypatch.setenv("HOME", str(tmp_path / "home"))

        rc = cli.main(["config", "check", "--json"])

        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        combined = [
            item
            for item in payload["artifacts"]
            if item["path"] == str(path)
        ]
        assert len(combined) == 1
        assert set(combined[0]["roles"]) == {"project", "store"}
        assert combined[0]["status"] == "valid"
        assert path.read_bytes() == before

    def test_config_check_reports_project_and_machine_artifacts_together(
        self, tmp_path, monkeypatch, capsys
    ):
        project = tmp_path / "project"
        project_path = project / ".orchestration" / "config.json"
        project_path.parent.mkdir(parents=True)
        project_path.write_text(json.dumps({"max_lanes": False}))
        home = tmp_path / "home"
        machine_path = home / ".claude" / "orchestrate" / "config.json"
        machine_path.parent.mkdir(parents=True)
        machine_path.write_text(json.dumps({"job_api": 42, "extra": 1}))
        before = {
            str(project_path): project_path.read_bytes(),
            str(machine_path): machine_path.read_bytes(),
        }
        monkeypatch.chdir(project)
        monkeypatch.setenv("HOME", str(home))

        rc = cli.main(["config", "check", "--json"])

        assert rc == 2
        payload = json.loads(capsys.readouterr().out)
        error_paths = {issue["path"] for issue in payload["errors"]}
        assert error_paths == {str(project_path), str(machine_path)}
        assert project_path.read_bytes() == before[str(project_path)]
        assert machine_path.read_bytes() == before[str(machine_path)]

    def test_config_check_inventories_intended_store_even_when_open_is_broken(
        self, tmp_path, monkeypatch, capsys
    ):
        project = tmp_path / "project"
        project_path = project / ".orchestration" / "config.json"
        project_path.parent.mkdir(parents=True)
        intended_store = tmp_path / "broken-store"
        store_config = intended_store / ".orchestration" / "config.json"
        store_config.parent.mkdir(parents=True)
        project_path.write_text(json.dumps({"store": str(intended_store)}))
        store_config.write_text(
            json.dumps({"max_lanes": False, "unknown": 1})
        )
        monkeypatch.chdir(project)
        monkeypatch.setenv("HOME", str(tmp_path / "home"))

        rc = cli.main(["config", "check", "--json"])

        assert rc == 2
        payload = json.loads(capsys.readouterr().out)
        store_rows = [
            row for row in payload["artifacts"] if "store" in row["roles"]
        ]
        assert len(store_rows) == 1
        assert store_rows[0]["path"] == str(store_config)
        assert store_rows[0]["status"] == "invalid"
        assert {issue["field"] for issue in store_rows[0]["issues"]} == {
            "max_lanes",
            "unknown",
        }
        assert payload["resolution"]["state"] == "broken"

    def test_config_check_renders_invalid_store_string_without_crashing(
        self, tmp_path, monkeypatch, capsys
    ):
        project = tmp_path / "project"
        path = project / ".orchestration" / "config.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"store": "bad\x00path"}))
        monkeypatch.chdir(project)
        monkeypatch.setenv("HOME", str(tmp_path / "home"))

        rc = cli.main(["config", "check", "--json"])

        assert rc == 2
        payload = json.loads(capsys.readouterr().out)
        assert payload["resolution"]["state"] == "broken"
        assert any(issue["field"] == "store" for issue in payload["errors"])

    def test_config_check_renders_explicit_nul_store_path(
        self, tmp_path, monkeypatch, capsys
    ):
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("HOME", str(tmp_path / "home"))

        rc = cli.main(
            ["config", "check", "--json", "--store", "bad\x00path"]
        )

        assert rc == 2
        payload = json.loads(capsys.readouterr().out)
        assert payload["resolution"]["state"] == "broken"
        assert "embedded null" in payload["resolution"]["error"]
