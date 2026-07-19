---
status: requirements
type: feature
created: 2026-07-16
target_repo: cmux-orchestrate
actors: [master-orchestrator, lane, orch-store, dag-viewer]
---

# Orchestrator-owned `solved` completion state, integration tracking, and auto-resolve

**Target repo:** `cmux-orchestrate` (the skill package at `~/.claude/skills/cmux-orchestrate/`). This requirements doc lives in the `tct` repo under `docs/brainstorms/`, matching the split used by the self-steering and viewer docs. All code paths below are repo-relative to the skill package.

---

## Summary

Rename the orch DAG's terminal completion state from `merged` to `solved`: the master's evidence-backed judgment that a unit is complete, decoupled from git wording. A successor unblocks only when its blocker is both `solved` AND observed merged-to-main. The master records `solved` automatically (recorded pass-evidence plus its own confirmation), can integrate work to main itself while also detecting external merges, and surfaces dead blockers (cancelled/abandoned) for an explicit decision instead of stalling forever. The live DAG viewer is reworked to reflect the new model.

---

## Problem Frame

The orch completion model is git-merge-coupled and manual, and it misleads:

- **Wrong word.** The terminal done-state is `merged`. It actually means "the orchestrator accepted this unit as complete", but users read it as a git fact. Nothing necessarily gets git-merged in the real workflow (work lands as a PR, or units run u1-u5 and a blocker is noticed mid-flight).
- **Manual.** Reaching `merged` requires someone to record the transition. The user has no discipline for this and wants it to run by itself.
- **Rigid unblock.** The frontier unblocks a successor only when its blocker reaches `merged`. A blocker that ends `cancelled`/`abandoned`/`superseded` (any non-merged terminal state) blocks its successor forever.

The net effect: the DAG is misleading about what is blocked, and it stalls because completion is never recorded automatically. This surfaced directly while watching the live viewer (an `in-stage` unit still showed `blocked-by` a predecessor that was already done).

---

## Actors

- **A1 Master (orchestrator).** Judges unit completion, records `solved`, can integrate work to main, and decides what to do with dead blockers. Owns the completion authority.
- **A2 Lane.** Executes a unit's implementation and review (the ce-work -> ce-code-review chain) and produces the evidence the master gates on.
- **A3 orch store.** The event-sourced record of lifecycle state and integration status; the single source of truth the frontier and viewer project from.
- **A4 DAG viewer.** The read-only live projection the operator watches (`orch watch`).

---

## Requirements

- **R1** Rename the terminal completion state `merged` -> `solved`, meaning the master's judgment that a unit is complete, decoupled from git. Existing stored `merged` records must still read (backward-compat).
- **R2** The master records `solved` automatically via a **hybrid gate**: recorded pass-evidence (review verdict green AND tests/gate green) MUST exist, AND the master confirms the unit. No `solved` without evidence (fail-closed); no purely-mechanical `solved` either (the master's confirmation is required).
- **R3** Track git integration status per node as a first-class fact: whether the unit's commits are on main (`merged-to-main`), plus PR url/state, target branch, and integrating sha where available.
- **R4** A successor unblocks only when its blocker is `solved` AND `merged-to-main`. The frontier's unblock condition becomes two-part; both facts are auto-tracked.
- **R5** `merged-to-main` is **observed** (via git ancestry: are the unit's commits on main), independent of who merged. The master MAY integrate a unit to main itself (evidence-gated), and external merges (GitHub auto-merge, human) are detected equally.
- **R6** A blocker in a terminal non-solved state (`cancelled`/`abandoned`/`superseded`) does NOT silently unblock its successor and does NOT cascade-cancel it. The successor is surfaced as "blocked by a dead node" for an explicit master decision (reroute, cancel the successor, or deliberately clear the edge).
- **R7** The DAG viewer reflects the new model: `solved` (not `merged`), integration status, a visible "solved but awaiting merge" state, and dead-blocker surfacing.
- **R8** Migrate the live store: existing `merged` nodes map to `solved` AND `merged-to-main`, so already-running successors are not re-blocked by the new two-part gate.
- **R9** (RULE 1) Missing facts fail closed: no evidence means no `solved`; unknown integration status means NOT `merged-to-main` (the successor stays blocked and is surfaced), never fabricated as satisfied.

---

## Key Flows

- **F1 Solve.** A lane finishes a unit's impl + review; the pass-evidence (review verdict green, tests/gate green) is recorded; the master confirms; `solved` is recorded. (Covers R2.)
- **F2 Integrate.** The unit's work reaches main, either by the master's evidence-gated merge or by an external merge; git-ancestry detection flips the node's integration status to `merged-to-main`. (Covers R3, R5.)
- **F3 Unblock.** A successor's blocker is `solved` AND `merged-to-main`; the successor leaves the open-blocker set and becomes dispatchable within one viewer poll. (Covers R4.)
- **F4 Dead blocker.** A blocker transitions to `cancelled`/`abandoned`/`superseded`; its successor is surfaced as blocked-by-a-dead-node and is neither auto-started nor auto-cancelled; the master decides. (Covers R6.)

---

## Acceptance Examples

- **AE1** A unit with recorded review-green + tests-green evidence and master confirmation transitions to `solved`. Without recorded evidence, the master cannot record `solved`. (F1)
- **AE2** A successor whose blocker is `solved` but whose PR is still open on a feature branch stays blocked; once the blocker's commits land on main, the successor becomes dispatchable within one poll. (F2, F3)
- **AE3** A blocker is cancelled; its successor shows "blocked by a dead node", is NOT auto-started and NOT auto-cancelled, and waits for a master decision. (F4)
- **AE4** A historical node recorded as `merged` reads as `solved` and `merged-to-main`; its already-running successors are unaffected by the new gate. (R8)
- **AE5** An external merge to main (GitHub auto-merge) is detected via git-ancestry and flips the node's integration status without the master performing the merge. (R5)

---

## Key Decisions

- **KD1 `solved` is not a git-merge (naming).** The state is the master's completion judgment; git integration is a separate tracked fact. `solved` chosen over `done`.
- **KD2 Hybrid solve gate over mechanical-only or judgment-only.** Recorded pass-evidence is required (RULE-1 fail-closed) while the master keeps its "das passt" confirmation authority. A purely-mechanical auto-solve removes the master's judgment; a purely-LLM-judgment solve can fail open.
- **KD3 Two-part unblock (`solved` AND `merged-to-main`).** Git integration is part of the gate, not just metadata, because a successor branching from main needs the blocker's code present. This deliberately reverses the initial "git is only metadata" framing.
- **KD4 `merged-to-main` is observed, not tied to a single merge actor.** The truth is git-ancestry, so the master can merge (evidence-gated) but any external merge counts equally; the model never depends on who pressed the button.
- **KD5 Dead blockers surface for a decision.** Fail-closed and visible: no silent auto-unblock (fail-open risk) and no cascade-cancel (too aggressive). The master owns the call.

---

## Scope Boundaries

**In scope (the full package, no MVP cut):** the rename plus live-store migration, the hybrid auto-solve, integration-status tracking, the two-part unblock gate, the master's evidence-gated merge capability, dead-blocker surfacing, and the viewer rework.

**Not changing:**
- The shadow-vs-binding authority model. `solved` rides on top of it (a claim in shadow, verified-capable in binding); this brainstorm does not redesign that two-stage authority.
- The core event-sourcing model and store line format.
- Lane launch and dispatch mechanics (the self-steering layer already covers those).

---

## Dependencies & Assumptions

- **Git observability.** Detecting `merged-to-main` depends on git (local ancestry checks and/or `gh` for PR state). The `merge-record` verb already performs a git ancestry check; that machinery is the natural basis.
- **Evidence machinery.** The solve gate depends on the existing evidence events (verdict/gate) in `orch/evidence.py`. Assumption: the ce-work -> ce-code-review chain produces a recordable pass/fail signal the master can gate on; if that recording does not exist yet, adding it is part of the work.
- **Master merge authority.** The master gaining the ability to integrate to main (evidence-gated) is a new, RULE-1-relevant capability (a write to main) that must be gated and logged.

---

## Outstanding Questions (resolve in planning)

- **Exact evidence set** that constitutes "review green + tests green" for the solve gate: which recorded events and thresholds count. (ce-plan)
- **`merged-to-main` detection mechanism:** local git ancestry vs `gh pr view` polling vs a recorded integration event, and where the poll lives (the reconciling sweep, a monitor, the viewer read). (ce-plan)
- **Migration mechanics** for the live store's ~127 `merged` nodes: a decode read-alias (`merged` reads as `solved`) plus backfilled integration status vs a one-time rewrite. (ce-plan)
- **`solved`-but-not-merged sub-status:** whether the frontier and viewer need an explicit "accepted, awaiting integration" state distinct from both blocked and dispatchable (likely yes for the viewer). (ce-plan)
