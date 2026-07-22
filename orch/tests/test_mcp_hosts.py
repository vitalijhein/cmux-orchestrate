from __future__ import annotations

import json
from pathlib import Path
import subprocess

import pytest

from orch.mcp_hosts import HostError, install_stable_proxy_runtime, reconcile_hosts


PROXY = Path("/plugin/bin/serena-mcp-proxy")


def test_stable_runtime_is_installed_outside_plugin_cache(tmp_path):
    source = Path(__file__).resolve().parents[2]
    target = tmp_path / ".serena/bin/serena-mcp-proxy"
    serena = tmp_path / "analysis-tools/bin/serena"
    serena.parent.mkdir(parents=True)
    serena.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    serena.chmod(0o700)

    installed, changed = install_stable_proxy_runtime(
        source_root=source, target=target, serena=serena
    )
    assert installed == target
    assert changed is True
    assert target.stat().st_mode & 0o777 == 0o700
    runtime = tmp_path / ".serena/lib/cmux-orchestrate-proxy/orch"
    assert (runtime / "serena_mcp_proxy.py").is_file()
    assert (runtime / "private_files.py").is_file()
    assert str(serena) in target.read_text(encoding="utf-8")


def test_stable_runtime_install_is_idempotent(tmp_path):
    source = Path(__file__).resolve().parents[2]
    target = tmp_path / ".serena/bin/serena-mcp-proxy"
    serena = tmp_path / "analysis-tools/bin/serena"
    serena.parent.mkdir(parents=True)
    serena.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    serena.chmod(0o700)
    _target, changed = install_stable_proxy_runtime(
        source_root=source, target=target, serena=serena
    )
    assert changed is True
    identity = (target.stat().st_ino, target.stat().st_mtime_ns)

    _target, changed = install_stable_proxy_runtime(
        source_root=source, target=target, serena=serena
    )

    assert changed is False
    assert (target.stat().st_ino, target.stat().st_mtime_ns) == identity


def test_runtime_change_requires_restart_without_rewriting_host_command(tmp_path):
    receipt = tmp_path / "hosts.json"
    receipt.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "generation": 4,
                "hosts": {
                    "codex": {
                        "command": str(PROXY),
                        "args": ["--context=codex"],
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    runner = FakeRunner(
        {
            ("codex", "--version"): (0, "codex-cli", ""),
            ("codex", "mcp", "get", "serena", "--json"): (
                0,
                json.dumps(
                    {
                        "transport": {
                            "type": "stdio",
                            "command": str(PROXY),
                            "args": ["--context=codex"],
                        }
                    }
                ),
                "",
            ),
            ("claude", "--version"): (127, "", "missing"),
        }
    )

    result = reconcile_hosts(
        proxy=PROXY,
        receipt_path=receipt,
        runtime_changed=True,
        runner=runner,
    )

    assert result["generation"] == 5
    assert result["state"] == "restart-required"
    assert result["hosts"]["codex"]["state"] == "restart-required"
    assert not any("remove" in call or "add" in call for call in runner.calls)


class FakeRunner:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def __call__(self, argv, **kwargs):
        self.calls.append(list(argv))
        key = tuple(argv)
        rc, out, err = self.responses.get(key, (0, "", ""))
        return subprocess.CompletedProcess(argv, rc, out, err)


def test_both_hosts_are_reconciled_with_full_commands(tmp_path):
    codex_get = json.dumps({"transport": {"type": "stdio", "command": str(PROXY), "args": ["--context=codex"]}})
    runner = FakeRunner({
        ("codex", "--version"): (0, "codex-cli 0.144.6", ""),
        ("codex", "mcp", "get", "serena", "--json"): (0, codex_get, ""),
        ("claude", "--version"): (0, "2.1.215 (Claude Code)", ""),
        ("claude", "mcp", "get", "serena"): (1, "", "not found"),
    })
    result = reconcile_hosts(proxy=PROXY, receipt_path=tmp_path / "hosts.json", runner=runner)
    assert result["hosts"]["codex"]["state"] == "ready"
    assert result["hosts"]["claude"]["state"] == "restart-required"
    assert ["claude", "mcp", "add", "--scope", "user", "serena", "--", str(PROXY), "--context=claude-code"] in runner.calls


def test_unmanaged_collision_blocks_without_mutation(tmp_path):
    runner = FakeRunner({
        ("codex", "--version"): (0, "codex-cli 0.144.6", ""),
        ("codex", "mcp", "get", "serena", "--json"): (0, json.dumps({"transport": {"type":"stdio", "command":"serena", "args":[]}}), ""),
        ("claude", "--version"): (127, "", "missing"),
    })
    with pytest.raises(HostError, match="ownership-conflict"):
        reconcile_hosts(proxy=PROXY, receipt_path=tmp_path / "hosts.json", runner=runner)
    assert not any(call[:3] == ["codex", "mcp", "remove"] for call in runner.calls)


def test_second_host_conflict_is_discovered_before_first_host_mutation(tmp_path):
    runner = FakeRunner({
        ("codex", "--version"): (0, "codex-cli", ""),
        ("codex", "mcp", "get", "serena", "--json"): (1, "", "not found"),
        ("claude", "--version"): (0, "claude-code", ""),
        ("claude", "mcp", "get", "serena"): (
            0, "Command: unmanaged\nArgs: --mutable\n", ""
        ),
    })
    with pytest.raises(HostError, match="ownership-conflict"):
        reconcile_hosts(proxy=PROXY, receipt_path=tmp_path / "hosts.json", runner=runner)
    assert not any("add" in call for call in runner.calls)


def test_owned_stale_registration_is_refreshed(tmp_path):
    receipt = tmp_path / "hosts.json"
    receipt.write_text(json.dumps({"schema_version":1,"generation":1,"hosts":{"codex":{"command":"/old/proxy","args":["--context=codex"]}}}))
    receipt.chmod(0o600)
    runner = FakeRunner({
        ("codex", "--version"): (0, "codex-cli 0.144.6", ""),
        ("codex", "mcp", "get", "serena", "--json"): (0, json.dumps({"transport":{"type":"stdio","command":"/old/proxy","args":["--context=codex"]}}), ""),
        ("claude", "--version"): (127, "", "missing"),
    })
    result = reconcile_hosts(proxy=PROXY, receipt_path=receipt, runner=runner)
    assert result["generation"] == 2
    assert ["codex", "mcp", "remove", "serena"] in runner.calls
    assert ["codex", "mcp", "add", "serena", "--", str(PROXY), "--context=codex"] in runner.calls
