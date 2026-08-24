Continue U12 in the same worktree with a new max-five-file phase.

The public curated authority is now correct, but one internal semantic violation remains:

- `CurationConsolidationIndex.zone_delta` and the incremental curation result still temporarily store an `EntityDelta[..., _Candidate]` inside `CurationZoneDelta`.
- `SupplyDemandCycle.curate()` later replaces it with the canonical `EntityDelta[..., CuratedZoneRecord]`.
- One domain type therefore still has two incompatible payload/key meanings. This must be deleted, not documented as “internal”.

Clean fix:

1. `CurationZoneDelta` is exclusively the public canonical curated record delta. It must never contain `_Candidate`.
2. The consolidation index may retain its own canonical `RevisionedEntityIndex` of unifier candidates and emit its exact `EntityDelta` through an internal metadata-only work/result envelope (or separate fields), but that type must not implement lifecycle semantics and must not be named/typed as `CurationZoneDelta`.
3. The curation layer passes internal candidate changes plus impact metadata to the cycle without constructing a public `CurationZoneDelta`.
4. The cycle publishes exactly one final `CurationZoneDelta` after state publication using the canonical curated delta and re-keyed impacts.
5. Delete obsolete casts/protocols/copy helpers/tests tied to `consolidation.index.zone_delta`.

Keep the phase to at most five files. Likely scope: `_consolidation_index.py`, `curation.py`, `curation_cache_cow.py`, `cycle.py`, and one focused test file. Do not add a compatibility property.

Focused bar:
- source search proves no `CurationZoneDelta` construction/field receives `_Candidate`;
- internal candidate lifecycle still uses canonical `EntityDelta`/`RevisionedEntityIndex`;
- warm add/revise/retire scanner parity remains green;
- curation consolidation add/revise/retire and COW/rollback focused nodes green;
- Ruff/py_compile/diff-check/stash count 28.

Hard boundaries unchanged: no git add/commit/stash/reset/checkout/rebase/push/PR/worktree operations; no broad tests; never weaken fail-closed behavior.

End `U12-INTERNAL-CANDIDATE-DELTA-DELETED` only when the bar is green. Continue through first failures autonomously.
