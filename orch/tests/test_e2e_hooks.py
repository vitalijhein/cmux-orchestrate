"""E2E: the real hook adapter (orch hook <event> reading stdin JSON cwd) and
the P1 isolation guarantee, plus the per-project config surface. Drives the
real resolve_store -> handler -> frontier join, never a stubbed store."""

from __future__ import annotations

import json

import pytest

from orch.store import Store
from orch.tests.e2e_helpers import build_plan_dag, hook_decision, run_cli


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for var in ("ORCH_STORE", "ORCH_LANE", "CMUX_LANES", "ORCH_JOB_API"):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def store_root(tmp_path):
    """A store with one startable (dispatchable, unblocked) node."""
    store = Store.init("hooks", root_base=tmp_path / "orchestrate")
    build_plan_dag(store.root, [{"id": "n1", "title": "work", "state": "dispatchable"}], [])
    return store.root


def _bind(proj, store_root, payload=None):
    d = proj / ".orchestration"
    d.mkdir(parents=True, exist_ok=True)
    (d / "config.json").write_text(
        payload if payload is not None else json.dumps({"store": str(store_root)}),
        encoding="utf-8",
    )
    return proj


# ---- bound: Stop blocks, SessionStart injects the brief ---------------------


def test_bound_stop_blocks_on_startable_work(tmp_path, store_root):
    proj = _bind(tmp_path / "bound", store_root)
    decision = hook_decision("stop", proj)
    assert decision["decision"] == "block"
    assert "n1" in decision["reason"]
    assert "free" in decision["reason"]  # capacity-aware reason


def test_bound_session_start_injects_brief(tmp_path, store_root):
    proj = _bind(tmp_path / "bound", store_root)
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


# ---- torn bound config: orchestrator Stop fails closed, pretool does not ----


def test_torn_bound_config_blocks_orchestrator_stop(tmp_path, store_root):
    proj = _bind(tmp_path / "bound", store_root, payload="{not json")
    decision = hook_decision("stop", proj)
    assert decision["decision"] == "block"
    assert "could not be resolved" in decision["reason"]


def test_torn_bound_config_does_not_brick_pretool(tmp_path, store_root):
    proj = _bind(tmp_path / "bound", store_root, payload="{not json")
    # pretool (a Bash gate) must never block on a torn store -> inert
    assert hook_decision("pretool", proj) == {}


# ---- lane role-guard --------------------------------------------------------


def test_lane_session_makes_orchestrator_stop_inert(tmp_path, store_root, monkeypatch):
    proj = _bind(tmp_path / "bound", store_root)
    monkeypatch.setenv("ORCH_LANE", "cm")
    # a lane session is not the orchestrator: the orchestrator Stop is inert
    assert hook_decision("stop", proj) == {}


def test_lane_stop_without_lane_env_is_inert(tmp_path, store_root):
    proj = _bind(tmp_path / "bound", store_root)
    # lane-stop is env-gated on ORCH_LANE; absent -> inert
    assert hook_decision("lane-stop", proj) == {}


# ---- per-project config surface ---------------------------------------------


def test_config_surface_resolves_each_layer(tmp_path, store_root, monkeypatch):
    proj = _bind(tmp_path / "bound", store_root)
    d = proj / ".orchestration"
    (d / "routing.json").write_text(
        json.dumps({"docs.impl": {"lane_group": "cyk", "model": "P", "effort": "low"}}),
        encoding="utf-8",
    )
    (d / "prompts").mkdir()
    (d / "prompts" / "impl.md").write_text("x {{context}}\n", encoding="utf-8")
    monkeypatch.setenv("CMUX_LANES", "/custom/lanes.json")
    monkeypatch.setenv("ORCH_JOB_API", "http://mirror-os:9999")
    monkeypatch.chdir(proj)
    rc, out, err = run_cli(["use"])
    assert rc == 0, err
    assert str(store_root) in out                       # store -> project
    assert str(d / "routing.json") in out               # routing -> project
    assert "project (impl)" in out                       # prompts -> project, one stage
    assert "/custom/lanes.json" in out                   # lanes -> env
    assert "http://mirror-os:9999" in out                # job-api -> env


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
