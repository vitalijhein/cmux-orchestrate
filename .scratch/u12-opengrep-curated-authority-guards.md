Continue U12 in the same worktree with a guard-only max-three-file phase.

Extend the existing canonical entity-index OpenGrep corpus to prevent the newly confirmed variants:

1. Public curated-delta payload drift:
   - flag `CurationZoneDelta` construction or typed storage that binds `.entities` to an `EntityDelta[..., _Candidate]` or another noncanonical candidate lifecycle;
   - allow the internal `CurationConsolidationWork.candidates: EntityDelta[..., _Candidate]`, because it is a distinct internal entity index work envelope and is not a public curated delta.

2. Split producer carriers:
   - flag sibling `supply_demand_raw_delta` / `supply_demand_curated_delta` fields or assignments outside the canonical single `SupplyDemandCurationDelta` envelope.

3. Consumer lifecycle translation:
   - preserve and strengthen detection of functions that create Raw/Curated `EntityDelta` from `CurationZoneDelta.entities`, current lookup contents, or per-TF rebucketing.
   - allow direct `RevisionedEntityIndex.apply_delta(producer_delta.raw)` and `.apply_delta(producer_delta.zone_delta.entities)`.

Use only:
- `.orchestration/variant-analysis/opengrep/u12/u12-guard-canonical-entity-index.yml`
- positive fixture
- near-negative fixture / guard test only if needed, but total max three files.

Every new rule needs at least one positive fixture and a near-negative proof. Update exact expected rule/result counts honestly.

Run:
- exact canonical guard fixture tests;
- full production OpenGrep scan over `tct/` with errors/findings/skips counts;
- git diff --check;
- stash count 28.

No production/test behavior edits, no git add/commit/stash/reset/checkout/rebase/push/PR.

End `U12-CURATED-AUTHORITY-OPENGREP-GREEN` only when fixture positives are detected, near-negative is zero, and production is zero.
