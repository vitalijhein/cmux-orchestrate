# solved-state feature: code-review residuals (2026-07-17)

Branch `feat/orch-solved-state` (9 units over the viewer branch). Two Opus
reviewers (a RULE-1 correctness lens and an adversarial lens) reviewed the
diff. Both confirmed the same two RULE-1 fail-opens; those were fixed in
`fix(review): close two epoch-blind fail-opens + the state->solved bypass`
(`c12bc35`), and the suite is green (456 tests). The items below were
adjudicated as accepted limitations or deferred follow-ups, not applied
this pass, and are recorded here so they are durable without a PR.

## Fixed this pass (both reviewers, confirmed)

- **effective_on_main assumed on_main for a reopened legacy node (P1).** A
  legacy-`merged` node that was reopened and re-solved kept the ancient
  `merged` event, so the migration default fabricated `on_main=True` for
  reworked commits not on main. Now gated on `epoch == 0` (only the
  original, un-reworked legacy completion is assumed integrated).
- **solve_evidence counted stale pre-reopen evidence (P1).** The gate
  scanned all history for the latest verdict/gate, so after a reopen the
  epoch-0 evidence re-certified unreviewed rework (auto-solve would fire).
  Now scoped to the current epoch via `lifecycle.current_epoch_events`.
- **`orch state --to solved` bypassed the evidence gate (P2).** The raw
  state verb is now refused for `solved`; the only path to `solved` is the
  evidence-gated `orch solve`.

## Accepted (not a defect; documented)

- **Raw-append forge of `merged`.** `orch event append --type state
  --data '{"to":"merged"}'` can write a raw state event that reads back as
  `solved` and (for a never-reopened node) trips the migration default,
  yielding `solved AND on_main` with no evidence. This is the low-level
  trusted-single-writer escape hatch (same class as `override`), outside
  the RULE-1 normal-path scope, and backstopped by `orch conformance`
  unattributed-activity detection. The typed verbs are gated: `orch state
  --to merged` is refused by argparse (not a NodeState), `--to solved` is
  refused explicitly, and `orch solve` is evidence-gated.
- **integrate() is built but unwired on the shipped CLI surface.** No
  production verb calls `integrate()` (active master merge to main); only
  the read-only detection (`reconcile-integration`) is wired into the
  sweep. This matches the plan's decision that actually enabling the master
  to push to main is an operational step outside this build. The capability
  and its evidence gate (refuses non-solved work) are tested with a fake
  runner; nothing pushes to a real remote.

## Deferred (follow-up, low priority)

- **solve_evidence is stage-unbound.** It takes the latest passing verdict
  of any stage plus the latest green gate of any stage, not a stage-matched
  pair. Not a fail-open (a later failing verdict blocks, a waived fail is
  not `satisfied`), but looser than the stage-scoped evidence machinery.
  Binding both reads to a review stage would tighten it.
- **replay.startable_at still uses the one-part gate.** `startable_at`
  (`orch/replay.py`) tests `state != SOLVED` without `on_main`. It is only
  consumed by the historical point-in-time brief cut, never the live
  dispatch path (which uses `compute_frontier`), so it is an advisory
  surface, not a gate. Aligning it to the two-part predicate would close a
  vocabulary drift.
- **External-merge detection needs a known tip.** `reconcile_integration`
  observes `on_main` only for solved nodes with a `latest_tip` (from a
  `merge`/`integration` event). A node merged externally with no recorded
  tip is skipped (fail-closed: its successor stalls, never fail-open).
  Supplying a tip for externally-merged nodes (e.g. from `gh pr view`)
  would complete the auto-detection promise (R5/AE5).
