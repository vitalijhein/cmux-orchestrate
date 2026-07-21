"""E2E: parallel dispatch, occupancy + capacity accounting, and its effect on
the Stop hook. Multiple lanes are captured concurrently; the frontier reports
occupancy and the hook blocks only when free capacity exists, staying quiet
(inert) at capacity even while startable work remains."""

import json
import time

import pytest

from orch.store import Store
from orch.tests.e2e_helpers import (
    bind_project,
    build_plan_dag,
    frontier,
    hook_decision,
    run_cli,
)

NODES = [
    {"id": f"m{i}", "title": f"work {i}", "state": "dispatchable"} for i in range(1, 5)
]


@pytest.fixture
def store_root(tmp_path):
    """Four independent dispatchable nodes; capacity capped at 2 lanes."""
    store = Store.init("par", root_base=tmp_path / "orchestrate")
    build_plan_dag(store.root, NODES, [])
    rc, _o, err = run_cli(
        ["config", "set", "max_lanes", "2", "--store", str(store.root)]
    )
    assert rc == 0, err
    return store.root


def _dispatch(store_root, node, lane):
    rc, _o, err = run_cli(
        [
            "capture",
            "dispatch",
            "--node",
            node,
            "--lane",
            lane,
            "--stage",
            "impl",
            "--store",
            str(store_root),
        ],
        stdin="probe",
    )
    assert rc == 0, err


def _startable_not_in_flight(fr: dict) -> set[str]:
    return {c["node"] for c in fr["candidates"] if not c["in_flight"]}


def _observe(store_root, **lanes):
    path = store_root / "runtime" / "fleet-observation.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    observed_at = time.time()
    path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "observed_at": observed_at,
                "lanes": {
                    lane: {"state": state, "observed_at": observed_at}
                    for lane, state in lanes.items()
                },
            }
        ),
        encoding="utf-8",
    )


# ---- occupancy accounting ---------------------------------------------------


def test_occupancy_counts_distinct_lanes(store_root):
    _dispatch(store_root, "m1", "cm")
    fr = frontier(store_root)
    assert fr["max_lanes"] == 2
    assert fr["occupied_lanes"] == 1  # free = 1


def test_same_lane_does_not_double_count(store_root):
    _dispatch(store_root, "m1", "cm")
    _dispatch(store_root, "m2", "cm")  # same lane
    fr = frontier(store_root)
    assert fr["occupied_lanes"] == 1  # distinct lanes = {cm}


# ---- capacity drives the Stop hook ------------------------------------------


def test_stop_blocks_with_free_capacity(tmp_path, store_root):
    _dispatch(store_root, "m1", "cm")  # occupied 1 of 2 -> free 1, m2..m4 startable
    proj = bind_project(tmp_path / "bound", store_root)
    _observe(store_root, cm="working", cy="working")
    decision = hook_decision("stop", proj)
    assert decision["decision"] == "block"
    assert "free" in decision["reason"]


def test_stop_quiet_at_capacity(tmp_path, store_root):
    _dispatch(store_root, "m1", "cm")
    _dispatch(store_root, "m2", "cy")  # occupied 2 of 2 -> free 0
    fr = frontier(store_root)
    assert fr["occupied_lanes"] == 2
    # startable, not-yet-dispatched work genuinely remains (else 'quiet' is trivial)
    assert _startable_not_in_flight(fr) >= {"m3", "m4"}
    proj = bind_project(tmp_path / "bound", store_root)
    _observe(store_root, cm="working", cy="working")
    # quiet DESPITE queued work: no free capacity -> idle, not a block
    assert hook_decision("stop", proj) == {}


def test_screen_idle_retains_lane_until_terminal_evidence(tmp_path, store_root):
    _dispatch(store_root, "m1", "cm")
    _dispatch(store_root, "m2", "cy")  # at capacity
    proj = bind_project(tmp_path / "bound", store_root)
    _observe(store_root, cm="working", cy="working")
    assert hook_decision("stop", proj) == {}  # quiet at capacity

    # A screen observation is diagnostic only and cannot free capacity.
    rc, _o, err = run_cli(
        [
            "reconcile-observed",
            "--idle",
            "cm",
            "--include-fresh",
            "--store",
            str(store_root),
        ]
    )
    assert rc == 0, err
    assert frontier(store_root)["occupied_lanes"] == 2
    assert hook_decision("stop", proj) == {}

    rc, _o, err = run_cli(
        [
            "capture",
            "result",
            "--node",
            "m1",
            "--lane",
            "cm",
            "--attempt",
            "1",
            "--outcome",
            "worker_terminal",
            "--store",
            str(store_root),
        ]
    )
    assert rc == 0, err
    assert frontier(store_root)["occupied_lanes"] == 1
    assert hook_decision("stop", proj)["decision"] == "block"
