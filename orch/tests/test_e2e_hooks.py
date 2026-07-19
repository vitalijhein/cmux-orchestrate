"""E2E: the real hook adapter (orch hook <event> reading stdin JSON cwd) and
the P1 isolation guarantee, plus the per-project config surface. Drives the
real resolve_store -> handler -> frontier join, never a stubbed store."""

import json

import pytest

from orch.store import Store
from orch.tests.e2e_helpers import bind_project, build_plan_dag, hook_decision, run_cli


@pytest.fixture
def store_root(tmp_path):
    """A store with one startable (dispatchable, unblocked) node."""
    store = Store.init("hooks", root_base=tmp_path / "orchestrate")
    build_plan_dag(store.root, [{"id": "n1", "title": "work", "state": "dispatchable"}], [])
    return store.root


# ---- bound: Stop blocks, SessionStart injects the brief ---------------------


def test_bound_stop_blocks_on_startable_work(tmp_path, store_root):
    proj = bind_project(tmp_path / "bound", store_root)
    decision = hook_decision("stop", proj)
    assert decision["decision"] == "block"
    assert "n1" in decision["reason"]
    assert "free" in decision["reason"]  # capacity-aware reason


def test_bound_session_start_injects_brief(tmp_path, store_root):
    proj = bind_project(tmp_path / "bound", store_root)
    decision = hook_decision("session-start", proj)
    hso = decision["hookSpecificOutput"]
    assert hso["hookEventName"] == "SessionStart"
    ctx = hso["additionalContext"]
    assert "n1" in ctx  # the queued node
    assert str(store_root) in ctx or store_root.name in ctx  # store identity
    assert "ORCH MASTER LOOP" in ctx


# ---- unbound: the P1 isolation guarantee ------------------------------------


def test_unbound_dir_is_inert(tmp_path, monkeypatch):
    # HOME at an empty tmp so no machine-default config resolves either
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    work = tmp_path / "nowhere"
    work.mkdir()
    assert hook_decision("stop", work) == {}
    assert hook_decision("session-start", work) == {}
    assert hook_decision(
        "pretool", work,
        stdin_extra={
            "tool_name": "Bash",
            "tool_input": {"command": 'cmux send --workspace w "text"'},
        },
    ) == {}


def test_parked_project_is_inert_for_orchestrator_hooks(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    proj = bind_project(tmp_path / "parked", tmp_path, payload="{}")
    assert hook_decision("stop", proj) == {}
    assert hook_decision("session-start", proj) == {}
    assert hook_decision(
        "pretool", proj,
        stdin_extra={
            "tool_name": "Bash",
            "tool_input": {"command": 'cmux send --workspace w "text"'},
        },
    ) == {}


# ---- torn bound config: orchestrator Stop fails closed, pretool does not ----


def test_torn_bound_config_blocks_orchestrator_stop(tmp_path, store_root):
    proj = bind_project(tmp_path / "bound", store_root, payload="{not json")
    decision = hook_decision("stop", proj)
    assert decision["decision"] == "block"
    assert "could not be resolved" in decision["reason"]


def test_torn_bound_config_does_not_brick_pretool(tmp_path, store_root):
    # pretool is a Bash gate: even under a torn store it must evaluate the command
    # on its real path and stay inert for a benign command, never crash or block.
    proj = bind_project(tmp_path / "bound", store_root, payload="{not json")
    decision = hook_decision(
        "pretool", proj,
        stdin_extra={"tool_name": "Bash", "tool_input": {"command": "echo hi"}},
    )
    assert decision == {}


def test_torn_bound_config_still_denies_raw_dispatch(tmp_path, store_root):
    proj = bind_project(tmp_path / "bound", store_root, payload="{not json")
    decision = hook_decision(
        "pretool", proj,
        stdin_extra={
            "tool_name": "Bash",
            "tool_input": {"command": 'cmux send --workspace w "text"'},
        },
    )
    assert decision["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_missing_bound_store_still_denies_raw_dispatch(tmp_path):
    proj = bind_project(tmp_path / "bound", tmp_path / "missing-store")
    decision = hook_decision(
        "pretool", proj,
        stdin_extra={
            "tool_name": "Bash",
            "tool_input": {"command": 'cmux send --workspace w "text"'},
        },
    )
    assert decision["hookSpecificOutput"]["permissionDecision"] == "deny"
    stop = hook_decision("stop", proj)
    assert stop["decision"] == "block"
    assert "could not be resolved" in stop["reason"]


# ---- lane role-guard --------------------------------------------------------


def test_lane_session_makes_orchestrator_stop_inert(tmp_path, store_root, monkeypatch):
    proj = bind_project(tmp_path / "bound", store_root)
    monkeypatch.setenv("ORCH_LANE", "cm")
    # a lane session is not the orchestrator: the orchestrator Stop is inert
    assert hook_decision("stop", proj) == {}


def test_lane_session_with_broken_binding_is_not_trapped(tmp_path, monkeypatch):
    proj = bind_project(tmp_path / "bound", tmp_path / "missing-store")
    monkeypatch.setenv("ORCH_LANE", "cm")
    assert hook_decision("session-start", proj) == {}
    assert hook_decision("stop", proj) == {}
    assert hook_decision(
        "pretool", proj,
        stdin_extra={
            "tool_name": "Bash",
            "tool_input": {"command": 'cmux send --workspace w "text"'},
        },
    ) == {}
    assert hook_decision("lane-stop", proj) == {}


def test_lane_stop_without_lane_env_is_inert(tmp_path, store_root):
    proj = bind_project(tmp_path / "bound", store_root)
    # lane-stop is env-gated on ORCH_LANE; absent -> inert
    assert hook_decision("lane-stop", proj) == {}


# ---- per-project config surface ---------------------------------------------


def test_config_surface_resolves_each_layer(tmp_path, store_root, monkeypatch):
    proj = bind_project(tmp_path / "bound", store_root)
    d = proj / ".orchestration"
    (d / "routing.json").write_text(
        json.dumps(
            {
                "docs.impl": {
                    "agent_invocation": (
                        "codex --model P -c 'model_reasoning_effort=\"low\"'"
                    ),
                    "model": "P",
                    "effort": "low",
                }
            }
        ),
        encoding="utf-8",
    )
    (d / "prompts").mkdir()
    (d / "prompts" / "impl.md").write_text("x {{context}}\n", encoding="utf-8")
    monkeypatch.setenv("CMUX_LANES", "/custom/lanes.json")
    monkeypatch.setenv("ORCH_JOB_API", "http://mirror-os:9999")
    monkeypatch.chdir(proj)
    rc, out, err = run_cli(["use"])
    assert rc == 0, err
    assert str(store_root.resolve()) in out              # store -> project
    assert "project (impl)" in out                        # prompts -> project, one stage
    assert "/custom/lanes.json" in out                    # lanes -> env
    assert "http://mirror-os:9999" in out                 # job-api -> env
    assert "routing.json" in out and "project" in out     # routing -> project


def test_config_surface_unbound_is_all_defaults(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    work = tmp_path / "nowhere"
    work.mkdir()
    monkeypatch.chdir(work)
    rc, out, err = run_cli(["use"])
    assert rc == 0, err
    assert "inert" in out          # store: none
    assert "plugin" in out         # routing/lanes/prompts fall to plugin default
    assert "default" in out        # job-api default
