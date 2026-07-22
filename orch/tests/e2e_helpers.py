"""Shared scaffolding for the orch e2e / integration suite.

These helpers drive the REAL seams (``cli.main`` in-process, real store, real
git for integration), never hand-built events, per this repo's testing rule:
real config -> real producer -> real gate. Import-clean on purpose -- a broken
helper fails the e2e suites loudly at collection.
"""

import io
import json
import os
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from orch import cli
from orch import graph as graph_ops
from orch.config import CONFIG_DIRNAME, CONFIG_FILENAME
from orch.store import Store


def run_cli(argv: list[str], stdin: str | None = None) -> tuple[int, str, str]:
    """Run ``cli.main(argv)`` in-process; return ``(rc, stdout, stderr)``.

    A self-contained callable (no capsys/monkeypatch fixture dependency) so it
    can drive both stdout capture AND a stdin JSON payload for the hook adapter
    in one call, from any of the ~40 e2e call sites. Fail-closed refusals surface
    as ``rc == 2`` with the ``orch: ...`` message on STDERR (cli.main's OrchError
    handler); the hook adapter prints its decision JSON on STDOUT. The stdin swap
    is exception-safe (try/finally). Environment (ORCH_LANE, ORCH_STORE, ...) is
    process-global; tests clear it via the autouse conftest fixture."""
    out, err = io.StringIO(), io.StringIO()
    old_stdin = sys.stdin
    if stdin is not None:
        sys.stdin = io.StringIO(stdin)
    try:
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli.main(argv)
    finally:
        sys.stdin = old_stdin
    return rc, out.getvalue(), err.getvalue()


def _ok(argv: list[str], stdin: str | None = None) -> str:
    """Run a CLI step that must succeed; return stdout, assert rc == 0."""
    rc, out, err = run_cli(argv, stdin=stdin)
    assert rc == 0, f"step failed rc={rc}: {argv}\n{out}{err}"
    return out


def hook_decision(event: str, cwd: Path, stdin_extra: dict | None = None) -> dict:
    """Drive the real hook adapter for ``event`` with ``{"cwd": cwd}`` on stdin;
    return the parsed decision dict.

    The adapter ALWAYS prints a decision line on a normal (rc 0) run, even an
    inert ``{}``. So a crash (nonzero rc, or no printed decision) must raise
    here, never be folded into ``{}`` -- otherwise a future silent no-print
    path would masquerade as legitimate inertness and pass every isolation /
    quiet assertion (a fail-open in the test harness itself)."""
    payload: dict = {"cwd": str(cwd)}
    if stdin_extra:
        payload.update(stdin_extra)
    prior_master = os.environ.get("ORCH_MASTER")
    os.environ["ORCH_MASTER"] = "1"
    try:
        rc, out, err = run_cli(["hook", event], stdin=json.dumps(payload))
    finally:
        if prior_master is None:
            os.environ.pop("ORCH_MASTER", None)
        else:
            os.environ["ORCH_MASTER"] = prior_master
    assert rc == 0, f"hook {event} exited {rc}: {err}"
    assert out.strip(), f"hook {event} printed no decision (would mask as inert): {err}"
    return json.loads(out)


def frontier(store_root: Path) -> dict:
    """The frontier read-model (``orch frontier --json``) as a dict."""
    return json.loads(_ok(["frontier", "--json", "--store", str(store_root)]))


def snapshot_node(store_root: Path, node_id: str) -> dict:
    """One node's projection from ``orch snapshot --json``."""
    snap = json.loads(_ok(["snapshot", "--json", "--store", str(store_root)]))
    return next(n for n in snap["nodes"] if n["id"] == node_id)


def bind_project(proj: Path, store_root: Path, payload: str | None = None) -> Path:
    """Bind a project dir to a store by writing its ``.orchestration/config.json``
    (or an arbitrary ``payload`` string, e.g. a torn config). Uses the canonical
    CONFIG_DIRNAME/CONFIG_FILENAME so a path rename is caught in one place."""
    d = proj / CONFIG_DIRNAME
    d.mkdir(parents=True, exist_ok=True)
    (d / CONFIG_FILENAME).write_text(
        payload if payload is not None else json.dumps({"store": str(store_root)}),
        encoding="utf-8",
    )
    return proj


def build_plan_dag(store_root: Path, nodes: list[dict], edges: list[dict]) -> None:
    """Ingest-and-apply a plan doc (nodes + edges) into the store at ``store_root``.

    ``nodes``: ``[{"id","title","state"}]`` (state a spawn state).
    ``edges``: ``[{"kind","src","dst"}]`` (kind in the graph's EDGE_KINDS)."""
    graph_ops.apply_ingest(Store.open(store_root), {"nodes": nodes, "edges": edges})


def assign_all(
    store_root: Path,
    template: str,
    node_ids: list[str],
    overrides: dict | None = None,
) -> None:
    """Assign ``template`` (with optional ``overrides``) to every node id."""
    ov = ["--overrides", json.dumps(overrides)] if overrides is not None else []
    for node_id in node_ids:
        _ok(["template", "assign", node_id, template, *ov, "--store", str(store_root)])


def tmp_git_repo(path: Path) -> tuple[str, str, str]:
    """Create a throwaway git repo with two real commits; return
    ``(repo_path, base_sha, tip_sha)`` where tip is one commit ahead of base.

    Used for the integration/reconcile path: merge-record wants tip AHEAD of
    base (``base..tip`` non-empty); reconcile-integration wants a base that
    CONTAINS tip. Callers pass ``--base base_sha`` to merge-record and
    ``--base tip_sha`` to reconcile-integration. Because base does NOT contain
    tip, ``--base base_sha`` to reconcile-integration is the fail-closed
    (not-on-main) direction -- exercised by the negative test."""
    path.mkdir(parents=True, exist_ok=True)

    def g(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=path, capture_output=True, text=True, check=True
        ).stdout.strip()

    g("init", "-q")
    g("config", "user.email", "e2e@test.local")
    g("config", "user.name", "e2e")
    (path / "a.txt").write_text("base\n", encoding="utf-8")
    g("add", "-A")
    g("commit", "-q", "-m", "base")
    base = g("rev-parse", "HEAD")
    (path / "b.txt").write_text("tip\n", encoding="utf-8")
    g("add", "-A")
    g("commit", "-q", "-m", "tip")
    tip = g("rev-parse", "HEAD")
    return str(path), base, tip


# Template that carries a `gate` stage; the override makes that gate satisfiable
# by a recorded verdict rather than the Mini job_gate sentinel (RULE 0: no Mini).
GATE_TEMPLATE = "tier1-impl"
GATE_OVERRIDE = {"gate": {"type": "verdict_recorded"}}


def drive_to_solved(store_root: Path, node_id: str, lane: str = "cm") -> None:
    """The evidence chain to SOLVED (but NOT integrated): dispatch capture ->
    variant-analysis + review + gate verdicts -> gate -> lifecycle walk ->
    solve. Leaves the node solved and not-on-main.

    Assumes ``node_id`` carries a template with a ``gate`` stage (assign
    ``GATE_TEMPLATE`` + ``GATE_OVERRIDE`` first)."""
    s = ["--store", str(store_root)]
    _ok(["capture", "dispatch", "--node", node_id, "--lane", lane, "--stage", "impl", *s],
        stdin="e2e probe dispatch")
    _ok(["verdict", node_id, "--stage", "variant-analysis", "--verdict", "pass", "--reason", "e2e sweep", *s])
    _ok(["verdict", node_id, "--stage", "review", "--verdict", "pass", "--reason", "e2e review", *s])
    _ok(["verdict", node_id, "--stage", "gate", "--verdict", "pass", "--reason", "e2e gate ovr", *s])
    _ok(["gate", node_id, "gate", *s])
    _ok(["state", node_id, "--to", "in-stage", "--reason", "e2e working", *s])
    _ok(["state", node_id, "--to", "in-acceptance", "--reason", "e2e evidence", *s])
    _ok(["solve", node_id, "--reason", "e2e all green", *s])


def drive_to_solved_on_main(
    store_root: Path,
    node_id: str,
    repo: str,
    base_sha: str,
    tip_sha: str,
    lane: str = "cm",
) -> None:
    """``drive_to_solved`` then record the merge and observe integration, so the
    node ends SOLVED and on-main (its tip is contained in ``base_sha``'s branch,
    verified by a real git ancestry check)."""
    drive_to_solved(store_root, node_id, lane=lane)
    s = ["--store", str(store_root)]
    _ok(["merge-record", node_id, "--tip", tip_sha, "--base", base_sha, "--repo", repo, *s])
    _ok(["reconcile-integration", "--repo", repo, "--base", tip_sha, *s])
