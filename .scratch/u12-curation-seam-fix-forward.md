Continue the active U12 canonical entity-index migration in exactly:

  /Users/vhein/Projects/tct/.worktrees/u12-ca4-prod-fix

Read its AGENTS.md and the objective:

  /Users/vhein/.codex/attachments/2117d1e0-83a6-4095-a9d8-5605425e9269/pasted-text-1.txt

You are the implementation worker. The orchestrator owns authoritative verification and integration. Preserve the existing dirty worktree; other work is present. Do not revert or overwrite unrelated edits.

Hard boundaries:
- no git add, commit, stash, reset, checkout, rebase, push, PR, worktree operations, or deletion of unrelated work;
- no broad local pytest; only one exact file/node or a -k selection confidently under 10 seconds;
- no Full12 or recall locally;
- never weaken a fail-closed guard;
- max five files in this implementation phase;
- use Serena before symbol changes and OpenGrep/rg for string/dynamic references.

Architecture invariant:
- all entity lifecycle changes and persistent entity indexes use tct/engine/entity_index.py;
- domain types may carry metadata only, never their own added/revised/retired, revision, index, overlay, or parent-chain logic;
- no CurationZoneDeltaEvent, .events compatibility property, from_events/event-to-delta translator, or consumer inference based on current contents;
- producer-owned SupplyDemandDelta.raw and canonical curated EntityDelta are distinct and exact;
- delete replaced legacy code in the same phase.

Current verified state:
- production forbidden-symbol counts for CurationZoneDeltaEvent, current_candidate_known, _transitions_to_legacy_events, _build_entities_from_events, _build_impacts_from_events, and curation_delta/zone_delta.events were zero;
- scanner public trade-evidence node passed;
- py_compile, Ruff, and git diff --check passed;
- stash count must remain exactly 28.

Fix forward the three remaining focused seam failures. Do not dismiss them merely as fixture failures; trace each real producer/restore boundary and decide whether the stale fixture must be methodology-correctly migrated or production wiring is incomplete:

1. tests/engine/supply_demand/test_consumer_adapters.py
   - test_liquidity_published_view_wins_over_stale_legacy_completion
   - currently fails before the consumer because replace_tct_ranges receives a SimpleNamespace without required id.

2. tests/engine/supply_demand/test_consumer_adapters.py
   - test_lean_restore_carries_no_supply_demand_view_owner
   - currently fails with LEAN_SUPPLY_DEMAND_FRONTIER_MISSING.

3. tests/engine/supply_demand/test_curated_scan_delta_bound_phase1b.py
   - test_orchestrator_liquidity_uses_bounded_when_present
   - after Pipeline.from_snapshot, bounded projection is absent and curated_zones is empty.

Completion bar for this phase:
- all three exact nodes green through real seams;
- no compatibility shim or guessed assertion;
- source forbidden-symbol grep still zero;
- py_compile/Ruff for touched files and git diff --check green;
- stash count 28;
- inspect actual diff and report exact changed files, root causes, tests, and unresolved blockers.

End exactly U12-CURATION-SEAMS-FIXED only when this bar is met. Otherwise end U12-CURATION-SEAMS-BLOCKED with precise evidence. Do not start another phase.
