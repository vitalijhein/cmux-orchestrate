---
title: "feat: orch scheduler-oracle CLI and event-sourced orchestration store"
type: feat
date: 2026-07-16
origin: docs/brainstorms/2026-07-16-stateful-dag-orchestration-requirements.md
---

# feat: orch scheduler-oracle CLI and event-sourced orchestration store

**Target root:** the `orch` package, its tests, and its project files live in the user-global skill directory `~/.claude/skills/cmux-orchestrate/` (written as `SKILL/` below). Project-side artifacts (rendered exports, ledgers) are repo-relative to `/Users/example/Projects/example-project`; the store's per-project data lives at `~/.claude/orchestrate/<project>/` per P1, outside any repo worktree.

## Summary

Build `orch`: a scheduler-oracle CLI plus append-only event-sourced store that holds an orchestration program as a DAG of work-unit nodes with stage templates, fail-closed evidence gates, and a ranked frontier. Deliverable 1 (Phases A+B) is the thin live layer: store, graph, evidence engine, frontier, capture instrumentation, and `orch brief`, deployed shadow-alongside-prose on the running program. Deliverable 2 (Phase C) reconstructs the 5-day Plan000-009 run and proves the system with a targeted point-in-time replay plus an independent oracle-quality measurement. The frontier becomes binding only after the proof.

---

## Problem Frame

A 5-day, ~250 MB orchestration session exposed the cost of prose-based state: hand-written compaction payloads, per-wake state re-derivation, adjudications decaying in ledger prose, and provenance traps (DONE-sentinel, censored timings) that only external correction caught. Full framing, requirements R1-R28, actors, flows F1-F5, and acceptance examples AE1-AE7 live in the origin document (see origin: docs/brainstorms/2026-07-16-stateful-dag-orchestration-requirements.md). This plan implements all of it and closes the integrity gaps found in flow analysis.

---

## Requirements

Plan-level requirements; each traces to the origin doc or to a flow-analysis gap closure. Origin R1-R28 are all in scope; the entries below restate them only where the plan adds precision.

**Store integrity and concurrency**

- P1. The store lives at `~/.claude/orchestrate/<project>/` (one dir per project): one JSONL event file per node plus `graph.json`. `orch init` refuses a store path on a synced or network filesystem (iCloud/Dropbox/NFS detection), fail-closed (origin R3; gap G12).
- P2. Event appends follow the Decision-Journal contract: deterministic `json.dumps(sort_keys=True)` single lines, per-line `crc32`, projection-time torn-write detection that surfaces (never absorbs) a corrupt line, hard refusal of unknown `schema_version` (origin R3; docs/solutions/architecture-patterns/content-addressed-decision-journal.md).
- P3. Every event carries a per-store monotonic ordinal; total order is `(timestamp, ordinal)`. Reconstructed events get a deterministic inferred ordinal (ledger line order, commit topo-order) marked `inferred` (gap G5).
- P4. `graph.json` mutations run under an OS-advisory `flock` (auto-released on holder death) and `graph.json` registration is the single atomic commit point for multi-object writes: spawn creates the node file idempotently first, then commits the edge; orphan node files and dangling edges surface at projection as explicit findings (gaps G2, G3).
- P5. Claim appends target registered nodes only; an append to an unregistered node id fails closed with a typed error (gap G7). All claim writers share the store's local filesystem; Mini-side facts enter only via the Mac-side wrapper (gap G18).

**Lifecycle and graph**

- P6. Nodes carry an explicit state machine derived from the observed program vocabulary: `draft`, `backlog`, `dispatchable`, `in-stage`, `blocked`, `in-acceptance`, `held`, `merged/complete`, `superseded`, `transferred`, `abandoned`, `cancelled`, with legal backward transitions (`reopened` on regression, from `in-acceptance`, `held`, and `merged`). Reopen semantics: reopening re-activates the node's blocking edges toward successors (surfaced as findings, never silently reverted) and completion counting is per lifecycle epoch, so a re-merge never double-counts. `unknown/incomplete` is a projection-only pseudo-state, not a transition target. Backlog-by-design requires a positive signal; otherwise a node with no stage events projects as `unknown/incomplete` (origin R24; gaps G1, G11).
- P7. Typed edges per origin R1 (`hard-blocker`, `soft-ordering`, `file-collision`, `spawned-from`) plus `superseded-by`. Ingestion validates cycles, dangling refs, orphans, and diffs against the existing graph on re-ingest (origin R19).

**Evidence and stages**

- P8. Stage templates are data files; `tier1-impl`, `tier2-impl`, `measurement`, `docs`, `gate-only` ship as defaults aligned with the risk-tier amendment (origin R13; docs/agent-runs/plan000-critical-path.md).
- P9. Evidence predicates re-read primary sources at evaluation time: the job service's per-job `/state` and `/logs` endpoints, raw gate output. The two-step poll is a hard primitive: terminality via `state`, pass evidence only via gate-own sentinel with exact counts (the recall gate asserts the exact line `22 passed, 1 skipped`). `state=done`, `exit_code`, and wrapper DONE lines are terminality, never pass evidence (origin R11, R14, R23; docs/solutions/remote-compute/mini-done-sentinel-can-carry-failure.md).
- P10. All seven job terminal states are modeled, mirroring the repo's `TERMINAL_STATES` (`done`, `failed`, `timed_out`, `crashed`, `oom_killed`, `stalled`, `cancelled`); only `done` plus matching sentinel can satisfy a gate stage; every other terminal state fails closed with reason recorded, and an unmodeled future state hits a fail-closed catch-all. A timeout is a distinct provenance state, never a measurement (gap G10; origin R14 censored-timing predicate: wall seconds + configured ceiling + kill flag, ceiling-proximity fails closed as censored; if the `/state` record lacks wall-time/kill fields, derive censoring from the `timed_out` state itself).
- P11. Unexpected skips fail closed: a gate expecting `22 passed, 1 skipped` treats any other skip count as NO-GO (docs/solutions/workflow-issues/lane-gate-skips-hide-regressions.md).
- P12. The override verb splits into `rule-defect override` (predicate mis-specified; does not alter evidence status) and `evidence-waiver` (louder, reason-mandatory, marks the gate `unmet-but-waived`, never `satisfied`) (origin R15; gap G14).
- P13. Completion events ("unit DONE") carry the committed tip SHA (exact 40-char width validated before the hex class) and `orch` verifies ancestry (`base..tip` non-empty) before recording completion (docs/solutions/workflow-issues/lost-pointer-marker-without-commit.md; docs/solutions/security-issues/exact-length-hex-required-for-sha-pinning.md).

**Oracle and capture**

- P14. `orch frontier` returns startable nodes ranked by unblock fan-out, then critical-path length, tier and lane-warmth tiebreakers, each with an explanation and a frontier snapshot id; `dispatched` events carry the snapshot ref they were computed against (origin R6-R9; gap G9).
- P15. Capture-before-dispatch, fail-closed: the capture hook durably appends `dispatch_attempted` before the send (append failure aborts the send), then reconciles each lane's WORKING/NOT-WORKING outcome into the event; retries key on `(node, lane, attempt)` (origin R10; gaps G4, G16). The dispatch spec carries the node id (the lane-to-node association is supplied at send time). The `node: unknown` fallback is permitted only in shadow mode or for non-node sends (ad-hoc queries); in binding mode a dispatch without a node mapping or override aborts, and reconciliation must either force a node association or mark the lane's work as unattributed.
- P16. Verified events are emitted only by verifying verbs (`orch gate`, `orch merge-record`, `orch verdict`, `orch adjudicate`); the result-summary event (origin R16) is claim-authority projection convenience, never scheduling-authoritative (origin R12; gap G17). `stage complete`'s completion write is serialized through the `graph.json` flock as its commit point, making evidence-eval plus completion-append plus state transition one serialized operation; the U3 idempotency assertion targets the projected completion (gap G8).

**Reconstruction and replay**

- P17. Extractors parse the ledger's H2 event sections in both observed date formats, harvest machine tokens (`SATISFIED_BY`, `SUPERSEDED_BY`, `MERGED` + SHA, job ids), and mark every event `reconstructed` with a source pointer; unknown fields stay absent (origin R20, R21).
- P18. Reconstructed events carry provenance `primary-reread` or `ledger-transcribed`; a reconstructed event is `verified` only when its primary source (job service record) was re-read. The R23 trap proofs run against re-read primaries (gap G13).
- P19. Ledger corrections are tagged `new-information` or `re-adjudication-of-standing-evidence`; replay keeps the former invisible to earlier point-in-time state and proves the gate catches the latter (gap G6). The DRAFT-merge-read-as-complete incident is a fourth trap regression case alongside origin R23's three.
- P20. Replay reconstructs graph state per decision point (discovery timestamps, corrections as later events) over the targeted corpus (traps + sampled set); divergence classification is coverage, not quality; oracle quality scores against the user-pinned held-out set plus forward shadow scoring, reported separately (origin R22, R28).

**Live operation**

- P21. The thin live layer deploys shadow-alongside-prose on the running program; the store is non-authoritative during shadow, prose/store divergences are captured findings, and go-live (binding frontier) has a named rollback back to shadow (origin R26; gap G15).
- P22. `orch brief` renders the five-block payload from the store; monitors register in the store for post-compaction re-arm (origin R25, R27).

---

## Key Technical Decisions

- **Code home: the cmux-orchestrate skill dir (user decision).** `orch` is cross-project orchestration tooling and lives beside `cmux-fleet.py` as a self-contained uv project (`SKILL/pyproject.toml`, own lockfile, pydantic v2 + pytest as its only deps). It never imports from the tct tree; lanes and the orchestrator invoke it via `uv run --project ~/.claude/skills/cmux-orchestrate orch ...` or the `SKILL/orch-cli` launcher. Rationale: survives across programs and repos; worktrees always reach it by absolute path; no coupling to any repo venv.
- **Thin self-owned job-service client.** Rather than importing `tools/backtest/chunked_year_submit.py`'s `MiniJobServiceClient` across the tree boundary, `orch` implements the same tiny contract (stdlib `urllib`, per-job `/state` and `/logs?tail=` endpoints, `TERMINAL_STATES`) itself. Deliberate small duplication for independence; the contract is stable and ~50 lines.
- **Pydantic v2 for events at the I/O boundary, frozen dataclasses internally.** Mirrors the repo rule (`.claude/rules/objects-vs-data.md`): the event taxonomy crossing the JSONL boundary is pydantic (validation + serialization); in-memory projections are frozen dataclasses.
- **Store contract lifted from the Decision Journal.** Deterministic serialization, per-line crc32, torn-write surfacing, `schema_version` hard-refusal, explicit coverage-gap states instead of silent absence. Proven in this project at month scale.
- **Event-sourced, single append path.** All writes go through one writer module; no public entrypoint bypasses validation (contract-bite negative controls per docs/solutions/logic-errors/master-gate-writer-validation-bypass-class.md).
- **`flock` for graph mutations, atomic-commit-point ordering for multi-object writes.** OS-advisory locks self-heal on holder death; spawn is node-file-first (idempotent), edge-commit-second, so a crash leaves a detectable orphan, never a dangling edge.
- **Capture-before-dispatch.** The store append is a precondition of the send. This couples dispatching to store availability by design: an uncapturable dispatch is the fail-open the system exists to kill.
- **RULE 1 as architecture.** Absent facts are absent, never defaulted; gates fail closed; `unknown/could-not-evaluate` is always distinct from `clean`; every consumed field has a proven producer.

---

## High-Level Technical Design

```mermaid
flowchart TB
  subgraph skill [SKILL/: orch package]
    CLI[orch CLI verbs] --> W[writer: validated append]
    CLI --> PRJ[projection + torn-write guard]
    CLI --> FR[frontier oracle + snapshot ids]
    CLI --> EV[evidence engine: predicates re-read primaries]
    CLI --> RP[replay harness]
    FLEET[cmux-fleet.py capture hook] --> W
    JOB[job wrapper: submit/poll/two-step read] --> W
  end
  subgraph store [~/.claude/orchestrate/tct/]
    NJ[(per-node JSONL)]
    GJ[(graph.json under flock)]
  end
  W --> NJ
  CLI --> GJ
  EV -->|/state + /logs re-read| MINI[Mini Job Service]
  PRJ --> BR[orch brief]
  PRJ --> EX[export -> docs/agent-runs/]
  subgraph sources [reconstruction sources]
    LG[ledgers] --> XT[extractors] --> W
    GH[git history] --> XT
    MJ[Mini job records] --> XT
  end
  RP --> PR[proof report: coverage + traps + quality]
```

Node lifecycle (P6):

```mermaid
stateDiagram-v2
  [*] --> draft
  draft --> backlog: spawn (non-blocking)
  draft --> dispatchable: ingest/unblocked
  backlog --> dispatchable: pin or blocking edge
  dispatchable --> in_stage: dispatch
  in_stage --> blocked: blocker discovered
  blocked --> dispatchable: unblocked
  in_stage --> in_acceptance: stages complete
  in_acceptance --> held: verified, merge deferred
  in_acceptance --> merged: merge recorded (SHA + ancestry)
  held --> merged
  in_acceptance --> in_stage: reopened (regression)
  held --> in_stage: reopened (regression)
  merged --> in_stage: reopened (regression)
  dispatchable --> superseded
  in_stage --> transferred: ownership moved
  backlog --> abandoned
  in_stage --> cancelled
  superseded --> [*]
  transferred --> [*]
  abandoned --> [*]
  cancelled --> [*]
  merged --> [*]
```

---

## Output Structure

```text
SKILL/                                  # ~/.claude/skills/cmux-orchestrate/
  pyproject.toml                        # uv project: pydantic v2, pytest
  orch-cli                              # thin launcher (uv run shim)
  orch/
    __init__.py
    cli.py                              # argparse verb dispatch
    schema.py                           # pydantic event taxonomy, node/edge models
    store.py                            # append writer, crc32, projection, ordinal
    graph.py                            # graph.json, flock, spawn/edge/ingest
    lifecycle.py                        # state machine + legal transitions
    stages.py                           # template loading
    evidence.py                         # predicates, primary-source re-read, overrides
    frontier.py                         # ranking, explanations, snapshots
    jobs.py                             # job-service client + wrapper + two-step poll
    capture.py                          # dispatch capture, claim verb backend
    brief.py                            # five-block brief
    export.py                           # docs/agent-runs renderer
    reconstruct/
      __init__.py
      ledger.py                         # H2 parser, both date formats, tokens
      gitlog.py                         # merge/commit extraction
      jobsvc.py                         # job-record re-read
    replay.py                           # point-in-time projection, corpus, proof report
    templates/                          # stage templates as data (json)
    tests/                              # pytest, fast, run via uv
```

---

## Implementation Units

### Phase A — Store core

### U1. Package scaffold, event schema, store primitives

- **Goal:** A validated append-only store with fail-closed init.
- **Requirements:** P1, P2, P3, P5; origin R1-R5.
- **Dependencies:** none.
- **Files:** `SKILL/pyproject.toml`, `SKILL/orch-cli`, `SKILL/orch/__init__.py`, `SKILL/orch/schema.py`, `SKILL/orch/store.py`, `SKILL/orch/cli.py`, `SKILL/orch/tests/test_schema.py`, `SKILL/orch/tests/test_store.py`.
- **Approach:** Pydantic v2 event taxonomy (base event: timestamp, ordinal, author, authority, event type, source refs; optional fields absent-not-defaulted). Writer module is the only append path; deterministic serialization + crc32 per line; projection verifies crc32 and line shape, surfacing corrupt lines as explicit findings. `orch init <project>` creates the store dir, refuses synced/network filesystems, stamps `schema_version`; readers hard-refuse unknown versions.
- **Execution note:** Test-first; the store is the foundation everything trusts.
- **Patterns to follow:** `docs/solutions/architecture-patterns/content-addressed-decision-journal.md`; `tct/io/persistence/execution_receipts.py` (append shape); `tct/io/persistence/events_jsonl.py` (crc32/tail-hash); `.claude/rules/objects-vs-data.md`.
- **Test scenarios:**
  - Append then project round-trips all fields; unknown optional fields stay absent (no fabricated defaults).
  - A hand-corrupted line (truncated mid-JSON) projects as an explicit torn-write finding, not a silent skip; subsequent lines still project. Covers origin AE5 discipline.
  - Unknown `schema_version` refuses with a typed error.
  - Ordinals are strictly monotonic across two interleaved writer processes (spawn two subprocesses appending concurrently; assert no duplicate ordinal, no interleaved corrupt line).
  - `orch init` on a path under a simulated synced dir (marker-based detection) exits non-zero with the reason; on a valid path it creates the layout.
  - Claim append to an unregistered node id fails with a typed error and writes nothing.
- **Verification:** `uv run pytest SKILL/orch/tests/test_store.py test_schema.py` green; a manual `orch init` + `orch event append` + `orch show <node>` round-trip works from a different cwd (worktree simulation).

### U2. Graph, lifecycle state machine, spawn and ingestion

- **Goal:** Typed-edge DAG with crash-safe mutation and the full observed node lifecycle.
- **Requirements:** P4, P6, P7; origin R1, R17-R19.
- **Dependencies:** U1.
- **Files:** `SKILL/orch/graph.py`, `SKILL/orch/lifecycle.py`, `SKILL/orch/tests/test_graph.py`, `SKILL/orch/tests/test_lifecycle.py`.
- **Approach:** `graph.json` mutations under `fcntl.flock` on a sentinel lock (context manager, auto-release on death, per `tct/io/persistence/retention.py` pattern); atomic rewrite via tmp+fsync+`os.replace`. Spawn: create node file idempotently, then commit edge+node registration in one graph write. Lifecycle as an explicit transition table; illegal transitions raise. Ingestion takes an LLM-produced node/edge JSON, validates (cycles, dangling refs, orphans), and diffs against the current graph.
- **Test scenarios:**
  - Crash injection between node-file creation and graph commit (kill the process between the two writes): re-run detects the orphan file as an explicit finding; retrying the spawn is idempotent. Covers gap G2.
  - Lock holder killed mid-mutation: a second process acquires the lock without manual cleanup (flock auto-release). Covers gap G3.
  - Cycle in ingested plan refused with the cycle path, no partial mutation (origin AE6).
  - Re-ingest diff reports added/removed/changed nodes and edges exactly.
  - Every legal transition of the P6 state machine accepted; a sample of illegal ones (merged -> backlog, superseded -> in_stage) raise.
  - Reopen path: merged -> in_stage on a regression event preserves full history.
- **Verification:** graph tests green; `orch spawn`/`orch block`/`orch ingest --diff` behave per scenarios from the CLI.

### U3. Stage templates and evidence engine

- **Goal:** Data-driven stage sequences whose completion is provable only from primary-source evidence.
- **Requirements:** P8-P13; origin R13-R16, R23.
- **Dependencies:** U1, U2.
- **Files:** `SKILL/orch/stages.py`, `SKILL/orch/evidence.py`, `SKILL/orch/templates/*.json`, `SKILL/orch/tests/test_evidence.py`, `SKILL/orch/tests/test_stages.py`.
- **Approach:** Templates as JSON data (stage list + per-stage evidence predicate spec). Predicates evaluate against the event log AND re-read primaries via `jobs.py` (U5 provides the client; U3 defines the predicate interface with an injectable reader so tests stub it). Measurement predicate: requires wall seconds + configured ceiling + kill flag; ceiling-proximity or fired kill evaluates `censored/unknown` (fail-closed). Recall predicate: exact-line match `22 passed, 1 skipped`; any other skip count is NO-GO. Override verbs per P12 (two event classes). `stage complete` idempotent on `(node, stage)` and atomic w.r.t. concurrent graph mutation (gap G8).
- **Execution note:** Test-first; every predicate lands with a fires-on-present AND fails-closed-on-absent pair (RULE 1 seam discipline).
- **Patterns to follow:** `docs/solutions/remote-compute/mini-done-sentinel-can-carry-failure.md` (two-step poll); `.claude/skills/remote-compute/scripts/parse_shard_result.py` (log-side validation shape); `docs/solutions/logic-errors/master-gate-writer-validation-bypass-class.md` (no validator bypass).
- **Test scenarios:**
  - Review stage without a `verdict` event refuses completion naming the missing predicate; passes after the verdict verb emits it (origin AE1).
  - Gate stage with job `state=done` but missing gate sentinel in the log tail: FAILED (DONE-sentinel trap, origin R23).
  - Measurement with wall seconds at the ceiling and kill flag set: censored/unknown, never a pass (origin AE4).
  - Recall log `17 passed, 6 skipped`: NO-GO despite green exit (P11).
  - Each of `failed`, `timed_out`, `crashed`, `oom_killed`, `stalled`, `cancelled` job records cannot satisfy a gate stage; reason recorded; an unknown terminal string hits the fail-closed catch-all (P10).
  - Evidence-waiver override marks the gate `unmet-but-waived`, never `satisfied`; rule-defect override leaves evidence status untouched; both are loud events with reasons (P12; origin AE2 analog).
  - A result-summary event alone never satisfies a gate predicate (P16 non-authoritative guard).
  - Two concurrent `stage complete` invocations converge to exactly one projected completion (serialized through the graph lock, P16).
  - Completion event with a 39-char SHA refused; 40-char accepted only when ancestry `base..tip` is non-empty (P13; stub git).
- **Verification:** evidence tests green; `orch stage complete` demonstrates fail-closed refusal and evidence-backed pass end-to-end against a stubbed job record.

### U4. Frontier oracle

- **Goal:** Ranked, explained, snapshot-bound frontier computation.
- **Requirements:** P14; origin R6-R9.
- **Dependencies:** U2.
- **Files:** `SKILL/orch/frontier.py`, `SKILL/orch/tests/test_frontier.py`.
- **Approach:** Startable set from open edges + lane capacity + tier rules; rank by transitive unblock fan-out, then longest path to program end, tier and lane-warmth tiebreak. Every result carries a `why` explanation and a frontier snapshot id (hash over graph state + inputs). Binding-mode flag defaults off (shadow); deviations only checked when binding (P21).
- **Test scenarios:**
  - A node blocking 5 transitive successors outranks one blocking 1, all else equal.
  - Blocked node absent from the frontier with the blocking edge named in its explanation.
  - Adding a blocker edge (U2 verb) changes the next snapshot id; a `dispatched` event carrying the old snapshot ref is evaluable as conformant-at-its-time (gap G9).
  - Ranking is deterministic for a fixed graph (stable sort, tiebreak by node id).
  - Emergent-graph degradation: a node whose children are not yet discovered ranks as a leaf; the explanation states fan-out is computed over known edges only (origin R22 degradation statement).
- **Verification:** frontier tests green; `orch frontier --explain` output on a fixture graph matches the documented ranking.

### Phase B — Capture and thin live layer

### U5. Job-service wrapper and client

- **Goal:** Job submission and polling whose evidence is machine-read from primaries.
- **Requirements:** P9, P10; origin R11.
- **Dependencies:** U1, U3 (predicate interface).
- **Requirements addition:** P16 (verified emission via the verifying verb).
- **Files:** `SKILL/orch/jobs.py`, `SKILL/orch/tests/test_jobs.py`.
- **Approach:** Stdlib-urllib client using the remote-compute SKILL's sanctioned per-job endpoints (`/api/jobs/<id>/state`, `/logs?tail=`; never the full list; note: `MiniJobServiceClient` itself scans the full list, mirror only its `logs()` shape and `TERMINAL_STATES`), seven terminal states. `orch job submit` appends `job_submitted` (job id, tree sha width-validated, purpose) and registers a poll; on terminal state appends `job_finished` with evidence extracted from the re-read log/state (sentinel lines, result counts, wall seconds, ceiling, kill flag). Verified emission is the wrapper's side effect (P16).
- **Test scenarios:**
  - Two-step read against stubbed HTTP: `state=done` + sentinel present -> verified pass evidence; `state=done` + sentinel absent -> FAILED evidence.
  - Each terminal state maps to its distinct provenance state; `timed_out` carries no duration measurement.
  - Evidence fields come from the stubbed log body, not from caller-supplied strings (attempting to pass a transcribed summary is ignored by design; the event's evidence provenance is `primary-reread`).
  - 41-char SHA in submit refused before any HTTP call.
  - HTTP failure during poll: event records `unknown/could-not-evaluate`, never a fabricated terminal state.
- **Verification:** job tests green against the HTTP stub; one live smoke against the real Job Service with a trivial echo job records submit+finish with correct evidence (manual, bounded).

### U6. Dispatch capture and lane claim verb

- **Goal:** Structural capture of every dispatch and lane self-report.
- **Requirements:** P5, P15, P16; origin R10, R12.
- **Dependencies:** U1, U4.
- **Files:** `SKILL/cmux-fleet.py` (hook in `_dispatch`), `SKILL/orch/capture.py`, `SKILL/orch/tests/test_capture.py`.
- **Boundary:** `cmux-fleet.py` stays stdlib-only and reaches the writer via a subprocess call to `SKILL/orch-cli`, which uses the pre-built project venv (`uv sync` at install time; invocations use `uv run --offline` or the venv python directly). Pre-warming the venv is a precondition of placing capture on the abort-the-send path; a lane `orch claim` that cannot resolve the venv fails with a typed error (blocked, never silently lost).
- **Approach:** `cmux-fleet` send commands accept a node-id mapping (`--node <lane>=<node_id>` or in the send-each JSON); `_dispatch` calls the capture backend before sending: append `dispatch_attempted` (prompt text, lane, snapshot ref, attempt ordinal); abort the send if the append fails; after the send phases, reconcile per-lane WORKING/SENT/NOT-WORKING into a follow-up event. `orch claim` is the lane-side verb (commit shas, markers, session ids), claim-authority, registered-node-only.
- **Test scenarios:**
  - Store append failure (read-only store dir) aborts the send with a clear error; no cmux call is made (gap G4).
  - A lane ending NOT-WORKING is recorded as not-started; the node does not enter `in-stage` (gap G4).
  - Retry after a dropped paste produces one logical dispatch with attempt=2, not two dispatches (gap G16).
  - Dispatch without a node mapping falls back to capture-with-`node: unknown` and a loud warning (never silently uncaptured; explicitly absent, not defaulted).
  - `orch claim` from a temp cwd (worktree simulation) lands with claim authority; scheduler-facing projection ignores it for gate satisfaction.
- **Verification:** capture tests green; a real `cmux-fleet send --lanes <idle test lane> --node ...` writes `dispatch_attempted` and reconciles the outcome.

### U7. Brief, export, and monitor registry

- **Goal:** State recovery and the durable PR artifact from the store, replacing hand-written payloads.
- **Requirements:** P22; origin R5, R25, R27.
- **Dependencies:** U1-U4.
- **Files:** `SKILL/orch/brief.py`, `SKILL/orch/export.py`, `SKILL/orch/tests/test_brief.py`, `SKILL/orch/tests/test_export.py`.
- **Approach:** `orch brief` renders the five blocks (baseline numbers, lane map, settled, queue, traps) from projections; `orch export` renders the per-program markdown committed to `docs/agent-runs/` by the orchestrator (projection only, never authority). Monitor registry: `orch monitor register/list` so post-compaction sessions re-arm from state.
- **Test scenarios:**
  - Brief on a fixture store contains all five blocks with non-empty content for populated blocks and explicit `none` for empty ones (output-content proof, not shape proof).
  - Export is deterministic for a fixed store (byte-identical on re-render).
  - Monitor registry round-trips register -> list -> remove.
  - Brief at a historical timestamp (projection cut at t) excludes later events (uses U10 point-in-time projection primitive if landed; else a projection-cut parameter).
- **Verification:** side-by-side comparison of `orch brief` against the last hand-written compact payload (origin success criterion) after U9 seeds the store; unit tests green immediately.

### U8. Shadow deployment on the running program

- **Goal:** The thin layer live, capturing, and non-authoritative alongside the prose process.
- **Requirements:** P21; origin R26.
- **Dependencies:** U1-U7.
- **Files:** `SKILL/SKILL.md` (integration section: capture-first dispatch, verbs, shadow rules), `docs/agent-runs/plan000-engine-redesign-program.md` (shadow-start entry, written in operation, not by this plan).
- **Approach:** `orch init tct`; ingest the current program state (open nodes only: the live frontier of Plan000-009 or its successor program); orchestrator wakes start using capture verbs and `orch brief` while the ledger remains authoritative; prose/store divergences are captured as findings (P21). Rollback is documented: stop using the verbs; the ledger never stopped being authoritative.
- **Test scenarios:** Test expectation: none -- operational unit; its verification is the shadow-phase criteria below.
- **Verification:** one full orchestrator wake cycle driven with capture verbs and brief, zero manual ledger-prose re-derivation for state questions; divergence findings list reviewed after 24h of shadow.

### Phase C — Reconstruction and proof

### U9. Extractors

- **Goal:** The 5-day run in the store, event-level complete, honestly provenance-marked.
- **Requirements:** P17, P18; origin R20, R21, R24.
- **Dependencies:** U1, U2.
- **Files:** `SKILL/orch/reconstruct/ledger.py`, `SKILL/orch/reconstruct/gitlog.py`, `SKILL/orch/reconstruct/jobsvc.py`, `SKILL/orch/tests/test_reconstruct.py`, fixtures under `SKILL/orch/tests/fixtures/` (real ledger excerpts).
- **Approach:** Ledger parser splits on `^## `, handles both date formats (trailing `— YYYY-MM-DD` and leading `YYYY-MM-DD HH:MM`), harvests machine tokens and job ids; LLM-assisted extraction produces candidate node/event JSON that the CLI validates and ingests (the LLM extracts, the CLI validates, per origin scope boundary). Git extractor walks `--no-ff` merges and branch tips; job extractor re-reads surviving job records (provenance `primary-reread`), ledger-only facts stay `ledger-transcribed`. Correction-class tagging per P19. Unknown fields absent; inferred ordinals marked.
- **Execution note:** Characterization-first: pin the parser against real ledger excerpts before generalizing.
- **Test scenarios:**
  - Both date formats parse from real excerpts; event count per fixture matches a hand count.
  - `SATISFIED_BY(<sha>)` and `SUPERSEDED_BY` tokens produce the corresponding lifecycle events/edges.
  - A ledger event whose job record still exists gets `primary-reread` provenance with re-read evidence; one whose record is gone stays `ledger-transcribed` and cannot satisfy a verified-gate predicate (P18).
  - A known correction entry (the over-inclusive KORREKTUR case) is tagged `re-adjudication-of-standing-evidence`; a discovered-later regression tags `new-information` (P19).
  - Missing prompt text: field absent + `reconstructed` marker (origin AE5).
  - Unrepresentable occurrence in a fixture surfaces as an explicit schema finding (origin R24), not a dropped line.
- **Verification:** full-run extraction completes; representability report lists zero unresolved schema findings (or enumerates them for resolution before U11). Fidelity is gated separately from representability: a fabricated-reconstruction negative control (inject a known-wrong SHA and verdict; the fidelity check must flag both), a stratified sample sized to the corpus and event-type mix, and a crosscheck of every machine token (SHAs, job ids) against git and job-service primaries rather than against the ledger prose the extractor read.

### U10. Replay harness and proof report

- **Goal:** The targeted proof: traps caught, point-in-time replay classified, quality scored independently.
- **Requirements:** P3, P19, P20; origin R22, R23, R28; origin AE4, AE7.
- **Dependencies:** U3, U4, U9.
- **Files:** `SKILL/orch/replay.py`, `SKILL/orch/tests/test_replay.py`.
- **Approach:** Point-in-time projection (events visible per `(timestamp, ordinal)` cut; corrections per class). Corpus: four trap regressions (censored-timing, DONE-sentinel, stale review anchor, DRAFT-re-adjudication) + sampled decision points + the user-pinned held-out set (the harness emits a candidate list; the user pins expected actions before scoring; parked as a user gate, not a blocker for building the harness). Divergences classified and recorded as events; report separates coverage (all classified) from quality (held-out agreement + forward shadow score from U8's window).
- **Test scenarios:**
  - Point-in-time cut before the CU8 spawn excludes the children; frontier explanation reflects known edges only (origin AE7).
  - Censored-timing trap: replayed candidate probes evaluate censored/unknown and the report marks the historical phase as caught (origin AE4).
  - DONE-sentinel trap: replayed `state=done` gate without sentinel evaluates FAILED.
  - Stale-anchor trap: a review-scope anchor invalidated by a rebase event surfaces as stale at the later decision point.
  - DRAFT-re-adjudication trap: the point-in-time gate flags the standing evidence the orchestrator mis-read (P19).
  - Tie-dense window (identical timestamps): replay is deterministic across runs (ordinal order).
  - Classification totals: every corpus divergence carries exactly one class; the report refuses to render with unclassified divergences (fail-closed).
- **Verification:** proof report generated with: representability 100% (or enumerated blockers), four traps caught, corpus fully classified, quality score vs pinned set reported separately; report reviewed with the user.

### U11. Go-live flip

- **Goal:** Binding frontier with a rollback path.
- **Requirements:** P14, P21; origin R8, R26.
- **Dependencies:** U8, U10 (proof passed).
- **Files:** `SKILL/orch/frontier.py` (binding mode), `SKILL/SKILL.md` (binding-mode rules), `SKILL/orch/tests/test_binding.py`.
- **Approach:** `orch authority bind` records the flip event (with the proof-report ref); in binding mode, dispatches without a matching frontier snapshot or override event are surfaced as deviations; `orch authority unbind --reason` is the rollback to shadow. Conformance is scoped honestly to instrumented dispatches; the blind spots get a compensating detector: lane WORKING transitions with no corresponding `dispatch_attempted` event surface as an `unattributed activity` divergence class, and `node: unknown` dispatches in binding mode are deviations-by-default requiring an override (P15).
- **Test scenarios:**
  - Bind refused while the proof-report ref is absent (fail-closed).
  - In binding mode, a dispatch with an override event passes conformance; one without is reported as a deviation (origin AE2).
  - Unbind restores shadow semantics and records the reason.
- **Verification:** binding tests green; conformance report on a fixture sequence matches expectations.

---

## Flow-Analysis Gap Register (G1-G18)

One line each; the requirements above cite these ids. G1 lifecycle state set never enumerated; G2 spawn is a torn multi-object write; G3 stale lock after holder crash; G4 capture-seam ordering and fail mode on non-atomic dispatch; G5 identical timestamps give replay no total order; G6 correction-of-misreading vs new-information conflated in replay; G7 claims to unregistered nodes silently orphaned; G8 concurrent stage-complete lacks idempotency mechanism; G9 dispatches not bound to a frontier snapshot; G10 job terminal states beyond done/timed_out unhandled; G11 backlog-by-design indistinguishable from extraction miss; G12 synced-filesystem precondition unenforced; G13 reconstructed-verified vs ledger-transcribed provenance unspecified; G14 override conflates rule defect with evidence waiver; G15 shadow dual-run has no divergence authority or rollback; G16 dispatch retry idempotency unkeyed; G17 result-summary authority unclear; G18 multi-machine claim writers unbounded.

---

## Risks & Dependencies

- **Ledger format drift:** the extractor targets the observed H2/token conventions; future ledgers that drift break extraction. Mitigation: parser fixtures are real excerpts; extraction failures are loud findings (P17), and post-go-live the store is primary so the extractor's long-term role shrinks.
- **Job-record retention:** P18's `primary-reread` provenance depends on the Mini Job Service retaining the run's records (verified present today, 2+ months retention observed). Extraction (U9) should run early to lock in re-reads.
- **cmux-fleet coupling:** the capture hook adds a store dependency to dispatching by design (P15). A store outage makes the append fail and therefore aborts the send (fail-closed, per P15/U6); the mitigation is `orch` being local-only with a pre-built venv (no network on the dispatch path). The `node: unknown` fallback applies only when the append succeeds but no node mapping was supplied, and only outside binding mode (P15).
- **Single-operator carrying cost:** the review flagged upkeep risk. Mitigation is scope discipline: the CE skills are referenced, not rewritten; no daemon; no UI; the store contract is copied from a proven in-repo pattern.
- **Held-out set needs user pinning** (P20): building the harness is not blocked; scoring is. Parked as a user gate surfaced by U10's candidate list.

---

## Scope Boundaries

Carried from origin: no auto-dispatch engine or daemon; no UI beyond render verbs; no store writes from the Mini; no deterministic plan-markdown parser (LLM extracts, CLI validates); CE skills referenced, not rewritten.

### Deferred to Follow-Up Work

- `/ce-compound` capture of the frontier-scheduler and prose-ledger-reconstruction designs once they stabilize (no prior art in docs/solutions/).
- Multi-project store management conveniences (listing, archiving old programs).
- Mermaid render verb for the graph (nice-to-have visualization).
- Retro-mining the 250 MB transcripts beyond the targeted trap/sample windows.

---

## Open Questions

- Held-out quality set: which decision points the user pins, and the expected actions (user gate at U10; candidate list is produced by the harness).

---

## Sources / Research

- Origin requirements: docs/brainstorms/2026-07-16-stateful-dag-orchestration-requirements.md (R1-R28, AE1-AE7, F1-F5).
- Store contract prior art: docs/solutions/architecture-patterns/content-addressed-decision-journal.md; tct/io/persistence/events_jsonl.py; tct/io/persistence/execution_receipts.py; tct/io/persistence/retention.py (flock).
- Gate/provenance learnings: docs/solutions/remote-compute/mini-done-sentinel-can-carry-failure.md; docs/solutions/workflow-issues/lane-gate-skips-hide-regressions.md; docs/solutions/workflow-issues/lost-pointer-marker-without-commit.md; docs/solutions/logic-errors/master-gate-writer-validation-bypass-class.md; docs/solutions/security-issues/exact-length-hex-required-for-sha-pinning.md.
- Job-service contract: tools/backtest/chunked_year_submit.py (`MiniJobServiceClient`, `TERMINAL_STATES`); .claude/skills/remote-compute/scripts/parse_shard_result.py; .claude/skills/remote-compute/SKILL.md.
- Reconstruction corpus: docs/agent-runs/plan000-engine-redesign-program.md (H2 events, two date formats, machine tokens); docs/agent-runs/plan000-status-reconciliation-2026-07-12.md and docs/agent-runs/plan000-critical-path.md (lifecycle vocabulary).
- Dispatch seam: ~/.claude/skills/cmux-orchestrate/cmux-fleet.py (`_dispatch`, lanes.json registry).
