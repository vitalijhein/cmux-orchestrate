Continue U12 autonomously in the same worktree. Start a new max-five-file phase.

Confirmed remaining root violation:
- `CurationZoneDelta.entities` currently carries curation-consolidation `_Candidate` values keyed `(tf, str(unifier_id))`.
- `SupplyDemandDelta.curated` carries the published canonical `CuratedZoneRecord` values keyed `(tf, record.id)`.
- Therefore two different curated lifecycle authorities still exist even though both use `EntityDelta`.
- The objective requires `CurationZoneDelta.entities` to be the exact canonical curated EntityDelta; domain wrappers may carry metadata only.

Implement the clean producer-side convergence:

1. After S/D state publication in `SupplyDemandCycle.curate()`, construct the returned/published `CurationZoneDelta` with:
   - the final merged exact `SupplyDemandDelta.curated` as `.entities`;
   - the existing sequence/full_reset semantics;
   - impact metadata re-keyed to the exact canonical `(tf, record.id)` keys.
2. Impact re-keying is metadata-only. It may match the consolidation impact to the canonical key by the stable textual zone identity, but it must fail closed on ambiguous or missing matches when a changed canonical entity needs impact metadata. It must never reconstruct added/revised/retired.
3. `SupplyDemandCurationDelta` should carry only:
   - `raw` canonical EntityDelta;
   - `zone_delta`, whose `.entities` is now the canonical curated EntityDelta.
   Delete the redundant `.curated` field.
4. `MultiTFResult.supply_demand_curation_delta` remains the one public envelope. Scanner consumes `.raw` and `.zone_delta.entities` directly.
5. Update directly affected consumers/tests within at most five files. `CuratedZoneRecord.zone` already exposes the canonical ZoneRecord payload, so do not create candidate translators or compatibility event types.

Do not accept `CurationZoneDelta.entities` with `_Candidate`, string-only surrogate keys, or a second curated EntityDelta anywhere after this phase.

Hard boundaries:
- no git add/commit/stash/reset/checkout/rebase/push/PR/worktree operations;
- max five changed files for this phase;
- no broad local tests; exact nodes or small -k selections under 10 seconds;
- never weaken fail-closed behavior;
- preserve stash count 28.

Focused proof:
- real curation add/revise/retire delta keys and payload types exactly equal the published `SupplyDemandDelta.curated`;
- scanner warm add/update/retire parity remains green;
- one real selection/evidence/promoted consumer seam proves canonical records are consumed without translation;
- no redundant `SupplyDemandCurationDelta.curated`;
- Ruff/py_compile/diff-check/stash.

End `U12-SINGLE-CURATED-AUTHORITY-PHASE1-FIXED` only when green. Otherwise keep fixing until an external authority blocker exists; do not stop after the first red.
