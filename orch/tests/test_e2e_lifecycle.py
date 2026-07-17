"""E2E: the full DAG lifecycle through the real store + CLI seam, and the
plan-complete steady state. Drives real producers (ingest, frontier, route,
capture, verdict, gate, solve, merge-record, reconcile) and asserts the real
gates, never hand-built events."""

from __future__ import annotations

import json

import pytest

from orch.graph import GraphCycleError
from orch.store import Store
from orch.tests.e2e_helpers import (
    GATE_OVERRIDE,
    GATE_TEMPLATE,
    assign_all,
    build_plan_dag,
    drive_to_solved_on_main,
    run_cli,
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


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for var in ("ORCH_STORE", "ORCH_LANE", "CMUX_LANES", "ORCH_JOB_API"):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def store_root(tmp_path):
    store = Store.init("e2e", root_base=tmp_path / "orchestrate")
    build_plan_dag(store.root, NODES, EDGES)
    return store.root


def _frontier(store_root) -> dict:
    rc, out, err = run_cli(["frontier", "--json", "--store", str(store_root)])
    assert rc == 0, err
    return json.loads(out)


def _startable(fr: dict) -> list[str]:
    return [c["node"] for c in fr["candidates"]]


def _excluded(fr: dict) -> dict[str, str]:
    return {e["node"]: e["reason"] for e in fr["excluded"]}


def _node(store_root, node_id: str) -> dict:
    rc, out, err = run_cli(["snapshot", "--json", "--store", str(store_root)])
    assert rc == 0, err
    snap = json.loads(out)
    return next(n for n in snap["nodes"] if n["id"] == node_id)


# ---- ingest + graph validation ---------------------------------------------


def test_ingest_applies_full_dag(store_root):
    rc, out, err = run_cli(["snapshot", "--json", "--store", str(store_root)])
    assert rc == 0, err
    snap = json.loads(out)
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
    fr = _frontier(store_root)
    assert _startable(fr) == ["u1"]
    excluded = _excluded(fr)
    assert set(excluded) == {"u2", "u3", "u4", "u5"}
    for reason in excluded.values():
        assert "backlog" in reason and "positive pin" in reason


# ---- per-stage routing ------------------------------------------------------


def test_route_differs_by_stage(store_root):
    assign_all(store_root, GATE_TEMPLATE, ["u1"], overrides=GATE_OVERRIDE)
    rc_i, impl, _ = run_cli(["route", "u1", "--stage", "impl", "--json", "--store", str(store_root)])
    rc_r, review, _ = run_cli(["route", "u1", "--stage", "review", "--json", "--store", str(store_root)])
    assert rc_i == 0 and rc_r == 0
    impl_p, review_p = json.loads(impl), json.loads(review)
    assert impl_p["model"] != review_p["model"]


# ---- the four fail-closed evidence-gate refusals ---------------------------


def test_solve_fail_closed_layers(store_root):
    assign_all(store_root, GATE_TEMPLATE, ["u1"], overrides=GATE_OVERRIDE)
    s = ["--store", str(store_root)]

    # (a) no review verdict
    rc, _o, err = run_cli(["solve", "u1", "--reason", "x", *s])
    assert rc == 2 and "review" in err and "verdict" in err
    assert _node(store_root, "u1")["state"] != "solved"

    # (b) review verdict present, gate result missing
    run_cli(["verdict", "u1", "--stage", "review", "--verdict", "pass", "--reason", "ok", *s])
    rc, _o, err = run_cli(["solve", "u1", "--reason", "x", *s])
    assert rc == 2 and "gate" in err
    assert _node(store_root, "u1")["state"] != "solved"

    # (c) a gate_result for the WRONG stage still leaves gate@gate missing.
    #     Recording a gate_result for stage 'review' (predicate verdict_recorded,
    #     already satisfied) must NOT satisfy solve's gate@gate requirement.
    run_cli(["gate", "u1", "review", *s])
    rc, _o, err = run_cli(["solve", "u1", "--reason", "x", *s])
    assert rc == 2 and "gate" in err
    assert _node(store_root, "u1")["state"] != "solved"

    # supply the real gate@gate, walk lifecycle, solve succeeds (no tip -> not on main)
    run_cli(["verdict", "u1", "--stage", "gate", "--verdict", "pass", "--reason", "ovr", *s])
    run_cli(["gate", "u1", "gate", *s])
    run_cli(["state", "u1", "--to", "in-stage", "--reason", "w", *s])
    run_cli(["state", "u1", "--to", "in-acceptance", "--reason", "e", *s])
    rc, _o, err = run_cli(["solve", "u1", "--reason", "green", *s])
    assert rc == 0, err
    node = _node(store_root, "u1")
    assert node["state"] == "solved"
    # (d) solved but NOT on main -> effective_on_main False
    assert node["effective_on_main"] is False


# ---- two-part unblock gate: solved AND on-main ------------------------------


def test_solved_blocker_unblocks_successor_only_after_on_main(store_root, tmp_path):
    assign_all(store_root, GATE_TEMPLATE, ["u1"], overrides=GATE_OVERRIDE)
    repo, base, tip = tmp_git_repo(tmp_path / "workrepo")
    s = ["--store", str(store_root)]

    # pin u2 so it is dispatchable (else it excludes on 'backlog', not the blocker)
    run_cli(["state", "u2", "--to", "dispatchable", "--reason", "start u2", *s])

    # solve u1 WITHOUT integrating: successor stays blocked on the solved-not-on-main blocker
    _solve_without_tip(store_root, "u1")
    fr = _frontier(store_root)
    assert "u2" not in _startable(fr)
    assert "u1" in _excluded(fr)["u2"] and "solved" in _excluded(fr)["u2"]

    # merge-record + reconcile-integration flips on_main -> u2 becomes startable
    run_cli(["merge-record", "u1", "--tip", tip, "--base", base, "--repo", repo, *s])
    run_cli(["reconcile-integration", "--repo", repo, "--base", tip, *s])
    assert _node(store_root, "u1")["effective_on_main"] is True
    fr = _frontier(store_root)
    assert "u2" in _startable(fr)


def _solve_without_tip(store_root, node_id):
    s = ["--store", str(store_root)]
    run_cli(["capture", "dispatch", "--node", node_id, "--lane", "cm", "--stage", "impl", *s], stdin="p")
    run_cli(["verdict", node_id, "--stage", "review", "--verdict", "pass", "--reason", "ok", *s])
    run_cli(["verdict", node_id, "--stage", "gate", "--verdict", "pass", "--reason", "ovr", *s])
    run_cli(["gate", node_id, "gate", *s])
    run_cli(["state", node_id, "--to", "in-stage", "--reason", "w", *s])
    run_cli(["state", node_id, "--to", "in-acceptance", "--reason", "e", *s])
    run_cli(["solve", node_id, "--reason", "green", *s])


# ---- plan-complete steady state --------------------------------------------


def test_plan_complete_is_quiet(store_root, tmp_path):
    repo, base, tip = tmp_git_repo(tmp_path / "workrepo")
    s = ["--store", str(store_root)]
    # pin every backlog node, assign gate template, drive all to solved-and-on-main
    for n in ["u2", "u3", "u4", "u5"]:
        run_cli(["state", n, "--to", "dispatchable", "--reason", "pin", *s])
    assign_all(store_root, GATE_TEMPLATE, ALL_NODES, overrides=GATE_OVERRIDE)
    for n in ALL_NODES:
        drive_to_solved_on_main(store_root, n, repo, base, tip)

    # frontier queue is empty
    fr = _frontier(store_root)
    assert _startable(fr) == []
    assert fr["excluded"] == [] or all(
        "solved" in e["reason"] for e in fr["excluded"]
    )
    # every node solved-and-on-main
    for n in ALL_NODES:
        node = _node(store_root, n)
        assert node["state"] == "solved" and node["effective_on_main"] is True

    # brief shows settled work and no queue
    rc, brief, err = run_cli(["brief", "--store", str(store_root)])
    assert rc == 0, err
    assert "settled" in brief.lower()

    # Stop hook from a bound dir is inert: nothing startable to dispatch
    proj = tmp_path / "bound"
    (proj / ".orchestration").mkdir(parents=True)
    (proj / ".orchestration" / "config.json").write_text(
        json.dumps({"store": str(store_root)}), encoding="utf-8"
    )
    from orch.tests.e2e_helpers import hook_decision

    assert hook_decision("stop", proj) == {}
