"""Dispatch-policy enforcement at the Claude PreToolUse production seam."""

from __future__ import annotations

import io
import json
from dataclasses import replace
from pathlib import Path
import subprocess

import pytest

from orch import cli
from orch.capture import capture_dispatch_attempted
from orch.dispatch_policy import DispatchPolicy
from orch.graph import spawn
from orch.hooks import hook_pretool, hook_session_start, hook_stop
from orch.leases import ExecutionLease, prepare_execution_lease
from orch.lifecycle import NodeState
from orch.session_bindings import bind_worker_session
from orch.store import Store


ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _clear_runtime_binding_env(monkeypatch):
    for key in (
        "CMUX_WORKSPACE_ID",
        "CMUX_SURFACE_ID",
        "ORCH_SESSION_BINDINGS_DIR",
        "ORCH_STORE",
        "ORCH_LEASE_ID",
        "ORCH_LANE",
        "ORCH_SESSION_ID",
        "ORCH_DISPATCH_POLICY",
    ):
        monkeypatch.delenv(key, raising=False)


def _policy(tmp_path, **updates) -> DispatchPolicy:
    checkout = tmp_path / "checkout"
    checkout.mkdir(exist_ok=True)
    payload = {
        "source_file_ceiling": 3,
        "generated_artifact_treatment": "count",
        "permitted_checkout_paths": [str(checkout)],
        "browser_authority": "deny",
        "local_renderer_authority": ["render-doc"],
    }
    payload.update(updates)
    return DispatchPolicy.from_mapping(payload)


def _bash(command: str, policy: DispatchPolicy) -> dict:
    return hook_pretool(
        {
            "tool_name": "Bash",
            "tool_input": {"command": command},
            "cwd": str(policy.permitted_checkout_paths[0]),
        },
        None,
        policy=policy,
    )


def _denied(decision: dict) -> str:
    output = decision["hookSpecificOutput"]
    assert output["permissionDecision"] == "deny"
    return output["permissionDecisionReason"]


def _bind_runtime_session(
    tmp_path, policy: DispatchPolicy
) -> tuple[dict[str, str], ExecutionLease]:
    store = Store.init("bound-worker", root_base=tmp_path / "orchestrate")
    checkout = policy.permitted_checkout_paths[0]
    subprocess.run(["git", "init", "-q", str(checkout)], check=True)
    subprocess.run(
        ["git", "-C", str(checkout), "config", "user.email", "policy@test.invalid"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(checkout), "config", "user.name", "Policy Tests"],
        check=True,
    )
    (checkout / "tracked.txt").write_text("base\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(checkout), "add", "tracked.txt"], check=True)
    subprocess.run(
        ["git", "-C", str(checkout), "commit", "-qm", "base"], check=True
    )
    revision = subprocess.run(
        ["git", "-C", str(checkout), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    spawn(store, "n1", initial_state=NodeState.DISPATCHABLE)
    lease = prepare_execution_lease(
        store,
        node="n1",
        lane="worker-1",
        lane_entry={
            "workspace": "workspace-1",
            "surface": "surface-1",
            "role": "worker",
            "session": {"id": "session-1", "launch_id": "launch-1"},
            "execution": {
                "mode": "writable",
                "repository_root": str(checkout),
                "worktree_root": str(tmp_path / "worker-checkouts"),
                "orch_executable": str(ROOT / "bin" / "orch"),
            },
        },
        stage="impl",
        base_revision=revision,
        policy=replace(policy, permitted_checkout_paths=()),
    )
    capture_dispatch_attempted(
        store,
        node=lease.node,
        lane=lease.lane,
        prompt="policy hook",
        stage=lease.stage,
        lease_id=lease.lease_id,
    )
    environ = {
        "ORCH_SESSION_BINDINGS_DIR": str(tmp_path / "session-bindings"),
        "CMUX_WORKSPACE_ID": lease.workspace,
        "CMUX_SURFACE_ID": lease.surface,
    }
    bind_worker_session(store, lease, environ=environ)
    return environ, lease


def test_plain_session_remains_inert_for_file_tool(tmp_path):
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": str(tmp_path / "outside.txt")},
        "cwd": str(tmp_path),
    }
    assert hook_pretool(payload, None) == {}


def test_plain_cmux_session_without_binding_remains_inert(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCH_SESSION_BINDINGS_DIR", str(tmp_path / "empty-bindings"))
    monkeypatch.setenv("CMUX_WORKSPACE_ID", "plain-workspace")
    monkeypatch.setenv("CMUX_SURFACE_ID", "plain-surface")
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": str(tmp_path / "outside.txt")},
        "cwd": str(tmp_path),
    }

    assert hook_pretool(payload, None) == {}


def test_cli_resolves_bound_policy_without_process_orch_environment(
    tmp_path, monkeypatch, capsys
):
    policy = _policy(tmp_path)
    environ, lease = _bind_runtime_session(tmp_path, policy)
    for key, value in environ.items():
        monkeypatch.setenv(key, value)
    for key in (
        "ORCH_STORE",
        "ORCH_LEASE_ID",
        "ORCH_LANE",
        "ORCH_SESSION_ID",
        "ORCH_DISPATCH_POLICY",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(
        "sys.stdin",
        io.StringIO(
            json.dumps(
                {
                    "tool_name": "Write",
                    "tool_input": {"file_path": str(tmp_path / "outside.txt")},
                    "cwd": str(lease.checkout_path),
                }
            )
        ),
    )

    assert cli.main(["hook", "pretool"]) == 0
    assert "outside permitted checkout" in _denied(
        json.loads(capsys.readouterr().out)
    )

    # The same registry entry owns role detection for the other hooks; the
    # already-running Claude process needs no injected ORCH_LANE.
    assert hook_stop({}, None) == {}
    assert hook_session_start({}, None) == {}


def test_file_mutation_inside_checkout_passes(tmp_path):
    policy = _policy(tmp_path)
    checkout = policy.permitted_checkout_paths[0]
    payload = {
        "tool_name": "Edit",
        "tool_input": {"file_path": str(checkout / "src.py")},
        "cwd": str(checkout),
    }
    assert hook_pretool(payload, None, policy=policy) == {}


def test_bound_hook_refuses_the_first_path_beyond_the_live_ceiling(
    tmp_path, monkeypatch
):
    policy = _policy(tmp_path, source_file_ceiling=1)
    environ, lease = _bind_runtime_session(tmp_path, policy)
    for key, value in environ.items():
        monkeypatch.setenv(key, value)
    checkout = lease.checkout_path
    (checkout / "first.py").write_text("first\n", encoding="utf-8")

    allowed = hook_pretool(
        {
            "tool_name": "Edit",
            "tool_input": {"file_path": str(checkout / "first.py")},
            "cwd": str(checkout),
        },
        None,
    )
    denied = hook_pretool(
        {
            "tool_name": "Write",
            "tool_input": {"file_path": str(checkout / "second.py")},
            "cwd": str(checkout),
        },
        None,
    )

    assert allowed == {}
    assert "source-file ceiling 1" in _denied(denied)


@pytest.mark.parametrize("tool_name", ["Write", "Edit", "MultiEdit", "NotebookEdit"])
def test_file_mutation_outside_or_unclassifiable_is_denied(
    tmp_path, tool_name
):
    policy = _policy(tmp_path)
    key = "notebook_path" if tool_name == "NotebookEdit" else "file_path"
    outside = hook_pretool(
        {
            "tool_name": tool_name,
            "tool_input": {key: str(tmp_path / "outside.txt")},
            "cwd": str(policy.permitted_checkout_paths[0]),
        },
        None,
        policy=policy,
    )
    missing = hook_pretool(
        {"tool_name": tool_name, "tool_input": {}, "cwd": str(tmp_path)},
        None,
        policy=policy,
    )
    assert "outside permitted checkout" in _denied(outside)
    assert "unclassifiable mutation" in _denied(missing)


@pytest.mark.parametrize(
    "tool_name",
    [
        "WebFetch",
        "Computer",
        "mcp__playwright__browser_navigate",
        "mcp__claude_in_chrome__computer",
    ],
)
def test_browser_tools_obey_authority(tmp_path, tool_name):
    denied = hook_pretool(
        {"tool_name": tool_name, "tool_input": {}},
        None,
        policy=_policy(tmp_path),
    )
    allowed = hook_pretool(
        {"tool_name": tool_name, "tool_input": {}},
        None,
        policy=_policy(tmp_path, browser_authority="allow"),
    )
    assert _denied(denied)
    assert allowed == {}


def test_lane_policy_still_denies_raw_dispatch(tmp_path, monkeypatch):
    policy = _policy(tmp_path)
    monkeypatch.setenv("ORCH_LANE", "worker-1")
    assert "cmux-fleet" in _denied(_bash("cmux send surface:1 hi", policy))


def test_bash_browser_and_named_renderer_authority(tmp_path):
    policy = _policy(tmp_path)
    assert _denied(_bash("playwright open https://example.com", policy))
    assert _bash("render-doc input.md", policy) == {}
    assert _denied(_bash("render-pdf input.md", policy))


@pytest.mark.parametrize(
    "command",
    [
        "env -S 'touch /tmp/outside-policy-file'",
        "env --split-string='touch /tmp/outside-policy-file'",
        "echo `touch /tmp/outside-policy-file`",
        "env -S 'playwright open https://example.com'",
        "env -S 'render-pdf input.md'",
        "sudo touch /tmp/outside-policy-file",
        "npx playwright open https://example.com",
        "python -m playwright open https://example.com",
    ],
)
def test_nested_wrapped_and_capability_bypasses_are_denied(tmp_path, command):
    assert _denied(_bash(command, _policy(tmp_path)))


def test_shell_cwd_change_cannot_rebase_mutation(tmp_path):
    policy = _policy(tmp_path)
    checkout = policy.permitted_checkout_paths[0]
    (checkout / "a").mkdir()
    decision = _bash(f"cd {checkout / 'a'} && touch ../../outside.txt", policy)
    assert "cwd-changing" in _denied(decision)


@pytest.mark.parametrize("operator", [">", ">>", "&>", "&>>", ">|", "<>", ">&"])
def test_output_redirections_outside_checkout_are_denied(
    tmp_path, operator
):
    policy = _policy(tmp_path)
    assert "outside permitted checkout" in _denied(
        _bash(f"printf x {operator} {tmp_path / 'outside.txt'}", policy)
    )


@pytest.mark.parametrize(
    "command",
    [
        "python -c 'open(\"/tmp/outside\", \"w\").write(\"x\")'",
        "perl -e 'open F,\">/tmp/outside\"'",
        "ruby -e 'File.write(\"/tmp/outside\", \"x\")'",
        "node --eval 'require(\"fs\").writeFileSync(\"/tmp/outside\",\"x\")'",
        "node -p'require(\"fs\").writeFileSync(\"/tmp/outside\",\"x\")'",
        "python -c'open(\"/tmp/outside\", \"w\")'",
        "uv run python -c 'open(\"/tmp/outside\", \"w\")'",
        "mystery-build --write-anywhere",
    ],
)
def test_opaque_executable_and_eval_forms_fail_closed(tmp_path, command):
    reason = _denied(_bash(command, _policy(tmp_path)))
    assert "unclassifiable mutation" in reason


@pytest.mark.parametrize(
    "command",
    [
        "dd if=/dev/zero of=/tmp/outside-policy-file bs=1 count=1",
        "sed -i.bak 's/a/b/' /tmp/outside-policy-file",
        "sed --in-place 's/a/b/' /tmp/outside-policy-file",
        "git -C /tmp status",
        "git -C/tmp status",
        "git --work-tree=/tmp status",
        "git clone https://example.invalid/repo /tmp/outside-clone",
        "git worktree add /tmp/outside-worktree topic",
        "pytest --basetemp=/tmp/outside-tests",
        "cargo build --target-dir /tmp/outside-target",
        "printf x > $UNCLASSIFIABLE_TARGET",
    ],
)
def test_explicit_outside_write_and_checkout_forms_are_denied(tmp_path, command):
    assert _denied(_bash(command, _policy(tmp_path)))


@pytest.mark.parametrize(
    "command",
    [
        "git status --short",
        "git diff --check",
        "rg -n policy orch",
        "sed -n '1,20p' README.md",
        "python -m pytest -q orch/tests/test_hooks.py",
        "uv run pytest -q orch/tests/test_hooks.py",
        "uv run ruff check orch",
        "cargo test",
        "npm test",
        "printf x > build.log",
        "dd if=/dev/zero bs=1 count=1",
    ],
)
def test_common_read_only_and_in_checkout_build_commands_remain_viable(
    tmp_path, command
):
    assert _bash(command, _policy(tmp_path)) == {}


def test_malformed_runtime_policy_fails_closed_in_lane(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("ORCH_LANE", "worker-1")
    monkeypatch.setenv("ORCH_DISPATCH_POLICY", '{"unknown":true}')
    decision = hook_pretool(
        {"tool_name": "Bash", "tool_input": {"command": "git status"}},
        None,
    )
    assert "active dispatch policy is invalid" in _denied(decision)


def test_cli_enforces_attached_policy_without_store_binding(
    tmp_path, monkeypatch, capsys
):
    policy = _policy(tmp_path)
    checkout = policy.permitted_checkout_paths[0]
    monkeypatch.setenv("ORCH_LANE", "worker-1")
    monkeypatch.setenv("ORCH_DISPATCH_POLICY", json.dumps(policy.to_mapping()))
    monkeypatch.setattr(
        "sys.stdin",
        io.StringIO(
            json.dumps(
                {
                    "tool_name": "Write",
                    "tool_input": {"file_path": str(tmp_path / "outside.txt")},
                    "cwd": str(checkout),
                }
            )
        ),
    )
    assert cli.main(["hook", "pretool"]) == 0
    assert "outside permitted checkout" in _denied(
        json.loads(capsys.readouterr().out)
    )
