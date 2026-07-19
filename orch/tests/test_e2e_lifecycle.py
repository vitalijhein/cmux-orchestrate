"""E2E: the full DAG lifecycle through the real store + CLI seam, and the
plan-complete steady state. Drives real producers (ingest, frontier, route,
capture, verdict, gate, solve, merge-record, reconcile) and asserts the real
gates, never hand-built events."""

import json
from pathlib import Path
import subprocess
import sys

import pytest
import orch.variant_analysis as variant_analysis

from orch.graph import GraphCycleError
from orch.dispatch_policy import DispatchPolicy
from orch.leases import prepare_execution_lease, record_worker_claim
from orch.stages import stage_complete
from orch.store import Store
from orch.serena_mcp_proxy import lease_nonce, lease_receipt_path, record_tool_receipt
from orch.tests.e2e_helpers import (
    GATE_OVERRIDE,
    GATE_TEMPLATE,
    assign_all,
    bind_project,
    build_plan_dag,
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


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _lease_repository(store_root: Path) -> tuple[Path, str]:
    """Stable current checkout used to exercise immutable execution leases."""
    repo = store_root.parent / "lease-source"
    if not (repo / ".git").exists():
        repo.mkdir()
        subprocess.run(
            ["git", "init", "-q", "-b", "main", str(repo)],
            check=True,
            capture_output=True,
        )
        _git(repo, "config", "user.email", "e2e@test.local")
        _git(repo, "config", "user.name", "e2e")
        (repo / "README.md").write_text("lease subject\n", encoding="utf-8")
        _git(repo, "add", "README.md")
        _git(repo, "commit", "-q", "-m", "lease subject")
    return repo, _git(repo, "rev-parse", "HEAD")


def _lane_entry(
    store_root: Path, repo: Path, *, lane: str, mode: str
) -> dict:
    return {
        "workspace": f"workspace:{lane}",
        "surface": f"surface:{lane}",
        "pane": "",
        "role": "worker",
        "session": {"id": f"session-{lane}", "launch_id": f"launch-{lane}"},
        "execution": {
            "repository_root": str(repo),
            "worktree_root": str(store_root.parent / "lease-worktrees"),
            "orch_executable": str(Path(sys.executable).resolve()),
            "mode": mode,
        },
    }


def _prepare_solve_leases(
    store_root: Path, node: str, *, lane: str = "cm"
) -> dict[str, list[str]]:
    """Record implementation and prepare the report-backed variant lease."""
    store = Store.open(store_root)
    repo, revision = _lease_repository(store_root)
    impl_lane = f"{lane}-{node}-impl"
    implementation = prepare_execution_lease(
        store,
        node=node,
        lane=impl_lane,
        lane_entry=_lane_entry(
            store_root, repo, lane=impl_lane, mode="writable"
        ),
        stage="impl",
        base_revision=revision,
        policy=DispatchPolicy(source_file_ceiling=10),
    )
    s = ["--store", str(store_root)]
    rc, _out, err = run_cli(
        [
            "capture",
            "dispatch",
            "--node",
            node,
            "--lane",
            impl_lane,
            "--stage",
            "impl",
            "--lease-id",
            implementation.lease_id,
            *s,
        ],
        stdin="e2e lease-bound dispatch",
    )
    assert rc == 0, err
    record_worker_claim(
        store,
        node=node,
        event_type="work_done",
        data={"stage": "impl"},
        environ={
            "ORCH_STORE": str(store.root),
            "ORCH_LEASE_ID": implementation.lease_id,
            "ORCH_LANE": implementation.lane,
            "ORCH_SESSION_ID": implementation.session_id,
            "CMUX_WORKSPACE_ID": implementation.workspace,
            "CMUX_SURFACE_ID": implementation.surface,
        },
    )
    completed = stage_complete(store, node, "impl")
    assert completed is not None
    rc, _out, err = run_cli(
        [
            "capture",
            "result",
            "--node",
            node,
            "--lane",
            impl_lane,
            "--attempt",
            str(implementation.attempt),
            "--outcome",
            "worker_terminal",
            *s,
        ]
    )
    assert rc == 0, err

    subject = completed.data["subject_revision"]
    bindings: dict[str, list[str]] = {}
    stage = "variant-analysis"
    review_lane = f"{lane}-{node}-{stage}"
    reviewer = prepare_execution_lease(
        store, node=node, lane=review_lane,
        lane_entry=_lane_entry(store_root, repo, lane=review_lane, mode="read-only"),
        stage=stage, base_revision=subject,
        policy=DispatchPolicy(source_file_ceiling=0),
        reviewed_lease_id=implementation.lease_id,
    )
    receipt = lease_receipt_path(store.root, reviewer.lease_id)
    record_tool_receipt("find_symbol", {
        "ORCH_LEASE_ID": reviewer.lease_id,
        "ORCH_SERENA_NONCE": lease_nonce(reviewer.lease_id, reviewer.launch_id),
        "ORCH_SUBJECT_REVISION": subject,
        "ORCH_ANALYSIS_ROOT": str(reviewer.checkout_path),
        "ORCH_SERENA_REGISTRATION_GENERATION": "1",
        "ORCH_SERENA_RECEIPT": str(receipt),
    })
    raw_root = store_root.parent / "variant-raw" / reviewer.lease_id
    raw_root.mkdir(parents=True)
    runs = {}
    for tool in variant_analysis._TOOLS:
        raw = raw_root / tool
        raw.write_text(tool, encoding="utf-8")
        runs[tool] = {
            "status": "complete", "raw_path": str(raw),
            "raw_sha256": variant_analysis._sha_bytes(tool.encode()),
        }
    inventory, inventory_sha = variant_analysis._inventory(reviewer.checkout_path)
    draft = {
        "schema_version": 1, "state": "ran", "status": "draft", "node": node,
        "lease_id": reviewer.lease_id, "reviewer_lease_id": reviewer.lease_id,
        "implementation_lease_id": implementation.lease_id,
        "launch_id": reviewer.launch_id, "epoch": reviewer.epoch,
        "revision": subject, "root": str(reviewer.checkout_path),
        "inventory": inventory, "inventory_sha256": inventory_sha,
        "corpus_sha256": "e2e", "rule_tests": {}, "toolchain_fingerprint": "e2e",
        "tool_paths": {}, "registration_generation": 1,
        "serena_query": {"status": "complete", "query": "find references"},
        "coverage": {"complete": True, "tracked_inventory_total": len(inventory),
                     "scanned_inventory_total": len(inventory), "skipped": [], "unsupported": []},
        "errors": [], "skips": [], "runs": runs, "findings": {}, "dispositions": {},
    }
    variant_analysis._write(variant_analysis._draft_path(store, reviewer.lease_id), draft)
    report = variant_analysis.seal(store, lease_id=reviewer.lease_id)
    bindings[stage] = [
        "--reviewer-lease", reviewer.lease_id,
        "--implementation-lease", implementation.lease_id,
        "--subject-revision", subject,
        "--report", report["evidence_path"],
        "--report-sha256", report["report_sha256"],
    ]
    return bindings


def _prepare_ordinary_review_lease(
    store_root: Path, node: str, *, lane: str = "cm"
) -> list[str]:
    store = Store.open(store_root)
    repo, _revision = _lease_repository(store_root)
    completion = next(
        event for event in reversed(store.project_node(node).events)
        if event.type == "stage_completed" and (event.data or {}).get("stage") == "impl"
    )
    data = completion.data or {}
    review_lane = f"{lane}-{node}-review"
    reviewer = prepare_execution_lease(
        store, node=node, lane=review_lane,
        lane_entry=_lane_entry(store_root, repo, lane=review_lane, mode="read-only"),
        stage="review", base_revision=data["subject_revision"],
        policy=DispatchPolicy(source_file_ceiling=0),
        reviewed_lease_id=data["lease_id"],
    )
    return [
        "--reviewer-lease", reviewer.lease_id,
        "--implementation-lease", data["lease_id"],
        "--subject-revision", data["subject_revision"],
    ]


def drive_to_solved(store_root: Path, node: str, lane: str = "cm") -> None:
    """Drive the current lease-backed evidence chain to SOLVED."""
    review_bindings = _prepare_solve_leases(store_root, node, lane=lane)
    s = ["--store", str(store_root)]
    stages = [
        ("variant-analysis", "approve", "e2e variant sweep", review_bindings["variant-analysis"])
    ]
    for stage, verdict, reason, binding in stages:
        rc, _out, err = run_cli(
            [
                "verdict",
                node,
                "--stage",
                stage,
                "--verdict",
                verdict,
                "--reason",
                reason,
                *binding,
                *s,
            ]
        )
        assert rc == 0, err
    review_binding = _prepare_ordinary_review_lease(store_root, node, lane=lane)
    for stage, reason, binding in (
        ("review", "e2e review", review_binding),
        ("gate", "e2e gate", []),
    ):
        rc, _out, err = run_cli(
            ["verdict", node, "--stage", stage, "--verdict", "pass",
             "--reason", reason, *binding, *s]
        )
        assert rc == 0, err
    for argv in (
        ["gate", node, "gate", *s],
        ["state", node, "--to", "in-stage", "--reason", "e2e working", *s],
        [
            "state",
            node,
            "--to",
            "in-acceptance",
            "--reason",
            "e2e evidence",
            *s,
        ],
        ["solve", node, "--reason", "e2e all green", *s],
    ):
        rc, _out, err = run_cli(argv)
        assert rc == 0, err


def drive_to_solved_on_main(
    store_root: Path,
    node: str,
    repo: str,
    base_sha: str,
    tip_sha: str,
    lane: str = "cm",
) -> None:
    drive_to_solved(store_root, node, lane=lane)
    s = ["--store", str(store_root)]
    for argv in (
        [
            "merge-record",
            node,
            "--tip",
            tip_sha,
            "--base",
            base_sha,
            "--repo",
            repo,
            *s,
        ],
        ["reconcile-integration", "--repo", repo, "--base", tip_sha, *s],
    ):
        rc, _out, err = run_cli(argv)
        assert rc == 0, err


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
    variant = json.loads(run_cli(["route", "u1", "--stage", "variant-analysis", "--json", "--store", str(store_root)])[1])
    review = json.loads(run_cli(["route", "u1", "--stage", "review", "--json", "--store", str(store_root)])[1])
    assert variant["model"] != impl["model"]
    assert impl["model"] != review["model"]


# ---- fail-closed evidence-gate refusal chain -------------------------------


def test_solve_fail_closed_layers(store_root):
    assign_all(store_root, GATE_TEMPLATE, ["u1"], overrides=GATE_OVERRIDE)
    s = ["--store", str(store_root)]
    review_bindings = _prepare_solve_leases(store_root, "u1")

    # (a) no variant-analysis verdict
    rc, _o, err = run_cli(["solve", "u1", "--reason", "x", *s])
    assert rc == 2 and "variant-analysis" in err and "verdict" in err
    assert snapshot_node(store_root, "u1")["state"] != "solved"

    # (b) variant-analysis present, ordinary review still missing
    run_cli(
        [
            "verdict",
            "u1",
            "--stage",
            "variant-analysis",
            "--verdict",
            "approve",
            "--reason",
            "class sweep clean",
            *review_bindings["variant-analysis"],
            *s,
        ]
    )
    rc, _o, err = run_cli(["solve", "u1", "--reason", "x", *s])
    assert rc == 2 and "'review'" in err and "verdict" in err
    assert snapshot_node(store_root, "u1")["state"] != "solved"

    # (c) both review verdicts present, gate result missing
    review_bindings["review"] = _prepare_ordinary_review_lease(store_root, "u1")
    run_cli(
        [
            "verdict",
            "u1",
            "--stage",
            "review",
            "--verdict",
            "pass",
            "--reason",
            "ok",
            *review_bindings["review"],
            *s,
        ]
    )
    rc, _o, err = run_cli(["solve", "u1", "--reason", "x", *s])
    assert rc == 2 and "gate" in err
    assert snapshot_node(store_root, "u1")["state"] != "solved"

    # (d) a gate_result for the WRONG stage (review) leaves gate@gate missing
    run_cli(["gate", "u1", "review", *s])
    rc, _o, err = run_cli(["solve", "u1", "--reason", "x", *s])
    assert rc == 2 and "gate" in err
    assert snapshot_node(store_root, "u1")["state"] != "solved"

    # Supply gate@gate; solve succeeds but remains not-on-main.
    run_cli(["verdict", "u1", "--stage", "gate", "--verdict", "pass", "--reason", "ovr", *s])
    run_cli(["gate", "u1", "gate", *s])
    run_cli(["state", "u1", "--to", "in-stage", "--reason", "w", *s])
    run_cli(["state", "u1", "--to", "in-acceptance", "--reason", "e", *s])
    rc, _o, err = run_cli(["solve", "u1", "--reason", "green", *s])
    assert rc == 0, err
    node = snapshot_node(store_root, "u1")
    assert node["state"] == "solved"
    assert node["effective_on_main"] is False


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
