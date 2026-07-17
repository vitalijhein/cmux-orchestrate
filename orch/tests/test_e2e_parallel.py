"""E2E: parallel dispatch, occupancy + capacity accounting, and its effect on
the Stop hook. Multiple lanes are captured concurrently; the frontier reports
occupancy and the hook blocks only when free capacity exists, staying quiet
(inert) at capacity."""

from __future__ import annotations

import json

import pytest

from orch.store import Store
from orch.tests.e2e_helpers import build_plan_dag, hook_decision, run_cli

NODES = [{"id": f"m{i}", "title": f"work {i}", "state": "dispatchable"} for i in range(1, 5)]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for var in ("ORCH_STORE", "ORCH_LANE", "CMUX_LANES", "ORCH_JOB_API"):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def store_root(tmp_path):
    """Four independent dispatchable nodes; capacity capped at 2 lanes."""
    store = Store.init("par", root_base=tmp_path / "orchestrate")
    build_plan_dag(store.root, NODES, [])
    rc, _o, err = run_cli(["config", "set", "max_lanes", "2", "--store", str(store.root)])
    assert rc == 0, err
    return store.root


def _dispatch(store_root, node, lane):
    rc, _o, err = run_cli(
        ["capture", "dispatch", "--node", node, "--lane", lane, "--stage", "impl",
         "--store", str(store_root)],
        stdin="probe",
    )
    assert rc == 0, err


def _frontier(store_root) -> dict:
    rc, out, err = run_cli(["frontier", "--json", "--store", str(store_root)])
    assert rc == 0, err
    return json.loads(out)


def _bound(tmp_path, store_root):
    proj = tmp_path / "bound"
    (proj / ".orchestration").mkdir(parents=True)
    (proj / ".orchestration" / "config.json").write_text(
        json.dumps({"store": str(store_root)}), encoding="utf-8"
    )
    return proj


# ---- occupancy accounting ---------------------------------------------------


def test_occupancy_counts_distinct_lanes(store_root):
    _dispatch(store_root, "m1", "cm")
    fr = _frontier(store_root)
    assert fr["max_lanes"] == 2
    assert fr["occupied_lanes"] == 1  # free = 1


def test_same_lane_does_not_double_count(store_root):
    _dispatch(store_root, "m1", "cm")
    _dispatch(store_root, "m2", "cm")  # same lane
    fr = _frontier(store_root)
    assert fr["occupied_lanes"] == 1  # distinct lanes = {cm}


# ---- capacity drives the Stop hook ------------------------------------------


def test_stop_blocks_with_free_capacity(tmp_path, store_root):
    _dispatch(store_root, "m1", "cm")  # occupied 1 of 2 -> free 1, m2..m4 startable
    proj = _bound(tmp_path, store_root)
    decision = hook_decision("stop", proj)
    assert decision["decision"] == "block"
    assert "free" in decision["reason"]


def test_stop_quiet_at_capacity(tmp_path, store_root):
    _dispatch(store_root, "m1", "cm")
    _dispatch(store_root, "m2", "cy")  # occupied 2 of 2 -> free 0
    fr = _frontier(store_root)
    assert fr["occupied_lanes"] == 2
    proj = _bound(tmp_path, store_root)
    # startable nodes remain (m3, m4) but there is no free capacity: idle, not a block
    assert hook_decision("stop", proj) == {}


def test_reconcile_observed_frees_a_lane_and_hook_blocks_again(tmp_path, store_root):
    _dispatch(store_root, "m1", "cm")
    _dispatch(store_root, "m2", "cy")  # at capacity
    proj = _bound(tmp_path, store_root)
    assert hook_decision("stop", proj) == {}  # quiet at capacity

    # a sweep observed cm idle -> release its open dispatch, freeing capacity
    rc, _o, err = run_cli(
        ["reconcile-observed", "--idle", "cm", "--include-fresh", "--store", str(store_root)]
    )
    assert rc == 0, err
    fr = _frontier(store_root)
    assert fr["occupied_lanes"] == 1  # cm freed
    # free capacity again + startable work -> Stop blocks
    decision = hook_decision("stop", proj)
    assert decision["decision"] == "block"
