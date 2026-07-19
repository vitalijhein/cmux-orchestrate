---
title: "test: orch end-to-end + integration test suite (lifecycle, hooks, parallel, live dispatch)"
type: test
date: 2026-07-17
target_repo: cmux-orchestrate
depth: standard
---

# test: orch end-to-end + integration test suite

**Target repo:** `cmux-orchestrate` (`~/Projects/cmux-orchestrate`). Repo-relative paths throughout. Verification is local and RULE-0-conformant (`.venv/bin/python -m pytest orch/tests/`, ~19s); there is no Mac Mini gate for this repo.

---

## Problem Frame

The orch scheduler-oracle and its Claude Code plugin were exercised end-to-end by hand in a live stress session: a plan-DAG was ingested, driven through routing, dispatch capture, the four-layer fail-closed evidence gate, the full lifecycle, merge-record + `reconcile-integration` (real git ancestry), and the two-part unblock gate; the hook adapter was driven bound (blocks on startable work, SessionStart injects the brief) and unbound (inert, the P1 isolation guarantee); the per-project config surface resolved every layer; and `cmux-fleet.py` swept a real cmux tree. None of that is captured as an automated regression: the existing suite is mostly per-module unit tests. A refactor that silently broke the frontier unblock gate, the hook isolation, or the capacity accounting would pass the current suite.

This plan turns the manual stress test into a durable, automated **integration/e2e** suite that drives the real store + CLI + hook seams (not fabricated events), plus a documented runnable harness for the one scenario that genuinely needs a live cmux lane.

## Goal

Add integration tests that fail if any of these regress, each exercised through the real producer path (`cli.main` / real store), never through hand-built events (this repo's testing rule: real config -> real producer -> real gate):

1. Full DAG lifecycle, ingest to unblock, including all four fail-closed evidence-gate refusals.
2. Plan-complete steady state (everything solved-and-on-main -> nothing startable -> hook inert).
3. Parallel dispatch: occupancy + capacity accounting drives the Stop hook's block/quiet decision.
4. Hook seam / P1 isolation: bound blocks + injects the brief; unbound is `{}`; torn-bound blocks with the diagnostic; a lane session is role-inert.
5. Per-project config resolution surfaced live through a bound project directory.
6. Live nonsense-task dispatch through `cmux-fleet.py` to a real lane, as a documented runnable harness (non-deterministic, not collected by pytest).

## Requirements Trace

| ID | Requirement | Source |
|----|-------------|--------|
| R1 | An e2e test drives ingest -> frontier (startable + why-excluded) -> per-stage routing -> dispatch capture -> the 4 fail-closed solve refusals -> template override -> lifecycle walk -> merge-record + reconcile (real git) -> two-part unblock, asserting the successor flips startable only after solved AND on-main. | scenario 1 |
| R2 | An e2e test asserts the plan-complete steady state: all nodes solved-and-on-main -> frontier startable is empty, brief shows all settled, the Stop hook returns inert. | scenario 2 |
| R3 | An e2e test dispatches to multiple lanes concurrently and asserts occupancy + `free = max_lanes - occupied`, that the Stop hook blocks only with free capacity, and is quiet (inert) at capacity. | scenario 3 |
| R4 | An integration test drives the real hook adapter (`orch hook stop` / `session-start` reading stdin JSON `cwd`): bound project -> Stop blocks on startable work AND SessionStart injects the brief as `additionalContext`; unbound dir -> `{}`; torn bound config -> orchestrator Stop blocks with the "could not be resolved" diagnostic; `ORCH_LANE` set -> orchestrator Stop role-inert. | scenario 4 |
| R5 | An integration test asserts the per-project config surface through a bound project directory resolves store/routing/lanes/prompts/job-api each from the correct layer (env > project > plugin/default). | scenario 5 |
| R6 | A documented runnable harness dispatches a nonsense task end-to-end via `cmux-fleet.py` to a real cmux lane and reconciles it; it depends on live cmux state and is NOT collected by the pytest suite. | scenario 6 |
| R7 | All deterministic tests run locally under the normal suite (`.venv/bin/python -m pytest orch/tests/`) and stay green; none require the Mac Mini, network, or a live cmux. | RULE 0 / testing rule |

## Design

### Real-seam strategy

- **CLI seam by default.** Drive commands through `cli.main([...])` (in-process, no subprocess) and assert on machine-readable output where a `--json` flag exists (`orch frontier --json`, `orch snapshot --json`) or on the store projection (`orch snapshot`). `brief` has no `--json`, so its assertions are on stable substrings of the text block.
- **Hook seam via stdin monkeypatch.** `_cmd_hook` reads `sys.stdin` and resolves the store from `payload["cwd"]` via `resolve_store` (layered). Tests set `sys.stdin` to a `StringIO` of `{"cwd": "<dir>"}`, call `cli.main(["hook", "<event>"])`, capture stdout with `capsys`, and `json.loads` the single decision line. This exercises the real `resolve_store -> handler -> frontier` path, not a stubbed store.
- **Real git for integration/reconcile.** The two-part unblock gate reads `effective_on_main`, which requires an observed `integration` event. `reconcile_integration` uses `latest_tip` (from a merge/integration event) and a real `git` ancestry check. Tests build a throwaway git repo in `tmp_path` with two real commits (base, tip), use those SHAs for `merge-record --tip/--base --repo` and `reconcile-integration --repo/--base`, so the git-ancestry path is genuinely exercised.
- **Isolation.** Every test uses a `tmp_path`-rooted store (`Store.init(name, root_base=tmp_path/...)` or `orch init --root-base tmp_path`), a `tmp_path` project dir for bindings, and `monkeypatch` for `HOME`, `ORCH_STORE`, `ORCH_LANE`, `CMUX_LANES`, `ORCH_JOB_API`. No test touches `~/.claude/orchestrate` or the real cmux tree.

### Template / evidence facts the tests rely on (confirmed this session)

- Class templates: `docs`, `tier1-impl`, `tier2-impl`, `measurement`, `gate-only`. `tier1-impl` has stages impl/review/**gate**/merge; `tier2-impl` has impl/review/merge (no `gate` stage).
- `solve_evidence` requires a VERIFIED `review` verdict (passing) AND a green `gate_result` for stage `gate` (`GATE_STAGE = "gate"`), scoped to the current epoch. Passing verdicts: green/accept/approve/pass/upheld/lgtm.
- The four fail-closed refusals, in order: no `review` verdict -> no `gate` result -> verdict recorded for the wrong stage (a `gate_result@gate` still missing) -> solved but not on-main (frontier keeps the successor blocked).
- To give a node a `gate` stage without a Mini job, assign `tier1-impl` with a `--overrides '{"gate": {"type": "verdict_recorded"}}'` and record a `verdict --stage gate --verdict pass`; this is a legitimate override, and it keeps the suite off the Mini `job_gate` sentinel.
- Legal lifecycle: dispatchable -> in-stage -> in-acceptance -> solved. Frontier startable requires state SOLVED AND `effective_on_main` True.
- Hook handlers: `session-start`, `stop`, `pretool`, `lane-stop`. Orchestrator `stop` blocks only when there is startable work AND free capacity; capacity from `<store>/.orchestration/config.json` `max_lanes` (`orch config set max_lanes N`), occupied = distinct lanes with an occupying dispatch.

## Implementation Units

### U1. Shared e2e helpers (`orch/tests/e2e_helpers.py`)  [foundation]

- **Goal:** one place for the repeated e2e scaffolding so the scenario tests stay readable.
- **Requirements:** R1-R5 (supporting).
- **Dependencies:** none.
- **Files:** create `orch/tests/e2e_helpers.py`.
- **Approach:** pure helpers, no test bodies. Provide:
  - `run_cli(*argv, stdin=None) -> (rc, stdout)`: monkeypatch-free wrapper that sets `sys.stdin` when `stdin` is given, calls `cli.main(list(argv))`, and returns rc + captured stdout (caller passes `capsys` or the helper uses `contextlib.redirect_stdout`). Prefer a `capsys`-based variant to match repo test style.
  - `build_plan_dag(store, nodes, edges)`: ingest a small plan doc (nodes + hard-blocker/soft-ordering/file-collision edges) via `graph_ops.apply_ingest` or `cli.main(["ingest","--apply",...])`.
  - `assign_all(store, template, nodes, overrides=None)`.
  - `tmp_git_repo(path) -> (repo_path, base_sha, tip_sha)`: `git init`, two real commits, return the SHAs (tip ahead of base) for merge-record / reconcile.
  - `drive_to_solved_on_main(store, node, repo, base_sha, tip_sha)`: the full happy-path evidence chain (dispatch capture -> verdict review + gate override -> gate -> lifecycle walk -> solve -> merge-record -> reconcile-integration), so scenario tests that need a solved-and-on-main node do not each re-spell it.
  - `hook_decision(cli, event, cwd, env=None) -> dict`: feed `{"cwd": cwd}` on stdin, run `cli.main(["hook", event])`, return the parsed decision.
- **Patterns to follow:** existing fixtures in `orch/tests/test_routing.py`, `orch/tests/test_jobs.py` (FakeHttp, tmp stores), `orch/tests/test_store_resolve.py` (config writers).
- **Test scenarios:** `Test expectation: none -- helper module, exercised transitively by U2-U4.` Keep it import-clean so a broken helper fails those suites loudly.
- **Verification:** U2-U4 import and use it; `pytest orch/tests/` collects with no import error.

### U2. Full lifecycle + plan-complete e2e (`orch/tests/test_e2e_lifecycle.py`)

- **Goal:** the scenario-1 happy path (ingest to unblock) and the scenario-2 steady state, through the real seam.
- **Requirements:** R1, R2, R7.
- **Dependencies:** U1.
- **Files:** create `orch/tests/test_e2e_lifecycle.py`.
- **Approach:** build a multi-node DAG (e.g. u1 -> {u2,u3,u4}, u4 -> u5, plus a file-collision and a soft-ordering edge) in a tmp store; drive u1 to solved-and-on-main via the helper; assert frontier transitions at each meaningful step through `orch frontier --json` and `orch snapshot --json`.
- **Execution note:** characterization-style -- assert the observed behavior of the real gates, not a hand-built expectation of internal events.
- **Test scenarios:**
  - Ingest applies the DAG: `snapshot --json` shows the 5 nodes and 6 edges; a self-edge or blocking cycle in the doc is refused (reuse a tiny bad doc).
  - Frontier ranks the entry node startable with a critical-path/fan-out reason and excludes the rest with `backlog: needs a positive pin`.
  - Routing: `route u1 --stage impl` and `--stage review` resolve DIFFERENT profiles (per-stage routing).
  - Fail-closed refusal chain (each asserts the specific message and that the node is NOT solved): (a) `solve` with no verdict; (b) after `verdict --stage review --verdict pass`, `solve` still refused for missing `gate`; (c) with a `gate_result` for the WRONG stage present, `solve` still refused for missing `gate@gate`; (d) after full evidence, `solve` succeeds but the successor stays excluded because the blocker is solved-not-on-main.
  - Two-part unblock: after `merge-record` + `reconcile-integration` (real git ancestry) flips `effective_on_main`, `frontier --json` shows the pinned successor startable; the exclusion reason before the flip is `hard-blocker ... (src state solved)`.
  - Covers scenario 2 (PLAN-COMPLETE): drive every node to solved-and-on-main; `frontier --json` startable is empty; `brief` shows all nodes settled and an empty queue; the Stop hook from a bound dir returns `{}` (inert -- nothing to dispatch).
- **Verification:** the file is green under `pytest orch/tests/test_e2e_lifecycle.py`; each fail-closed layer has its own assertion; the unblock flip is asserted before AND after reconcile.

### U3. Hook seam / P1 isolation + per-project config (`orch/tests/test_e2e_hooks.py`)

- **Goal:** the scenario-4 hook-adapter behaviors and the scenario-5 config surface, through the real `resolve_store -> handler -> frontier` path.
- **Requirements:** R4, R5, R7.
- **Dependencies:** U1.
- **Files:** create `orch/tests/test_e2e_hooks.py`.
- **Approach:** build a tmp store with at least one startable node; bind a tmp project dir via `orch use <store>` (or write `.orchestration/config.json` directly); drive the hooks with stdin payloads; also drop project `routing.json` / `prompts/<stage>.md` and set `CMUX_LANES` / `ORCH_JOB_API` to assert the surface layers.
- **Execution note:** drive the REAL hook adapter (`cli.main(["hook", ...])` with monkeypatched stdin), never `hook_stop` in isolation with a hand-built store, so the join through `resolve_store` is proven.
- **Test scenarios:**
  - Bound Stop: `hook stop` from the bound dir returns `{"decision":"block", ...}` whose reason names the startable node and free capacity.
  - Bound SessionStart: `hook session-start` from the bound dir returns `{"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext": <brief>}}` and the brief text contains the store name, the queue, and the ORCH MASTER LOOP.
  - Unbound isolation (the P1 fix): `hook stop` and `hook session-start` from an unbound tmp dir (no `.orchestration`, no `ORCH_STORE`, `HOME` pointed at an empty tmp so no machine default) each return `{}`.
  - Torn bound config: a malformed `.orchestration/config.json` -> orchestrator `hook stop` (no `ORCH_LANE`) returns `{"decision":"block", reason: contains "could not be resolved"}`; a `pretool` event with the same torn config returns `{}` (does not brick Bash).
  - Lane role-guard: with `ORCH_LANE` set, orchestrator `hook stop` is inert (the lane is not the orchestrator); `hook lane-stop` without `ORCH_LANE` is inert.
  - Config surface (scenario 5): `orch use` (no arg) from the bound dir with a project `routing.json`, a project `prompts/impl.md`, `CMUX_LANES` set, and `ORCH_JOB_API` set prints store=project, routing=project, lanes=env, prompts=`project (impl)`, job-api=env; from an unbound dir it prints store=none/inert with routing/lanes/prompts=plugin and job-api=default.
- **Verification:** green under `pytest orch/tests/test_e2e_hooks.py`; the unbound `{}` and the bound block are both asserted on parsed JSON, not substrings of a larger blob.

### U4. Parallel dispatch + capacity (`orch/tests/test_e2e_parallel.py`)

- **Goal:** scenario-3 occupancy/capacity accounting and its effect on the Stop hook.
- **Requirements:** R3, R7.
- **Dependencies:** U1.
- **Files:** create `orch/tests/test_e2e_parallel.py`.
- **Approach:** build a store with several independent dispatchable nodes; `orch config set max_lanes N`; `capture dispatch` each node to a DISTINCT lane; read occupancy from `frontier --json`; drive the Stop hook at below-capacity and at-capacity.
- **Test scenarios:**
  - Occupancy accounting: after capturing K distinct-lane dispatches with `max_lanes = M` (K < M), `frontier --json` reports `lanes K/M busy` and `M - K` free.
  - Stop blocks with free capacity: with startable work AND free lanes, `hook stop` returns block and its reason names the free count.
  - Quiet at capacity: capture dispatches until occupied == `max_lanes`; `hook stop` returns `{}` (inert idle -- legitimate waiting, never a false block) even though unstarted nodes remain.
  - Same-lane re-dispatch does not double-count occupancy (two attempts on one lane = one occupied lane).
  - `reconcile-observed` frees a lane: after freeing, occupancy drops and the Stop hook blocks again if startable work remains.
- **Verification:** green under `pytest orch/tests/test_e2e_parallel.py`; the capacity boundary (below vs at) is asserted on both the frontier count and the hook decision.

### U5. Live nonsense-dispatch harness (`orch/tests/e2e_live/`)  [runnable, not collected]

- **Goal:** scenario-6 real end-to-end dispatch to a live cmux lane, kept out of the deterministic suite.
- **Requirements:** R6.
- **Dependencies:** U1 (may reuse `build_plan_dag`, but must not import test-only fixtures).
- **Files:** create `orch/tests/e2e_live/run_live_dispatch.py` (executable script, NO `test_` prefix so pytest does not collect it) and `orch/tests/e2e_live/README.md`.
- **Approach:** a `__main__` script taking `--lane <cmux-lane> [--store <dir>] [--keep]`. It inits a throwaway store, ingests a single nonsense node (title makes clear it is a disposable e2e probe), assigns a template, dispatches via `cmux-fleet.py send --lanes <lane> --node <lane>=<node> --stage impl --prompt "<nonsense probe>" --orch-store <store>`, then verifies the dispatch was captured (`orch snapshot --json`), runs `cmux-fleet.py sweep`, and `orch reconcile-observed` / `reconcile-integration` as applicable. Prints a PASS/FAIL summary. Never targets a real work lane by default; requires the operator to pass a spare lane.
- **Execution note:** this is operator tooling, not a unit; it must be explicitly runnable (`python orch/tests/e2e_live/run_live_dispatch.py --lane <n>`) and must fail loudly (non-zero exit) if capture or sweep does not reflect the dispatch.
- **Test scenarios:** `Test expectation: none -- non-deterministic live harness. It is the executable regression for the dispatch path; the README documents the manual invocation and the spare-lane requirement.`
- **Verification:** `pytest orch/tests/` does NOT collect it (confirm no `test_`-prefixed callables in the dir); a manual `--lane` run against a spare cmux lane exits 0 and the probe node shows a captured dispatch. The README states the live-cmux dependency and that it is excluded from CI/local pytest.

## Scope Boundaries

- **Integration/e2e only, not a unit-test rewrite.** The existing per-module unit tests stay; this suite adds the cross-module scenarios they do not cover. No existing test is deleted or restructured.
- **No Mini `job_gate` path.** The suite deliberately uses a `verdict_recorded` gate override rather than submitting a real Mini job; testing the `job_gate` sentinel against the live Mini is out of scope (and RULE-0-relevant).
- **The live harness is not wired into CI or the default pytest run.** It is operator-invoked only.
- **No new orch behavior.** This plan adds tests and one runnable harness; it must not change `orch/` or `cmux-fleet.py` behavior. If a test cannot be written without a code change, that is a finding to surface, not a silent production edit.

## Verification

- Local, RULE-0-conformant: `.venv/bin/python -m pytest orch/tests/` green after each unit, run from `~/Projects/cmux-orchestrate`.
- Phased U1 -> U2/U3/U4 (independent, can land in any order after U1) -> U5.
- The four fail-closed refusals, the unblock flip (before/after reconcile), the unbound `{}` isolation, and the capacity boundary are each asserted explicitly -- these are the regressions the suite exists to catch.
- `pytest orch/tests/` must NOT collect the live harness; confirm the collected test count rises only by the deterministic files.
