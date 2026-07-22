"""Release identity and dependency-free ``corch`` launcher contracts."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib
from types import SimpleNamespace

import pytest

from orch import __version__
from orch import launcher


ROOT = Path(__file__).resolve().parents[2]
INSTALLER = ROOT / "scripts" / "install-corch-launcher.sh"
INTERNAL = ROOT / "bin" / "corch-internal"
PLUGIN_ID = "cmux-orchestrate@cmux-orchestrate"
RUNTIME_INVENTORY = ROOT / ".claude-plugin" / "runtime.json"


def _fake_claude(tmp_path: Path, listing: object, *, exit_code: int = 0) -> dict:
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    python = fake_bin / "python3"
    python.symlink_to(sys.executable)
    listing_path = tmp_path / "listing.json"
    listing_path.write_text(json.dumps(listing), encoding="utf-8")
    calls_path = tmp_path / "claude-calls.jsonl"
    claude = fake_bin / "claude"
    claude.write_text(
        f"#!{sys.executable}\n"
        "import json, os, pathlib, sys, time\n"
        "call = pathlib.Path(os.environ['FAKE_CLAUDE_CALLS'])\n"
        "with call.open('a', encoding='utf-8') as fh:\n"
        "    fh.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "if sys.argv[1:] == ['plugin', 'list', '--json']:\n"
        "    time.sleep(float(os.environ.get('FAKE_CLAUDE_DELAY', '0')))\n"
        f"    if {exit_code}:\n"
        f"        sys.exit({exit_code})\n"
        "    print(pathlib.Path(os.environ['FAKE_CLAUDE_LISTING']).read_text())\n"
        "    sys.exit(0)\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )
    claude.chmod(0o755)
    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{fake_bin}:/usr/bin:/bin",
            "CORCH_PYTHON": str(sys.executable),
            "CORCH_CLAUDE_BIN": str(claude),
            "FAKE_CLAUDE_LISTING": str(listing_path),
            "FAKE_CLAUDE_CALLS": str(calls_path),
        }
    )
    return {"env": env, "calls": calls_path, "claude": claude}


def _record(*, install_path: Path = ROOT, **overrides: object) -> dict:
    record: dict[str, object] = {
        "id": PLUGIN_ID,
        "version": "0.10.21",
        "scope": "user",
        "enabled": False,
        "installPath": str(install_path),
    }
    record.update(overrides)
    return record


def _companion_record() -> dict:
    return {
        "id": "compound-engineering@compound-engineering-plugin",
        "version": "3.19.0",
        "enabled": False,
        "installPath": "/unused/compound-engineering",
    }


def _launch_preflight(stderr: str) -> dict[str, object]:
    prefix = "corch preflight: "
    lines = [line for line in stderr.splitlines() if line.startswith(prefix)]
    assert len(lines) == 1, stderr
    return json.loads(lines[0][len(prefix) :])


def _copy_runtime_root(
    destination: Path, *, omit: frozenset[str] = frozenset()
) -> None:
    inventory = json.loads(RUNTIME_INVENTORY.read_text(encoding="utf-8"))
    for relative in [
        ".claude-plugin/runtime.json",
        *inventory["required_files"],
    ]:
        if relative in omit:
            continue
        source = ROOT / relative
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


def _run_installer(tmp_path: Path, listing: object, *, exit_code: int = 0):
    fake = _fake_claude(tmp_path, listing, exit_code=exit_code)
    target = tmp_path / "external-bin" / "corch"
    profile = tmp_path / "profiles" / "orchestration.json"
    fake["env"].update(
        {
            "CORCH_INSTALL_PATH": str(target),
            "CORCH_PROFILE_PATH": str(profile),
        }
    )
    result = subprocess.run(
        ["/bin/sh", str(INSTALLER)],
        cwd=ROOT,
        env=fake["env"],
        text=True,
        capture_output=True,
    )
    return result, target, profile, fake


class TestReleaseIdentity:
    def test_canonical_version_is_mirrored_by_manifest(self):
        manifest = json.loads(
            (ROOT / ".claude-plugin" / "plugin.json").read_text()
        )
        marketplace = json.loads(
            (ROOT / ".claude-plugin" / "marketplace.json").read_text()
        )
        assert __version__ == "0.10.21"
        assert manifest["version"] == __version__
        assert marketplace["plugins"][0]["version"] == __version__
        assert manifest["defaultEnabled"] is False

    def test_hatch_reads_the_canonical_version_module(self):
        package = tomllib.loads((ROOT / "pyproject.toml").read_text())
        assert package["project"]["dynamic"] == ["version"]
        assert "version" not in package["project"]
        assert package["tool"]["hatch"]["version"]["path"] == (
            "orch/__about__.py"
        )

    def test_launcher_marks_only_corch_children_as_orchestrator_master(self):
        template = (ROOT / "scripts" / "corch-launcher.sh.tmpl").read_text()
        marker = 'os.environ["ORCH_MASTER"] = "1"'
        assert template.count(marker) == 1
        assert template.index(marker) < template.index("os.execv(")


@pytest.mark.parametrize(
    ("listing", "exit_code", "message"),
    [
        ([], 0, "exactly one"),
        ([_record(), _record()], 0, "exactly one"),
        ([_record(install_path=Path("/definitely/missing"))], 0, "cache"),
        ([_record(version="0.2.2")], 0, "version"),
        (
            [{"id": PLUGIN_ID, "enabled": False, "installPath": str(ROOT)}],
            0,
            "version",
        ),
        (
            [{"id": PLUGIN_ID, "version": "0.10.21", "installPath": str(ROOT)}],
            0,
            "enabled",
        ),
        ([_record(enabled=True)], 0, f"claude plugin disable {PLUGIN_ID}"),
        (
            [{"id": PLUGIN_ID, "version": "0.10.21", "enabled": False}],
            0,
            "installpath",
        ),
        ([], 17, "plugin list"),
        (
            [
                _record(),
                {
                    "id": "cmux-orchestrate@skills-dir",
                    "version": "0.2.2",
                    "enabled": True,
                    "installPath": "/unused/legacy",
                },
            ],
            0,
            "uninstall",
        ),
    ],
)
def test_installer_failures_write_neither_launcher_nor_profile(
    tmp_path, listing, exit_code, message
):
    result, target, profile, _ = _run_installer(
        tmp_path, listing, exit_code=exit_code
    )
    assert result.returncode != 0
    assert message in result.stderr.lower()
    assert not target.exists()
    assert not profile.exists()


def test_invalid_symlink_cache_root_writes_nothing(tmp_path):
    cache_link = tmp_path / "cache-link"
    cache_link.symlink_to(ROOT, target_is_directory=True)
    result, target, profile, _ = _run_installer(
        tmp_path, [_record(install_path=cache_link)]
    )
    assert result.returncode != 0
    assert "cache" in result.stderr.lower()
    assert not target.exists()
    assert not profile.exists()


def test_incomplete_cache_root_writes_nothing(tmp_path):
    incomplete = tmp_path / "cache" / "0.10.21"
    _copy_runtime_root(
        incomplete, omit=frozenset({"hooks/hooks.json"})
    )

    run_root = tmp_path / "run"
    run_root.mkdir()
    result, target, profile, _ = _run_installer(
        run_root, [_record(install_path=incomplete)]
    )

    assert result.returncode != 0
    assert "hooks/hooks.json" in result.stderr
    assert not target.exists()
    assert not profile.exists()


def test_symlinked_cache_component_writes_nothing(tmp_path):
    cache_root = tmp_path / "cache" / "0.10.21"
    _copy_runtime_root(
        cache_root, omit=frozenset({"orch/profile.py"})
    )
    outside = tmp_path / "outside-profile.py"
    outside.write_text("raise AssertionError('must not import')\n", encoding="utf-8")
    (cache_root / "orch" / "profile.py").symlink_to(outside)

    run_root = tmp_path / "run"
    run_root.mkdir()
    result, target, profile, _ = _run_installer(
        run_root, [_record(install_path=cache_root)]
    )

    assert result.returncode != 0
    assert "orch/profile.py" in result.stderr
    assert "unsafe" in result.stderr.lower()
    assert not target.exists()
    assert not profile.exists()


def test_failed_preflight_preserves_existing_launcher_and_profile(tmp_path):
    fake = _fake_claude(tmp_path, [])
    target = tmp_path / "external-bin" / "corch"
    target.parent.mkdir()
    target.write_text("existing launcher\n")
    profile = tmp_path / "profiles" / "orchestration.json"
    profile.parent.mkdir()
    profile.write_text('{"existing": true}\n')
    fake["env"].update(
        {
            "CORCH_INSTALL_PATH": str(target),
            "CORCH_PROFILE_PATH": str(profile),
        }
    )

    result = subprocess.run(
        ["/bin/sh", str(INSTALLER)],
        cwd=ROOT,
        env=fake["env"],
        text=True,
        capture_output=True,
    )

    assert result.returncode != 0
    assert target.read_text() == "existing launcher\n"
    assert profile.read_text() == '{"existing": true}\n'


def test_installer_plugin_listing_has_a_finite_timeout(tmp_path):
    fake = _fake_claude(tmp_path, [_record()])
    target = tmp_path / "external-bin" / "corch"
    fake["env"].update(
        {
            "CORCH_INSTALL_PATH": str(target),
            "CORCH_PLUGIN_LIST_TIMEOUT_SECONDS": "1",
            "FAKE_CLAUDE_DELAY": "2",
        }
    )

    result = subprocess.run(
        ["/bin/sh", str(INSTALLER)],
        cwd=ROOT,
        env=fake["env"],
        text=True,
        capture_output=True,
        timeout=5,
    )

    assert result.returncode != 0
    assert "timed out after 1 seconds" in result.stderr
    assert not target.exists()


def test_stable_launcher_plugin_listing_has_a_finite_timeout(tmp_path):
    result, target, profile, fake = _run_installer(tmp_path, [_record()])
    assert result.returncode == 0, result.stderr
    fake["env"].update(
        {
            "CORCH_PLUGIN_LIST_TIMEOUT_SECONDS": "1",
            "FAKE_CLAUDE_DELAY": "2",
        }
    )

    launched = subprocess.run(
        [str(target)],
        env=fake["env"],
        text=True,
        capture_output=True,
        timeout=5,
    )

    assert launched.returncode != 0
    assert "timed out after 1 seconds" in launched.stderr
    assert not profile.exists()


@pytest.mark.parametrize("timeout", ["0", "301", "not-an-integer"])
def test_plugin_listing_timeout_configuration_is_validated(tmp_path, timeout):
    result, target, profile, fake = _run_installer(tmp_path, [_record()])
    assert result.returncode == 0, result.stderr
    fake["env"]["CORCH_PLUGIN_LIST_TIMEOUT_SECONDS"] = timeout

    launched = subprocess.run(
        [str(target)],
        env=fake["env"],
        text=True,
        capture_output=True,
    )

    assert launched.returncode != 0
    assert "must be" in launched.stderr
    assert not profile.exists()


def test_launcher_generates_isolated_authoritative_profile_then_starts_claude(
    tmp_path,
):
    listing = [
        _record(),
        {
            "id": "compound-engineering@compound-engineering-plugin",
            "version": "3.19.0",
            "enabled": False,
            "installPath": "/unused/compound-engineering",
        },
        {
            "id": "playwright@claude-plugins-official",
            "version": "1.0.0",
            "enabled": True,
            "installPath": "/unused/playwright",
        },
    ]
    result, target, profile, fake = _run_installer(tmp_path, listing)
    assert result.returncode == 0, result.stderr
    assert shutil.which("uv", path=fake["env"]["PATH"]) is None
    assert target.is_file()
    assert target.stat().st_mode & 0o111
    assert not profile.exists(), "installing the shim must not activate a profile"

    launched = subprocess.run(
        [str(target), "--model", "opusplan"],
        cwd=tmp_path,
        env=fake["env"],
        text=True,
        capture_output=True,
    )
    assert launched.returncode == 0, launched.stderr
    calls = [
        json.loads(line) for line in fake["calls"].read_text().splitlines()
    ]
    settings_index = calls[-1].index("--settings") + 1
    launch_profile = Path(calls[-1][settings_index])
    assert launch_profile != profile
    assert launch_profile.parent == profile.parent
    assert launch_profile.stat().st_mode & 0o777 == 0o600
    payload = json.loads(launch_profile.read_text())
    assert payload == {
        "enabledPlugins": {
            PLUGIN_ID: True,
            "compound-engineering@compound-engineering-plugin": True,
            "playwright@claude-plugins-official": False,
        }
    }
    assert calls[-1] == [
        "--settings",
        str(launch_profile),
        "--model",
        "opusplan",
    ]
    assert json.loads(profile.read_text()) == payload


@pytest.mark.parametrize("command", ["stage", "solve", "claim"])
def test_launcher_rejects_orch_command_collisions_before_profile_write(
    tmp_path, command
):
    result, target, profile, fake = _run_installer(tmp_path, [_record()])
    assert result.returncode == 0, result.stderr

    launched = subprocess.run(
        [str(target), command, "node-1"],
        cwd=tmp_path,
        env=fake["env"],
        text=True,
        capture_output=True,
    )

    assert launched.returncode == 2
    assert repr(command) in launched.stderr
    assert str(ROOT / "bin" / "orch") in launched.stderr
    assert "corch preflight:" not in launched.stderr
    assert not profile.exists()
    calls = [json.loads(line) for line in fake["calls"].read_text().splitlines()]
    assert calls == [
        ["plugin", "list", "--json"],
        ["plugin", "list", "--json"],
    ]


def test_launcher_collision_escape_and_unknown_model_forward_unchanged(tmp_path):
    result, target, _, fake = _run_installer(tmp_path, [_record(), _companion_record()])
    assert result.returncode == 0, result.stderr

    launched = subprocess.run(
        [
            str(target),
            "--model",
            "future-claude-model",
            "--effort=xhigh",
            "--permission-mode",
            "plan",
            "--",
            "stage",
        ],
        cwd=tmp_path,
        env=fake["env"],
        text=True,
        capture_output=True,
    )

    assert launched.returncode == 0, launched.stderr
    assert _launch_preflight(launched.stderr) == {
        "effort": "xhigh",
        "permission_mode": "plan",
        "profile_source": "claude-argument",
        "requested_token": "future-claude-model",
        "resolved_model": "unresolved",
        "setup_mode": False,
    }
    calls = [json.loads(line) for line in fake["calls"].read_text().splitlines()]
    assert calls[-1][2:] == [
        "--model",
        "future-claude-model",
        "--effort=xhigh",
        "--permission-mode",
        "plan",
        "--",
        "stage",
    ]


def test_launcher_preflight_reports_claude_defaults(tmp_path):
    result, target, _, fake = _run_installer(tmp_path, [_record(), _companion_record()])
    assert result.returncode == 0, result.stderr

    launched = subprocess.run(
        [str(target), "review this change"],
        cwd=tmp_path,
        env=fake["env"],
        text=True,
        capture_output=True,
    )

    assert launched.returncode == 0, launched.stderr
    assert _launch_preflight(launched.stderr) == {
        "effort": "claude-default",
        "permission_mode": "claude-default",
        "profile_source": "claude-default",
        "requested_token": None,
        "resolved_model": "unresolved",
        "setup_mode": False,
    }


def test_corch_owned_model_mapping_requires_explicit_mismatch_override():
    aliases = {"owned-plan": "resolved-opus"}

    with pytest.raises(launcher.ProfileError, match="material model mismatch"):
        launcher._prepare_launch_args(["--model", "owned-plan"], aliases=aliases)

    prepared, preflight = launcher._prepare_launch_args(
        [
            "--model=owned-plan",
            "--corch-allow-model-mismatch",
            "prompt",
        ],
        aliases=aliases,
    )
    assert prepared == ["--model=resolved-opus", "prompt"]
    assert preflight == {
        "effort": "claude-default",
        "permission_mode": "claude-default",
        "profile_source": "corch-owned:owned-plan",
        "requested_token": "owned-plan",
        "resolved_model": "resolved-opus",
        "setup_mode": False,
    }


def test_unknown_claude_model_preflight_preserves_every_argument():
    original = [
        "--model",
        "future-model",
        "--effort",
        "max",
        "--permission-mode=manual",
        "prompt",
    ]

    prepared, preflight = launcher._prepare_launch_args(original)

    assert prepared == original
    assert preflight == {
        "effort": "max",
        "permission_mode": "manual",
        "profile_source": "claude-argument",
        "requested_token": "future-model",
        "resolved_model": "unresolved",
        "setup_mode": False,
    }


def test_setup_mode_is_consumed_and_not_forwarded_to_claude():
    prepared, preflight = launcher._prepare_launch_args(
        ["--setup", "--model", "opus", "prompt"]
    )

    assert prepared == ["--model", "opus", "prompt"]
    assert preflight["setup_mode"] is True

    with pytest.raises(launcher.ProfileError, match="only once"):
        launcher._prepare_launch_args(["--setup", "--setup"])


def test_main_rejects_orch_collision_before_claude_listing(monkeypatch, capsys):
    monkeypatch.setattr(
        launcher,
        "load_claude_listing",
        lambda _: pytest.fail("collision reached Claude plugin listing"),
    )

    assert launcher.main(["stage", "complete", "node-1"]) == 2
    stderr = capsys.readouterr().err
    assert repr("stage") in stderr
    assert str(ROOT / "bin" / "orch") in stderr


def test_launcher_orch_collision_names_follow_the_real_cli():
    from orch.cli import build_parser

    parser = build_parser()
    subparsers = next(
        action
        for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    assert launcher._orch_command_names() == frozenset(subparsers.choices)


def test_launcher_requires_installed_companion_before_profile_write(tmp_path):
    result, target, profile, fake = _run_installer(tmp_path, [_record()])
    assert result.returncode == 0, result.stderr

    launched = subprocess.run(
        [str(target)],
        cwd=tmp_path,
        env=fake["env"],
        text=True,
        capture_output=True,
    )

    assert launched.returncode != 0
    assert "exactly one installed Compound Engineering companion" in launched.stderr
    assert not profile.exists()


def test_launcher_shrink_guard_preserves_then_intentionally_replaces_profile(
    tmp_path,
):
    companion = {
        "id": "compound-engineering@compound-engineering-plugin",
        "version": "3.19.0",
        "enabled": False,
        "installPath": "/unused/compound-engineering",
    }
    extra = {
        "id": "playwright@claude-plugins-official",
        "version": "1.0.0",
        "enabled": False,
        "installPath": "/unused/playwright",
    }
    result, target, profile, fake = _run_installer(
        tmp_path, [_record(), companion, extra]
    )
    assert result.returncode == 0, result.stderr
    first = subprocess.run(
        [str(target)], env=fake["env"], text=True, capture_output=True
    )
    assert first.returncode == 0, first.stderr
    before = profile.read_bytes()

    Path(fake["env"]["FAKE_CLAUDE_LISTING"]).write_text(
        json.dumps([_record(), companion]), encoding="utf-8"
    )
    refused = subprocess.run(
        [str(target)], env=fake["env"], text=True, capture_output=True
    )
    assert refused.returncode != 0
    assert "CORCH_ALLOW_PROFILE_SHRINK=1" in refused.stderr
    assert profile.read_bytes() == before

    allowed_env = dict(fake["env"], CORCH_ALLOW_PROFILE_SHRINK="1")
    allowed = subprocess.run(
        [str(target)], env=allowed_env, text=True, capture_output=True
    )
    assert allowed.returncode == 0, allowed.stderr
    assert "playwright@claude-plugins-official" not in profile.read_text()


@pytest.mark.parametrize(
    "claude_args",
    [
        ["--settings", "/tmp/other.json"],
        ["--settings=/tmp/other.json"],
        ["--safe-mode"],
        ["--safe-mode=true"],
        ["--bare"],
        ["--bare=true"],
        ["--plugin-dir", "/tmp/extra-plugin"],
        ["--plugin-dir=/tmp/extra-plugin"],
        ["--plugin-url", "https://example.invalid/plugin.zip"],
        ["--plugin-url=https://example.invalid/plugin.zip"],
    ],
)
def test_launcher_rejects_activation_overrides_before_profile_write(
    tmp_path, claude_args
):
    result, target, profile, fake = _run_installer(tmp_path, [_record()])
    assert result.returncode == 0, result.stderr
    assert not profile.exists()

    launched = subprocess.run(
        [str(target), *claude_args],
        cwd=tmp_path,
        env=fake["env"],
        text=True,
        capture_output=True,
    )

    assert launched.returncode != 0
    assert claude_args[0].split("=", 1)[0] in launched.stderr
    assert "orchestration activation" in launched.stderr
    assert not profile.exists()


def test_stable_shim_rejects_plugin_enabled_after_install(tmp_path):
    result, target, profile, fake = _run_installer(tmp_path, [_record()])
    assert result.returncode == 0, result.stderr
    Path(fake["env"]["FAKE_CLAUDE_LISTING"]).write_text(
        json.dumps([_record(enabled=True)]), encoding="utf-8"
    )

    launched = subprocess.run(
        [str(target), "--model", "sonnet"],
        cwd=tmp_path,
        env=fake["env"],
        text=True,
        capture_output=True,
    )

    assert launched.returncode != 0
    assert f"claude plugin disable {PLUGIN_ID} --scope user" in launched.stderr
    assert not profile.exists()


def test_update_requires_reinstall_before_new_cache_can_launch(tmp_path):
    initial, target, profile, fake = _run_installer(tmp_path, [_record()])
    assert initial.returncode == 0, initial.stderr

    updated_root = tmp_path / "cache" / "0.5.2"
    _copy_runtime_root(updated_root)
    for relative in (
        ".claude-plugin/plugin.json",
        ".claude-plugin/marketplace.json",
    ):
        path = updated_root / relative
        path.write_text(path.read_text().replace('"0.10.21"', '"0.5.2"'))
    (updated_root / "orch" / "__about__.py").write_text(
        '"""Test update identity."""\n\n__version__ = "0.5.2"\n'
    )
    subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "generate-runtime-inventory.py"),
            "--root",
            str(updated_root),
        ],
        cwd=updated_root,
        check=True,
        text=True,
        capture_output=True,
    )

    updated_listing = [
        _record(install_path=updated_root, version="0.5.2"),
        {
            "id": "compound-engineering@compound-engineering-plugin",
            "version": "3.19.0",
            "enabled": False,
            "installPath": "/unused/compound-engineering",
        },
    ]
    Path(fake["env"]["FAKE_CLAUDE_LISTING"]).write_text(
        json.dumps(updated_listing)
    )

    launched = subprocess.run(
        [str(target), "--model", "sonnet"],
        cwd=tmp_path,
        env=fake["env"],
        text=True,
        capture_output=True,
    )

    assert launched.returncode == 2
    assert "reinstall" in launched.stderr.lower()
    assert not profile.exists()

    reinstalled = subprocess.run(
        ["/bin/sh", str(updated_root / "scripts" / "install-corch-launcher.sh")],
        cwd=updated_root,
        env=fake["env"],
        text=True,
        capture_output=True,
    )
    assert reinstalled.returncode == 0, reinstalled.stderr

    relaunched = subprocess.run(
        [str(target), "--model", "sonnet"],
        cwd=tmp_path,
        env=fake["env"],
        text=True,
        capture_output=True,
    )
    assert relaunched.returncode == 0, relaunched.stderr
    assert profile.exists()


def test_stable_shim_rejects_runtime_byte_tamper_before_cache_execution(
    tmp_path,
):
    cache_root = tmp_path / "cache" / "0.10.21"
    _copy_runtime_root(cache_root)
    companion = {
        "id": "compound-engineering@compound-engineering-plugin",
        "version": "3.19.0",
        "enabled": False,
        "installPath": "/unused/compound-engineering",
    }
    run_root = tmp_path / "run"
    run_root.mkdir()
    result, target, profile, fake = _run_installer(
        run_root, [_record(install_path=cache_root), companion]
    )
    assert result.returncode == 0, result.stderr
    readme = cache_root / "README.md"
    original = readme.read_bytes()
    readme.write_bytes(bytes([original[0] ^ 1]) + original[1:])

    launched = subprocess.run(
        [str(target)], env=fake["env"], text=True, capture_output=True
    )

    assert launched.returncode == 2
    assert "attestation digest mismatch" in launched.stderr.lower()
    assert not profile.exists()


def test_stable_shim_rejects_coordinated_payload_and_inventory_tamper(tmp_path):
    cache_root = tmp_path / "cache" / "0.10.21"
    _copy_runtime_root(cache_root)
    companion = {
        "id": "compound-engineering@compound-engineering-plugin",
        "version": "3.19.0",
        "enabled": False,
        "installPath": "/unused/compound-engineering",
    }
    run_root = tmp_path / "run"
    run_root.mkdir()
    result, target, profile, fake = _run_installer(
        run_root, [_record(install_path=cache_root), companion]
    )
    assert result.returncode == 0, result.stderr
    readme = cache_root / "README.md"
    original = readme.read_bytes()
    tampered = bytes([original[0] ^ 1]) + original[1:]
    readme.write_bytes(tampered)
    inventory_path = cache_root / ".claude-plugin" / "runtime.json"
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    inventory["files"]["README.md"] = {
        "sha256": hashlib.sha256(tampered).hexdigest(),
        "size": len(tampered),
    }
    inventory_path.write_text(
        json.dumps(inventory, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    launched = subprocess.run(
        [str(target)], env=fake["env"], text=True, capture_output=True
    )

    assert launched.returncode == 2
    assert "inventory digest does not match" in launched.stderr.lower()
    assert not profile.exists()


def test_stable_shim_rejects_fifo_inventory_without_blocking(tmp_path):
    cache_root = tmp_path / "cache" / "0.10.21"
    _copy_runtime_root(cache_root)
    companion = {
        "id": "compound-engineering@compound-engineering-plugin",
        "version": "3.19.0",
        "enabled": False,
        "installPath": "/unused/compound-engineering",
    }
    run_root = tmp_path / "run"
    run_root.mkdir()
    result, target, profile, fake = _run_installer(
        run_root, [_record(install_path=cache_root), companion]
    )
    assert result.returncode == 0, result.stderr
    inventory_path = cache_root / ".claude-plugin" / "runtime.json"
    inventory_path.unlink()
    os.mkfifo(inventory_path)

    launched = subprocess.run(
        [str(target)],
        env=fake["env"],
        text=True,
        capture_output=True,
        timeout=3,
    )

    assert launched.returncode == 2
    assert "inventory is missing or unsafe" in launched.stderr.lower()
    assert not profile.exists()


def test_internal_handoff_disables_cache_sitecustomize(tmp_path):
    cache_root = tmp_path / "cache" / "0.10.21"
    _copy_runtime_root(cache_root)
    companion = {
        "id": "compound-engineering@compound-engineering-plugin",
        "version": "3.19.0",
        "enabled": False,
        "installPath": "/unused/compound-engineering",
    }
    run_root = tmp_path / "run"
    run_root.mkdir()
    result, target, _, fake = _run_installer(
        run_root, [_record(install_path=cache_root), companion]
    )
    assert result.returncode == 0, result.stderr
    marker = tmp_path / "sitecustomize-ran"
    (cache_root / "bin" / "sitecustomize.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('ran')\n",
        encoding="utf-8",
    )
    shell_claude = tmp_path / "claude-shell"
    shell_claude.write_text(
        "#!/bin/sh\n"
        "if [ \"$1 $2 $3\" = 'plugin list --json' ]; then\n"
        "  /bin/cat \"$FAKE_CLAUDE_LISTING\"\n"
        "fi\n",
        encoding="utf-8",
    )
    shell_claude.chmod(0o755)
    fake["env"]["CORCH_CLAUDE_BIN"] = str(shell_claude)
    fake["env"]["PYTHONPATH"] = str(cache_root / "bin")

    launched = subprocess.run(
        [str(target)], env=fake["env"], text=True, capture_output=True
    )

    assert launched.returncode == 0, launched.stderr
    assert not marker.exists()


def test_launcher_rejects_unsafe_custom_profile_parent(tmp_path):
    companion = {
        "id": "compound-engineering@compound-engineering-plugin",
        "version": "3.19.0",
        "enabled": False,
        "installPath": "/unused/compound-engineering",
    }
    result, target, profile, fake = _run_installer(
        tmp_path, [_record(), companion]
    )
    assert result.returncode == 0, result.stderr
    profile.parent.mkdir(parents=True)
    profile.parent.chmod(0o777)

    launched = subprocess.run(
        [str(target)], env=fake["env"], text=True, capture_output=True
    )

    assert launched.returncode == 2
    assert "profile" in launched.stderr.lower()
    assert not profile.exists()


def test_internal_preflights_before_importing_cache_module(tmp_path):
    unsafe_root = tmp_path / "cache" / "unsafe"
    _copy_runtime_root(
        unsafe_root, omit=frozenset({"orch/profile.py"})
    )
    marker = tmp_path / "cache-module-imported"
    outside = tmp_path / "outside-profile.py"
    outside.write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('imported')\n",
        encoding="utf-8",
    )
    (unsafe_root / "orch" / "profile.py").symlink_to(outside)
    launched = subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            str(unsafe_root / "bin" / "corch-internal"),
            "--model",
            "sonnet",
        ],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        timeout=3,
    )

    assert launched.returncode != 0
    assert "orch/profile.py" in launched.stderr
    assert not marker.exists(), "cache-owned Python ran before preflight"


def test_internal_preflight_rejects_fifo_inventory_without_blocking(tmp_path):
    unsafe_root = tmp_path / "cache" / "fifo"
    _copy_runtime_root(unsafe_root)
    inventory_path = unsafe_root / ".claude-plugin" / "runtime.json"
    inventory_path.unlink()
    os.mkfifo(inventory_path)

    launched = subprocess.run(
        [sys.executable, "-I", "-S", str(unsafe_root / "bin" / "corch-internal")],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        timeout=3,
    )

    assert launched.returncode == 2
    assert "inventory is unreadable" in launched.stderr.lower()


def test_two_stable_launches_receive_distinct_settings_paths(tmp_path):
    companion = {
        "id": "compound-engineering@compound-engineering-plugin",
        "version": "3.19.0",
        "enabled": False,
        "installPath": "/unused/compound-engineering",
    }
    result, target, profile, fake = _run_installer(
        tmp_path, [_record(), companion]
    )
    assert result.returncode == 0, result.stderr
    fake["env"]["FAKE_CLAUDE_DELAY"] = "0.2"

    launches = [
        subprocess.Popen(
            [str(target), "--model", model],
            env=fake["env"],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        for model in ("sonnet", "opus")
    ]
    completed = [process.communicate(timeout=10) for process in launches]

    for process, (_, stderr) in zip(launches, completed, strict=True):
        assert process.returncode == 0, stderr
    calls = [
        json.loads(line)
        for line in fake["calls"].read_text(encoding="utf-8").splitlines()
    ]
    settings_calls = [call for call in calls if call[:1] == ["--settings"]]
    assert len(settings_calls) == 2
    settings_paths = {Path(call[1]) for call in settings_calls}
    assert len(settings_paths) == 2
    for path in settings_paths:
        assert path.is_file()
        assert path.stat().st_mode & 0o777 == 0o600
    assert json.loads(profile.read_text(encoding="utf-8")) == json.loads(
        next(iter(settings_paths)).read_text(encoding="utf-8")
    )
    assert profile.stat().st_mode & 0o777 == 0o600
    assert profile.with_name(f"{profile.name}.lock").stat().st_mode & 0o777 == 0o600


def test_launcher_renderer_rejects_unknown_placeholder(tmp_path, monkeypatch):
    template = tmp_path / "corch-launcher.sh.tmpl"
    template.write_text(
        launcher.LAUNCHER_TEMPLATE.read_text(encoding="utf-8")
        + "\n__UNKNOWN_TOKEN__\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(launcher, "LAUNCHER_TEMPLATE", template)

    with pytest.raises(launcher.ProfileError, match="substitutions do not match"):
        launcher._render_launcher(
            interpreter=Path(sys.executable),
            installed_id=PLUGIN_ID,
            version="0.10.21",
            inventory_sha256="0" * 64,
        )


def test_trusted_interpreter_resolves_base_executable_by_descriptor(monkeypatch):
    checked: list[Path] = []

    def validate(path, *, label):
        assert label == "trusted Python interpreter"
        checked.append(path)
        return path

    monkeypatch.setattr(launcher.sys, "_base_executable", "/trusted/python")
    monkeypatch.setattr(launcher, "resolve_trusted_file", validate)
    assert launcher._trusted_interpreter() == Path("/trusted/python")
    assert checked == [Path("/trusted/python")]


@pytest.mark.parametrize(
    ("committed", "message"),
    [
        (False, "launcher was not changed"),
        (
            True,
            "launcher replacement committed, but directory durability could not be confirmed",
        ),
    ],
)
def test_install_launcher_reports_atomic_commit_boundary(
    tmp_path, monkeypatch, capsys, committed, message
):
    target = tmp_path / "external" / "corch"
    target.parent.mkdir()
    target.write_text("old")
    selected = SimpleNamespace(
        install_path=launcher.PLUGIN_ROOT,
        installed_id=PLUGIN_ID,
        version="0.10.21",
    )
    monkeypatch.setattr(
        launcher,
        "manifest_identity",
        lambda _: SimpleNamespace(installed_id=PLUGIN_ID, version="0.10.21"),
    )
    monkeypatch.setattr(
        launcher,
        "verify_runtime_root",
        lambda _: SimpleNamespace(inventory_sha256="0" * 64),
    )
    monkeypatch.setattr(launcher, "load_claude_listing", lambda _: [])
    monkeypatch.setattr(launcher, "select_installed_plugin", lambda *a, **k: selected)
    monkeypatch.setattr(launcher, "_trusted_interpreter", lambda: Path("/python"))
    monkeypatch.setattr(launcher, "_render_launcher", lambda **kwargs: "new")

    def fail_atomic(path, content, *, mode):
        if committed:
            path.write_text(content)
        raise launcher.AtomicWriteError("injected failure", committed=committed)

    monkeypatch.setattr(launcher, "atomic_write_text", fail_atomic)
    assert launcher.main(["--install-launcher", str(target)]) == 2
    assert message in capsys.readouterr().err
    assert target.read_text() == ("new" if committed else "old")


def test_launch_preserves_exec_error_when_profile_discard_fails(
    tmp_path, monkeypatch
):
    launch_profile = tmp_path / "orchestration.launch-1-deadbeef.json"
    lease_fd = os.open(os.devnull, os.O_RDONLY)
    selected = SimpleNamespace(
        install_path=launcher.PLUGIN_ROOT,
        installed_id=PLUGIN_ID,
    )
    monkeypatch.setattr(launcher, "load_claude_listing", lambda _: [])
    monkeypatch.setattr(launcher, "select_installed_plugin", lambda *a, **k: selected)
    monkeypatch.setattr(
        launcher,
        "write_launch_profile_from_listing",
        lambda *a, **k: ({}, launch_profile),
    )
    monkeypatch.setattr(launcher, "lease_launch_profile", lambda _: lease_fd)
    monkeypatch.setattr(
        launcher.os,
        "execvp",
        lambda *a, **k: (_ for _ in ()).throw(OSError("exec failed")),
    )
    monkeypatch.setattr(
        launcher,
        "discard_launch_profile",
        lambda _: (_ for _ in ()).throw(launcher.ProfileError("discard failed")),
    )

    with pytest.raises(OSError, match="exec failed") as caught:
        launcher.launch([], "claude")
    assert any("discard failed" in note for note in caught.value.__notes__)


def test_launch_discards_published_profile_when_lease_fails(
    tmp_path, monkeypatch
):
    launch_profile = tmp_path / "orchestration.launch-1-deadbeef.json"
    selected = SimpleNamespace(
        install_path=launcher.PLUGIN_ROOT,
        installed_id=PLUGIN_ID,
    )
    discarded: list[Path] = []
    monkeypatch.setattr(launcher, "load_claude_listing", lambda _: [])
    monkeypatch.setattr(launcher, "select_installed_plugin", lambda *a, **k: selected)
    monkeypatch.setattr(
        launcher,
        "write_launch_profile_from_listing",
        lambda *a, **k: ({}, launch_profile),
    )
    monkeypatch.setattr(
        launcher,
        "lease_launch_profile",
        lambda _: (_ for _ in ()).throw(launcher.ProfileError("lease failed")),
    )
    monkeypatch.setattr(launcher, "discard_launch_profile", discarded.append)

    with pytest.raises(launcher.ProfileError, match="lease failed"):
        launcher.launch([], "claude")
    assert discarded == [launch_profile]


def test_cleanup_cli_reports_paths_removed_before_failure(
    tmp_path, monkeypatch, capsys
):
    removed = tmp_path / "orchestration.launch-1-deadbeef.json"
    monkeypatch.setattr(
        launcher,
        "cleanup_launch_profiles",
        lambda *a, **k: (_ for _ in ()).throw(
            launcher.ProfileCleanupError(
                "cleanup durability unconfirmed",
                removed=(removed,),
                durability_confirmed=False,
            )
        ),
    )
    assert launcher.main(["--corch-profile-cleanup"]) == 2
    stderr = capsys.readouterr().err
    assert "cleanup durability unconfirmed" in stderr
    assert f"removed before failure: {removed}" in stderr


def test_internal_launcher_starts_without_project_dependencies(tmp_path):
    """The pre-SessionStart path can run with isolated stdlib imports."""
    assert INTERNAL.is_file()
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    result = subprocess.run(
        [sys.executable, "-I", str(INTERNAL), "--corch-internal-help"],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    imported = (ROOT / "orch" / "profile.py").read_text()
    assert "pydantic" not in imported
    assert "orch.store" not in imported
    assert "uv " not in INTERNAL.read_text()
