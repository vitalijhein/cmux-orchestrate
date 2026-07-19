---
type: feat
origin: docs/brainstorms/2026-07-16-orchestrator-solved-state-requirements.md
title: "feat: orch solved-state, integration tracking, and auto-resolve"
date: 2026-07-16
target_repo: cmux-orchestrate
---

# feat: orch `solved` completion state, integration tracking, and auto-resolve

**Target repo:** `cmux-orchestrate` (the skill package at `~/.claude/skills/cmux-orchestrate/`). This plan lives in the `tct` repo under `docs/plans/`. All code paths below are repo-relative to the skill package. Origin: `docs/brainstorms/2026-07-16-orchestrator-solved-state-requirements.md`.

---

## Summary

Rename the orch terminal completion state `merged` -> `solved` (the master's evidence-backed completion judgment, decoupled from git), with a backward-compatible read-alias so the live store's historical `merged` events still project. Add per-node git-integration status (`on_main` plus PR fields), observed from git ancestry regardless of who merged. Make the frontier unblock a successor only when its blocker is `solved` AND `on_main` (two-part gate), surface dead blockers instead of stalling silently, add a hybrid evidence-gated `solve` verb the master uses to auto-record completion, give the master an evidence-gated merge capability, and rework the live viewer to reflect all of it.

---

## Problem Frame

The orch completion model is git-merge-coupled and manual (see origin: `docs/brainstorms/2026-07-16-orchestrator-solved-state-requirements.md`). The terminal state `merged` misleads (reads as a git fact), requires manual recording (the user has no discipline for it), and the frontier only unblocks a successor at `merged`; any non-merged terminal state blocks a successor forever. The result is a DAG that misleads about what is blocked and stalls because completion is never recorded automatically. This was seen live: an `in-stage` unit still showed `blocked-by` a predecessor that was already done.

**In scope (the full package):** the rename plus non-destructive migration, integration-status tracking, the two-part unblock gate, dead-blocker surfacing, a hybrid auto-`solve` verb, an evidence-gated master merge capability with observation, auto-resolve wiring, and the viewer rework.

**Out of scope:** the shadow-vs-binding authority model (unchanged; `solved` rides on it), the event-sourcing line format, and lane launch/dispatch mechanics.

---

## Requirements

Carried from origin (R-IDs preserved):

- **R1** Rename terminal completion state `merged` -> `solved`; historical `merged` records still read (backward-compat).
- **R2** The master records `solved` via a hybrid gate: recorded pass-evidence (review verdict green AND tests/gate green) MUST exist AND the master confirms. No `solved` without evidence; no purely-mechanical `solved`.
- **R3** Track git integration status per node: `on_main`, plus PR url/state, target branch, integrating sha where available.
- **R4** A successor unblocks only when its blocker is `solved` AND `on_main`.
- **R5** `on_main` is observed via git ancestry, independent of who merged; the master MAY integrate (evidence-gated) and external merges are detected equally.
- **R6** A blocker in a terminal non-solved state (`cancelled`/`abandoned`/`superseded`/`transferred`) does not silently unblock or cascade-cancel its successor; the successor is surfaced for an explicit master decision.
- **R7** The viewer reflects the new model: `solved`, integration status, a visible "solved but awaiting merge", and dead-blocker surfacing.
- **R8** Migrate the live store non-destructively: existing `merged` nodes read as `solved` AND `on_main` so running successors are not re-blocked.
- **R9** (RULE 1) Missing facts fail closed: no evidence -> no `solve`; unknown integration -> not `on_main` (successor stays blocked and is surfaced), never fabricated as satisfied.

---

## Key Technical Decisions

**KTD1: Rename via a new enum value plus a legacy read-alias, no store rewrite.** `NodeState.MERGED = "merged"` becomes `NodeState.SOLVED = "solved"`; every internal reference (frontier, graph findings, snapshot, export, tests) uses `SOLVED`. The decode seam `_parse_state` in `orch/lifecycle.py` maps the legacy string `"merged"` -> `SOLVED`, so the live store's ~127 historical `merged` events project as `solved` with no rewrite (R1, R8). New writes emit `"solved"`.

**KTD2: Integration status is a projected fact, observed from git, recorded as events.** Add an `integration` event type carrying `on_main` (bool) plus optional `pr_url`, `pr_state`, `target`, `sha`. The status is OBSERVED: a detection step runs a git-ancestry check (is the unit's tip an ancestor of `main`) and/or `gh pr view`, and appends/updates the integration event; the snapshot projects the latest per node (R3, R5). This mirrors the existing `merge_record` evidence pattern (`orch/evidence.py`), which already does a git ancestry check via an injectable `GitRunner`. RULE 1: absent integration event -> `on_main = False`.

**KTD3: The frontier gate becomes two-part.** In `compute_frontier` (`orch/frontier.py`) a blocker is satisfied only when `solved(src) AND on_main(src)`; the open-blocker test changes from `src_view.state != NodeState.MERGED` to `not (is_solved(src) and is_on_main(src))`. The snapshot's `open_blocked_by` (`orch/snapshot.py`, added earlier this session) uses the same predicate (R4, R9).

**KTD4: Hybrid auto-solve is a verb with a fail-closed evidence gate.** A new `orch solve <node>` verb records the `SOLVED` transition only after asserting recorded pass-evidence exists (a green review verdict AND a green gate/test result, read via the existing `orch/evidence.py` verdict/gate machinery). Absent evidence, it refuses (fail-closed, R2/R9). The master's confirmation is the act of invoking `solve` (its judgment); the gate guarantees the evidence floor. This composes with the existing lifecycle path (`in-acceptance -> solved`).

**KTD5: The master can integrate to main (evidence-gated), but `on_main` is observation, not authorship.** A merge capability (evidence-gated on CI/tests green) lets the master integrate; a separate detection step records `on_main` from git ancestry regardless of who merged, so external auto-merges are detected equally (R5). Both use the injectable `GitRunner` so the capability is testable without touching a real remote and ce-work never pushes to a real `main` during the build.

**KTD6: Dead blockers are surfaced, never auto-cleared or cascaded.** A successor whose blocker is in a terminal non-solved state (`cancelled`/`abandoned`/`superseded`/`transferred`) can never satisfy the gate; the frontier/snapshot surface it as a distinct `blocked_by_dead` exclusion/finding, neither auto-unblocked nor cascade-cancelled. The master decides (R6). RULE 1: surfaced and visible, not silently resolved either way.

**KTD7: The viewer reflects the new model.** The snapshot exposes `solved`, integration status, and a dead-blocker flag; the tree/detail/header (`orch/viewer/`) render `solved` (not merged), the integration status, a "solved, awaiting merge" sub-state, and dead-blocker surfacing (R7).

---

## High-Level Technical Design

Lifecycle terminal + the two facts that gate unblocking:

```mermaid
stateDiagram-v2
    [*] --> dispatchable
    dispatchable --> in_stage: claimed
    in_stage --> in_acceptance: work + review done
    in_acceptance --> solved: orch solve (evidence gate + master confirm)
    in_acceptance --> in_stage: reopen
    solved --> [*]
    in_stage --> cancelled: dead
    in_stage --> transferred: dead
    dispatchable --> superseded: dead
    note right of solved
        solved is the master judgment.
        on_main is a SEPARATE observed
        git fact. A successor unblocks
        only on solved AND on_main.
    end note
```

Solve + integrate + unblock flow:

```mermaid
sequenceDiagram
    participant Lane
    participant Evidence as evidence log
    participant Master
    participant Git as git/gh (observed)
    participant Frontier
    Lane->>Evidence: record review verdict green + gate green
    Master->>Evidence: read evidence (gate)
    alt evidence present
        Master->>Master: orch solve <node> -> SOLVED
    else evidence absent
        Master--xMaster: refuse (fail-closed)
    end
    Master->>Git: integrate (evidence-gated)  [optional]
    Git-->>Frontier: detection: tip ancestor of main -> on_main=true
    Frontier->>Frontier: successor unblocks iff solved AND on_main
    Note over Frontier: dead blocker (cancelled/...) -> surfaced, master decides
```

---

## Implementation Units

### U1. Rename `merged` -> `solved` with legacy read-alias

**Goal:** The terminal completion state is `solved`; the live store's historical `merged` events still project.

**Requirements:** R1, R8.

**Dependencies:** none.

**Files:** `orch/lifecycle.py`, `orch/frontier.py`, `orch/graph.py`, `orch/export.py`, `orch/snapshot.py`, plus test updates across `orch/tests/` (lifecycle, frontier, graph, export, snapshot).

**Approach:** Rename `NodeState.MERGED` -> `SOLVED` (value `"solved"`). Update `LEGAL_TRANSITIONS`, `_REOPEN_SOURCES`, and every `NodeState.MERGED` reference to `SOLVED`. In `_parse_state`, map the legacy raw string `"merged"` to `SOLVED` before the enum lookup, so stored `state{to:"merged"}` and `spawned{initial_state:...}` events still decode. Keep the mapping one-directional (read alias only); all writes use `"solved"`. Do NOT rewrite the live store.

**Execution note:** Start with a characterization test that a fixture store containing a legacy `"merged"` state event projects to `solved`, before renaming.

**Patterns to follow:** `orch/lifecycle.py` `_parse_state` / `project_lifecycle`; the `StrEnum` pattern already in `NodeState`.

**Test scenarios:**
- Covers R1. A node transitioned via a fresh `solve`-style `state{to:"solved"}` event projects state `solved`.
- Covers R8. A fixture store with a legacy `state{to:"merged"}` event projects state `solved` (read-alias), and its epoch/transition history is unchanged.
- A `spawned` event is unaffected (spawn states never included `merged`).
- Every prior test asserting `NodeState.MERGED`/`"merged"` is updated to `SOLVED`/`"solved"` and stays green.
- Round-trip: encoding a `solved` transition and decoding it yields `solved`; decoding a hand-written legacy `merged` line yields `solved`.

**Verification:** lifecycle/frontier/graph/export/snapshot suites green; a legacy-`merged` fixture reads as `solved`.

---

### U2. Integration status model (`on_main` + PR metadata), observed from git

**Goal:** Each node carries an observed git-integration status, projected from recorded `integration` events.

**Requirements:** R3, R5.

**Dependencies:** U1.

**Files:** `orch/schema.py` (event type allowance if constrained), `orch/evidence.py` or a new `orch/integration.py` (record + project integration), `orch/snapshot.py` (expose per-node integration), `orch/tests/test_integration.py` (new).

**Approach:** Define an `integration` event: `data = {on_main: bool, pr_url?, pr_state?, target?, sha?}`. Add a recorder (`record_integration`) and a projection (`project_integration(events) -> IntegrationStatus`) returning the latest status, defaulting `on_main = False` when no event exists (RULE 1). Provide a detection helper that, given an injectable `GitRunner` (mirroring `merge_record`'s `SubprocessGit`/`GitRunner` seam) and optional `gh` output, computes `on_main` from a tip-is-ancestor-of-main ancestry check. The snapshot's `NodeView` gains an `integration` field.

**Patterns to follow:** `orch/evidence.py` `merge_record` (injectable `GitRunner`, ancestry check, VERIFIED authority); `orch/snapshot.py` `_latest_by_type` for latest-event projection.

**Test scenarios:**
- Covers R3. Recording an `integration{on_main:true, pr_url, sha}` event projects that status; the snapshot's `NodeView.integration.on_main` is `true`.
- Covers R5. A fake `GitRunner` where the unit's tip IS an ancestor of `main` -> detection yields `on_main = true`; where it is NOT -> `on_main = false`.
- RULE 1: a node with no integration event projects `on_main = false`, never `true`.
- Latest-wins: two integration events (open PR, then merged) project the merged status.
- External-merge parity: `on_main` becomes true from a detection event whose author is not the master (no master merge required).

**Verification:** `test_integration.py` green; snapshot exposes integration per node with fail-closed default.

---

### U3. Two-part unblock gate (`solved` AND `on_main`)

**Goal:** A successor unblocks only when its blocker is `solved` and `on_main`.

**Requirements:** R4, R9.

**Dependencies:** U1, U2.

**Files:** `orch/frontier.py`, `orch/snapshot.py`, `orch/tests/test_frontier.py`, `orch/tests/test_snapshot.py`.

**Approach:** In `compute_frontier`, change the open-blocker predicate to treat a blocker as satisfied only when `is_solved(src) AND is_on_main(src)` (both from the projections of U1/U2). The snapshot's `open_blocked_by` (added earlier this session) uses the identical predicate so the viewer and frontier never diverge. RULE 1: unknown integration -> treated as not-on-main -> blocker stays open.

**Patterns to follow:** `orch/frontier.py` `open_blockers` loop; `orch/snapshot.py` `open_blocked_by` computation.

**Test scenarios:**
- Covers AE2. Blocker `solved` but `on_main = false` -> successor stays in `open_blocked_by` / excluded; once `on_main` flips true, the successor becomes a candidate.
- Covers AE4. A legacy node reading as `solved` AND treated as `on_main` (see U7 migration default) does not re-block its successor.
- A blocker `solved` AND `on_main` -> successor is a frontier candidate.
- RULE 1: a blocker `solved` with unknown integration -> successor stays blocked.
- Determinism: two `compute_frontier` runs on a static store yield the same candidates.

**Verification:** frontier + snapshot suites green; the two-part gate holds both directions.

---

### U4. Dead-blocker surfacing

**Goal:** A successor blocked by a terminal non-solved node is surfaced for a decision, never silently unblocked or cascaded.

**Requirements:** R6.

**Dependencies:** U3.

**Files:** `orch/frontier.py`, `orch/snapshot.py`, `orch/tests/test_frontier.py`, `orch/tests/test_snapshot.py`.

**Approach:** When a blocker's state is terminal-non-solved (`cancelled`/`abandoned`/`superseded`/`transferred`), the successor can never satisfy the gate. Surface it distinctly: a `blocked_by_dead` excluded reason in the frontier and a matching flag/finding in the snapshot, carrying the dead blocker's id and state. Do NOT auto-clear the edge and do NOT cascade-cancel the successor.

**Patterns to follow:** `orch/frontier.py` `Excluded` reasons; `orch/snapshot.py` `read_findings` / node fields.

**Test scenarios:**
- Covers AE3. Blocker transitions to `cancelled`; its successor is surfaced as `blocked_by_dead` (naming the dead blocker), is NOT a candidate, and is NOT auto-cancelled.
- `abandoned`, `superseded`, `transferred` blockers surface the same way.
- A successor with one dead blocker and one still-open live blocker surfaces both signals without contradiction.
- RULE 1: the successor is never silently unblocked by a dead blocker.

**Verification:** frontier + snapshot suites green; dead blockers surface and stall visibly, not silently.

---

### U5. `orch solve` verb with fail-closed evidence gate

**Goal:** The master records `solved` only when recorded pass-evidence exists.

**Requirements:** R2, R9.

**Dependencies:** U1.

**Files:** `orch/cli.py` (new `solve` subparser + `_cmd_solve`), `orch/evidence.py` or `orch/graph.py` (the gated transition helper), `orch/tests/test_solve.py` (new).

**Approach:** Add `orch solve <node>` that (1) asserts recorded pass-evidence exists for the node (a green review verdict AND a green gate/test result, read via existing `orch/evidence.py` verdict/gate events), refusing with a typed error when absent (fail-closed); (2) records the `state{to:"solved"}` transition from `in-acceptance` via the existing `record_transition`. The master's confirmation is the invocation. Register `solve` in the auto-export allowlist (it mutates lifecycle).

**Execution note:** Start with a failing test that `solve` refuses when evidence is absent, before the happy path.

**Patterns to follow:** `orch/evidence.py` verdict/gate evaluators; `orch/graph.py` `record_transition`; `orch/cli.py` `_cmd_state` for the subparser + store resolution.

**Test scenarios:**
- Covers AE1. A node in `in-acceptance` with a green verdict AND green gate recorded -> `solve` records `solved`.
- Covers R2/R9. The same node WITHOUT recorded evidence -> `solve` refuses (typed error, non-zero rc), no `solved` written.
- Partial evidence (verdict green, gate missing, or vice versa) -> refused.
- `solve` from an illegal source state (e.g. `dispatchable`) -> refused by the lifecycle transition rules.
- Auto-export: a successful `solve` regenerates `ledger.md`.

**Verification:** `test_solve.py` green; `solve` is fail-closed on missing/partial evidence.

---

### U6. Master merge capability (evidence-gated) + integration detection step

**Goal:** The master can integrate to main (gated), and integration is detected regardless of who merged.

**Requirements:** R5.

**Dependencies:** U2.

**Files:** `orch/integration.py` (merge capability + detection), `cmux-fleet.py` (wire detection into the reconciling sweep), `orch/tests/test_integration.py`.

**Approach:** Add an evidence-gated merge capability that integrates a unit's tip to `main` only when a green CI/test signal is recorded, using the injectable `GitRunner` (no real remote in tests). Add a detection step that records the `integration{on_main}` status from a git-ancestry check plus optional `gh pr view`, run from the existing reconciling sweep (`cmux-fleet.py sweep`) so external merges (auto-merge, human) are picked up. RULE 1: detection defaults `on_main = false` on unknown.

**Execution note:** All git interaction goes through the injectable `GitRunner`; the build and tests never push to a real `main`.

**Patterns to follow:** `orch/evidence.py` `merge_record` (`GitRunner`/`SubprocessGit`); `cmux-fleet.py` `sweep` + `reconcile_observed` wiring.

**Test scenarios:**
- Covers R5. With a fake `GitRunner`, an external merge (tip becomes ancestor of main, author not master) is detected and recorded `on_main = true`.
- The evidence-gated merge refuses when no green CI/test signal is recorded (fail-closed).
- The evidence-gated merge, given a green signal and a fake `GitRunner`, records the integration status.
- The sweep records/updates integration status for observed nodes without writing when nothing changed (idempotent).
- RULE 1: detection with an unknown/failed git check records `on_main = false`, never true.

**Verification:** `test_integration.py` green; merge capability gated; detection observes any merge.

---

### U7. Auto-resolve wiring + non-destructive migration default

**Goal:** The master records `solve` automatically when evidence is present, and historical `merged` nodes are treated as solved-and-on-main so running work is not re-blocked.

**Requirements:** R2, R8.

**Dependencies:** U3, U5, U6.

**Files:** `orch/hooks.py` (lane-stop / wake wiring), `orch/snapshot.py` and `orch/frontier.py` (legacy-node integration default), `SKILL.md`, `orch/tests/test_hooks.py`, `orch/tests/test_snapshot.py`.

**Approach:** Wire the auto-resolve trigger: on the orchestrator wake / lane-stop path, when a node sits in `in-acceptance` with green evidence recorded, the master invokes `solve` (via the existing hook -> verb path), so completion is recorded without a manual step. For migration: a node whose lifecycle projects `solved` via the legacy `merged` alias AND has no explicit `integration` event is treated as `on_main = true` (historical merges are integrated), so already-running successors are not re-blocked by the new gate. New `solved` nodes get `on_main` from real detection (U6), not this default.

**Execution note:** The migration default applies ONLY to legacy-`merged`-derived `solved` nodes with no integration event; a fresh `solve` without integration stays `on_main = false` (fail-closed).

**Patterns to follow:** `orch/hooks.py` `hook_lane_stop`; the self-steering operating-loop docs in `SKILL.md`.

**Test scenarios:**
- Covers R2. A node in `in-acceptance` with green evidence, on the wake/lane-stop path, gets `solve` invoked and becomes `solved`; without evidence, no auto-solve fires.
- Covers R8/AE4. A legacy `merged`-derived `solved` node with no integration event is treated as `on_main = true`; its successors are not re-blocked.
- A fresh `solve`d node with no integration event is `on_main = false` (not covered by the legacy default) and its successor stays blocked until detection.
- The migration default does not fabricate `on_main` for any non-legacy node.

**Verification:** hooks + snapshot suites green; auto-solve fires only with evidence; legacy nodes unblock, fresh nodes fail-closed.

---

### U8. Viewer rework: solved, integration status, awaiting-merge, dead blockers

**Goal:** The live viewer reflects the new model.

**Requirements:** R7.

**Dependencies:** U3, U4, U7.

**Files:** `orch/viewer/tree.py`, `orch/viewer/detail.py`, `orch/viewer/header.py`, `orch/viewer/plain.py`, `orch/tests/test_viewer.py`.

**Approach:** Update the viewer built earlier this session: status badges say `solved` (not `merged`); the node detail shows integration status (`on main` / `PR open` / `no PR`) and distinguishes `solved, awaiting merge` (solved but `on_main = false`) from ready and from blocked; the tree annotation and detail surface `blocked by a dead node` for dead-blocker successors. The `open_blocked_by` predicate already reflects the two-part gate (U3), so the red blocker annotation is correct automatically.

**Patterns to follow:** the existing `orch/viewer/` widgets and their fixture-driven `run_test()` tests.

**Test scenarios:**
- Covers R7. A `solved` node renders with a `solved` badge, never `merged`.
- A node `solved` but `on_main = false` renders a visible `awaiting merge` sub-state, distinct from ready.
- A successor blocked by a dead node renders a `blocked by a dead node` annotation and detail line.
- Integration status (`on main` / `PR open` / unknown) renders in the node detail; unknown renders as not-on-main, never fabricated.
- Existing viewer tests updated for the `solved` vocabulary stay green.

**Verification:** `test_viewer.py` green; the pane shows solved / awaiting-merge / dead-blocker states correctly.

---

### U9. Docs: SKILL.md model + migration note

**Goal:** Document the new completion model, the two-part gate, auto-solve, and the migration.

**Requirements:** supports R1-R8 (operator understanding).

**Dependencies:** U1-U8.

**Files:** `SKILL.md`.

**Approach:** Additive SKILL.md section: `solved` is the master's judgment (not git-merge); `on_main` is the observed integration fact; a successor unblocks on `solved` AND `on_main`; the master auto-solves on recorded evidence and can integrate (evidence-gated) while detecting external merges; dead blockers surface for a decision; the legacy `merged` read-alias and the migration default. Keep existing content intact (additive only).

**Test expectation: none -- docs only.** Verify documented verbs/behavior match the shipped `--help` and that the diff is additive.

**Verification:** SKILL.md renders; documented behavior matches U1-U8; existing sections unchanged.

---

## Risks & Dependencies

- **Live-store migration (R8) is the highest risk.** The two-part gate would re-block already-running successors of historical `merged` nodes if those nodes are not treated as `on_main`. Mitigation: the read-alias (U1) plus the migration default (U7) make legacy `merged` nodes project `solved` AND `on_main` with no store rewrite; U3/U7 tests assert running successors are not re-blocked (AE4). Nothing in the build runs against `~/.claude/orchestrate/tct`.
- **Master merge authority (U6) writes to main.** Building the capability is safe (all git via injectable `GitRunner`; tests never touch a real remote); actually enabling it against a real repo is an operational step outside this build. The plan builds and tests the capability; it does not push to a real `main`.
- **Auto-solve fail-open risk (R2).** If the evidence gate is weak, the master could solve unfinished work. Mitigation: U5 is fail-closed by construction (refuses without recorded green verdict AND gate) and is tested for refusal on absent/partial evidence.
- **Evidence signal may not exist yet.** The plan assumes the ce-work -> ce-code-review chain records a green verdict/gate the `solve` gate can read. If that recording is thin, U5's gate has less to assert on; the gate still fails closed (no evidence -> no solve), so the failure mode is a stall, not a fail-open.
- **RULE 0.** All tests run locally (`orch/tests/`, historically <11s); no Mini gate in this repo. No heavy compute.

---

## Sources & Research

Internal grounding (first-hand from this session; no external research needed, patterns already in-repo): `orch/lifecycle.py` (`NodeState`, `_parse_state`, `LEGAL_TRANSITIONS`), `orch/frontier.py` (`compute_frontier` open-blocker loop), `orch/evidence.py` (`merge_record` with injectable `GitRunner`, verdict/gate evaluators), `orch/snapshot.py` (`open_blocked_by`, `NodeView`, added earlier this session), `orch/viewer/` (the live viewer built this session), `cmux-fleet.py` (`sweep`/`reconcile_observed`). Verified at plan time: `NodeState.MERGED = "merged"` decoded via `_parse_state` is the alias seam; no existing integration/`on_main` concept (greenfield).
