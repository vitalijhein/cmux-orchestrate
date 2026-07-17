# Closeout: orch scheduler-oracle CLI (Plan 2026-07-16-001)

Plan: `docs/plans/2026-07-16-001-feat-orch-scheduler-oracle-plan.md`
Origin: `docs/brainstorms/2026-07-16-stateful-dag-orchestration-requirements.md`
Closed: 2026-07-16 17:15 CEST. Authority mode at closeout: **SHADOW** (by design).

## Deliverable 1: build (Phases A+B) -- DONE

- `orch` package + CLI at `~/.claude/skills/cmux-orchestrate/` (uv project,
  `./orch-cli`). 11 implementation units, **208 tests green** (207 at build
  completion + 1 for the session-id extension below).
- Published as public repo **github.com/vitalijhein/cmux-orchestrate**
  (master tip `1a5ffad`; `lanes.json`/`.venv` gitignored).
- Node naming convention (user directive, in SKILL.md + memory
  `orch-node-ids-semantic-no-codenames`): `datum-plan###-phase##`, umbrella
  `datum-plan###`, program `datum-plan000`; no stage nodes, no gate aliases,
  no ledger codenames in ids or titles.

## Deliverable 2: reconstruction fill (Phase C substance) -- DONE

Live store `~/.claude/orchestrate/tct/`, event ordinal 2557 at closeout:

- **249 nodes** (235 plan units 000-009, 9 umbrellas, plan000 program node,
  4 legacy nodes of the running session as grandfathered attribution).
- **State distribution:** 127 merged (each SHA-verified), 103 backlog with
  blocker evidence, 12 in-stage (7 real in-flight units + 5 active plan
  umbrellas), 3 transferred, 3 superseded, 1 dispatchable.
- **634 ledger sections** mapped as `ledger_entry` events with source line
  refs into `plan000-engine-redesign-program.md`; 184 carry Mini job ids,
  139 `merge_candidate` events carry merge SHAs.
- **Fidelity gates all green:** 107/107 SHA claims exist + ancestor-of-canon
  with injected negative control caught; 21/21 sampled sections verified
  against ledger source; 9/10 job ids live-verified on the Mini (1
  documented-rotated). Fill export committed as `251e85f1e`
  (`docs/agent-runs/2026-07-16-orch-store-plan000-009-fill.md`).

## Addendum: session attribution (user directive 2026-07-16 afternoon)

Nodes are now traceable to the agent sessions that worked them:

- **Forward:** `orch capture dispatch --session-id <uuid>` lands the lane's
  session id in `dispatch_attempted.data.session_id`; lanes can self-report
  via `orch claim --data '{"session_id": ...}'`. cmux-fleet deliberately does
  NOT auto-fill it (the rollout uuid is minted inside the lane process;
  unset beats fabricated, RULE 1). Skill commit `1a5ffad`.
- **Backfill:** anchor scan of 326 store anchors (232 Mini job ids, 94 merge
  SHAs) over 3105 tct sessions (~4.6 GB: Codex rollouts 07-09..07-16 +
  Claude project dir) -> 22,331 raw hits -> ranked per node
  (dispatch-prompt match > job-id > SHA, capped at 8, orchestrator/lane role
  tagged) -> **148 `session_ref` events** live (one per ever-worked node;
  the ~100 nodes without one are never-started backlog units). Staging
  validated first; 0 findings.
- **Spot verification:** `2026-07-10-plan005-u10` top session is codex
  rollout `019f554a-50f8-7cd1-8d7c-96b1253c8f81` whose cwd is the
  `plan005-u10-fix4` worktree (the executing lane), followed by orchestrator
  session `a4ca1b93` and the review rollouts.
- **Caveat:** Claude Code transcript retention is ~30 days by default; the
  stored paths outlive the transcripts unless archived.

## Parked (not part of this plan's DONE, tracked for the program)

1. First real orchestrator wake cycle through the verbs + 24h divergence
   review (U8 criterion) -- belongs to orchestration session a4ca1b93.
2. User pins the held-out set (`emit_held_out_candidates`).
3. U10 proof report over the reconstructed corpus.
4. Only then: `orch authority bind --proof-report <ref>`.
