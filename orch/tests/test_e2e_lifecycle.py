"""E2E: the full DAG lifecycle through the real store + CLI seam, and the
plan-complete steady state. Drives real producers (ingest, frontier, route,
capture, verdict, gate, solve, merge-record, reconcile) and asserts the real
gates, never hand-built events."""

import json

import pytest

from orch.graph import GraphCycleError
from orch.store import Store
from orch.tests.e2e_helpers import (
    GATE_OVERRIDE,
    GATE_TEMPLATE,
    assign_all,
    bind_project,
    build_plan_dag,
    drive_to_solved,
    drive_to_solved_on_main,
    frontier,
    hook_decision,
    run_cli,
    snapshot_node,
    tmp_git_repo,
)

NODES = [
    {"id": "u1", "title": "resolvers", "state": "dispatchable"},
    {"id": "u2", "title": "routing", "state": "backlog"},
    {"id": "u3", "title": "prompts", "state": "backlog"},
    {"id": "u4", "title": "lanes", "state": "backlog"},
    {"id": "u5", "title": "surface", "state": "backlog"},
]
EDGES = [
    {"kind": "hard-blocker", "src": "u1", "dst": "u2"},
    {"kind": "hard-blocker", "src": "u1", "dst": "u3"},
    {"kind": "hard-blocker", "src": "u1", "dst": "u4"},
    {"kind": "hard-blocker", "src": "u4", "dst": "u5"},
    {"kind": "file-collision", "src": "u2", "dst": "u3"},
    {"kind": "soft-ordering", "src": "u2", "dst": "u4"},
]
ALL_NODES = [n["id"] for n in NODES]


@pytest.fixture
def store_root(tmp_path):
    store = Store.init("e2e", root_base=tmp_path / "orchestrate")
    build_plan_dag(store.root, NODES, EDGES)
    return store.root


def _startable(fr: dict) -> list[str]:
    return [c["node"] for c in fr["candidates"]]


def _excluded(fr: dict) -> dict[str, str]:
    return {e["node"]: e["reason"] for e in fr["excluded"]}


# ---- ingest + graph validation ---------------------------------------------


def test_ingest_applies_full_dag(store_root):
    snap = json.loads(run_cli(["snapshot", "--json", "--store", str(store_root)])[1])
    assert len(snap["nodes"]) == 5
    assert len(snap["edges"]) == 6


def test_blocking_cycle_is_refused(tmp_path):
    store = Store.init("cyc", root_base=tmp_path / "orchestrate")
    with pytest.raises(GraphCycleError):
        build_plan_dag(
            store.root,
            [{"id": "a", "state": "backlog"}, {"id": "b", "state": "backlog"}],
            [
                {"kind": "hard-blocker", "src": "a", "dst": "b"},
                {"kind": "hard-blocker", "src": "b", "dst": "a"},
            ],
        )


# ---- frontier ranking + exclusions -----------------------------------------


def test_frontier_ranks_entry_startable_excludes_backlog(store_root):
    fr = frontier(store_root)
    assert _startable(fr) == ["u1"]
    excluded = _excluded(fr)
    assert set(excluded) == {"u2", "u3", "u4", "u5"}
    for reason in excluded.values():
        assert "backlog" in reason and "positive pin" in reason


# ---- per-stage routing ------------------------------------------------------


def test_route_differs_by_stage(store_root, tmp_path, monkeypatch):
    # hermetic: chdir to an isolated dir with no .orchestration up-tree, so
    # route resolves the SHIPPED routing.json (not a stray project override).
    monkeypatch.chdir(tmp_path)
    assign_all(store_root, GATE_TEMPLATE, ["u1"], overrides=GATE_OVERRIDE)
    impl = json.loads(run_cli(["route", "u1", "--stage", "impl", "--json", "--store", str(store_root)])[1])
    review = json.loads(run_cli(["route", "u1", "--stage", "review", "--json", "--store", str(store_root)])[1])
    assert impl["model"] != review["model"]


# ---- the four fail-closed evidence-gate refusals ---------------------------


def test_solve_fail_closed_layers(store_root):
    assign_all(store_root, GATE_TEMPLATE, ["u1"], overrides=GATE_OVERRIDE)
    s = ["--store", str(store_root)]

    # (a) no review verdict
    rc, _o, err = run_cli(["solve", "u1", "--reason", "x", *s])
    assert rc == 2 and "review" in err and "verdict" in err
    assert snapshot_node(store_root, "u1")["state"] != "solved"

    # (b) review verdict present, gate result missing
    run_cli(["verdict", "u1", "--stage", "review", "--verdict", "pass", "--reason", "ok", *s])
    rc, _o, err = run_cli(["solve", "u1", "--reason", "x", *s])
    assert rc == 2 and "gate" in err
    assert snapshot_node(store_root, "u1")["state"] != "solved"

    # (c) a gate_result for the WRONG stage (review) still leaves gate@gate missing
    run_cli(["gate", "u1", "review", *s])
    rc, _o, err = run_cli(["solve", "u1", "--reason", "x", *s])
    assert rc == 2 and "gate" in err
    assert snapshot_node(store_root, "u1")["state"] != "solved"

    # supply the real gate@gate, walk lifecycle, solve succeeds (no tip -> not on main)
    run_cli(["verdict", "u1", "--stage", "gate", "--verdict", "pass", "--reason", "ovr", *s])
    run_cli(["gate", "u1", "gate", *s])
    run_cli(["state", "u1", "--to", "in-stage", "--reason", "w", *s])
    run_cli(["state", "u1", "--to", "in-acceptance", "--reason", "e", *s])
    rc, _o, err = run_cli(["solve", "u1", "--reason", "green", *s])
    assert rc == 0, err
    node = snapshot_node(store_root, "u1")
    assert node["state"] == "solved"
    assert node["effective_on_main"] is False  # (d) solved but NOT on main


# ---- two-part unblock gate: solved AND on-main ------------------------------


def test_solved_blocker_unblocks_successor_only_after_on_main(store_root, tmp_path):
    assign_all(store_root, GATE_TEMPLATE, ["u1"], overrides=GATE_OVERRIDE)
    repo, base, tip = tmp_git_repo(tmp_path / "workrepo")
    s = ["--store", str(store_root)]

    # pin u2 so it is dispatchable (else it excludes on 'backlog', not the blocker)
    run_cli(["state", "u2", "--to", "dispatchable", "--reason", "start u2", *s])

    # solve u1 WITHOUT integrating: successor stays blocked on the solved-not-on-main blocker
    drive_to_solved(store_root, "u1")
    fr = frontier(store_root)
    assert "u2" not in _startable(fr)
    assert "u1" in _excluded(fr)["u2"] and "solved" in _excluded(fr)["u2"]

    # merge-record + reconcile-integration flips on_main -> u2 becomes startable
    run_cli(["merge-record", "u1", "--tip", tip, "--base", base, "--repo", repo, *s])
    run_cli(["reconcile-integration", "--repo", repo, "--base", tip, *s])
    assert snapshot_node(store_root, "u1")["effective_on_main"] is True
    assert "u2" in _startable(frontier(store_root))


# ---- git-ancestry directionality (fail-closed) ------------------------------


def test_merge_record_refuses_tip_not_ahead_of_base(store_root, tmp_path):
    assign_all(store_root, GATE_TEMPLATE, ["u1"], overrides=GATE_OVERRIDE)
    repo, base, tip = tmp_git_repo(tmp_path / "workrepo")
    s = ["--store", str(store_root)]
    drive_to_solved(store_root, "u1")
    # swap tip/base: base is BEHIND tip, so base..tip-under-swap is empty -> refused
    rc, _o, err = run_cli(["merge-record", "u1", "--tip", base, "--base", tip, "--repo", repo, *s])
    assert rc == 2 and ("empty" in err or "refus" in err.lower())
    assert snapshot_node(store_root, "u1")["effective_on_main"] is False


def test_reconcile_stays_off_main_when_base_lacks_tip(store_root, tmp_path):
    assign_all(store_root, GATE_TEMPLATE, ["u1"], overrides=GATE_OVERRIDE)
    repo, base, tip = tmp_git_repo(tmp_path / "workrepo")
    s = ["--store", str(store_root)]
    drive_to_solved(store_root, "u1")
    run_cli(["merge-record", "u1", "--tip", tip, "--base", base, "--repo", repo, *s])
    # reconcile against a base that does NOT contain the tip -> stays off main
    run_cli(["reconcile-integration", "--repo", repo, "--base", base, *s])
    assert snapshot_node(store_root, "u1")["effective_on_main"] is False


# ---- plan-complete steady state --------------------------------------------


def test_plan_complete_is_quiet(store_root, tmp_path):
    repo, base, tip = tmp_git_repo(tmp_path / "workrepo")
    s = ["--store", str(store_root)]
    for n in ["u2", "u3", "u4", "u5"]:
        run_cli(["state", n, "--to", "dispatchable", "--reason", "pin", *s])
    assign_all(store_root, GATE_TEMPLATE, ALL_NODES, overrides=GATE_OVERRIDE)
    for n in ALL_NODES:
        drive_to_solved_on_main(store_root, n, repo, base, tip)

    # frontier queue is empty
    fr = frontier(store_root)
    assert _startable(fr) == []
    # every node solved-and-on-main
    for n in ALL_NODES:
        node = snapshot_node(store_root, n)
        assert node["state"] == "solved" and node["effective_on_main"] is True

    # brief shows the settled nodes by id (not just the '## settled' header word)
    rc, brief, err = run_cli(["brief", "--store", str(store_root)])
    assert rc == 0, err
    assert all(n in brief for n in ALL_NODES)
    assert "solved" in brief.lower()

    # Stop hook from a bound dir is inert: nothing startable to dispatch
    proj = bind_project(tmp_path / "bound", store_root)
    assert hook_decision("stop", proj) == {}
