"""Shared scaffolding for the orch e2e / integration suite.

These helpers drive the REAL seams (``cli.main`` in-process, real store, real
git for integration), never hand-built events, per this repo's testing rule:
real config -> real producer -> real gate. Import-clean on purpose -- a broken
helper fails the e2e suites loudly at collection.
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from orch import cli
from orch import graph as graph_ops


def run_cli(argv: list[str], stdin: str | None = None) -> tuple[int, str, str]:
    """Run ``cli.main(argv)`` in-process; return ``(rc, stdout, stderr)``.

    Captures both streams via redirect (not capsys, so helpers stay self-
    contained) and, when ``stdin`` is given, swaps ``sys.stdin`` for the hook
    adapter which reads a JSON payload from it. Fail-closed refusals surface as
    ``rc == 2`` with the ``orch: ...`` message on STDERR (cli.main's OrchError
    handler); the hook adapter prints its decision JSON on STDOUT. Environment
    (ORCH_LANE, ORCH_STORE, ...) is process-global; tests set it with
    monkeypatch before calling."""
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


def hook_decision(event: str, cwd: Path, stdin_extra: dict | None = None) -> dict:
    """Drive the real hook adapter for ``event`` with ``{"cwd": cwd}`` on stdin;
    return the parsed decision dict (``{}`` when the hook is inert)."""
    payload: dict = {"cwd": str(cwd)}
    if stdin_extra:
        payload.update(stdin_extra)
    _rc, out, _err = run_cli(["hook", event], stdin=json.dumps(payload))
    return json.loads(out.strip() or "{}")


def build_plan_dag(store_root: Path, nodes: list[dict], edges: list[dict]) -> None:
    """Ingest-and-apply a plan doc (nodes + edges) into the store at ``store_root``.

    ``nodes``: ``[{"id","title","state"}]`` (state a spawn state).
    ``edges``: ``[{"kind","src","dst"}]`` (kind in the graph's EDGE_KINDS)."""
    from orch.store import Store

    store = Store.open(store_root)
    graph_ops.apply_ingest(store, {"nodes": nodes, "edges": edges})


def assign_all(
    store_root: Path,
    template: str,
    node_ids: list[str],
    overrides: dict | None = None,
) -> None:
    """Assign ``template`` (with optional ``overrides``) to every node id."""
    argv_tail = ["--store", str(store_root)]
    ov = ["--overrides", json.dumps(overrides)] if overrides is not None else []
    for node_id in node_ids:
        rc, _out, err = run_cli(
            ["template", "assign", node_id, template, *ov, *argv_tail]
        )
        assert rc == 0, f"template assign {node_id} failed: {err}"


def tmp_git_repo(path: Path) -> tuple[str, str, str]:
    """Create a throwaway git repo with two real commits; return
    ``(repo_path, base_sha, tip_sha)`` where tip is one commit ahead of base.

    Used for the integration/reconcile path: merge-record wants tip AHEAD of
    base (``base..tip`` non-empty); reconcile-integration wants a base that
    CONTAINS tip. Callers pass ``--base base_sha`` to merge-record and
    ``--base tip_sha`` to reconcile-integration."""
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


def drive_to_solved_on_main(
    store_root: Path,
    node_id: str,
    repo: str,
    base_sha: str,
    tip_sha: str,
    lane: str = "cm",
) -> None:
    """Take a dispatchable node all the way to SOLVED-and-on-main through the
    real evidence chain: dispatch capture -> review + gate verdicts -> gate ->
    lifecycle walk -> solve -> merge-record -> reconcile-integration.

    Assumes ``node_id`` already carries a template with a ``gate`` stage (assign
    ``GATE_TEMPLATE`` + ``GATE_OVERRIDE`` first). Asserts each step succeeds."""
    s = ["--store", str(store_root)]

    def ok(argv: list[str], stdin: str | None = None) -> str:
        rc, out, err = run_cli(argv, stdin=stdin)
        assert rc == 0, f"step failed rc={rc}: {argv}\n{out}{err}"
        return out

    ok(["capture", "dispatch", "--node", node_id, "--lane", lane, "--stage", "impl", *s],
       stdin="e2e probe dispatch")
    ok(["verdict", node_id, "--stage", "review", "--verdict", "pass",
        "--reason", "e2e review pass", *s])
    ok(["verdict", node_id, "--stage", "gate", "--verdict", "pass",
        "--reason", "e2e gate via override", *s])
    ok(["gate", node_id, "gate", *s])
    ok(["state", node_id, "--to", "in-stage", "--reason", "e2e working", *s])
    ok(["state", node_id, "--to", "in-acceptance", "--reason", "e2e evidence", *s])
    ok(["solve", node_id, "--reason", "e2e all green", *s])
    ok(["merge-record", node_id, "--tip", tip_sha, "--base", base_sha,
        "--repo", repo, *s])
    ok(["reconcile-integration", "--repo", repo, "--base", tip_sha, *s])
