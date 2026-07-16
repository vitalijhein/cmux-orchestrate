"""Per-program operator config in <store>/.orchestration/ (self-steering).

Config is operator tuning, not event-sourced state: absent config uses
safe defaults that keep enforcement active; a present-but-malformed
config refuses (fail-closed on corruption, default on absence).
"""

import json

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
        path.write_text(json.dumps({"other": 1}))
        assert load_config(store).max_lanes == DEFAULT_MAX_LANES


class TestSet:
    def test_set_persists_and_validates(self, store):
        cfg = set_config_value(store, "max_lanes", "8")
        assert cfg.max_lanes == 8
        on_disk = json.loads(config_path(store).read_text())
        assert on_disk["max_lanes"] == 8

    def test_set_preserves_other_keys(self, store):
        path = config_path(store)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"other": "keep"}))
        set_config_value(store, "max_lanes", "4")
        on_disk = json.loads(path.read_text())
        assert on_disk["other"] == "keep"
        assert on_disk["max_lanes"] == 4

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
