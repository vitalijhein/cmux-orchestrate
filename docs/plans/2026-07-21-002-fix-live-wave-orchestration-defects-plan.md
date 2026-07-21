---
title: "fix: Resolve live-wave orchestration defects"
date: 2026-07-21
type: fix
artifact_contract: ce-unified-plan/v1
artifact_readiness: implementation-ready
product_contract_source: ce-plan-bootstrap
execution: code
---

# fix: Resolve live-wave orchestration defects

## Goal Capsule

- **Objective:** Close the still-open cmux-orchestrate defects recorded in `BUGS.md` without reimplementing TCT-owned remote-compute fixes or regressing the newly shipped fleet monitor.
- **Authority:** Live observations in `BUGS.md` outrank source-level assumptions; runtime identity, exact checkout placement, and verified transport outcomes must fail closed.
- **Execution profile:** Behavior-changing fixes with regression tests at the real fleet, hook, routing, CLI, and registry seams.
- **Stop conditions:** Do not claim review routing success without post-respawn identity evidence; do not mutate TCT remote-compute tooling from this repository.
- **Tail ownership:** LFG owns implementation, review, PR creation, and CI convergence.

---

## Product Contract

### Summary

The 2026-07-21 TCT wave exposed isolation, routing, steering, watcher-surface, and registry-drift failures that either put work in the shared checkout or let a weaker-than-routed reviewer appear valid. The fix must make the leased checkout and routed process identity observable runtime facts, while keeping operator steering and monitoring usable.

### Problem Frame

Prompt text currently carries responsibilities that belong in transport and hook enforcement. Writable workers can begin in the shared repository, review lanes can inherit an unrelated process despite a stronger route, and several corrective commands either fail unclearly or expose inconsistent CLI contracts. `BUGS.md` also contains already-fixed monitoring and TCT-side incidents; those require disposition and regression coverage, not duplicate implementations here.

### Requirements

- R1. Every writable implementation dispatch starts the routed agent in the exact leased checkout before the task prompt is submitted.
- R2. Lease-bound mutation and checkout-changing commands fail closed when they target or move the shared repository rather than the leased checkout.
- R3. Monitoring reports a shared-root branch or cleanliness breach as an observation without inventing a causal diagnosis.
- R4. Both `variant-analysis` and ordinary `review` launch the exact routed full invocation in the review checkout and verify the resulting process/session identity before dispatch can be recorded as delivered.
- R5. A failed review respawn or identity verification produces a loud pre-dispatch abort and no review prompt transport.
- R6. Stage dispatch errors explain that `--prompt` or `--prompt-file` supplies the stage template context.
- R7. Active-lease steering failures point operators to `cmux-fleet notify`, and control lanes—including the caller's own surface—have a sanctioned message/keystroke path.
- R8. `wake-status` accepts the same optional owner assertion used to identify watcher ownership elsewhere and rejects mismatches explicitly.
- R9. Registry validation detects a stale packaged `orch` executable and repairs or refuses it before worker dispatch.
- R10. The shipped default fleet monitor retains independent branch-tip and debounced pane-state signals, full-screen reads, visible read failures, and physical-versus-DAG divergence reporting.
- R11. Every `BUGS.md` item receives an explicit disposition: fixed here, already fixed with evidence, external/TCT-owned, or observational guidance only.
- R12. OpenGrep full-inventory compatibility is proven before a variant-analysis lane begins its expensive sweep; every partial/internal parse failure names the exact file, and no file may be silently dropped or reinterpreted as clean.
- R13. A clean installed `corch` launch proves that the current cached SessionStart, PreToolUse, and Stop hooks are active; stale, missing, or inert hook activation refuses startup rather than opening an unprotected session.
- R14. Writable Codex lanes receive equivalent enforceable lease guards even though Claude Code hooks do not execute in Codex; unsupported agent/hook combinations refuse writable dispatch rather than relying on prompt discipline.
- R15. Master continuation decisions reconcile physical pane state with store occupancy so stale open dispatches cannot make idle panes appear fully occupied and thereby disable the Stop continuation guard.
- R16. Historical reconstruction must not convert evidence explicitly marked blocking, parked, or fail-open into `solved`; contradictions fail closed and require an auditable reopen/adjudication path.
- R17. A retained live legacy surface records a concrete owning DAG node and dependency/adjudication; an unowned prose-only deferral cannot satisfy review or cleanup closeout.

### Scope Boundaries

- In scope: A1-A3, B1-B2, C1-C5, D1-D3 regression/disposition, and the durable source report.
- Already resolved and regression-pinned: sanctioned `notify`, truthful supersession/interrupt, default monitoring, robust spinner/debounce, and unlimited implementation file cardinality.
- External/TCT-owned: E1-E6 and the operator-process retrospective in F. They remain evidence in `BUGS.md` but are not copied into cmux-orchestrate runtime code.
- No new causal claims about SSH saturation, orphan impact, or remote-compute health.

---

## Planning Contract

### Key Technical Decisions

- KTD1. Respawn every execution stage whose routed invocation or checkout differs from the live surface, then verify identity before prompt transport. A route is an enforceable runtime contract, not advisory metadata.
- KTD2. Keep path containment in the lease-bound PreToolUse hook and add explicit Git checkout/worktree command classification; prompt warnings are defense-in-depth only.
- KTD3. Extend the transition-only fleet monitor with shared-root integrity observations rather than creating a third scratch monitor.
- KTD4. Treat the project registry as relocatable metadata: resolve the current installed `orch` at setup/validation time and refuse stale cache pins at dispatch.
- KTD5. Preserve observations and dispositions in `BUGS.md`; never convert unproven incident hypotheses into product output.
- KTD6. The four-engine Variant Analysis contract is atomic. OpenGrep inventory incompatibility cannot degrade to a three-engine approval; preflight isolates exact failing files, while any exclusion is explicit, configuration-bound, and sealed as a visible coverage gap.
- KTD7. Hook capability is an agent-runtime property, not a plugin-installation assumption. Claude hook registration and Codex mutation enforcement are attested separately.
- KTD8. Store occupancy alone is not capacity authority. Continuation uses reconciled lease facts plus debounced physical pane observations and treats disagreement as work to reconcile, not permission to stop.

### High-Level Technical Design

```mermaid
flowchart TB
  R[Route resolution] --> L[Immutable execution lease]
  L --> X[Respawn routed invocation in leased checkout]
  X --> I{Identity and checkout verified?}
  I -->|no| A[Abort before capture and prompt]
  I -->|yes| C[Capture and single prompt transport]
  C --> H[Lease-bound mutation hooks]
  H --> M[Default fleet monitor]
  M --> P[Pane transitions]
  M --> B[Lease branch tips]
  M --> S[Shared-root integrity]
  M --> D[Physical vs DAG divergence]
```

### Sequencing

Checkout placement and hook enforcement land first because all later runtime tests depend on safe worker roots. Review respawn/identity follows on the same launch seam. CLI and registry ergonomics then close recovery paths. Cross-runtime enforcement and truthful capacity reconciliation prevent Codex or stale store state from bypassing those protections. Monitoring and disposition finish the system-wide audit.

---

## Implementation Units

### U1. Enforce leased checkout placement and shared-root isolation

- **Goal:** Make the leased checkout the worker's actual process root and reject commands that would mutate or force-checkout the shared repository.
- **Requirements:** R1, R2; KTD2.
- **Dependencies:** None.
- **Files:** `cmux-fleet.py`, `orch/hooks.py`, `orch/dispatch_policy.py`, `orch/tests/test_cmux_fleet_lanes.py`, `orch/tests/test_dispatch_policy_hooks.py`, `orch/tests/test_hooks.py`.
- **Approach:** Generalize the existing review respawn carrier so writable implementation launches run in `lease.checkout_path`; preserve exact full agent invocations. Extend mutation classification to cover Git checkout/switch/worktree operations against repository roots outside the permitted leased checkout.
- **Execution note:** Begin with reproductions proving a worker command starts in the shared root and a forced checkout command is currently admitted.
- **Patterns to follow:** `_launch_fresh_variant_sessions`, immutable session bindings, and `validate_mutation_path` fail-closed diagnostics.
- **Test scenarios:**
  1. An implementation lease launches with cwd equal to its exact checkout and receives one prompt.
  2. A force checkout or switch aimed at the shared repository is denied before execution.
  3. Git operations inside the leased checkout remain allowed.
  4. A respawn failure aborts before capture/prompt transport.
- **Verification:** Fleet and hook integration tests prove process cwd and denial ordering, not merely prompt content.

### U2. Enforce routed identity and OpenGrep readiness for both review stages

- **Goal:** Prevent variant-analysis or review from running under a stale model, effort, invocation, or checkout.
- **Requirements:** R4, R5, R12; KTD1, KTD6.
- **Dependencies:** U1.
- **Files:** `cmux-fleet.py`, `orch/routing.py`, `orch/lanes_contract.py`, `orch/analysis_toolchain.py`, `orch/variant_analysis.py`, `orch/tests/test_cmux_fleet_lanes.py`, `orch/tests/test_routing.py`, `orch/tests/test_analysis_toolchain.py`, `orch/tests/test_variant_analysis.py`.
- **Approach:** Apply fresh routed-session launch to both review-class stages, retain Serena registration evidence where required, and verify the post-launch identity/cwd before capture proceeds. Run a pinned OpenGrep full-inventory compatibility probe during VA preflight; when the batch reports partial/internal parse failure, bisect or per-file probe the same inventory to return exact failing paths. Preserve atomic four-engine sealing: unresolved files block sealing, while explicitly configured exclusions remain visible coverage gaps in the sealed report.
- **Execution note:** Add characterization for the current ordinary-review inheritance before changing the shared launch path.
- **Patterns to follow:** Route decision payloads, full written agent invocations, Serena generation receipts, and capture-before-dispatch.
- **Test scenarios:**
  1. Variant-analysis launches the exact routed model and effort in the reviewed checkout.
  2. Ordinary review launches its distinct routed model and effort rather than inheriting the VA process.
  3. Missing Serena evidence, respawn failure, or identity mismatch produces no capture and no prompt send.
  4. A correctly verified process records the identity evidence on the lease.
-  5. A 236-file-compatible inventory passes preflight; one partial/internal parse failure identifies the exact path before prompt transport.
-  6. A three-engine result with failed OpenGrep remains `analysis-blocked` and cannot be sealed or converted into a verdict.
- **Verification:** Tests assert the respawn command, verification result, lease evidence, and absence of downstream transport on every failure path.

### U3. Repair steering, watcher, registry, and installed-hook contracts

- **Goal:** Make correction paths discoverable and consistent while refusing stale executable pins.
- **Requirements:** R6, R7, R8, R9, R13; KTD4.
- **Dependencies:** U1.
- **Files:** `cmux-fleet.py`, `orch/commands/dispatch_read_models.py`, `orch/lanes_contract.py`, `orch/project_onboard.py`, `orch/profile.py`, `scripts/corch-launcher.sh.tmpl`, `orch/tests/test_capture.py`, `orch/tests/test_watcher.py`, `orch/tests/test_lanes_contract.py`, `orch/tests/test_project_onboard.py`, `orch/tests/test_corch_launcher.py`, `orch/tests/test_installed_workflow.py`, `skills/setup-cmux-orchestrator/SKILL.md`.
- **Approach:** Improve missing-context and active-binding errors, permit sanctioned control/self messaging without creating worker leases, accept an owner assertion on watcher status, and validate/refresh installed executable paths during setup and dispatch preflight. Extend the clean installed workflow so the generated profile and current cache must demonstrate SessionStart, PreToolUse, and Stop hook execution before a launch is considered protected; refuse stale/inert hook configuration.
- **Patterns to follow:** `notify`/`interrupt`, watcher owner fencing, schema-v2 registry validation, and project-local setup materialization.
- **Test scenarios:**
  1. `--stage` without context names the exact missing context options.
  2. A blocked worker `send` names `notify` as the sanctioned correction path.
  3. A control surface can notify itself without a node mapping or worker lease.
  4. `wake-status --owner` succeeds for the owner and refuses a mismatched owner.
  5. A stale plugin-cache executable is refreshed to the installed release or refused before dispatch.
-  6. A clean cached install records observable SessionStart, PreToolUse, and Stop invocations from the current version.
-  7. Missing, stale, or inactive hook registration prevents the launcher from opening an apparently protected session.
- **Verification:** CLI help/error tests and installed-workflow tests cover both source and cached plugin layouts.

### U4. Integrate shared-root integrity into default monitoring and close the defect ledger

- **Goal:** Surface isolation breaches automatically and leave every incident item honestly dispositioned.
- **Requirements:** R3, R10, R11; KTD3, KTD5.
- **Dependencies:** U1, U2, U3.
- **Files:** `cmux-fleet.py`, `orch/tests/test_cmux_fleet_lanes.py`, `BUGS.md`, `skills/cmux-orchestrate/references/fleet-operations.md`.
- **Approach:** Add transition-only shared-root branch/dirty observations to the existing foreground monitor, including read/probe failure and recovery events. Update `BUGS.md` with resolution evidence and explicit ownership for excluded TCT items; keep output observational.
- **Test scenarios:**
  1. Clean expected shared root emits no event.
  2. Branch drift or new dirty state emits once and recovery emits once.
  3. Repeated unchanged breach does not flood output.
  4. Probe failure is not translated into clean or causal diagnosis.
  5. Existing branch-tip, pane debounce, and capacity-divergence tests remain green.
- **Verification:** The default monitor test suite demonstrates independent signals and the ledger contains a disposition for A through G.

### U5. Enforce Codex lanes, truthful continuation, and owned legacy retirement

- **Goal:** Close the enforcement gap outside Claude Code and prevent stale bookkeeping or prose-only deferrals from terminating orchestration early.
- **Requirements:** R14, R15, R16, R17; KTD7, KTD8.
- **Dependencies:** U1, U2, U3, U4.
- **Files:** `cmux-fleet.py`, Codex launcher/profile integration, `orch/hooks.py`, frontier/reconciliation/lifecycle-ingestion modules, variant-analysis disposition schema, corresponding tests, `BUGS.md`, and fleet-operation docs.
- **Approach:** Detect each routed agent runtime before writable dispatch and require a native enforcement carrier for Codex that validates cwd, permitted paths, lease identity, and completion attribution at its actual tool-execution seam. Before the master Stop decision, reconcile active store leases against debounced physical lane state; stale occupancy triggers reconciliation/continued monitoring rather than returning "at capacity". Reject historical `solved` reconstruction when source evidence says blocking/parked/fail-open. Require every intentionally retained live legacy symbol to name an existing owning node plus a recorded graph relationship/adjudication; otherwise review remains findings/open.
- **Execution note:** Begin with four reproductions: a Codex worker mutates the shared root because Claude hooks never fire; three idle panes coexist with `occupied: 5/5` and permit controller Stop; a blocking historic ledger entry projects as solved; and a legacy-retirement comment has no graph owner edge.
- **Test scenarios:**
  1. A writable Codex route without a verified native guard is refused before capture and prompt transport.
  2. A guarded Codex lane may mutate only its leased checkout and rejects shared-root Git checkout/switch/write operations.
  3. Store-full plus physically idle lanes produces capacity divergence/reconciliation and does not authorize controller idle.
  4. Persistently working physical lanes remain occupied and do not create false free slots.
  5. Historical blocking/parked/fail-open evidence cannot project directly to `solved`; the conflict names its source and requires explicit adjudication or epoch reopen.
  6. A live legacy surface is accepted only with an existing owner node and recorded dependency/adjudication; missing or parked-without-follow-up ownership remains a finding.
  7. Scope evidence reports selected inventory, total eligible inventory, and query/output truncation so `head`, narrow globs, or one-file probes cannot be mistaken for exhaustive search.
- **Verification:** Cross-runtime installed tests execute real Codex and Claude enforcement probes; continuation tests cover store/pane disagreement; lifecycle and VA tests prove fail-closed historical and legacy-residue behavior.

---

## Verification Contract

| Gate | Applies to | Done signal |
|---|---|---|
| Focused fleet, hook, routing, watcher, registry, onboarding, lifecycle, and cross-runtime tests | U1-U5 | All new reproductions and adjacent tests pass |
| Full `orch/tests/` suite | U1-U5 | No regressions across lifecycle, packaging, or installed workflow |
| Plugin package validator and runtime inventory check | U1-U5 | Release package is internally consistent and cache-attestable |
| Static/lint and diff checks | U1-U5 | Modified Python and markdown pass repository checks |

---

## Definition of Done

- Writable and review workers execute in the exact leased checkout under the exact routed invocation.
- Runtime launch or identity mismatch stops before capture and prompt delivery.
- Shared-root mutation attempts and integrity drift are denied or surfaced automatically.
- Steering, watcher ownership, and executable-pin errors provide sanctioned recovery paths.
- Existing default monitoring behavior remains independent, debounced, transition-only, and failure-visible.
- Writable Codex lanes cannot bypass lease-path enforcement merely because Claude hooks are unavailable.
- Stale store occupancy cannot disable the controller's continuation guard while physical lanes are idle.
- Contradictory historic completion and unowned legacy residue remain explicitly open rather than false-green.
- `BUGS.md` is tracked with explicit dispositions and no unsupported causal claims.
- The full suite, package validation, PR checks, and CI are green.
