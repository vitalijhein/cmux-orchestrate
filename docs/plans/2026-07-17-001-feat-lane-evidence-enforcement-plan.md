---
title: "feat: Lane-stop evidence enforcement + normal-session isolation guarantee"
type: feat
date: 2026-07-17
origin: docs/brainstorms/2026-07-17-lane-evidence-enforcement-requirements.md
target_repo: cmux-orchestrate
depth: standard
---

# feat: Lane-stop evidence enforcement + normal-session isolation guarantee

**Target repo:** `cmux-orchestrate` (the skill package at `~/.claude/skills/cmux-orchestrate/`). This plan doc lives in the `tct` repo under `docs/plans/`. All file paths below are relative to the `cmux-orchestrate` repo root. Rides on top of the just-shipped solved-state completion model.

---

## Summary

Make it mechanically enforced that an orch-dispatched lane records its DAG bookkeeping before its Claude session can stop. Today the lane-stop hook (`orch/hooks.py` `hook_lane_stop`) pulls the lane's next in-slice node and blocks the stop if one exists, but it never checks that the node the lane just worked recorded the evidence its dispatch stage requires. So auto-solve depends on evidence that nothing forces the worker to record.

This plan closes that gap: for every OPEN dispatch a lane holds, the hook requires either a stage-completion for that dispatch's stage (current epoch) or an explicit non-completion outcome (blocked / transferred / cancelled, with a reason). A silent walk-away is blocked and the block message names exactly what is missing. Two producer facts make this possible: the dispatch capture now records its stage, and a new `lane_outcome` fact lets a lane signal it could not finish. The hard isolation invariant is preserved and gets its own tests: a normal `claude` session with no `ORCH_LANE`, no store, or no matching open dispatch is never blocked. Two escape hatches keep a lane from ever being permanently trapped: an immediate env override and the existing durable store-release path.

---

## Problem Frame

The evidence machinery (`stage_complete` in `orch/stages.py`, the predicate engine in `orch/evidence.py`) already gates completion, and the solved-state model auto-solves nodes that have recorded evidence. But nothing forces a worker to record that evidence. The lane-stop hook only pulls the lane's next unclaimed in-slice node (`next_for_lane`); once a lane records ANY claim-authority event after its dispatch, `_claimed_after_dispatch` returns true and the pull skips the node, allowing the stop — even though no stage-completion and no explicit outcome were recorded. The node then stalls (fail-closed, visible, never fail-open), but the operator wanted the system self-running with no manual bookkeeping.

The operator's hard constraint: this enforcement must NOT leak into normal use. A plain `claude` session with no DAG must never be stop-hooked. The orchestration is a default-off plugin and the lane-hooks are env-gated (`ORCH_LANE` + `ORCH_STORE`); the enforcement must preserve that inert-without-context posture.

**In scope:** lane-stop evidence enforcement, the isolation guarantee and its tests, the two escape hatches, and recording the dispatch stage in the capture.

**Out of scope:** the `prepare-orchestration` skill (the follow-up build). The orchestrator Stop hook, the PreToolUse dispatch gate, dispatch/routing mechanics, and the default-off plugin structure are unchanged. The raw event-append escape hatch stays an accepted low-level capability.

---

## Requirements Trace

Carried from the origin requirements doc (see origin: `docs/brainstorms/2026-07-17-lane-evidence-enforcement-requirements.md`).

| Req | Statement | Units |
|-----|-----------|-------|
| R1 | Block a real dispatched lane's stop unless, for its dispatched node in the current epoch, it recorded a stage-completion for its dispatch stage OR an explicit non-completion outcome; the block message names what is missing. | U3, U4 |
| R2 | Inert (allow the stop) whenever it is not a real orch-dispatched lane: no `ORCH_LANE`, no readable store, or no matching open dispatch capture. | U4 |
| R3 | The dispatch capture records the dispatch stage; a pre-change dispatch with no recorded stage fails safe (allows the stop). | U1, U3 |
| R4 | Escape hatch (immediate): env override lets the lane stop unconditionally, logged loudly. | U4 |
| R5 | Escape hatch (durable): releasing the dispatch via the existing reconcile path (RELEASED) makes the hook go inert for that lane. | U3 (preserved, no code change) |
| R6 | The evidence check is epoch-scoped: after a reopen, stale pre-reopen stage-completion does not satisfy the current dispatch. | U3 |
| R7 | RULE 1, direction-aware: uncertainty resolves to the SAFE side (isolation -> allow; enforcement -> block only when certain it is a real dispatched lane with nothing recorded). | U3, U4 |

Acceptance examples AE1-AE7 from the origin map onto the Test Scenarios of U3 and U4.

---

## Key Technical Decisions

- **KTD1 — Enforcement set is the lane's OPEN dispatches, not the slice-union.** The slice-union (`next_for_lane`'s pool) answers "what may the lane pull next"; enforcement answers "what assigned work must the lane finish or account for". These are different sets. A node counts for enforcement when the lane holds an OPEN dispatch on it (`latest_outcome in {None, SENT, WORKING}` per `capture._OPEN_OUTCOMES`). RELEASED / NOT-WORKING dispatches are closed and drop out (this is R5, preserved for free). This answers origin outstanding-question 1 (which node in a multi-node slice): every node the lane holds an open dispatch on, each checked independently.
- **KTD2 — Non-completion is a dedicated `lane_outcome` claim fact, not a lifecycle transition.** A lane signals "I could not finish" via a new `lane_outcome` event (`orch lane-outcome <node> --outcome blocked|transferred|cancelled --reason ...`), carrying a mandatory reason. Rationale: the outcome is the lane's own claim, kept distinct from the master-owned lifecycle transitions (`orch state`) and the master-owned solved judgment. Reusing `orch state --to blocked` would let a worker drive master-owned lifecycle transitions as a side effect of stopping; a dedicated claim fact keeps the authority boundary clean and is trivially epoch-scopeable. Fail-closed: empty reason or unknown outcome raises. This answers origin outstanding-question 2.
- **KTD3 — Stage-completion evidence is `stage_completed` for the dispatch stage, current epoch.** Reuses the existing `stage_complete` fact (`orch/stages.py`), which is itself evidence-gated. The hook does NOT re-evaluate stage predicates; it only checks that a `stage_completed` event for the dispatch stage exists in the current epoch. KD1 in the origin: stage-completion OR non-completion is enough — the hook never re-runs the full per-stage evidence spec, so a stage that cannot self-satisfy (e.g. a gate waiting on an external job) is not trapped.
- **KTD4 — Epoch scoping via `lifecycle.current_epoch_events`.** Both evidence checks scan only the current epoch's events (the same primitive the solved-state gate uses in `orch/solve.py`). After a reopen, epoch-0 stage-completion no longer satisfies the reworked dispatch (R6). An open dispatch stranded in a prior epoch finds no current-epoch evidence and blocks — the safe side.
- **KTD5 — Env override is `ORCH_LANE_STOP=force`, global, logged.** When set to `force`, the hook allows the stop unconditionally before any store read, emitting a loud stderr line. Global (not per-lane): it lives in the wedged lane's own session environment, so it only affects that session, and a global name keeps the operator gesture simple (R4). This answers origin outstanding-question 3.
- **KTD6 — No master finding surfaced in this build.** A blocked stop tells the lane what to record; it does not additionally raise a finding to the master. The existing stale-lane sweep (`hook_stop`'s stale-lane block) and the RELEASED / override paths already surface wedged lanes to the master/operator. Adding a finding is deferred to avoid new coupling. This answers origin outstanding-question 4 (decision: no).

---

## Assumptions

- `cmux-fleet.py --stage` knows the dispatch stage at dispatch time (confirmed: `_dispatch` receives `stage`, threads it into `_stage_dispatch_prep`). Threading it into `_capture_all` is the only wiring gap.
- The lane Stop event resolves the lane via `ORCH_LANE` (env), as the current hook already does; the identity contract (ORCH_LANE byte-equals the capture's lane token) is unchanged.
- The valid dispatch stages are `plan | impl | review | compound` (the SessionStart hook's own vocabulary in `orch/hooks.py`); `lane_outcome` outcomes are `blocked | transferred | cancelled`.

---

## High-Level Technical Design

The hook's decision flow after this change. The isolation guards (top) are unchanged in spirit; the evidence gate (middle) is new; the pull (bottom) is the existing U8 behavior, now reached only when every open dispatch is accounted for.

```mermaid
flowchart TD
    A[hook_lane_stop] --> B{ORCH_LANE_STOP == force?}
    B -- yes --> Z1[allow stop, log loudly]
    B -- no --> C{ORCH_LANE set AND store readable?}
    C -- no --> Z2[allow stop, inert]
    C -- yes --> D[find OPEN dispatches for this lane]
    D --> E{any open dispatch?}
    E -- no --> Z3[allow stop, inert - no assigned work]
    E -- yes --> F[for each open dispatch]
    F --> G{dispatch stage recorded?}
    G -- no, pre-change --> H[skip this node, fail-safe]
    G -- yes --> I{stage_completed for stage in current epoch<br/>OR lane_outcome non-completion in current epoch?}
    I -- yes --> H
    I -- no --> J[add node+stage to MISSING]
    H --> K{more dispatches?}
    J --> K
    K -- yes --> F
    K -- no --> L{MISSING non-empty?}
    L -- yes --> Z4[BLOCK: name each missing node,<br/>stage, and what to record]
    L -- no --> M[existing next_for_lane pull]
    M --> N{startable in-slice node?}
    N -- yes --> Z5[BLOCK: continue with next node]
    N -- no --> Z6[allow stop]
```

Fail-closed reading: the only paths to a block are Z4 (a certain real dispatch with nothing recorded) and Z5 (the existing pull). Every uncertainty — no lane, unreadable store, no open dispatch, pre-change dispatch — routes to allow (Z2/Z3/H). That is R7 made mechanical.

---

## Implementation Units

### U1. Record the dispatch stage in the capture

**Goal:** Thread the dispatch stage from `cmux-fleet.py --stage` through `orch capture dispatch` into the `dispatch_attempted` event, and expose it on `LogicalDispatch`. This is the producer half of R3.

**Requirements:** R3.

**Dependencies:** none.

**Files:**
- `orch/capture.py` (modify: `capture_dispatch_attempted` gains `stage: str | None = None`, written to `data["stage"]` only when set; `LogicalDispatch` gains `stage: str | None = None`; `logical_dispatches` fills `stage` from the latest `dispatch_attempted` per `(node, lane)`)
- `orch/cli.py` (modify: `_cmd_capture_dispatch` passes `args.stage`; add `--stage` to the `capture dispatch` subparser)
- `cmux-fleet.py` (modify: `_capture_all` gains a `stage` param and appends `--stage <stage>` to the `orch capture dispatch` argv when set; `_dispatch` passes its existing `stage` into `_capture_all`)
- `orch/tests/test_capture.py` (modify/add tests)

**Approach:** `stage` is optional and absent-by-default so pre-change stores and non-staged dispatches are unaffected (they read back `stage=None`, which U3 treats as fail-safe). `logical_dispatches` already groups by `(node, lane)`; extend it to also capture the stage of the latest attempt in that group. Do not change `_OPEN_OUTCOMES` or the outcome logic. The `LogicalDispatch` field is additive with a default, so `reconcile_observed` (the other caller) is untouched.

**Patterns to follow:** mirror how `snapshot_ref` / `template_version` are threaded (optional param -> conditional `data[...]` write in `capture_dispatch_attempted`; optional `--flag` -> conditional argv append in `_capture_all`).

**Test scenarios:**
- `capture_dispatch_attempted(..., stage="impl")` writes `data["stage"] == "impl"`; omitting `stage` leaves no `stage` key in `data`.
- `logical_dispatches` returns `stage="impl"` for a single dispatch; for retries `(node, lane, attempt bumped)`, the stage of the latest attempt wins.
- A dispatch captured without a stage yields `LogicalDispatch.stage is None`. Covers AE7 (producer half).
- CLI seam: `cli.main(["capture", "dispatch", "--node", n, "--lane", l, "--stage", "review", ...])` with prompt on stdin records `data["stage"] == "review"`.

**Verification:** the stage round-trips capture -> event -> `logical_dispatches`; existing `test_capture.py` stays green; `reconcile_observed` behavior unchanged.

---

### U2. Lane non-completion outcome fact and verb

**Goal:** Add a `lane_outcome` claim fact and its `orch lane-outcome` verb so a lane can explicitly signal blocked / transferred / cancelled with a reason. This is the producer for the non-completion half of R1.

**Requirements:** R1 (non-completion path).

**Dependencies:** none (independent of U1).

**Files:**
- `orch/capture.py` (add: `NON_COMPLETION_OUTCOMES = frozenset({"blocked", "transferred", "cancelled"})`; `record_lane_outcome(store, *, node, outcome, reason, author="lane") -> Event` — fail-closed on unknown outcome or empty reason; appends `event_type="lane_outcome"`, `authority=Authority.CLAIM`, `data={"outcome": outcome, "reason": reason}`)
- `orch/cli.py` (add: `_cmd_lane_outcome`; `lane-outcome` subparser with `node_id`, `--outcome` choices, `--reason` required, store args)
- `orch/tests/test_capture.py` (add tests)

**Approach:** model the fail-closed shape on `record_verdict` / `record_override` in `orch/evidence.py` (empty-reason guard, membership-checked class/outcome). Keep it a CLAIM (the lane's own assertion), not VERIFIED — it is a lane signal, not a master judgment. No lifecycle transition is emitted; the master still owns `orch state`. The fact is deliberately minimal: outcome + reason.

**Patterns to follow:** `record_override` in `orch/evidence.py` (unknown-class guard, empty-reason guard, `store.append` with a small typed `data` dict); CLI verb wiring mirrors `_cmd_override` / its subparser.

**Test scenarios:**
- `record_lane_outcome(..., outcome="blocked", reason="waiting on U1")` appends a `lane_outcome` event with that data.
- Empty or whitespace-only reason raises (fail-closed).
- Unknown outcome (e.g. `"done"`) raises with the known set named.
- CLI seam: `cli.main(["lane-outcome", n, "--outcome", "transferred", "--reason", "handed to cy", ...])` records the fact; missing `--reason` is rejected by argparse.

**Verification:** the fact records with authority CLAIM and a mandatory reason; unknown outcomes and empty reasons fail closed.

---

### U3. Epoch-scoped evidence check (pure function)

**Goal:** The core enforcement logic as a pure, independently-tested function: given a store and a lane, return whether the lane may stop, and if not, exactly which open dispatches are missing evidence. Consumes U1's stage and U2's outcome. Covers R1, R3, R5, R6, R7 (enforcement side).

**Requirements:** R1, R3, R5, R6, R7.

**Dependencies:** U1, U2.

**Files:**
- `orch/capture.py` (add: `open_dispatches_for_lane(store, lane) -> tuple[LogicalDispatch, ...]` — the lane's dispatches whose latest outcome is open) OR reuse `logical_dispatches` filtered in the new module; and a `LaneStopEvidence` result + `lane_stop_evidence(store, *, lane) -> LaneStopEvidence` function. Prefer a small new module `orch/lane_stop.py` to keep `hooks.py` thin and the logic unit-testable without env/stdin.
- `orch/tests/test_lane_stop.py` (new: pure-function tests)

**Approach:** `lane_stop_evidence` computes the lane's open dispatches (KTD1), then for each: if `stage is None` -> skip (pre-change fail-safe, R3); else scan `current_epoch_events(store.project_node(node).events)` for a `stage_completed` event with `data["stage"] == dispatch_stage` (KTD3) OR a `lane_outcome` event with `data["outcome"]` in `NON_COMPLETION_OUTCOMES` (KTD2). A dispatch satisfying neither is a "missing" entry `(node, stage)`. The result is a small dataclass: `verdict` in `{allow, block, inert}` plus the `missing` list and a rendered reason for the block. `inert` when the lane has no open dispatch at all (R2/R5 — RELEASED dispatches are already excluded by the open-outcome filter, so a swept lane returns inert with no special-casing). Epoch scoping (KTD4/R6) falls out of `current_epoch_events`.

**Patterns to follow:** `solve.py`'s `solve_evidence` (epoch-scoped scan of `current_epoch_events`, stage-bound event matching, a typed result object); `frontier.py`'s dataclass-result style.

**Test scenarios:**
- Complete: open dispatch (stage impl) with a `stage_completed` impl event in the current epoch -> allow. Covers AE1.
- Non-completion: open dispatch (stage review) with a `lane_outcome` blocked event -> allow. Covers AE2.
- Silent walk-away: open dispatch (stage impl) with nothing recorded -> block, missing names the node + impl stage. Covers AE3 (function half).
- Pre-change: open dispatch with `stage=None` -> skip -> allow. Covers AE7.
- Epoch: solve/record at epoch 0, reopen (`in-stage`), open dispatch again, epoch-0 `stage_completed` present but no epoch-1 evidence -> block (stale evidence does not satisfy). Covers R6.
- Wrong-stage evidence: dispatch stage `review`, only a `stage_completed` for `impl` present -> block (stage must match).
- Multi-node: two open dispatches (n1 has stage-complete, n2 has nothing) -> block, missing names only n2. Covers KTD1.
- RELEASED: dispatch reconciled RELEASED -> not an open dispatch -> inert. Covers R5.
- No dispatch for the lane -> inert.

**Verification:** every uncertainty routes to allow/inert; block fires only on a certain open dispatch with no current-epoch evidence; the missing list is exact.

---

### U4. Wire the evidence gate into `hook_lane_stop` (consumer + isolation + escape hatch)

**Goal:** `hook_lane_stop` runs the U3 gate before its existing pull, honors the `ORCH_LANE_STOP=force` override, and preserves the hard isolation invariant. This is the consumer end of R1/R2/R4/R7 and the real producer->consumer seam.

**Requirements:** R1, R2, R4, R7.

**Dependencies:** U3.

**Files:**
- `orch/hooks.py` (modify: `hook_lane_stop`)
- `orch/tests/test_hooks.py` (modify/add: hook-level tests through the real capture -> hook seam, plus the CLI seam)

**Approach:** at the top of `hook_lane_stop`, check `os.environ.get("ORCH_LANE_STOP") == "force"` -> print a loud stderr line and return `{}` (R4), before any lane/store read. Keep the existing `if not lane or store is None: return {}` inert guard (R2). Then call `lane_stop_evidence(store, lane=lane)` inside the existing try/except (an unreadable store still routes to loud-inert, unchanged). On `verdict == "inert"` -> return `{}` (loud-inert diagnostic preserved for the no-dispatch case, matching today's `NextError` stderr line). On `verdict == "block"` -> return `{"decision": "block", "reason": <missing evidence, per node/stage, with how to record: 'orch stage complete ... --stage <s>' or 'orch lane-outcome ... --outcome blocked --reason ...'>}`. On `verdict == "allow"` -> fall through to the existing `next_for_lane` pull unchanged (so an accounted-for lane still gets pulled to its next in-slice node). The block message must name each missing node, its stage, and the two ways to satisfy it (R1: "names exactly what is missing").

**Patterns to follow:** the existing `hook_lane_stop` structure (env read -> inert guards -> try/except store read -> decision dict); `hook_stop`'s block-reason composition style (actionable, names the exact verb to run).

**Test scenarios:**
- F1 Complete: real `capture_dispatch_attempted(stage="impl")` + real `stage_complete(...)` -> `hook_lane_stop` allows (`{}`). Covers AE1 through the real seam.
- F2 Non-completion: real capture + real `record_lane_outcome(blocked)` -> allows. Covers AE2.
- F3 Silent walk-away: real capture (stage impl), nothing else -> blocks, reason names the node + "impl" + both record options. Covers AE3.
- AE4 Isolation: no `ORCH_LANE` -> `{}` (inert). Preserves existing `test_missing_lane_env_is_silently_inert`.
- AE5 Isolation: `ORCH_LANE` set but no matching dispatch capture -> `{}` (loud-inert). Preserves existing token-identity test.
- AE6 Override: `ORCH_LANE_STOP=force` with an unsatisfied open dispatch -> `{}` and a loud stderr line. New.
- AE7 Pre-change: dispatch captured without a stage -> allows (fail-safe), not blocked on an unknown requirement. Preserves `test_exhausted_slice_allows_stop` semantics.
- Accounted-then-pull: open dispatch on n1 is stage-complete, but slice still has an unclaimed startable n2 -> the evidence gate passes and the existing pull blocks with n2 (evidence gate does not swallow the pull).
- No-store / unreadable-store inert: preserves `test_lane_stop_inert_when_store_cannot_open`.
- CLI seam: `cli.main(["hook", "lane-stop"])` with `ORCH_STORE` + `ORCH_LANE` set, real store state -> emits the block JSON when evidence is missing, `{}` when satisfied.

**Execution note:** Start with the F3 silent-walk-away test (the core new behavior) failing against the current hook, then wire the gate. This is the producer->consumer seam CLAUDE.md RULE 1 requires: real capture -> real gate -> block-when-missing AND allow-when-present.

**Verification:** the hook blocks a real silent walk-away, allows a completed or explicitly-blocked lane, allows the override, and never blocks a non-orch session; existing `test_hooks.py` lane-stop tests stay green.

---

## Scope Boundaries

**In scope:** the four units above — dispatch-stage capture (U1), the `lane_outcome` fact (U2), the pure evidence check (U3), and the hook wiring with isolation + override (U4).

### Deferred to Follow-Up Work

- The `prepare-orchestration` skill (plan -> graph-doc -> `orch ingest` -> launch corch) — the next build.
- Surfacing a blocked lane to the master as a finding (KTD6) — deferred to avoid new coupling; the stale-lane sweep and RELEASED/override paths already escalate.
- An automatic head-SHA capture at lane completion (so auto-solved nodes get a tip without `orch solve --tip`) — a lane-flow follow-up noted in the solved-state residuals, not part of this build.

**Not changing:** the orchestrator Stop hook, the PreToolUse dispatch gate, dispatch/routing mechanics, the default-off plugin structure, and the raw event-append escape hatch (accepted low-level capability).

---

## Risks & Mitigations

- **Risk: a false block traps a legitimate lane.** Mitigation: three converging safeguards — pre-change dispatches fail safe (R3), the `lane_outcome` fact gives the lane a first-class "I could not finish" path (KTD2), and `ORCH_LANE_STOP=force` is an immediate unconditional escape (R4). The store-release path (RELEASED) is the durable escape (R5).
- **Risk: the enforcement leaks into a normal session.** Mitigation: the isolation invariant is guarded before any evidence read (no `ORCH_LANE` / no store / no open dispatch -> inert) and gets dedicated tests (AE4, AE5, no-store). This is KD2 in the origin: isolation is an explicitly-tested invariant, not an assumption.
- **Risk: epoch drift re-certifies reworked code.** Mitigation: `current_epoch_events` scoping (KTD4/R6), the same primitive the solved-state gate uses, with an explicit reopen test.
- **Risk: `logical_dispatches` field addition breaks `reconcile_observed`.** Mitigation: the new `stage` field is additive with a `None` default; `reconcile_observed` reads only `lane` / `latest_outcome` / `attempts`. A regression test on `reconcile_observed` stays in scope via the existing `test_capture.py`.

---

## Verification Strategy

All verification is local and RULE-0-conformant (this is the skill repo, not the trading engine): `.venv/bin/python -m pytest orch/tests/` runs in well under 30s. No Mac Mini gate applies to the skill repo. Per unit: run the unit's own test file plus `test_capture.py`, `test_hooks.py`, and `test_lane_stop.py`. Before reporting done, run the full `orch/tests/` suite once and confirm green.

Do NOT run the tct mentor-recall corpus or any tct Mini gate — those belong to the trading engine, not this skill package.
