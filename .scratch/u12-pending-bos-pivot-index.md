Continue U12 in the same worktree with a new max-four-file production/test phase.

Confirmed remaining special index:

`tct/engine/entry/triggers.py::PendingBOSPivotIndex` owns a persistent
`by_tf_type` dict of duplicated pivot lists and timestamp lists, then path-copies
the whole dict in `with_changed_timeframes`.

Migrate it to the shared canonical primitive:

1. Store pivots in `RevisionedEntityIndex` with a stable key that cannot collide
   when pivots share timestamps/types.
2. Use a generic ordered partition projection from `entity_index.py` for
   `(timeframe, pivot_type)` chronological lookup. Reuse
   `KeyOwnerPartitionedOrderedKeyProjection` or another existing generic
   projection; add no domain projection class.
3. `with_changed_timeframes` must fork the canonical index and apply one exact
   producer-owned `EntityDelta`/`apply(...)` per changed TF, retiring only that
   TF's former keys. No full dictionary copy and no duplicate timestamp array
   authority.
4. Replace direct `.by_tf_type` reads with a typed query method returning the
   ordered pivots/timestamps needed by bisect. Delete `by_tf_type`.
5. Preserve exact pending-BOS trigger selection behavior and same-timestamp
   deterministic order.

Likely files:
- tct/engine/entry/triggers.py
- tct/engine/entry/pending_bos.py
- tests/engine/selection/test_advance_state.py
- tests/drivers/backtest/test_scanner_promotion_delta_bound.py

Max four files. No compatibility `.by_tf_type` property.

Focused proof:
- batch vs warm changed-TF parity;
- unchanged TF is not iterated/materialized;
- same timestamp/type pivots remain deterministic;
- existing pending BOS/reentry focused nodes green;
- source grep `.by_tf_type=0` in production;
- Ruff/py_compile/diff-check/stash count 28.

Hard boundaries: no git add/commit/stash/reset/checkout/rebase/push/PR/worktree
operations; no broad tests; fail closed.

End `U12-PENDING-BOS-PIVOT-INDEX-CANONICAL` only when all focused gates are
green. Continue through first failures autonomously.
