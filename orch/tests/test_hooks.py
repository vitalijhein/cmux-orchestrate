"""Claude Code hook adapters: pure functions from stdin payload + store
to decision JSON (self-steering U7/U8).

Fail-closed where it matters: an unreadable store BLOCKS the stop with a
diagnostic; a missing ORCH_STORE leaves the hook inert (a session
without a configured program is not an orchestrator session).
"""

import io
import json
from pathlib import Path

import pytest

from orch import cli
from orch.capture import capture_dispatch_attempted
from orch.frontier import authority_bind
from orch.graph import pause, spawn
from orch.hooks import (
    classify_dispatch_command,
    hook_pretool,
    hook_session_start,
    hook_stop,
)
from orch.lifecycle import NodeState
from orch.store import Store

SKILL_DIR = Path(__file__).resolve().parents[2]


@pytest.fixture
def store(tmp_path) -> Store:
    s = Store.init("proj", root_base=tmp_path / "orchestrate")
    spawn(s, "n1", title="First", initial_state=NodeState.DISPATCHABLE)
    return s


class TestStopHook:
    def test_open_frontier_blocks_with_top_action(self, store):
        decision = hook_stop({}, store)
        assert decision["decision"] == "block"
        assert "n1" in decision["reason"]
        assert "cmux-fleet" in decision["reason"]

    def test_pause_allows_stop(self, store):
        pause(store, reason="deliberate break")
        assert hook_stop({}, store) == {}

    def test_all_startable_in_flight_allows_stop(self, store):
        capture_dispatch_attempted(store, node="n1", lane="cm", prompt="p")
        assert hook_stop({}, store) == {}

    def test_empty_frontier_allows_stop(self, tmp_path):
        empty = Store.init("empty", root_base=tmp_path / "orchestrate")
        assert hook_stop({}, empty) == {}

    def test_no_store_is_inert(self):
        assert hook_stop({}, None) == {}

    def test_corrupt_store_blocks_with_diagnostic(self, store):
        store.graph_path.write_text("{torn")
        decision = hook_stop({}, store)
        assert decision["decision"] == "block"
        assert "unreadable" in decision["reason"]
        assert "orch pause" in decision["reason"]

    def test_bound_authority_demands_conformance(self, store):
        authority_bind(store, proof_report="docs/proof.md")
        decision = hook_stop({}, store)
        assert decision["decision"] == "block"
        assert "override" in decision["reason"]


class TestPretoolGate:
    def _payload(self, command):
        return {"tool_name": "Bash", "tool_input": {"command": command}}

    def test_raw_cmux_send_denied_naming_fleet(self, store):
        decision = hook_pretool(self._payload('cmux send --workspace w "text"'), store)
        out = decision["hookSpecificOutput"]
        assert out["permissionDecision"] == "deny"
        assert "cmux-fleet" in out["permissionDecisionReason"]

    def test_path_and_whitespace_variants_denied(self, store):
        for cmd in (
            '/opt/homebrew/bin/cmux  send --workspace w "text"',
            'FOO=bar cmux send-key surface:9 type hello',
            'env cmux send --workspace w "text"',
            'cd /tmp && cmux send --workspace w "text"',
        ):
            decision = hook_pretool(self._payload(cmd), store)
            assert decision.get("hookSpecificOutput", {}).get(
                "permissionDecision"
            ) == "deny", cmd

    def test_sanctioned_and_benign_commands_pass(self, store):
        for cmd in (
            "python3 cmux-fleet.py send --lanes cm --prompt hi",
            "~/.claude/skills/cmux-orchestrate/cmux-fleet.py send --lanes cm",
            "cmux read-screen --workspace w --surface s",
            "cmux list",
            "cmux send-key surface:314 enter",
            "echo cmux send is a string",
        ):
            assert hook_pretool(self._payload(cmd), store) == {}, cmd

    def test_non_bash_tool_ignored(self, store):
        assert hook_pretool({"tool_name": "Edit", "tool_input": {}}, store) == {}

    def test_unparseable_quoting_passes_cooperatively(self, store):
        # gate is drift-prevention, not a sandbox; conformance backstops
        assert hook_pretool(self._payload('cmux send "unclosed'), store) == {}

    def test_classifier_is_pure(self):
        assert classify_dispatch_command("git status") is None
        assert classify_dispatch_command("cmux send x y") is not None


class TestSessionStartHook:
    def test_injects_brief_and_wip(self, store):
        decision = hook_session_start({}, store)
        context = decision["hookSpecificOutput"]["additionalContext"]
        assert "orch brief" in context
        assert "wip" in context

    def test_no_store_is_inert(self):
        assert hook_session_start({}, None) == {}

    def test_corrupt_store_reports_in_context(self, store):
        store.graph_path.write_text("{torn")
        decision = hook_session_start({}, store)
        context = decision["hookSpecificOutput"]["additionalContext"]
        assert "unreadable" in context


class TestHooksJson:
    def test_wires_exactly_the_orchestrator_events(self):
        payload = json.loads((SKILL_DIR / "hooks" / "hooks.json").read_text())
        hooks = payload["hooks"]
        assert set(hooks) == {"SessionStart", "Stop", "PreToolUse"}
        assert "SubagentStop" not in hooks
        for event, entries in hooks.items():
            for entry in entries:
                for hook in entry["hooks"]:
                    assert "${CLAUDE_PLUGIN_ROOT}" in hook["command"]
                    assert "bin/orch" in hook["command"]
        assert hooks["PreToolUse"][0]["matcher"] == "Bash"


class TestCliSeam:
    def test_hook_stop_verb_reads_env_store(self, store, monkeypatch, capsys):
        monkeypatch.setenv("ORCH_STORE", str(store.root))
        monkeypatch.setattr("sys.stdin", io.StringIO("{}"))
        rc = cli.main(["hook", "stop"])
        assert rc == 0
        decision = json.loads(capsys.readouterr().out)
        assert decision["decision"] == "block"

    def test_hook_without_env_store_is_inert(self, monkeypatch, capsys):
        monkeypatch.delenv("ORCH_STORE", raising=False)
        monkeypatch.setattr("sys.stdin", io.StringIO("{}"))
        rc = cli.main(["hook", "stop"])
        assert rc == 0
        assert json.loads(capsys.readouterr().out) == {}
