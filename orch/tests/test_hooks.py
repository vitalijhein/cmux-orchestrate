"""Claude Code hook adapters: pure functions from stdin payload + store
to decision JSON (self-steering U7/U8).

Fail-closed where it matters: an unreadable store BLOCKS the stop with a
diagnostic; a missing ORCH_STORE leaves the hook inert (a session
without a configured program is not an orchestrator session).
"""

import io
import json
import os
from pathlib import Path
import signal
import subprocess
import time

import pytest

from orch import cli
from orch.capture import capture_dispatch_attempted, reconcile_dispatch
from orch.dispatch_policy import DispatchPolicy
from orch.graph import pause, spawn
from orch.hooks import (
    classify_dispatch_command,
    hook_lane_stop,
    hook_pretool,
    hook_session_start,
    hook_stop,
)
from orch.lifecycle import NodeState
from orch.leases import prepare_execution_lease, record_worker_claim
from orch.session_bindings import bind_worker_session
from orch.store import Store

SKILL_DIR = Path(__file__).resolve().parents[2]


@pytest.fixture
def store(tmp_path) -> Store:
    s = Store.init("proj", root_base=tmp_path / "orchestrate")
    spawn(s, "n1", title="First", initial_state=NodeState.DISPATCHABLE)
    return s


@pytest.fixture
def worker_repository(tmp_path):
    repository = tmp_path / "worker-repository"
    repository.mkdir()
    subprocess.run(["git", "init", "-q", str(repository)], check=True)
    subprocess.run(
        ["git", "-C", str(repository), "config", "user.email", "hooks@test.invalid"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(repository), "config", "user.name", "Hook Tests"],
        check=True,
    )
    (repository / "tracked.txt").write_text("base\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repository), "add", "tracked.txt"], check=True)
    subprocess.run(["git", "-C", str(repository), "commit", "-qm", "base"], check=True)
    revision = subprocess.run(
        ["git", "-C", str(repository), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return repository, revision


def _prepare_worker(store, worker_repository, tmp_path, *, node="n1", lane="cm"):
    repository, revision = worker_repository
    lane_entry = {
        "workspace": "workspace:hooks",
        "surface": f"surface:{lane}",
        "pane": "",
        "role": "worker",
        "session": {"id": f"session-{lane}", "launch_id": f"launch-{lane}"},
        "execution": {
            "mode": "writable",
            "repository_root": str(repository),
            "worktree_root": str(tmp_path / "worker-checkouts"),
            "orch_executable": str(SKILL_DIR / "bin" / "orch"),
        },
    }
    return prepare_execution_lease(
        store,
        node=node,
        lane=lane,
        lane_entry=lane_entry,
        stage="impl",
        base_revision=revision,
        policy=DispatchPolicy(source_file_ceiling=5, browser_authority="deny"),
    )


def _worker_environ(store, lease):
    return {
        "ORCH_STORE": str(store.root),
        "ORCH_LEASE_ID": lease.lease_id,
        "ORCH_LANE": lease.lane,
        "ORCH_SESSION_ID": lease.session_id,
        "CMUX_WORKSPACE_ID": lease.workspace,
        "CMUX_SURFACE_ID": lease.surface,
    }


def _capture_and_claim_worker(store, lease, *, slice_nodes=None):
    capture_dispatch_attempted(
        store,
        node=lease.node,
        lane=lease.lane,
        prompt="p",
        stage=lease.stage,
        slice_nodes=slice_nodes,
        lease_id=lease.lease_id,
    )
    return record_worker_claim(
        store,
        node=lease.node,
        event_type="work_done",
        data={"stage": lease.stage},
        environ=_worker_environ(store, lease),
    )


def _bind_captured_worker(store, lease, tmp_path, monkeypatch):
    capture_dispatch_attempted(
        store,
        node=lease.node,
        lane=lease.lane,
        prompt="p",
        stage=lease.stage,
        lease_id=lease.lease_id,
    )
    environ = _worker_environ(store, lease) | {
        "ORCH_SESSION_BINDINGS_DIR": str(tmp_path / "session-bindings")
    }
    bind_worker_session(store, lease, environ=environ)
    for key, value in environ.items():
        monkeypatch.setenv(key, value)
    return environ


@pytest.fixture(autouse=True)
def _clear_role_env(monkeypatch):
    # Role env must not leak from the outer shell into orchestrator tests;
    # lane tests set ORCH_LANE explicitly after this clears it.
    monkeypatch.delenv("ORCH_LANE", raising=False)
    monkeypatch.delenv("ORCH_LANE_STOP", raising=False)
    monkeypatch.delenv("ORCH_DISPATCH_POLICY", raising=False)
    monkeypatch.delenv("CMUX_WORKSPACE_ID", raising=False)
    monkeypatch.delenv("CMUX_SURFACE_ID", raising=False)
    monkeypatch.setenv("ORCH_MASTER", "1")


class TestRoleGating:
    """Orchestrator hooks are inert in a lane session (ORCH_LANE set), so the
    two roles are mutually exclusive within the shared plugin hook set."""

    def test_loose_lane_marker_is_ordinary_on_stop(self, store, monkeypatch):
        monkeypatch.setenv("ORCH_LANE", "cm")
        assert hook_stop({}, store) == {}

    def test_loose_lane_marker_is_ordinary_on_session_start(self, store, monkeypatch):
        monkeypatch.setenv("ORCH_LANE", "cm")
        assert hook_session_start({}, store) == {}

    def test_loose_lane_marker_is_ordinary_on_pretool(self, store, monkeypatch):
        monkeypatch.setenv("ORCH_LANE", "cm")
        payload = {
            "tool_name": "Bash",
            "tool_input": {"command": 'cmux send --workspace w "x"'},
        }
        assert hook_pretool(payload, store) == {}

    def test_only_lane_stop_fires_in_lane_session(self, store, monkeypatch):
        # Real seam: ORCH_LANE set + an open unsatisfied dispatch -> the
        # orchestrator Stop is inert and only lane-stop blocks.
        capture_dispatch_attempted(
            store, node="n1", lane="cm", prompt="p", stage="impl"
        )
        monkeypatch.setenv("ORCH_LANE", "cm")
        assert hook_stop({}, store) == {}
        assert hook_lane_stop({}, store)["decision"] == "block"

    def test_orchestrator_hooks_require_explicit_master(self, store):
        assert hook_stop({}, store)["decision"] == "block"

    def test_ordinary_bound_repo_session_is_inert(self, store, monkeypatch):
        monkeypatch.delenv("ORCH_MASTER")
        payload = {
            "tool_name": "Bash",
            "tool_input": {"command": 'cmux send --workspace w "x"'},
        }
        assert hook_session_start({}, store) == {}
        assert hook_stop({}, store) == {}
        assert hook_pretool(payload, store) == {}

    def test_partial_worker_carrier_fails_closed(self, store, monkeypatch):
        monkeypatch.delenv("ORCH_MASTER")
        monkeypatch.setenv("ORCH_LANE", "cm")
        monkeypatch.setenv("ORCH_STORE", str(store.root))
        decision = hook_lane_stop({}, store)
        assert decision["decision"] == "block"
        assert "explicit worker role lacks" in decision["reason"]


class TestStopHook:
    def test_setup_mode_is_inert_before_configuration(self, store, monkeypatch):
        monkeypatch.setenv("ORCH_SETUP_MODE", "1")
        assert hook_stop({}, store) == {}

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
        assert "repair" in decision["reason"]

    def test_bound_authority_demands_conformance(self, store):
        from orch.tests.operator_helpers import approve_authority_bind

        approve_authority_bind(store, proof_report="docs/proof.md")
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

    def test_setup_mode_allows_only_fresh_corch_handoff(self, store, monkeypatch):
        monkeypatch.setenv("ORCH_SETUP_MODE", "1")
        session_id = "9476f70b-4dad-463e-bd6b-4092b1f6c7f6"
        command = (
            "cmux send --workspace workspace:84 --surface surface:398 "
            f'"/Users/example/.local/bin/corch --session-id {session_id} '
            "'Use the confirmed local routing and dispatch the approved wave.'\""
        )

        assert hook_pretool(self._payload(command), store) == {}

    @pytest.mark.parametrize(
        "sent",
        [
            "ordinary work prompt",
            "corch --setup --session-id 9476f70b-4dad-463e-bd6b-4092b1f6c7f6 prompt",
            "corch --session-id not-a-uuid prompt",
            "codex --model MiniMax-M3 prompt",
        ],
    )
    def test_setup_mode_still_denies_non_handoff_sends(self, store, monkeypatch, sent):
        monkeypatch.setenv("ORCH_SETUP_MODE", "1")
        decision = hook_pretool(
            self._payload(f'cmux send --workspace workspace:84 "{sent}"'), store
        )
        assert decision["hookSpecificOutput"]["permissionDecision"] == "deny"

    def test_raw_cmux_send_is_inert_without_binding(self):
        assert hook_pretool(self._payload('cmux send --workspace w "text"'), None) == {}

    def test_first_pretool_bootstraps_exact_worker_started_once(
        self, store, worker_repository, tmp_path, monkeypatch
    ):
        lease = _prepare_worker(store, worker_repository, tmp_path)
        _bind_captured_worker(store, lease, tmp_path, monkeypatch)
        payload = self._payload("git status --short")
        payload["cwd"] = str(lease.checkout_path)

        assert hook_pretool(payload, None) == {}
        assert hook_pretool(payload, None) == {}

        started = [
            event
            for event in store.project_node("n1").events
            if event.type == "dispatch_result"
            and (event.data or {}).get("outcome") == "worker_started"
        ]
        assert len(started) == 1
        assert started[0].data == {
            "lane": lease.lane,
            "attempt": lease.attempt,
            "outcome": "worker_started",
        }

    def test_pretool_stale_binding_cannot_acknowledge_newer_attempt(
        self, store, worker_repository, tmp_path, monkeypatch
    ):
        lease = _prepare_worker(store, worker_repository, tmp_path)
        _bind_captured_worker(store, lease, tmp_path, monkeypatch)
        capture_dispatch_attempted(
            store, node=lease.node, lane=lease.lane, prompt="newer"
        )

        decision = hook_pretool(self._payload("git status --short"), None)

        assert "stale" in decision["hookSpecificOutput"]["permissionDecisionReason"]
        assert not any(
            event.type == "dispatch_result"
            and (event.data or {}).get("outcome") == "worker_started"
            for event in store.project_node("n1").events
        )

    def test_pretool_terminal_binding_fails_closed_without_new_result(
        self, store, worker_repository, tmp_path, monkeypatch
    ):
        lease = _prepare_worker(store, worker_repository, tmp_path)
        _bind_captured_worker(store, lease, tmp_path, monkeypatch)
        reconcile_dispatch(
            store,
            node=lease.node,
            lane=lease.lane,
            attempt=lease.attempt,
            outcome="worker_terminal",
        )
        before = len(store.project_node("n1").events)

        decision = hook_pretool(self._payload("git status --short"), None)

        assert (
            "no active session binding"
            in decision["hookSpecificOutput"]["permissionDecisionReason"]
        )
        assert len(store.project_node("n1").events) == before

    def test_pretool_terminal_result_fails_closed_if_revocation_did_not_commit(
        self, store, worker_repository, tmp_path, monkeypatch
    ):
        lease = _prepare_worker(store, worker_repository, tmp_path)
        _bind_captured_worker(store, lease, tmp_path, monkeypatch)
        monkeypatch.setattr(
            "orch.capture._revoke_closed_dispatch_binding",
            lambda *args, **kwargs: (_ for _ in ()).throw(
                RuntimeError("revocation failed")
            ),
        )
        with pytest.raises(Exception, match="could not be revoked"):
            reconcile_dispatch(
                store,
                node=lease.node,
                lane=lease.lane,
                attempt=lease.attempt,
                outcome="worker_terminal",
            )
        before = len(store.project_node("n1").events)

        decision = hook_pretool(self._payload("git status --short"), None)

        assert (
            "already terminal"
            in decision["hookSpecificOutput"]["permissionDecisionReason"]
        )
        assert len(store.project_node("n1").events) == before

    def test_path_and_whitespace_variants_denied(self, store):
        for cmd in (
            '/opt/homebrew/bin/cmux  send --workspace w "text"',
            "FOO=bar cmux send-key surface:9 type hello",
            'env cmux send --workspace w "text"',
            'env -i cmux send --workspace w "text"',
            'command -- cmux send --workspace w "text"',
            'cd /tmp && cmux send --workspace w "text"',
            'true; cmux send --workspace w "text"',
            'true\ncmux send --workspace w "text"',
            'if true; then cmux send --workspace w "text"; fi',
            '! cmux send --workspace w "text"',
            'time cmux send --workspace w "text"',
            "bash -lc 'cmux send --workspace w text'",
            "env -S 'cmux send --workspace w text'",
            "env -S'cmux send --workspace w text'",
            "eval 'cmux send --workspace w text'",
            "echo `cmux send --workspace w text`",
            "echo $(cmux send --workspace w text)",
            "cat <(cmux send --workspace w text)",
            'bash -c "$ORCH_COMMAND"',
        ):
            decision = hook_pretool(self._payload(cmd), store)
            assert (
                decision.get("hookSpecificOutput", {}).get("permissionDecision")
                == "deny"
            ), cmd

    def test_sanctioned_and_benign_commands_pass(self, store):
        for cmd in (
            "cmux-fleet send --lanes cm --prompt hi",
            "/usr/local/bin/cmux-fleet send --lanes cm",
            "cmux read-screen --workspace w --surface s",
            "cmux list",
            "cmux send-key surface:314 enter",
            "echo cmux send is a string",
            "bash -c 'echo cmux send is a string'",
            "env -S 'echo cmux send is a string'",
            "echo 'literal `cmux send` documentation'",
            "echo 'literal $(cmux send) documentation'",
        ):
            assert hook_pretool(self._payload(cmd), store) == {}, cmd

    def test_non_bash_tool_ignored(self, store):
        assert hook_pretool({"tool_name": "Edit", "tool_input": {}}, store) == {}

    def test_unparseable_quoting_fails_closed(self, store):
        decision = hook_pretool(self._payload('cmux send "unclosed'), store)
        assert decision["hookSpecificOutput"]["permissionDecision"] == "deny"
        assert "parse" in decision["hookSpecificOutput"]["permissionDecisionReason"]

    @pytest.mark.parametrize(
        "tool_input",
        [None, [], [1], {"command": None}, {"command": 42}],
    )
    def test_malformed_bash_payload_fails_closed(self, store, tool_input):
        decision = hook_pretool({"tool_name": "Bash", "tool_input": tool_input}, store)
        assert decision["hookSpecificOutput"]["permissionDecision"] == "deny"
        assert "malformed" in decision["hookSpecificOutput"]["permissionDecisionReason"]

    def test_classifier_is_pure(self):
        assert classify_dispatch_command("git status") is None
        assert classify_dispatch_command("cmux send x y") is not None


class TestSessionStartHook:
    def test_setup_mode_injects_questions_first_guard(self, store, monkeypatch):
        monkeypatch.setenv("ORCH_SETUP_MODE", "1")
        decision = hook_session_start({}, store)
        context = decision["hookSpecificOutput"]["additionalContext"]
        assert "Do not inspect" in context
        assert "setup-cmux-orchestrator" in context
        assert "orch brief" not in context

    def test_injects_brief_and_wip(self, store):
        decision = hook_session_start({}, store)
        context = decision["hookSpecificOutput"]["additionalContext"]
        assert "orch brief" in context
        assert "wip" in context

    def test_injects_cheatsheet_and_skill_pointer(self, store):
        # The SessionStart brief guarantees the master sees the loop + the
        # pointer to the full skill every session (the read-guarantee mechanism).
        decision = hook_session_start({}, store)
        context = decision["hookSpecificOutput"]["additionalContext"]
        assert "MASTER LOOP" in context  # the injected cheat-sheet
        assert "/cmux-orchestrate:orch-master" in context  # full manual pointer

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
                    cmd = hook["command"]
                    assert "${CLAUDE_PLUGIN_ROOT:-" in cmd  # self-contained, no ../
                    # startup is one serialized wrapper; other events call orch
                    assert "bin/orch" in cmd or "scripts/session-start.sh" in cmd
        matcher = hooks["PreToolUse"][0]["matcher"]
        for tool in ("Bash", "Write", "Edit", "NotebookEdit", "WebFetch", "Computer"):
            assert tool in matcher
        assert "mcp__.*" in matcher

    def test_session_start_has_exactly_one_serialized_wrapper(self):
        hooks = json.loads((SKILL_DIR / "hooks" / "hooks.json").read_text())["hooks"]
        entries = hooks["SessionStart"]
        assert len(entries) == 1
        commands = [hook["command"] for hook in entries[0]["hooks"]]
        assert len(commands) == 1
        assert (
            "${CLAUDE_PLUGIN_ROOT:-${CODEX_PLUGIN_ROOT:-$HOME/.codex/plugins/cache/"
            in commands[0]
        )
        assert "test -x" in commands[0]
        assert "exit 2" in commands[0]
        assert 'exec "$root/scripts/session-start.sh"' in commands[0]

    def test_stop_and_pretool_registrations_remain_unchanged(self):
        hooks = json.loads((SKILL_DIR / "hooks" / "hooks.json").read_text())["hooks"]
        stop_commands = [hook["command"] for hook in hooks["Stop"][0]["hooks"]]
        assert [command.rsplit('exec "$root/bin/orch" ', 1)[1] for command in stop_commands] == [
            "hook stop",
            "hook lane-stop",
        ]
        assert hooks["PreToolUse"][0]["matcher"] == (
            "Bash|Write|Edit|MultiEdit|NotebookEdit|WebFetch|WebSearch|Computer|mcp__.*"
        )
        pretool = hooks["PreToolUse"][0]["hooks"][0]["command"]
        assert pretool.endswith('exec "$root/bin/orch" hook pretool')

    def test_codex_hook_fallback_executes_exact_cached_release(self, tmp_path):
        hooks = json.loads((SKILL_DIR / "hooks" / "hooks.json").read_text())["hooks"]
        command = hooks["Stop"][0]["hooks"][1]["command"]
        root = tmp_path / ".codex/plugins/cache/cmux-orchestrate/cmux-orchestrate/current"
        (root / "bin").mkdir(parents=True)
        target = root / "bin/orch"
        target.write_text("#!/bin/sh\nprintf '%s\\n' \"$*\"\n")
        target.chmod(0o755)
        env = {**os.environ, "HOME": str(tmp_path)}
        env.pop("CLAUDE_PLUGIN_ROOT", None)
        env.pop("CODEX_PLUGIN_ROOT", None)
        result = subprocess.run(
            ["/bin/sh", "-c", command], env=env, text=True, capture_output=True
        )
        assert result.returncode == 0
        assert result.stdout == "hook lane-stop\n"

    def test_missing_codex_hook_target_fails_loudly_not_127(self, tmp_path):
        hooks = json.loads((SKILL_DIR / "hooks" / "hooks.json").read_text())["hooks"]
        command = hooks["PreToolUse"][0]["hooks"][0]["command"]
        env = {**os.environ, "HOME": str(tmp_path)}
        env.pop("CLAUDE_PLUGIN_ROOT", None)
        env.pop("CODEX_PLUGIN_ROOT", None)
        result = subprocess.run(
            ["/bin/sh", "-c", command], env=env, text=True, capture_output=True
        )
        assert result.returncode == 2
        assert "cmux-orchestrate hook unavailable" in result.stderr
        assert "reinstall the enabled plugin" in result.stderr


def _fake_session_plugin(
    tmp_path: Path, *, bootstrap_exit: int = 0
) -> tuple[Path, Path, Path]:
    root = tmp_path / "plugin"
    scripts = root / "scripts"
    bin_dir = root / "bin"
    scripts.mkdir(parents=True)
    bin_dir.mkdir()
    trace = tmp_path / "trace"
    payload = tmp_path / "payload"
    bootstrap = scripts / "bootstrap-venv.sh"
    bootstrap.write_text(
        "#!/bin/sh\n"
        "if IFS= read -r consumed; then "
        "printf 'bootstrap-consumed:%s\\n' \"$consumed\" "
        '>>"$ORCH_TEST_TRACE"; fi\n'
        "printf 'bootstrap:%s:%s\\n' \"$CLAUDE_PLUGIN_ROOT\""
        ' "$CLAUDE_PLUGIN_DATA" >>"$ORCH_TEST_TRACE"\n'
        + ("echo 'synthetic bootstrap failure' >&2\n" if bootstrap_exit else "")
        + f"exit {bootstrap_exit}\n",
        encoding="utf-8",
    )
    bootstrap.chmod(0o755)
    orch = bin_dir / "orch"
    orch.write_text(
        "#!/bin/sh\n"
        'printf \'orch:%s:%s:%s:%s\\n\' "$1" "$2"'
        ' "$CLAUDE_SESSION_ID" "$ORCH_STORE" >>"$ORCH_TEST_TRACE"\n'
        'cat >"$ORCH_TEST_PAYLOAD"\n'
        'printf \'{"hook":"ok"}\\n\'\n',
        encoding="utf-8",
    )
    orch.chmod(0o755)
    return root, trace, payload


class TestSessionStartWrapper:
    def _env(self, root: Path, trace: Path, payload: Path) -> dict[str, str]:
        env = os.environ.copy()
        env.update(
            {
                "CLAUDE_PLUGIN_ROOT": str(root),
                "CLAUDE_PLUGIN_DATA": str(root.parent / "plugin-data"),
                "CLAUDE_SESSION_ID": "session-u2",
                "ORCH_STORE": str(root.parent / "store"),
                "ORCH_TEST_TRACE": str(trace),
                "ORCH_TEST_PAYLOAD": str(payload),
            }
        )
        return env

    def test_bootstrap_precedes_orch_and_payload_and_env_are_preserved(self, tmp_path):
        root, trace, captured = _fake_session_plugin(tmp_path)
        original = b' \t{"cwd":"/tmp/project","note":"bytes"}\r\n'
        result = subprocess.run(
            [str(SKILL_DIR / "scripts" / "session-start.sh")],
            input=original,
            capture_output=True,
            env=self._env(root, trace, captured),
            timeout=10,
        )

        assert result.returncode == 0, result.stderr.decode()
        assert captured.read_bytes() == original
        assert trace.read_text(encoding="utf-8").splitlines() == [
            f"bootstrap:{root}:{root.parent / 'plugin-data'}",
            f"orch:analysis-tools:status:session-u2:{root.parent / 'store'}",
            f"orch:hook:session-start:session-u2:{root.parent / 'store'}",
        ]
        assert json.loads(result.stdout) == {"hook": "ok"}

    def test_bootstrap_failure_never_invokes_orch_and_is_actionable(self, tmp_path):
        root, trace, captured = _fake_session_plugin(tmp_path, bootstrap_exit=23)
        result = subprocess.run(
            [str(SKILL_DIR / "scripts" / "session-start.sh")],
            input=b'{"cwd":"/tmp/project"}\n',
            capture_output=True,
            env=self._env(root, trace, captured),
            timeout=10,
        )

        assert result.returncode == 23
        assert not captured.exists(), (
            "orch must not receive stdin after failed readiness"
        )
        assert trace.read_text(encoding="utf-8").splitlines() == [
            f"bootstrap:{root}:{root.parent / 'plugin-data'}"
        ]
        diagnostic = result.stderr.decode()
        assert "synthetic bootstrap failure" in diagnostic
        assert "session-start" in diagnostic
        assert "retry" in diagnostic.lower()

    def test_termination_is_forwarded_and_waits_for_bootstrap(self, tmp_path):
        root, trace, captured = _fake_session_plugin(tmp_path)
        bootstrap = root / "scripts" / "bootstrap-venv.sh"
        child_pid_path = tmp_path / "bootstrap-child.pid"
        bootstrap.write_text(
            "#!/bin/sh\n"
            "sleep 30 &\n"
            "child=$!\n"
            'printf \'%s\\n\' "$child" >"$ORCH_TEST_CHILD_PID"\n'
            'trap \'kill -TERM "$child" 2>/dev/null; '
            'wait "$child" 2>/dev/null; exit 143\' TERM\n'
            'wait "$child"\n',
            encoding="utf-8",
        )
        bootstrap.chmod(0o755)
        env = self._env(root, trace, captured)
        env["ORCH_TEST_CHILD_PID"] = str(child_pid_path)
        wrapper = subprocess.Popen(
            [str(SKILL_DIR / "scripts" / "session-start.sh")],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        deadline = time.monotonic() + 5
        while not child_pid_path.is_file():
            assert time.monotonic() < deadline
            time.sleep(0.01)

        wrapper.terminate()
        wrapper.communicate(timeout=5)
        child_pid = int(child_pid_path.read_text().strip())

        assert wrapper.returncode == 143
        with pytest.raises(ProcessLookupError):
            os.kill(child_pid, 0)
        assert not captured.exists()

    @pytest.mark.parametrize(
        ("signum", "name"),
        [
            (signal.SIGHUP, "HUP"),
            (signal.SIGINT, "INT"),
            (signal.SIGQUIT, "QUIT"),
            (signal.SIGTERM, "TERM"),
        ],
    )
    def test_signal_identity_and_status_are_forwarded(self, tmp_path, signum, name):
        root, trace, captured = _fake_session_plugin(tmp_path)
        bootstrap = root / "scripts" / "bootstrap-venv.sh"
        ready = tmp_path / "bootstrap-ready"
        received = tmp_path / "bootstrap-signal"
        child_pid_path = tmp_path / "bootstrap-child.pid"
        bootstrap.write_text(
            "#!/bin/sh\n"
            "child=\n"
            'finish() { printf \'%s\' "$1" >"$ORCH_TEST_SIGNAL_RECEIVED"; '
            'kill -TERM "$child" 2>/dev/null || true; '
            'wait "$child" 2>/dev/null || true; exit "$2"; }\n'
            "trap 'finish HUP 129' HUP\n"
            "trap 'finish INT 130' INT\n"
            "trap 'finish QUIT 131' QUIT\n"
            "trap 'finish TERM 143' TERM\n"
            "sleep 30 &\n"
            "child=$!\n"
            'printf \'%s\' "$child" >"$ORCH_TEST_SIGNAL_CHILD"\n'
            'printf ready >"$ORCH_TEST_SIGNAL_READY"\n'
            'wait "$child"\n',
            encoding="utf-8",
        )
        bootstrap.chmod(0o755)
        env = self._env(root, trace, captured)
        env.update(
            {
                "ORCH_TEST_SIGNAL_READY": str(ready),
                "ORCH_TEST_SIGNAL_RECEIVED": str(received),
                "ORCH_TEST_SIGNAL_CHILD": str(child_pid_path),
            }
        )
        wrapper = subprocess.Popen(
            [str(SKILL_DIR / "scripts" / "session-start.sh")],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            start_new_session=True,
        )
        try:
            deadline = time.monotonic() + 5
            while not ready.is_file() or not child_pid_path.is_file():
                assert time.monotonic() < deadline
                time.sleep(0.01)

            wrapper.send_signal(signum)
            wrapper.communicate(timeout=5)

            assert wrapper.returncode == 128 + signum
            assert received.read_text(encoding="utf-8") == name
            assert not captured.exists()
            child_pid = int(child_pid_path.read_text(encoding="utf-8"))
            with pytest.raises(ProcessLookupError):
                os.kill(child_pid, 0)
        finally:
            # The private process group makes failure and timeout cleanup
            # deterministic for the wrapper, bootstrap, and fake sleeper.
            try:
                os.killpg(wrapper.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            if wrapper.poll() is None:
                wrapper.communicate(timeout=2)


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


class TestLaneStopHook:
    @pytest.fixture(autouse=True)
    def _unit_lane_identity(self, monkeypatch):
        # These tests exercise the lane evidence reducer in isolation. Runtime
        # carrier validation has dedicated role-gating coverage above.
        monkeypatch.setattr(
            "orch.hooks._runtime_worker_binding", lambda: (None, None, None)
        )

    def _slice_dispatch(self, store, lane, nodes):
        for node in nodes:
            capture_dispatch_attempted(
                store, node=node, lane=lane, prompt="p", slice_nodes=list(nodes)
            )

    def test_startable_in_slice_node_blocks_with_node_named(self, store, monkeypatch):
        spawn(store, "n2", initial_state=NodeState.DISPATCHABLE)
        self._slice_dispatch(store, "cm", ["n1", "n2"])
        monkeypatch.setenv("ORCH_LANE", "cm")
        decision = hook_lane_stop({}, store)
        assert decision["decision"] == "block"
        assert "n1" in decision["reason"]

    def test_exhausted_slice_allows_stop(
        self, store, monkeypatch, worker_repository, tmp_path
    ):
        from orch.stages import assign_template, stage_complete

        assign_template(store, "n1", "tier1-impl")
        lease = _prepare_worker(store, worker_repository, tmp_path)
        _capture_and_claim_worker(store, lease, slice_nodes=["n1"])
        stage_complete(store, "n1", "impl")
        monkeypatch.setenv("ORCH_LANE", "cm")
        assert hook_lane_stop({}, store) == {}

    def test_missing_lane_env_is_silently_inert(self, store, monkeypatch):
        monkeypatch.delenv("ORCH_LANE", raising=False)
        assert hook_lane_stop({}, store) == {}

    def test_lane_token_without_dispatch_is_loud_inert(
        self, store, monkeypatch, capsys
    ):
        # end-to-end token identity: dispatch captured under 'cm', a hook
        # running as surface number '241' must not act on that slice
        self._slice_dispatch(store, "cm", ["n1"])
        monkeypatch.setenv("ORCH_LANE", "241")
        assert hook_lane_stop({}, store) == {}
        assert "241" in capsys.readouterr().err

    def test_no_store_is_inert(self, monkeypatch):
        monkeypatch.setenv("ORCH_LANE", "cm")
        assert hook_lane_stop({}, None) == {}

    def test_silent_walk_away_with_claim_blocks_on_missing_evidence(
        self, store, monkeypatch, worker_repository, tmp_path
    ):
        # The real worker producer records a claim but no stage-completion.
        # The evidence gate must block and name what to record (F3).
        lease = _prepare_worker(store, worker_repository, tmp_path)
        _capture_and_claim_worker(store, lease)
        monkeypatch.setenv("ORCH_LANE", "cm")
        decision = hook_lane_stop({}, store)
        assert decision["decision"] == "block"
        assert "n1" in decision["reason"]
        assert "stage complete" in decision["reason"]
        assert "lane-outcome" in decision["reason"]

    def test_stage_complete_through_real_seam_allows(
        self, store, monkeypatch, worker_repository, tmp_path
    ):
        # Real producer -> real gate: lease-bound capture and worker claim +
        # evidence-gated stage_complete let the hook allow the stop (F1, AE1).
        from orch.stages import assign_template, stage_complete

        assign_template(store, "n1", "tier1-impl")
        lease = _prepare_worker(store, worker_repository, tmp_path)
        _capture_and_claim_worker(store, lease)
        stage_complete(store, "n1", "impl")
        monkeypatch.setenv("ORCH_LANE", "cm")
        assert hook_lane_stop({}, store) == {}

    def test_non_completion_through_real_seam_allows(self, store, monkeypatch):
        # F2, AE2: an explicit lane_outcome lets the lane stop.
        from orch.capture import record_lane_outcome

        capture_dispatch_attempted(
            store, node="n1", lane="cm", prompt="p", stage="impl"
        )
        record_lane_outcome(store, node="n1", outcome="blocked", reason="waiting on cy")
        monkeypatch.setenv("ORCH_LANE", "cm")
        assert hook_lane_stop({}, store) == {}

    def test_env_override_forces_stop_with_loud_log(self, store, monkeypatch, capsys):
        # AE6, R4: ORCH_LANE_STOP=force allows an unsatisfied lane to stop.
        capture_dispatch_attempted(
            store, node="n1", lane="cm", prompt="p", stage="impl"
        )
        monkeypatch.setenv("ORCH_LANE", "cm")
        monkeypatch.setenv("ORCH_LANE_STOP", "force")
        assert hook_lane_stop({}, store) == {}
        assert "force" in capsys.readouterr().err.lower()

    def test_accounted_dispatch_still_pulls_next_slice_node(
        self, store, monkeypatch, worker_repository, tmp_path
    ):
        # The evidence gate does not swallow the pull: n1 accounted, but the
        # slice still has a startable n2 -> block on n2 (existing U8 pull).
        from orch.stages import assign_template, stage_complete

        spawn(store, "n2", initial_state=NodeState.DISPATCHABLE)
        assign_template(store, "n1", "tier1-impl")
        lease = _prepare_worker(store, worker_repository, tmp_path)
        _capture_and_claim_worker(store, lease, slice_nodes=["n1", "n2"])
        stage_complete(store, "n1", "impl")
        monkeypatch.setenv("ORCH_LANE", "cm")
        decision = hook_lane_stop({}, store)
        assert decision["decision"] == "block"
        assert "n2" in decision["reason"]
        assert "startable node" in decision["reason"]

    def test_cli_lane_stop_blocks_on_missing_evidence(self, store, monkeypatch, capsys):
        # AE3 through the CLI seam.
        capture_dispatch_attempted(
            store, node="n1", lane="cm", prompt="p", stage="impl"
        )
        monkeypatch.setenv("ORCH_STORE", str(store.root))
        monkeypatch.setenv("ORCH_LANE", "cm")
        monkeypatch.setattr("sys.stdin", io.StringIO("{}"))
        rc = cli.main(["hook", "lane-stop"])
        assert rc == 0
        decision = json.loads(capsys.readouterr().out)
        assert decision["decision"] == "block"
        assert "stage complete" in decision["reason"]

    def test_stageless_open_dispatch_warns_loudly(self, store, monkeypatch, capsys):
        # An unstaged open dispatch cannot be enforced (fail-safe allow) but
        # must not fall silently inert -- the hook says so loudly.
        capture_dispatch_attempted(store, node="n1", lane="cm", prompt="p")  # no stage
        monkeypatch.setenv("ORCH_LANE", "cm")
        hook_lane_stop({}, store)
        err = capsys.readouterr().err
        assert "no dispatch stage" in err
        assert "n1" in err


class TestConsolidatedHooks:
    """The lane-stop hook ships in the single plugin hook set, not a separate
    lane-hooks sub-plugin (U2). Enabling/disabling the one plugin arms/disarms
    every hook."""

    def _stop_commands(self):
        hooks = json.loads((SKILL_DIR / "hooks" / "hooks.json").read_text())["hooks"]
        return [h["command"] for h in hooks["Stop"][0]["hooks"]]

    def test_stop_event_carries_both_orchestrator_and_lane_commands(self):
        commands = self._stop_commands()
        assert any("hook stop" in c for c in commands)
        assert any("hook lane-stop" in c for c in commands)

    def test_lane_stop_command_carries_no_hardcoded_store(self):
        # The store binding is resolved layered + directory-scoped by the CLI
        # (env > project .orchestration > machine default > inert), NOT baked
        # into the command. A hardcoded store default here would defeat
        # isolation: every plugin-enabled session would resolve to that store.
        lane = next(c for c in self._stop_commands() if "hook lane-stop" in c)
        assert "${CLAUDE_PLUGIN_ROOT:-" in lane and "/bin/orch" in lane
        assert "../orch-cli" not in lane  # the sub-plugin path hack is gone
        assert "ORCH_STORE=" not in lane and "orchestrate/tct" not in lane

    def test_no_separate_lane_hooks_plugin_remains(self):
        assert not (SKILL_DIR / "lane-hooks").exists()


class TestHookStoreOpenResilience:
    """A misconfigured ORCH_STORE must not brick Bash or trap lanes (U7 fix)."""

    def test_pretool_ignores_broken_store_and_still_gates(
        self, tmp_path, monkeypatch, capsys
    ):
        monkeypatch.setenv("ORCH_STORE", str(tmp_path / "nonexistent"))
        monkeypatch.setattr(
            "sys.stdin",
            io.StringIO(
                json.dumps(
                    {
                        "tool_name": "Bash",
                        "tool_input": {"command": 'cmux send --workspace w "x"'},
                    }
                )
            ),
        )
        rc = cli.main(["hook", "pretool"])
        assert rc == 0
        decision = json.loads(capsys.readouterr().out)
        assert decision["hookSpecificOutput"]["permissionDecision"] == "deny"

    def test_stop_blocks_when_store_cannot_open(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("ORCH_STORE", str(tmp_path / "nonexistent"))
        monkeypatch.setattr("sys.stdin", io.StringIO("{}"))
        rc = cli.main(["hook", "stop"])
        assert rc == 0
        decision = json.loads(capsys.readouterr().out)
        assert decision["decision"] == "block"
        assert "could not be resolved" in decision["reason"]

    def test_lane_stop_rejects_incomplete_worker_carrier_before_store_open(
        self, tmp_path, monkeypatch, capsys
    ):
        monkeypatch.setenv("ORCH_STORE", str(tmp_path / "nonexistent"))
        monkeypatch.setenv("ORCH_LANE", "cm")
        monkeypatch.setattr("sys.stdin", io.StringIO("{}"))
        rc = cli.main(["hook", "lane-stop"])
        assert rc == 0
        decision = json.loads(capsys.readouterr().out)
        assert decision["decision"] == "block"
        assert "explicit worker role lacks" in decision["reason"]

    def test_orchestrator_stop_rejects_incomplete_lane_when_store_cannot_open(
        self, tmp_path, monkeypatch, capsys
    ):
        # The orchestrator Stop's fail-closed store-open block is role-gated in
        # _cmd_hook: a lane session (ORCH_LANE set) on a torn store must NOT be
        # blocked on an orchestrator liveness concern -- it falls to store=None
        # and hook_stop's role guard returns inert.
        monkeypatch.setenv("ORCH_STORE", str(tmp_path / "nonexistent"))
        monkeypatch.setenv("ORCH_LANE", "cm")
        monkeypatch.setattr("sys.stdin", io.StringIO("{}"))
        rc = cli.main(["hook", "stop"])
        assert rc == 0
        decision = json.loads(capsys.readouterr().out)
        assert decision["decision"] == "block"
        assert "explicit worker role lacks" in decision["reason"]

    def test_orchestrator_stop_still_blocks_without_lane_when_store_cannot_open(
        self, tmp_path, monkeypatch, capsys
    ):
        # Regression guard: with no ORCH_LANE the orchestrator Stop still
        # fail-closes on a torn store (the gate did not weaken the real path).
        monkeypatch.setenv("ORCH_STORE", str(tmp_path / "nonexistent"))
        monkeypatch.setattr("sys.stdin", io.StringIO("{}"))
        rc = cli.main(["hook", "stop"])
        assert rc == 0
        decision = json.loads(capsys.readouterr().out)
        assert decision["decision"] == "block"
        assert "could not be resolved" in decision["reason"]

    def test_malformed_stdin_does_not_crash(self, store, monkeypatch, capsys):
        monkeypatch.setenv("ORCH_STORE", str(store.root))
        monkeypatch.setattr("sys.stdin", io.StringIO("{not json"))
        rc = cli.main(["hook", "pretool"])
        assert rc == 0
        decision = json.loads(capsys.readouterr().out)
        output = decision["hookSpecificOutput"]
        assert output["hookEventName"] == "PreToolUse"
        assert output["permissionDecision"] == "deny"
        assert "malformed" in output["permissionDecisionReason"]

    @pytest.mark.parametrize(
        "payload",
        [
            "[]",
            "{}",
            json.dumps({"tool_name": "Bash", "tool_input": []}),
            json.dumps({"tool_name": "Bash", "tool_input": {"command": 42}}),
        ],
    )
    def test_pretool_invalid_shapes_fail_closed_with_valid_decision(
        self, store, monkeypatch, capsys, payload
    ):
        monkeypatch.setenv("ORCH_STORE", str(store.root))
        monkeypatch.setattr("sys.stdin", io.StringIO(payload))

        rc = cli.main(["hook", "pretool"])

        assert rc == 0
        output = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
        assert output["hookEventName"] == "PreToolUse"
        assert output["permissionDecision"] == "deny"

    @pytest.mark.parametrize(
        ("event", "decision_path", "expected"),
        [
            ("pretool", ("hookSpecificOutput", "permissionDecision"), "deny"),
            ("stop", ("decision",), "block"),
            ("lane-stop", ("decision",), "block"),
            (
                "session-start",
                ("hookSpecificOutput", "hookEventName"),
                "SessionStart",
            ),
        ],
    )
    def test_every_hook_event_returns_valid_fail_closed_nonobject_decision(
        self, monkeypatch, capsys, event, decision_path, expected
    ):
        monkeypatch.setattr("sys.stdin", io.StringIO("[]"))

        rc = cli.main(["hook", event])

        assert rc == 0
        decision = json.loads(capsys.readouterr().out)
        value = decision
        for key in decision_path:
            value = value[key]
        assert value == expected


class TestPretoolNudgeBoundary:
    def _payload(self, command):
        return {"tool_name": "Bash", "tool_input": {"command": command}}

    def test_bare_send_key_enter_passes(self, store):
        assert hook_pretool(self._payload("cmux send-key surface:9 enter"), store) == {}

    def test_send_key_carrying_text_before_enter_is_denied(self, store):
        # `send-key <t> type <text> enter` is a real dispatch, not the nudge
        decision = hook_pretool(
            self._payload("cmux send-key surface:9 type hello enter"), store
        )
        assert decision["hookSpecificOutput"]["permissionDecision"] == "deny"


class TestCapacityGate:
    """Stop hook blocks only when there is free lane capacity (config-driven)."""

    def _set_max(self, store, n):
        from orch.config import set_config_value

        set_config_value(store, "max_lanes", str(n))

    def _observe(self, store, *, observed_at=None, schema_version=2, **lanes):
        path = store.root / "runtime" / "fleet-observation.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "schema_version": schema_version,
                    "observed_at": time.time(),
                    "lanes": (
                        {
                            lane: {
                                "state": state,
                                "observed_at": (
                                    time.time() if observed_at is None else observed_at
                                ),
                            }
                            for lane, state in lanes.items()
                        }
                        if schema_version == 2
                        else lanes
                    ),
                }
            ),
            encoding="utf-8",
        )

    def test_blocks_when_free_capacity_exists(self, store):
        self._set_max(store, 5)
        spawn(store, "n2", initial_state=NodeState.DISPATCHABLE)
        capture_dispatch_attempted(store, node="n1", lane="cm", prompt="p")
        decision = hook_stop({}, store)
        assert decision["decision"] == "block"
        assert "free capacity" in decision["reason"]
        assert "n2" in decision["reason"]

    def test_allows_idle_when_full_and_all_fresh(self, store):
        self._set_max(store, 1)
        spawn(store, "n2", initial_state=NodeState.DISPATCHABLE)
        capture_dispatch_attempted(store, node="n1", lane="cm", prompt="p")
        self._observe(store, cm="working")
        # 1 lane busy (fresh), cap 1, n2 queued but no free lane -> idle ok
        assert hook_stop({}, store) == {}

    def test_refuses_legacy_observation_without_per_lane_freshness(self, store):
        self._set_max(store, 1)
        spawn(store, "n2", initial_state=NodeState.DISPATCHABLE)
        capture_dispatch_attempted(store, node="n1", lane="cm", prompt="p")
        self._observe(store, schema_version=1, cm="working")

        decision = hook_stop({}, store)

        assert decision["decision"] == "block"
        assert "without a fresh physical fleet observation" in decision["reason"]

    def test_blocks_when_store_is_full_but_physical_lane_is_idle(self, store):
        self._set_max(store, 1)
        spawn(store, "n2", initial_state=NodeState.DISPATCHABLE)
        capture_dispatch_attempted(store, node="n1", lane="cm", prompt="p")
        self._observe(store, cm="idle")

        decision = hook_stop({}, store)

        assert decision["decision"] == "block"
        assert "idle lane(s) cm" in decision["reason"]
        assert "stale occupancy" in decision["reason"]

    def test_blocks_when_store_is_full_without_fresh_physical_observation(self, store):
        self._set_max(store, 1)
        spawn(store, "n2", initial_state=NodeState.DISPATCHABLE)
        capture_dispatch_attempted(store, node="n1", lane="cm", prompt="p")

        decision = hook_stop({}, store)

        assert decision["decision"] == "block"
        assert "without a fresh physical fleet observation" in decision["reason"]

    def test_blocks_when_observation_omits_an_occupied_lane(self, store):
        self._set_max(store, 1)
        spawn(store, "n2", initial_state=NodeState.DISPATCHABLE)
        capture_dispatch_attempted(store, node="n1", lane="cm", prompt="p")
        self._observe(store)

        decision = hook_stop({}, store)

        assert decision["decision"] == "block"
        assert "without a fresh physical fleet observation" in decision["reason"]

    @pytest.mark.parametrize(
        ("state", "observed_at"),
        [
            ("unknown", None),
            ("working", 0.0),
            ("working", "future"),
        ],
    )
    def test_refuses_unknown_stale_or_future_per_lane_observation(
        self, store, monkeypatch, state, observed_at
    ):
        self._set_max(store, 1)
        spawn(store, "n2", initial_state=NodeState.DISPATCHABLE)
        capture_dispatch_attempted(store, node="n1", lane="cm", prompt="p")
        now = 10_000.0
        monkeypatch.setattr("orch.hooks.time.time", lambda: now)
        timestamp = (
            now
            if observed_at is None
            else now + 1
            if observed_at == "future"
            else observed_at
        )
        self._observe(
            store,
            schema_version=2,
            observed_at=timestamp,
            cm=state,
        )

        decision = hook_stop({}, store)

        assert decision["decision"] == "block"
        assert "without a fresh physical fleet observation" in decision["reason"]

    def test_blocks_to_investigate_when_full_but_stale(self, store, monkeypatch):
        from orch.capture import reconcile_dispatch

        self._set_max(store, 1)
        spawn(store, "n2", initial_state=NodeState.DISPATCHABLE)
        old = "2020-01-01T00:00:00.000000Z"
        monkeypatch.setattr("orch.store.now_ts", lambda: old)
        capture_dispatch_attempted(store, node="n1", lane="cm", prompt="p")
        reconcile_dispatch(
            store,
            node="n1",
            lane="cm",
            attempt=1,
            outcome="WORKING",
        )
        self._observe(store, cm="working")
        decision = hook_stop({}, store)
        assert decision["decision"] == "block"
        assert "stale bound" in decision["reason"]
        assert "sweep" in decision["reason"].lower()
