from __future__ import annotations

import json
from pathlib import Path
import subprocess

import pytest

from orch.mcp_hosts import HostError, reconcile_hosts


PROXY = Path("/plugin/bin/serena-mcp-proxy")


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
