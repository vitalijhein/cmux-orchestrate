# Self-steering DAG execution: review residuals (2026-07-16)

Branch `feat/self-steering-dag-execution`. Eight-reviewer ce-code-review ran
against the U1-U9 diff; the confirmed, clearly-localized findings were applied
in commit `fix(review): close fail-open hook paths, drop broken lane gate,
harden dispatch` (322 tests green). The items below were deliberately NOT applied
this pass because each is a design decision or touches a shared primitive with a
broader blast radius than the fix warranted. They are recorded here so they are
durable without a PR.

## Resolved after the review (capacity + stranded pass, commit follows this doc)

- **Capacity-aware Stop hook + `.orchestration/` config.** New per-program config
  at `<store>/.orchestration/config.json` (`max_lanes`, `lane_stale_seconds`).
  The frontier now counts occupied lanes (distinct lanes with an occupying
  dispatch) and the Stop hook blocks only when `free_lanes > 0`. At capacity with
  all lanes fresh it allows idle (legitimate waiting, re-engaged on the next lane
  claim / wake). Kills the busy-wait/livelock the WIP cap could produce.

- **Stranded dispatch (was P1, anchor 75).** `_dispatch_state` splits open
  dispatches: an unconfirmed dispatch (None/SENT) gone stale is treated as
  never-picked-up, so its node re-enters liveness and its lane frees (safe: no
  lane was working it). A WORKING dispatch gone quiet stays occupying (never
  auto-freed, may be genuinely mid-work) but is reported as `stale_lanes`, and at
  capacity the Stop hook blocks with a "sweep and reconcile" instruction instead
  of idling on a possibly-dead lane. Auto-freeing a WORKING lane still requires an
  operator/monitor sweep + `orch capture result --outcome NOT-WORKING`; the hook
  surfaces it rather than guessing.

- **Re-dispatch mid-slice orphan (was P2).** `next_for_lane` now pulls over the
  UNION of all a lane's dispatched slices, not just its latest dispatch, so an
  unclaimed node from an earlier slice is never orphaned.

## Still open (accepted limitation, needs live signal)

- **A WORKING lane that dies is only recovered by a sweep.** The stranded pass
  surfaces stale-WORKING lanes but cannot prove death from the event log alone; a
  heartbeat (periodic lane claim) or an observation pass (`cmux-fleet.py sweep`
  reconciling idle-but-open lanes) is the durable auto-recovery. `lane_stale_seconds`
  tunes when the hook nags. A lane that claims per unit stays fresh naturally.

## Deferred (shared primitive / maintenance debt)

- **`_atomic_write_text` fixed `.tmp` name under concurrency (P2, anchor 50).**
  Two lock-free writers to the same target (auto-export `ledger.md`; corch
  `settings.json`) can race on the shared temp path. Rare on a single-operator
  box; a unique temp name (`mkstemp`/pid+uuid) in the store primitive is the fix
  but touches every writer, so deferred.

- **Auto-export trigger duplicates parser knowledge (P2, maintainability).**
  `_should_auto_export` re-derives mutation-ness from a command-name frozenset
  plus per-subcommand special cases ~700 lines from `build_parser`. A
  `mutates=True` default on each mutating subparser's `set_defaults` read via
  `getattr(args, "mutates", False)` removes the drift risk; ~40 call sites, so
  deferred.

- **Tempfile IPC in `_stage_dispatch_prep` (P2, maintainability).** Render context
  is passed via a `NamedTemporaryFile`; adding a stdin `-` convention to `orch
  template render` (mirroring `read_prompt`) would delete the temp-file dance.
  Low value now that `_orch` has the defensive timeout wrapper; deferred.

- **`bin/orch` uv/network fallback on the hot hook path (P2, anchor 50,
  reliability).** `orch-cli` prefers `.venv` and only falls back to `uv run` when
  the venv is absent. On this machine the venv exists, so the fallback never
  fires on Stop/PreToolUse; a fail-fast venv check is a nice-to-have, deferred.

## Accepted (already documented, not a defect)

- Codex-lane enforcement asymmetry (no hooks; template contract + orchestrator
  verification) is an accepted origin call-out.
- PreToolUse gate is cooperative drift-prevention, not a sandbox; `bash -c` and
  script-file bypasses are out of scope by design, backstopped by
  `orch conformance` unattributed-activity detection.
- `hook_lane_stop` fails open (allow-stop) on an unreadable store while
  `hook_stop` fails closed (block): intentional asymmetry (a lane must never be
  trapped by someone else's store state; the orchestrator must never idle past
  its own open work).
