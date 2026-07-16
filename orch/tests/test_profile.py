"""corch launcher profile: complete authoritative enabledPlugins map.

``enabledPlugins`` overrides wholesale across settings scopes, and any
installed plugin missing from the map falls back to its own
``defaultEnabled: true`` -- so enumeration completeness is fail-closed:
a partial enumeration must refuse, never silently enable extras.
"""

import json
from pathlib import Path

import pytest

from orch import cli
from orch.profile import (
    WANTED_PLUGINS,
    ProfileError,
    ensure_default_off,
    write_profile,
)

SKILL_DIR = Path(__file__).resolve().parents[2]


@pytest.fixture
def env(tmp_path):
    settings = tmp_path / "settings.json"
    settings.write_text(
        json.dumps(
            {
                "model": "opusplan",
                "env": {"FOO": "bar"},
                "hooks": {"UserPromptSubmit": [{"hooks": []}]},
                "permissions": {"allow": ["Bash"]},
                "enabledPlugins": {
                    "playwright@claude-plugins-official": True,
                    "compound-engineering@compound-engineering-plugin": True,
                },
            }
        )
    )
    registry = tmp_path / "installed_plugins.json"
    registry.write_text(
        json.dumps(
            {
                "version": 2,
                "plugins": {
                    "code-review@claude-plugins-official": [{}],
                    "playwright@claude-plugins-official": [{}],
                    "compound-engineering@compound-engineering-plugin": [{}],
                },
            }
        )
    )
    return {
        "settings": settings,
        "registry": registry,
        "out": tmp_path / "profiles" / "orchestration.json",
    }


def _write(env, **kwargs):
    return write_profile(
        settings_path=env["settings"],
        registry_path=env["registry"],
        out_path=env["out"],
        **kwargs,
    )


class TestWriteProfile:
    def test_exactly_the_wanted_plugins_true_everything_else_false(self, env):
        _write(env)
        plugins = json.loads(env["out"].read_text())["enabledPlugins"]
        for wanted in WANTED_PLUGINS:
            assert plugins[wanted] is True
        others = {k: v for k, v in plugins.items() if k not in WANTED_PLUGINS}
        assert others, "enumeration must cover non-wanted plugins"
        assert all(value is False for value in others.values())
        # union of settings and registry sources
        assert "code-review@claude-plugins-official" in others
        assert "playwright@claude-plugins-official" in others

    def test_new_plugin_lands_as_false_on_regeneration(self, env):
        _write(env)
        registry = json.loads(env["registry"].read_text())
        registry["plugins"]["newcomer@some-marketplace"] = [{}]
        env["registry"].write_text(json.dumps(registry))
        _write(env)
        plugins = json.loads(env["out"].read_text())["enabledPlugins"]
        assert plugins["newcomer@some-marketplace"] is False

    def test_unreadable_settings_refuses_without_partial_write(self, env):
        env["settings"].write_text("{broken")
        with pytest.raises(ProfileError):
            _write(env)
        assert not env["out"].exists()

    def test_missing_registry_refuses(self, env):
        env["registry"].unlink()
        with pytest.raises(ProfileError, match="registry"):
            _write(env)

    def test_shrunken_enumeration_refuses_unless_allowed(self, env):
        _write(env)
        registry = json.loads(env["registry"].read_text())
        del registry["plugins"]["code-review@claude-plugins-official"]
        env["registry"].write_text(json.dumps(registry))
        settings = json.loads(env["settings"].read_text())
        env["settings"].write_text(json.dumps(settings))
        with pytest.raises(ProfileError, match="allow-shrink"):
            _write(env)
        _write(env, allow_shrink=True)
        plugins = json.loads(env["out"].read_text())["enabledPlugins"]
        assert "code-review@claude-plugins-official" not in plugins


class TestEnsureDefaultOff:
    def test_ordinary_settings_leave_orchestration_plugin_disabled(self, env):
        # Covers AE1 (config half): default-off in the user-scope map.
        changed = ensure_default_off(settings_path=env["settings"])
        assert changed is True
        data = json.loads(env["settings"].read_text())
        assert data["enabledPlugins"]["cmux-orchestrate@skills-dir"] is False
        # unrelated keys preserved verbatim
        assert data["env"] == {"FOO": "bar"}
        assert data["hooks"] == {"UserPromptSubmit": [{"hooks": []}]}
        assert data["permissions"] == {"allow": ["Bash"]}
        assert data["model"] == "opusplan"

    def test_idempotent_second_run_writes_nothing(self, env):
        ensure_default_off(settings_path=env["settings"])
        assert ensure_default_off(settings_path=env["settings"]) is False


class TestPluginManifest:
    def test_manifest_ships_default_off(self):
        manifest = json.loads(
            (SKILL_DIR / ".claude-plugin" / "plugin.json").read_text()
        )
        assert manifest["name"] == "cmux-orchestrate"
        assert manifest["defaultEnabled"] is False

    def test_bin_orch_is_executable(self):
        bin_orch = SKILL_DIR / "bin" / "orch"
        assert bin_orch.is_file()
        assert bin_orch.stat().st_mode & 0o111


class TestCli:
    def test_profile_write_verb(self, env, capsys):
        rc = cli.main(
            [
                "profile", "write",
                "--settings-path", str(env["settings"]),
                "--registry-path", str(env["registry"]),
                "--out", str(env["out"]),
            ]
        )
        assert rc == 0
        assert env["out"].is_file()
        assert "orchestration" in capsys.readouterr().out
