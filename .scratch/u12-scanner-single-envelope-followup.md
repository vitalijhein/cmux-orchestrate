Continue fix-forward in the same U12 worktree. The previous phase is not yet accepted as complete.

Authoritative orchestrator evidence:
- the new real warm add/update/retire parity node passes;
- canonical guard fixture tests pass and production OpenGrep reports zero findings;
- BUT these two retained focused contracts still fail because they use the deleted `.events` API:
  1. test_warm_envelope_does_not_materialize_retained_tf_projections
  2. test_real_range_scanner_uses_changed_zone_id_without_retained_projection_scan
- the current production patch also adds separate `MultiTFResult.supply_demand_raw_delta` and `.supply_demand_curated_delta` fields. That is another fragmented domain-specific lifecycle surface and does not satisfy the one-envelope architecture.

Implement one bounded production/test phase, max four files:

1. Extend `SupplyDemandCurationDelta` as the single metadata envelope holding:
   - `zone_delta` for curation impact/sequence metadata;
   - exact producer-owned canonical `raw: EntityDelta`;
   - exact producer-owned canonical `curated: EntityDelta`.
   It must not implement any lifecycle semantics itself.

2. Replace the two sibling MTF raw/curated fields with one typed
   `supply_demand_curation_delta: SupplyDemandCurationDelta | None`.
   Delete `supply_demand_raw_delta` and `supply_demand_curated_delta`.

3. `SupplyDemandCycle.curate()` must publish and return that exact complete envelope after producer-side `merge_entity_deltas`. Scanner reads raw and curated from the envelope and directly calls `RevisionedEntityIndex.apply_delta`. No consumer reconstruction, no compatibility properties, no inferred previous payload.

4. Migrate the two authoritative red tests from `.events` to `EntityDelta.transitions` / current canonical entity payloads. Preserve their real behavioral claims:
   - changed TF/key only, no unrelated/global partition iteration;
   - real changed-zone-id consumption.
   Do not delete or weaken those contracts.

Hard boundaries remain: no git add/commit/stash/reset/checkout/rebase/push/PR/worktree operations; no broad tests; no more than these four files; stash count 28.

Focused bar:
- new warm add/update/retire parity node green;
- both red retained contracts green;
- exact direct previous/current/retired index assertions green;
- source grep shows no `.events`, `_unpack_curation_delta_for_scanner`, or split raw/curated MTF fields;
- Ruff/py_compile touched files, git diff --check, stash 28.

End exactly U12-SCANNER-SINGLE-ENVELOPE-FIXED only when all are green. Continue autonomously; do not stop after a plan or first failure.
