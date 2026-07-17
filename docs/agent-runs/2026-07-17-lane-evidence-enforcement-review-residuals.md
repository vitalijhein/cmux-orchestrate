# lane-stop evidence enforcement: code-review residuals (2026-07-17)

Branch `feat/lane-evidence-enforcement` (4 units over `feat/orch-solved-state`).
Two Opus reviewers (a RULE-1 fail-open lens and an adversarial bypass lens)
reviewed the diff. Both INDEPENDENTLY reproduced the same P2 fail-open against
the real producers. The fixes landed in `fix(lane-stop): scope evidence to the
current attempt, not the epoch` (`ec0f81a`); the full `orch/tests/` suite is
green. The items below are the accepted limitations, recorded here so they are
durable without a PR.

## Fixed this pass (both reviewers confirmed the P2)

- **Evidence was epoch-scoped, not attempt-scoped (P2, fail-open).** A
  re-dispatch bumps the dispatch attempt but NOT the lifecycle epoch (only a
  reopen through `{in-acceptance, held, solved} -> in-stage` does). So a stale
  `stage_completed` / `lane_outcome` from an earlier attempt still lived in the
  current epoch and satisfied a fresh same-epoch dispatch: a genuine silent
  walk-away passed. Fixed by scoping both evidence checks to events after the
  lane's latest `dispatch_attempted` of that node
  (`_events_since_latest_lane_dispatch`, mirroring
  `frontier._claimed_after_dispatch`). This also closes the symmetric
  false-trap: a completed dispatch that the master later reopens without
  re-dispatching is no longer blocked, because the completion predates any new
  dispatch of the lane's own.
- **`logical_dispatches` did not reopen the outcome on a new attempt (P3,
  latent inconsistency).** `frontier._dispatch_state` resets `latest_outcome`
  to `None` on a new `dispatch_attempted`; `logical_dispatches` did not, so a
  re-dispatch after a terminal `RELEASED`/`NOT-WORKING` read as *closed* until a
  fresh result landed, and the two projections disagreed on the open/closed
  split. Masked in the normal fleet path (reconcile always writes a fresh
  result) but a real trap. Fixed by mirroring frontier's reopen semantics.
- **Unstaged open dispatch fell silently inert (P3, visibility).** `--stage` is
  optional end-to-end, so a dispatch that omits it disables the gate for that
  node with no signal. The R3 fail-safe (allow) is correct, but silence is the
  repo's classic wiring hole. Fixed by surfacing skipped nodes on
  `LaneStopEvidence.stageless` and having the hook warn loudly.

## Accepted (not a defect; documented)

- **The `inert` short-circuit skips the same-slice pull.** When a lane holds no
  OPEN dispatch (every dispatch `RELEASED`/`NOT-WORKING`), the hook returns
  inert-allow before reaching `next_for_lane`, whereas the pre-feature hook
  always ran the pull (whose pool is the slice union including closed
  dispatches). This is a conscious sign-off: a lane whose dispatches are all
  closed has been released or never landed its send, so allowing it to stop is
  correct; the released node re-enters the master frontier via the orchestrator
  Stop hook. Not restored.
- **Raw `capture dispatch --slice` superset.** `capture_dispatch_attempted`
  checks only that a node is a member of its own slice, not that every slice
  member is itself captured. Via the raw-append path one could put a node in
  the pull pool with no `dispatch_attempted` of its own, so the enforcement set
  (captured open dispatches) would not cover it. Unreachable through the
  sanctioned path: `cmux-fleet _capture_all` always captures every slice
  member. Same class as the accepted raw-append escape hatch in the solved-state
  residuals; the typed CLI surface does not expose it.

## Checked and clean (both lenses)

The hard isolation invariant holds: no `ORCH_LANE`, no/unreadable store, no open
dispatch, and `ORCH_LANE_STOP=force` all route to allow/inert before any
enforcement; neither reviewer could construct a normal-session false block.
Producer->consumer pairing is complete (every fact the gate reads has exactly
one real producer on the dispatch path); no permissive fabricated-defaults; the
cross-lane / cross-node identity contract holds through `open_dispatches_for_lane`.
