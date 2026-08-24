Start the next bounded U12 phase in the same worktree:

  /Users/vhein/Projects/tct/.worktrees/u12-ca4-prod-fix

The prior U12-CURATION-SEAMS-FIXED phase is accepted locally. Continue autonomously. Preserve every prior edit and the same hard boundaries: no git add/commit/stash/reset/checkout/rebase/push/PR/worktree operations; no broad local tests; max five changed files in this phase; stash count must remain 28; use Serena before symbol changes and rg/OpenGrep for string references.

Fix the confirmed architecture violation in tct/drivers/backtest/scanner.py:

- `_unpack_curation_delta_for_scanner` reconstructs a raw EntityDelta from the curated CurationZoneDelta and current consumer contents.
- `_advance_supply_demand_scanner_envelope` then re-buckets/rebuilds per-TF EntityDelta objects.
- This violates the objective: raw and curated lifecycle are distinct producer-owned authorities. A consumer must never infer raw added/revised/retired from curated contents or look up its current state to synthesize `previous`.

Required clean design:

1. The producer/cycle public boundary exposes the exact `SupplyDemandDelta.raw` and exact curated `EntityDelta` together. `SupplyDemandCurationDelta` may remain only as a metadata envelope around those canonical deltas.
2. Scanner consumes those exact deltas directly and applies them through `RevisionedEntityIndex.apply_delta`; it must not translate curated records into raw entities, infer lifecycle classification, synthesize previous payloads, or construct replacement lifecycle deltas.
3. Delete `_unpack_curation_delta_for_scanner` and all now-dead adapter code.
4. Preserve full-reset bootstrap and deterministic per-TF projection behavior.
5. Add an OpenGrep regression that catches this consumer-side raw/curated delta reconstruction pattern, with positive and near-negative fixtures and updated exact guard expectations.

Choose the smallest real public seam that satisfies this without a compatibility shim. Do not preserve the old `supply_demand_zone_delta` shape merely for byte compatibility if the clean producer-owned envelope should replace it; migrate the directly affected production consumers within this five-file phase. If the complete migration cannot fit honestly in five files, implement the producer/public boundary first and stop with a precise next-phase file list rather than adding a translator.

Focused proof must include:
- scanner add/update/retire warm-vs-batch parity;
- key-owner/per-TF no-global-iteration contract;
- canonical entity-index OpenGrep fixture tests;
- production forbidden-symbol scan for the new rule and the existing curation symbols;
- Ruff/py_compile touched files, git diff --check, stash count 28.

End exactly U12-SCANNER-PRODUCER-DELTAS-FIXED only when the clean direct seam is complete and focused proof is green. Otherwise end U12-SCANNER-PRODUCER-DELTAS-BLOCKED with exact evidence and no workaround.
