from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

from orch.cli import main
from orch.analysis_toolchain import (
    AnalysisToolchainError,
    PlatformIdentity,
    classify_platform,
    load_manifest,
    setup_toolchain,
    toolchain_status,
)


ROOT = Path(__file__).resolve().parents[2]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _fixture_manifest(tmp_path: Path) -> Path:
    artifacts = []
    for name, version in {
        "ripgrep": "15.2.0", "ast-grep": "0.44.1",
        "opengrep": "1.25.0", "serena": "1.6.0",
    }.items():
        source = tmp_path / f"{name}.bin"
        source.write_text(f"#!/bin/sh\necho '{name} {version}'\n", encoding="utf-8")
        source.chmod(0o755)
        artifacts.append({
            "tool": name, "version": version, "url": source.as_uri(),
            "sha256": _sha(source), "kind": "raw", "member": None,
            "executable": name, "version_args": ["--version"],
            "version_contains": version,
        })
    path = tmp_path / "manifest.json"
    platforms = {"darwin-arm64": {"artifacts": artifacts}}
    platforms[classify_platform().key] = {"artifacts": artifacts}
    path.write_text(json.dumps({
        "schema_version": 1, "bootstrap_format": 1,
        "python_requirements": None, "vendored_wheels": [],
        "platforms": platforms,
    }), encoding="utf-8")
    return path


@pytest.mark.parametrize(("system", "machine", "libc", "expected"), [
    ("Darwin", "arm64", ("", ""), "darwin-arm64"),
    ("Darwin", "x86_64", ("", ""), "darwin-x86_64"),
    ("Linux", "aarch64", ("glibc", "2.28"), "linux-glibc-arm64"),
    ("Linux", "x86_64", ("GNU libc", "2.39"), "linux-glibc-x86_64"),
])
def test_supported_platforms(system, machine, libc, expected):
    assert classify_platform(system, machine, libc).key == expected


@pytest.mark.parametrize("identity", [
    ("Windows", "AMD64", ("", "")),
    ("Linux", "x86_64", ("musl", "1.2.5")),
    ("Linux", "x86_64", ("glibc", "2.27")),
    ("Darwin", "i386", ("", "")),
])
def test_unsupported_platforms_fail_typed(identity):
    with pytest.raises(AnalysisToolchainError, match="unsupported-platform"):
        classify_platform(*identity)


def test_shipped_manifest_is_closed_pinned_and_records_vendor_provenance():
    manifest = load_manifest(ROOT / "scripts" / "analysis-tools.lock.json")
    assert set(manifest.platforms) == {
        "darwin-arm64", "darwin-x86_64",
        "linux-glibc-arm64", "linux-glibc-x86_64",
    }
    for platform in manifest.platforms.values():
        assert {a.tool: a.version for a in platform.artifacts} == {
            "ripgrep": "15.2.0", "ast-grep": "0.44.1",
            "opengrep": "1.25.0", "serena": "1.6.0",
        }
    vendor = manifest.vendored_wheels[0]
    assert vendor.source_sha256 == "ccb3751f529c047e2d8a58440d86b205303cf0fe8146f784d1cbcd94f0a28010"
    assert vendor.sha256 == _sha(ROOT / vendor.path)
    assert vendor.license == "MIT"


def test_committed_analysis_locks_are_consistent_offline():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check-analysis-locks.py")],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr


def test_setup_publishes_content_addressed_environment_and_revalidates_bytes(tmp_path):
    manifest_path = _fixture_manifest(tmp_path)
    identity = PlatformIdentity("darwin-arm64", "Darwin", "arm64", None)
    data = tmp_path / "data"
    first = setup_toolchain(manifest_path=manifest_path, data_root=data, platform_identity=identity)
    assert first["state"] == "ready"
    assert Path(first["environment"]).name == first["fingerprint"]
    assert toolchain_status(manifest_path=manifest_path, data_root=data, platform_identity=identity)["state"] == "ready"

    executable = Path(first["tools"]["ripgrep"]["path"])
    executable.write_text("#!/bin/sh\necho corruption\n", encoding="utf-8")
    status = toolchain_status(manifest_path=manifest_path, data_root=data, platform_identity=identity)
    assert status["state"] == "invalid"
    assert status["code"] == "executable-digest-mismatch"


def test_missing_environment_never_falls_back_to_path(tmp_path, monkeypatch):
    ambient = tmp_path / "ambient"
    ambient.mkdir()
    for name in ("rg", "ast-grep", "opengrep", "serena"):
        executable = ambient / name
        executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        executable.chmod(0o755)
    monkeypatch.setenv("PATH", str(ambient))
    status = toolchain_status(
        manifest_path=_fixture_manifest(tmp_path), data_root=tmp_path / "missing",
        platform_identity=PlatformIdentity("darwin-arm64", "Darwin", "arm64", None),
    )
    assert status["state"] == "missing"
    assert status["code"] == "analysis-tools-not-installed"
    assert status["remediation"] == "orch analysis-tools setup"


def test_manifest_rejects_open_payload(tmp_path):
    path = _fixture_manifest(tmp_path)
    payload = json.loads(path.read_text())
    payload["unexpected"] = True
    path.write_text(json.dumps(payload))
    with pytest.raises(AnalysisToolchainError, match="manifest-invalid"):
        load_manifest(path)


def test_cli_status_is_typed_json_and_setup_is_explicit(tmp_path, capsys):
    manifest = _fixture_manifest(tmp_path)
    data = tmp_path / "data"
    args = ["analysis-tools", "status", "--json", "--manifest", str(manifest), "--data-root", str(data)]
    assert main(args) == 2
    assert json.loads(capsys.readouterr().out)["code"] == "analysis-tools-not-installed"

    args[1] = "setup"
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "ready"


def test_venv_console_script_relocation_preserves_tail(tmp_path):
    from orch.analysis_toolchain import _relocate_venv_scripts

    stage = tmp_path / "staging" / "fingerprint.123"
    final = tmp_path / "envs" / "fingerprint"
    (stage / "bin").mkdir(parents=True)
    script = stage / "bin" / "serena"
    script.write_bytes(f"#!{stage}/bin/python\nprint('ok')\n".encode())
    script.chmod(0o755)
    _relocate_venv_scripts(stage, final)
    assert script.read_bytes() == f"#!{final}/bin/python\nprint('ok')\n".encode()
