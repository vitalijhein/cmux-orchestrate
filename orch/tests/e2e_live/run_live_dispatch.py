#!/usr/bin/env python3
"""Live end-to-end dispatch probe.

Dispatch a DISPOSABLE nonsense task to a real cmux lane via cmux-fleet.py, then
verify that orch captured the dispatch, that a sweep reads the lane, and that
idle reconciliation retains its capacity. The harness then records explicit
``worker_terminal`` evidence and verifies that only this terminal fact releases
the lane. This is the executable regression for the real dispatch path
(cmux-fleet lane resolution + capture-before-dispatch + sweep + reconcile).

It is deliberately NOT a pytest (no ``test_`` prefix, lives outside the
collected suite) because it needs a live cmux tree and a spare lane, so it can
never be deterministic. Run it by hand against a spare, IDLE lane:

    python orch/tests/e2e_live/run_live_dispatch.py --lane 303

Options:
    --lane LANE     cmux lane token (must exist in the resolved lanes.json)
    --store DIR     store dir (default: a throwaway temp store, removed on exit)
    --stage impl    also render+route the implementation template (full path);
                    omit for a raw harmless probe prompt (default)
    --keep          keep the throwaway store on exit (for inspection)

Exit code 0 on PASS, nonzero on FAIL. The probe prompt tells the receiving agent
to acknowledge and do nothing, so it is safe to send to an idle worker lane.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]  # e2e_live -> tests -> orch -> repo root
PY = str(REPO / ".venv" / "bin" / "python")
FLEET = str(REPO / "cmux-fleet.py")
NODE = "e2e-probe"
PROBE_PROMPT = (
    "DISPOSABLE ORCH E2E PROBE. This is an automated end-to-end orchestration "
    "test, not real work. Reply with exactly: PROBE-ACK. Do NOT edit files, run "
    "commands, or take any other action. Then stop."
)
PROBE_POLICY = json.dumps(
    {
        "schema_version": 1,
        "source_file_ceiling": 0,
        "generated_artifact_treatment": "count",
        "allowed_generated_paths": [],
        # Lease preparation attaches the exact isolated checkout.
        "permitted_checkout_paths": [],
        "browser_authority": "deny",
        "local_renderer_authority": [],
    },
    separators=(",", ":"),
    sort_keys=True,
)


def orch(args: list[str], store: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [PY, "-m", "orch", *args, "--store", store],
        input=stdin, capture_output=True, text=True, cwd=str(REPO),
    )


def fleet(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [PY, FLEET, *args], capture_output=True, text=True, cwd=str(REPO),
    )


def fail(msg: str) -> None:
    print(f"FAIL: {msg}")
    sys.exit(1)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lane", required=True, help="cmux lane token (spare/idle)")
    ap.add_argument("--store", default=None)
    ap.add_argument(
        "--stage",
        choices=["impl"],
        default=None,
        help="exercise stage routing with the implementation route",
    )
    ap.add_argument("--keep", action="store_true")
    ap.add_argument(
        "--require-working", action="store_true",
        help="require the lane to become WORKING after Enter (needs a live agent "
        "in the lane); default sends with --no-verify and proves the dispatch via "
        "the orch capture instead of the cmux Working spinner",
    )
    a = ap.parse_args()

    tmp = None
    if a.store:
        root_base, name = str(Path(a.store).parent), Path(a.store).name
    else:
        tmp = tempfile.mkdtemp(prefix="orch-e2e-live-")
        root_base, name = tmp, "e2e-live"
    store = str(Path(root_base) / name)

    try:
        # 1. init (takes --root-base + name, NOT --store) + ingest a nonsense node
        r = subprocess.run(
            [PY, "-m", "orch", "init", name, "--root-base", root_base],
            capture_output=True, text=True, cwd=str(REPO),
        )
        if r.returncode != 0 and "already" not in (r.stderr + r.stdout):
            fail(f"init: {r.stderr or r.stdout}")

        doc = {"nodes": [{"id": NODE, "title": "disposable e2e probe", "state": "dispatchable"}], "edges": []}
        doc_path = Path(root_base) / "probe_doc.json"
        doc_path.write_text(json.dumps(doc), encoding="utf-8")
        r = orch(["ingest", "--apply", str(doc_path)], store=store)
        if r.returncode != 0:
            fail(f"ingest: {r.stderr or r.stdout}")
        print(f"OK: ingested node {NODE!r} into {store}")

        send = [
            "send", "--lanes", a.lane, "--node", f"{a.lane}={NODE}",
            "--orch-store", store, "--prompt", PROBE_PROMPT,
            "--policy", PROBE_POLICY,
        ]
        if not a.require_working:
            # The harness proves the dispatch via the orch capture below, not the
            # cmux Working spinner, so it runs against any resolvable lane (a spare
            # idle pane need not be a live agent). --require-working opts into the
            # full verify when a live agent is present in the lane.
            send += ["--no-verify"]
        if a.stage:
            r = orch(["template", "assign", NODE, "tier2-impl"], store=store)
            if r.returncode != 0:
                fail(f"template assign: {r.stderr or r.stdout}")
            base = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                cwd=str(REPO),
            )
            if base.returncode != 0:
                fail(f"resolve implementation base: {base.stderr or base.stdout}")
            send += [
                "--stage", a.stage,
                "--base-revision", base.stdout.strip(),
            ]

        # 2. dispatch via cmux-fleet (capture-before-dispatch is fail-closed)
        print(f"dispatching probe to lane {a.lane} ...")
        r = fleet(send)
        print(r.stdout.strip())
        if r.returncode != 0:
            fail(f"cmux-fleet send: {r.stderr or r.stdout}")

        # 3. verify orch captured the dispatch
        r = orch(["snapshot", "--json"], store=store)
        if r.returncode != 0:
            fail(f"snapshot: {r.stderr or r.stdout}")
        snap = json.loads(r.stdout)
        node = next((n for n in snap["nodes"] if n["id"] == NODE), None)
        if node is None:
            fail("probe node missing from snapshot")
        captured = node.get("lane") == a.lane or any(
            e.get("type") == "dispatch_attempted" for e in node.get("recent_events", [])
        )
        if not captured:
            fail(f"no dispatch captured for {NODE} on lane {a.lane}: {node}")
        print(f"OK: dispatch captured (lane={node.get('lane')})")
        attempt = None
        for event in reversed(node.get("recent_events", [])):
            if event.get("type") != "dispatch_attempted":
                continue
            match = re.search(r"(?:^| )attempt=(\d+)(?: |$)", event.get("detail", ""))
            if match:
                attempt = int(match.group(1))
                break
        if attempt is None:
            fail(f"dispatch attempt missing from node snapshot: {node}")

        # 4. sweep reads the lane
        r = fleet(["sweep", a.lane])
        print(f"sweep: {r.stdout.strip()}")

        # 5. IDLE is diagnostic: reconcile records it but retains capacity.
        r = orch(["reconcile-observed", "--idle", a.lane, "--include-fresh"], store=store)
        if r.returncode != 0:
            fail(f"reconcile-observed: {r.stderr or r.stdout}")
        r = orch(["snapshot", "--node", NODE, "--json"], store=store)
        if r.returncode != 0:
            fail(f"snapshot after idle observation: {r.stderr or r.stdout}")
        node = json.loads(r.stdout)
        if node.get("dispatch_outcome") != "worker_idle":
            fail(f"idle observation was not persisted as worker_idle: {node}")
        r = orch(["frontier", "--json"], store=store)
        if r.returncode != 0:
            fail(f"frontier after idle observation: {r.stderr or r.stdout}")
        occupied_idle = json.loads(r.stdout)["occupied_lanes"]
        if occupied_idle < 1:
            fail("worker_idle incorrectly released dispatch capacity")
        print("OK: worker_idle remained diagnostic and retained capacity")

        # 6. Only explicit terminal evidence releases the dispatch.
        r = orch(
            [
                "capture", "result", "--node", NODE, "--lane", a.lane,
                "--attempt", str(attempt), "--outcome", "worker_terminal",
            ],
            store=store,
        )
        if r.returncode != 0:
            fail(f"record worker_terminal: {r.stderr or r.stdout}")
        r = orch(["snapshot", "--node", NODE, "--json"], store=store)
        if r.returncode != 0:
            fail(f"snapshot after terminal evidence: {r.stderr or r.stdout}")
        node = json.loads(r.stdout)
        if node.get("dispatch_outcome") != "worker_terminal":
            fail(f"terminal evidence was not persisted: {node}")
        r = orch(["frontier", "--json"], store=store)
        if r.returncode != 0:
            fail(f"frontier after terminal evidence: {r.stderr or r.stdout}")
        occupied_terminal = json.loads(r.stdout)["occupied_lanes"]
        if occupied_terminal != occupied_idle - 1:
            fail(
                "worker_terminal did not release exactly one lane of capacity: "
                f"before={occupied_idle} after={occupied_terminal}"
            )
        print("OK: explicit worker_terminal evidence released the lane")

        print("PASS: live dispatch e2e completed")
        return 0
    finally:
        if tmp and not a.keep:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
