---
status: requirements
type: feature
created: 2026-07-17
target_repo: cmux-orchestrate
actors: [lane-worker, lane-stop-hook, master-orchestrator, orch-store, operator]
---

# Lane-stop evidence enforcement + normal-session isolation guarantee

**Target repo:** `cmux-orchestrate` (the skill package at `~/.claude/skills/cmux-orchestrate/`). This doc lives in the `tct` repo under `docs/brainstorms/`. Rides on top of the just-built solved-state completion model.

---

## Summary

Make it mechanically enforced that a real orch-dispatched lane records its DAG bookkeeping (a stage-completion for its dispatch stage, OR an explicit non-completion outcome) before its Claude session can stop. The lane-stop hook blocks a silent walk-away and names exactly what is missing. A hard isolation guarantee keeps normal non-orch sessions from ever being blocked, and an operator escape hatch (an immediate env override plus the durable store-release path) means a lane is never permanently trapped.

---

## Problem Frame

Auto-solve depends on evidence (stage-completion, review verdict, gate) that today nothing forces the worker to record. The lane-stop hook (`orch/hooks.py` `hook_lane_stop`) pulls the lane's next in-slice node and blocks the stop if one exists, but it never checks that the node the lane just worked recorded its expected evidence. So a lane can finish and stop having filled nothing; the node then stalls (fail-closed, visible, never fail-open), but the operator wanted the system self-running with no manual bookkeeping.

The operator's hard constraint: this enforcement must NOT leak into normal use. A plain `claude` session with no DAG must never be stop-hooked. The orchestration is a default-off plugin and the lane-hooks are env-gated; the enforcement must preserve that.

**In scope:** the lane-stop evidence enforcement, the isolation guarantee, the two escape hatches, and recording the dispatch stage so the hook knows what to require.

**Out of scope:** the `prepare-orchestration` skill (the follow-up build). The orchestrator Stop hook, the PreToolUse dispatch gate, and the dispatch/routing mechanics are unchanged. The raw-append escape hatch stays an accepted low-level capability.

---

## Actors

- **A1 Lane worker.** A coding-agent session dispatched to a node for a stage (plan/impl/review/compound); it does the work and should record its bookkeeping.
- **A2 lane-stop hook.** The Stop hook in the `lane-hooks` plugin; it decides whether the lane may stop.
- **A3 Master (orchestrator).** Owns the DAG and the solved transition; the stuck lane is surfaced to it.
- **A4 orch store.** The event-sourced record; the source of truth for the dispatch capture and the evidence.
- **A5 Operator.** The human who can force a wedged lane to stop.

---

## Requirements

- **R1** When a real orch-dispatched lane tries to stop, the hook allows it only if, for its dispatched node in the current epoch, it recorded EITHER a stage-completion for its dispatch stage OR an explicit non-completion outcome (blocked / transferred / cancelled, with a reason). A silent walk-away (nothing recorded) is blocked, and the block message names exactly what is missing.
- **R2** (Isolation, hard invariant) The hook is inert (allows the stop) whenever it is not a real orch-dispatched lane: no `ORCH_LANE`, no readable store, or no matching open dispatch capture for the lane. A normal `claude` session with no DAG is never blocked.
- **R3** The dispatch capture records the dispatch stage, so the hook knows which evidence to require. A dispatch captured before this change (no recorded stage) fails safe: the hook allows the stop, because it cannot enforce what it cannot determine.
- **R4** (Escape hatch, immediate) An operator env override (e.g. `ORCH_LANE_STOP=force`) lets the lane stop unconditionally, logged loudly.
- **R5** (Escape hatch, durable) Releasing the dispatch via the existing reconcile path (RELEASED) removes the matching open dispatch, so the hook goes inert for that lane and capacity stays consistent.
- **R6** The evidence check is epoch-scoped, consistent with the solved-state model: after a reopen, stale pre-reopen stage-completion does not satisfy the current dispatch.
- **R7** (RULE 1, direction-aware) Uncertainty resolves to the SAFE side. For isolation, unknown (no lane / unreadable store / no matching dispatch) means allow the stop, never trap an innocent session. For enforcement, a lane matched to a real open dispatch that recorded nothing means block, never let the worker skip filling the DAG silently. The hook only blocks when it is certain it is a real dispatched lane with nothing recorded.

---

## Key Flows

- **F1 Complete.** The lane finishes and records stage-completion for its dispatch stage (itself evidence-gated); the hook allows the stop. (R1)
- **F2 Explicit non-completion.** The lane hits a blocker or hands off and records blocked/transferred/cancelled with a reason; the hook allows the stop. (R1)
- **F3 Silent walk-away.** The lane tries to stop with nothing recorded; the hook blocks and names the missing evidence; the lane records it, then stops. (R1)
- **F4 Normal session.** A session with no `ORCH_LANE` stops; the hook is inert. (R2)
- **F5 Wedged lane.** The operator sets the env override, or releases the dispatch; the stop is allowed / the hook goes inert. (R4, R5)

---

## Acceptance Examples

- **AE1** A lane that recorded stage-complete for its dispatch stage stops freely. (F1)
- **AE2** A lane that recorded a blocked or cancelled outcome (with a reason) stops freely. (F2)
- **AE3** A lane dispatched for the review stage that recorded nothing is blocked with a message naming the missing evidence (record the review verdict + gate, or an explicit outcome). (F3)
- **AE4** A session with no `ORCH_LANE` stops without any block. (F4, R2)
- **AE5** A session with `ORCH_LANE` set but no matching open dispatch capture stops without any block. (R2)
- **AE6** With the env override set, a lane stops even with nothing recorded, and the override is logged. (R4)
- **AE7** A dispatch captured before this change (no recorded stage) allows the stop rather than blocking on an unknown requirement. (R3)

---

## Key Decisions

- **KD1 Block only silent walk-aways.** Stage-completion OR an explicit non-completion outcome is enough; the full per-stage evidence spec is NOT required, so a lane whose stage cannot self-satisfy (e.g. a gate waiting on an external job) is not trapped.
- **KD2 Isolation is a hard, explicitly-tested invariant.** Inert unless the hook is certain it is a real matched dispatch; a normal session is never blocked. This gets its own tests, not just an assumption.
- **KD3 Record the dispatch stage in the capture.** A new producer fact so the hook can require the right evidence; pre-change dispatches with no stage fail safe to allow.
- **KD4 Two escape hatches.** An immediate env override (always local, logged) and the durable store-release (keeps the capacity model consistent). A lane is never permanently trapped.
- **KD5 Epoch-scoped evidence.** Consistent with the solved-state gate; reworked work needs fresh bookkeeping.

---

## Scope Boundaries

**In scope:** the lane-stop evidence enforcement, the isolation guarantee and its tests, the two escape hatches, and recording the dispatch stage in the capture.

**Not in scope (deferred to the follow-up):** the `prepare-orchestration` skill (plan -> graph-doc -> `orch ingest` -> launch corch).

**Not changing:** the orchestrator Stop hook, the PreToolUse dispatch gate, dispatch/routing mechanics, and the default-off plugin structure. The raw event-append escape hatch stays accepted.

---

## Dependencies & Assumptions

- Depends on the evidence machinery (`stage_complete` / `effective_stage_status` in `orch/stages.py`, `orch/evidence.py`) and the dispatch capture (`orch/capture.py`).
- Assumes `cmux-fleet.py --stage` knows the dispatch stage at dispatch time (it does) and can record it in the capture.
- Assumes the lane Stop event resolves the lane via `ORCH_LANE` (env), as the current hook already does.

---

## Outstanding Questions (resolve in planning)

- When a lane's slice has multiple nodes, which node's evidence does the hook check: the dispatched primary, the most-recently-claimed, or every unfinished node in the slice? (ce-plan)
- The exact set of non-completion outcomes that satisfy R1: `blocked` / `transferred` / `cancelled`, plus whether a dedicated handoff fact is needed. (ce-plan)
- The exact env override name and whether it is per-lane or global. (ce-plan)
- Whether a blocked stop should also surface the stuck lane to the master (a finding) rather than only telling the lane. (ce-plan)
