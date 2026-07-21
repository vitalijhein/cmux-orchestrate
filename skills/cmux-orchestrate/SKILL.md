---
name: "cmux-orchestrate"
description: "Route plans and DAG work into interactive cmux lanes, keep evidence and handoffs traceable, and use self-steering only when explicitly requested."
---

# cmux-orchestrate

Use this skill to delegate work from an orchestration session into persistent,
interactive cmux lanes. It is the discovery and routing entrypoint. Load only
the reference needed for the current mode; load `skills/orch-master/SKILL.md`
for detailed `orch` DAG commands and lifecycle semantics.

## Choose the mode

- **Single handoff:** a plan is ready and one implementation or review lane
  should own it. Preserve the current tab as orchestrator and create a separate
  interactive lane with a run ledger.
- **Fleet:** several independent, bounded units can run concurrently. Use
  `cmux-fleet` for discovery, dispatch, sweeps, and captured stage routing.
- **Self-steering:** the user explicitly says `corch`, self-steering, drive the
  DAG, or run the frontier. Use the default-off plugin and a deliberately bound
  `orch` store.

Do not silently switch modes. A normal handoff does not enable self-steering,
and a broad plan is not automatically safe to fan out.

## Discover before dispatch

1. Confirm the repository, branch, worktree, and current cmux caller. If
   `.orchestration/project-context.json` is absent or `orch project check`
   reports drift, use
   [`$orch-project-onboard`](../orch-project-onboard/SKILL.md) before dispatch.
2. Run `cmux-fleet discover <workspace-ref> [...]` to resolve the lane registry.
   If no registry is bound, discovery creates a project-local
   `.orchestration/lanes.json` from the packaged default; inspect it before
   first use.
3. Run `cmux-fleet sweep` and treat lane state as observed evidence, not as an
   assumption from a previous session.
   For an ongoing fleet, then keep `cmux-fleet monitor --orch-store <store>`
   visible in a dedicated control surface; this is the default monitor, not an
   optional hand-polled replacement.
4. Read the plan or task source and split it into non-overlapping ownership
   units. Record completion bars, dependencies, and forbidden files.
5. For DAG work, run `orch resolve-store --json`, then `orch brief` and
   `orch frontier`. Stop on absent, parked, or broken store resolution unless
   the user explicitly asks to bind or repair it.

Explicit `--config` and the configured environment override project-local
discovery. Do not modify the packaged default registry at runtime.

## Routing

- Lanes are interactive terminal agents. The lane registry identifies terminal
  topology only. Resolve the required full coding-agent command with `orch route
  <node> --stage <stage>` and verify the selected lane was started with that
  exact invocation. Routing contracts must spell out `codex ...` or `claude ...`;
  shell-local aliases such as `cm`, `cy`, or `cyk` are not portable authority.
- Implementation, variant analysis, and ordinary review are different stages
  and may route to different profiles. Variant analysis is an independent,
  read-only, exact-tip sweep for the same defect class; findings return to a
  fix-forward implementation round before ordinary diff review. It always uses
  pinned Serena, `rg`, `ast-grep`, and OpenGrep and seals their evidence before
  approval.
- Keep dispatch prompts lean: goal, completion bar, scope, dependencies,
  evidence command, and required closeout. Let the worker choose local tactics.
- Use `cmux-fleet send ... --stage
  <plan|impl|variant-analysis|review|compound>` for captured DAG dispatch. Use
  `cmux-fleet send-each` only for independent prompts that do not need a shared
  slice.
- Run `orch frontier --json` immediately before a DAG dispatch and pass its
  persisted `snapshot_id` as `--snapshot`; binding-mode dispatches without it
  are deviations. `orch snapshot` is a different, read-only viewer surface.
- Use `orch capture dispatch` only as the documented low-level integration
  surface; normal operators dispatch through `cmux-fleet`.

## Hard rules

- Never launch billed agents headlessly. Use interactive cmux panes.
- Never raw-dispatch agent prompts with `cmux send` or `send-key`; dispatch
  through `cmux-fleet` so routing and evidence capture remain authoritative.
- Never exceed the user-approved lane ceiling. Parallelize only independent
  units with explicit file ownership.
- Never let two lanes edit the same file concurrently. Stop and re-slice when
  ownership overlaps or a prerequisite changes.
- Never infer success from an idle pane, a terminal job state, or a worker's
  prose. Verify the named tests, artifacts, diff, and current branch tip.
- Never merge or publish without the user's authority. Preserve unrelated
  worktree changes and use fix-forward review after integration when that is
  the selected workflow.
- Keep the orchestrator out of worker-lane environment. A Claude orchestrator
  must not carry `ORCH_LANE`.
- Codex and Claude have different lifecycle integration. Do not claim that
  Claude plugin hooks execute inside Codex lanes.
- Record every handoff and disposition in the run ledger or `orch` event store
  before relying on it after compaction.

## Load the needed reference

- Load `fleet-operations.md` when dispatching, sweeping, scaling, bouncing, or
  verifying multiple persistent lanes. See
  [references/fleet-operations.md](references/fleet-operations.md).
- Load `handoff-and-review.md` when creating a single implementation tab,
  maintaining a run ledger, handing work to review, or closing a run. See
  [references/handoff-and-review.md](references/handoff-and-review.md).
- Load `self-steering.md` when the user explicitly enables `corch` or asks the
  orchestrator to drive a bound `orch` frontier. See
  [references/self-steering.md](references/self-steering.md).

For detailed DAG construction, lifecycle transitions, evidence gates, solve,
and reconciliation commands, load `skills/orch-master/SKILL.md`. It is the sole
detailed `orch` CLI operating reference.

## Minimal closeout

Report the mode used, lanes and units dispatched, branch and exact tip verified,
gates run, unresolved blockers, and where the durable ledger or store evidence
lives. Do not present lane activity as completed work until verification passes.
