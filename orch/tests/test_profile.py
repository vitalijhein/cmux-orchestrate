"""corch launcher profile: complete authoritative enabledPlugins map.

``enabledPlugins`` overrides wholesale across settings scopes, and any
installed plugin missing from the map falls back to its own
``defaultEnabled: true`` -- so enumeration completeness is fail-closed:
a partial enumeration must refuse, never silently enable extras.
"""

import json
from pathlib import Path
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

from orch import cli
from orch.__about__ import __version__ as canonical_version
from orch.launcher_contract import (
    InstalledPlugin as ContractInstalledPlugin,
    ManifestIdentity as ContractManifestIdentity,
)
import orch.profile_store as profile_store
from orch.profile import (
    COMPOUND_ENGINEERING_ID,
    DEFAULT_PLUGIN_LIST_TIMEOUT_SECONDS,
    InstalledPlugin,
    ManifestIdentity,
    MAX_PLUGIN_LIST_TIMEOUT_SECONDS,
    ProfileError,
    RUNTIME_INVENTORY,
    RUNTIME_INVENTORY_VERSION,
    __version__ as profile_version,
    ensure_default_off,
    installed_plugin_identity,
    manifest_plugin_names,
    write_profile,
)
from orch.profile_store import write_launch_profile_from_listing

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
                    "cmux-orchestrate@skills-dir": True,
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
                    "cmux-orchestrate@cmux-orchestrate": [{}],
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
    def test_compatibility_facade_reexports_public_contracts(self):
        assert ManifestIdentity is ContractManifestIdentity
        assert InstalledPlugin is ContractInstalledPlugin
        assert DEFAULT_PLUGIN_LIST_TIMEOUT_SECONDS == 30
        assert MAX_PLUGIN_LIST_TIMEOUT_SECONDS == 300
        assert RUNTIME_INVENTORY.as_posix() == ".claude-plugin/runtime.json"
        assert RUNTIME_INVENTORY_VERSION == 2
        assert profile_version == canonical_version

    def test_exactly_the_wanted_plugins_true_everything_else_false(self, env):
        _write(env)
        plugins = json.loads(env["out"].read_text())["enabledPlugins"]
        wanted = {
            "cmux-orchestrate@cmux-orchestrate",
            COMPOUND_ENGINEERING_ID,
        }
        assert {name for name, enabled in plugins.items() if enabled} == wanted
        others = {k: v for k, v in plugins.items() if k not in wanted}
        assert others, "enumeration must cover non-wanted plugins"
        assert all(value is False for value in others.values())
        # union of settings and registry sources
        assert "code-review@claude-plugins-official" in others
        assert "playwright@claude-plugins-official" in others
        assert all("@skills-dir" not in name for name in plugins)

    def test_identity_is_discovered_and_verified_against_both_manifests(self, env):
        registry = json.loads(env["registry"].read_text())
        plugin_name, marketplace_name = manifest_plugin_names()
        assert (plugin_name, marketplace_name) == (
            "cmux-orchestrate",
            "cmux-orchestrate",
        )
        assert installed_plugin_identity(registry) == (
            "cmux-orchestrate@cmux-orchestrate"
        )

    def test_claude_plugin_list_json_is_supported_by_identity_boundary(self):
        listing = [
            {
                "id": "cmux-orchestrate@cmux-orchestrate",
                "version": "0.2.2",
                "installPath": "/tmp/plugin",
            }
        ]
        assert installed_plugin_identity(listing) == (
            "cmux-orchestrate@cmux-orchestrate"
        )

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

    def test_invalid_utf8_settings_refuses_without_partial_write(self, env):
        env["settings"].write_bytes(b'{"enabledPlugins": "\xff"}')
        with pytest.raises(ProfileError, match="unreadable"):
            _write(env)
        assert not env["out"].exists()

    def test_missing_registry_refuses(self, env):
        env["registry"].unlink()
        with pytest.raises(ProfileError, match="registry"):
            _write(env)

    def test_missing_companion_refuses_without_profile(self, env):
        registry = json.loads(env["registry"].read_text())
        del registry["plugins"][COMPOUND_ENGINEERING_ID]
        env["registry"].write_text(json.dumps(registry))

        with pytest.raises(ProfileError, match="Compound Engineering companion"):
            _write(env)

        assert not env["out"].exists()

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

    def test_known_legacy_id_does_not_trip_profile_shrink_guard(self, env):
        env["out"].parent.mkdir(parents=True)
        env["out"].write_text(
            json.dumps(
                {
                    "enabledPlugins": {
                        "cmux-orchestrate@skills-dir": True,
                        "cmux-orchestrate@cmux-orchestrate": True,
                        COMPOUND_ENGINEERING_ID: True,
                    }
                }
            )
        )

        _write(env)

        plugins = json.loads(env["out"].read_text())["enabledPlugins"]
        assert "cmux-orchestrate@skills-dir" not in plugins

    def test_installed_legacy_plugin_requires_removal_before_profile_write(
        self, env
    ):
        registry = json.loads(env["registry"].read_text())
        registry["plugins"]["cmux-orchestrate@skills-dir"] = [{}]
        env["registry"].write_text(json.dumps(registry))

        with pytest.raises(ProfileError, match="uninstall.*skills-dir"):
            _write(env)


class TestLaunchProfileStore:
    @staticmethod
    def listing():
        return [
            {
                "id": "cmux-orchestrate@cmux-orchestrate",
                "version": "0.4.1",
                "enabled": False,
                "installPath": "/unused/self",
            },
            {
                "id": COMPOUND_ENGINEERING_ID,
                "version": "3.19.0",
                "enabled": False,
                "installPath": "/unused/companion",
            },
        ]

    def test_concurrent_equal_launches_publish_distinct_owner_only_profiles(
        self, tmp_path
    ):
        baseline = tmp_path / "profiles" / "orchestration.json"

        def write_one():
            return write_launch_profile_from_listing(
                self.listing(),
                self_identity="cmux-orchestrate@cmux-orchestrate",
                baseline_path=baseline,
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = list(pool.map(lambda _: write_one(), range(2)))

        first_path = first[1]
        second_path = second[1]
        assert first_path != second_path
        assert json.loads(first_path.read_text()) == first[0]
        assert json.loads(second_path.read_text()) == second[0]
        assert json.loads(baseline.read_text()) == first[0] == second[0]
        for path in (baseline, first_path, second_path, baseline.with_name(
            f"{baseline.name}.lock"
        )):
            assert path.stat().st_mode & 0o777 == 0o600

    def test_live_lock_wait_is_bounded_and_preserves_baseline(
        self, tmp_path, monkeypatch
    ):
        parent = tmp_path / "profiles"
        parent.mkdir(mode=0o700)
        baseline = parent / "orchestration.json"
        lock = baseline.with_name(f"{baseline.name}.lock")
        holder = subprocess.Popen(
            [
                sys.executable,
                "-c",
                (
                    "import fcntl, os, sys, time; "
                    "fd=os.open(sys.argv[1], os.O_RDWR|os.O_CREAT, 0o600); "
                    "fcntl.flock(fd, fcntl.LOCK_EX); print('ready', flush=True); "
                    "time.sleep(5)"
                ),
                str(lock),
            ],
            text=True,
            stdout=subprocess.PIPE,
        )
        try:
            assert holder.stdout is not None
            assert holder.stdout.readline().strip() == "ready"
            monkeypatch.setenv("CORCH_PROFILE_LOCK_TIMEOUT_SECONDS", "1")
            with pytest.raises(ProfileError, match="timed out after 1 seconds"):
                write_launch_profile_from_listing(
                    self.listing(),
                    self_identity="cmux-orchestrate@cmux-orchestrate",
                    baseline_path=baseline,
                )
            assert not baseline.exists()
            assert not list(parent.glob("orchestration.launch-*.json"))
        finally:
            holder.terminate()
            holder.wait(timeout=5)

    @pytest.mark.parametrize("failure", ["first-fsync", "prepare", "replace"])
    def test_precommit_failures_preserve_baseline_and_remove_new_launch_profile(
        self, tmp_path, monkeypatch, failure
    ):
        baseline = tmp_path / "profiles" / "orchestration.json"
        _, initial_launch = write_launch_profile_from_listing(
            self.listing(),
            self_identity="cmux-orchestrate@cmux-orchestrate",
            baseline_path=baseline,
        )
        initial_launch.unlink()
        before = baseline.read_bytes()

        if failure == "first-fsync":
            real_fsync = profile_store._fsync_parent
            calls = 0

            def fail_first_fsync(parent_fd):
                nonlocal calls
                calls += 1
                if calls == 1:
                    raise OSError("first fsync failed")
                return real_fsync(parent_fd)

            monkeypatch.setattr(profile_store, "_fsync_parent", fail_first_fsync)
        elif failure == "prepare":
            real_prepare = profile_store._prepare

            def fail_baseline_prepare(parent, prefix, content):
                if ".baseline." in prefix:
                    raise OSError("baseline prepare failed")
                return real_prepare(parent, prefix, content)

            monkeypatch.setattr(profile_store, "_prepare", fail_baseline_prepare)
        else:
            monkeypatch.setattr(
                profile_store.os,
                "replace",
                lambda *args, **kwargs: (_ for _ in ()).throw(
                    OSError("replace failed")
                ),
            )

        with pytest.raises(OSError, match="failed"):
            write_launch_profile_from_listing(
                self.listing(),
                self_identity="cmux-orchestrate@cmux-orchestrate",
                baseline_path=baseline,
            )

        assert baseline.read_bytes() == before
        assert not list(baseline.parent.glob("orchestration.launch-*.json"))

    def test_postcommit_fsync_failure_retains_committed_baseline_and_launch(
        self, tmp_path, monkeypatch
    ):
        baseline = tmp_path / "profiles" / "orchestration.json"
        _, initial_launch = write_launch_profile_from_listing(
            self.listing(),
            self_identity="cmux-orchestrate@cmux-orchestrate",
            baseline_path=baseline,
        )
        initial_launch.unlink()
        expanded = [
            *self.listing(),
            {
                "id": "newcomer@example",
                "version": "1.0.0",
                "enabled": False,
                "installPath": "/unused/newcomer",
            },
        ]
        real_fsync = profile_store._fsync_parent
        calls = 0

        def fail_second_fsync(parent_fd):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("second fsync failed")
            return real_fsync(parent_fd)

        monkeypatch.setattr(profile_store, "_fsync_parent", fail_second_fsync)

        with pytest.raises(ProfileError, match="committed.*durability"):
            write_launch_profile_from_listing(
                expanded,
                self_identity="cmux-orchestrate@cmux-orchestrate",
                baseline_path=baseline,
            )

        committed = json.loads(baseline.read_text(encoding="utf-8"))
        assert committed["enabledPlugins"]["newcomer@example"] is False
        launch_profiles = list(
            baseline.parent.glob("orchestration.launch-*.json")
        )
        assert len(launch_profiles) == 1
        assert json.loads(launch_profiles[0].read_text(encoding="utf-8")) == committed


class TestEnsureDefaultOff:
    def test_ordinary_settings_leave_orchestration_plugin_disabled(self, env):
        # Covers AE1 (config half): default-off in the user-scope map.
        changed = ensure_default_off(
            settings_path=env["settings"], registry_path=env["registry"]
        )
        assert changed is True
        data = json.loads(env["settings"].read_text())
        assert data["enabledPlugins"][
            "cmux-orchestrate@cmux-orchestrate"
        ] is False
        assert "cmux-orchestrate@skills-dir" not in data["enabledPlugins"]
        # unrelated keys preserved verbatim
        assert data["env"] == {"FOO": "bar"}
        assert data["hooks"] == {"UserPromptSubmit": [{"hooks": []}]}
        assert data["permissions"] == {"allow": ["Bash"]}
        assert data["model"] == "opusplan"

    def test_idempotent_second_run_writes_nothing(self, env):
        ensure_default_off(
            settings_path=env["settings"], registry_path=env["registry"]
        )
        assert ensure_default_off(
            settings_path=env["settings"], registry_path=env["registry"]
        ) is False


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
