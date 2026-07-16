# Self-steering DAG execution: review residuals (2026-07-16)

Branch `feat/self-steering-dag-execution`. Eight-reviewer ce-code-review ran
against the U1-U9 diff; the confirmed, clearly-localized findings were applied
in commit `fix(review): close fail-open hook paths, drop broken lane gate,
harden dispatch` (322 tests green). The items below were deliberately NOT applied
this pass because each is a design decision or touches a shared primitive with a
broader blast radius than the fix warranted. They are recorded here so they are
durable without a PR.

## Deferred (need a decision, not a mechanical fix)

- **Stranded dispatch hides a node from liveness (P1, anchor 75, adversarial).**
  `in_flight` = open dispatch (outcome None/SENT/WORKING). A lane that dispatches
  (SENT/WORKING) then crashes without reconciling NOT-WORKING and without a claim
  leaves its node in-flight forever, so the Stop hook can idle past it. The
  ambiguity is real: SENT-but-not-WORKING is indistinguishable from
  just-dispatched (which the in-flight subtraction exists to protect) vs stranded.
  Disambiguating needs a staleness clock or a lane heartbeat, both design changes.
  Interim recovery is manual: reconcile the dead lane NOT-WORKING (reopens the
  node) or re-dispatch. This is precisely the "watch the first live sessions"
  risk in the plan. Decide heartbeat vs staleness-bound before relying on the
  never-idle guarantee across lane crashes.

- **Re-dispatch mid-slice orphans the prior slice's unfinished nodes (P2,
  adversarial).** Latest-dispatch-wins slice resolution means re-dispatching a
  lane to a new slice drops the old slice's still-open nodes from that lane's
  `orch next` scope, and they stay in-flight-hidden. Options: union all of a
  lane's open slices in its pull scope, or refuse re-dispatch while a lane holds
  open prior-slice nodes.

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
