---
name: "setup-cmux-orchestrator"
description: "Interactively configure a cmux orchestration workspace, DAG/store, control session, full agent invocations, isolated worker lanes, review roles, and optional first dispatch."
---

# Setup cmux Orchestrator

Create the topology only after the user has reviewed its decisions. Keep setup, agent launch, and DAG dispatch as separate authorization boundaries.

Run this skill from `corch --setup`. Setup mode keeps orchestration SessionStart and Stop hooks inert until configuration is confirmed.

## 1. Ask before inspecting

Ask Round A immediately. Before the user answers, do not read project files, run shell commands, load `orch-master`, inspect the DAG/frontier, or infer answers. The current directory may be the recommended repository, but it is not authorization.

Ask at most these three blocking questions and wait:

1. Which repository and DAG/store should this workspace control: the resolved project store, a named existing store, or a new store?
2. Create a new workspace or reuse an explicitly named workspace?
3. Stop after topology setup, start the orchestrator too, or also dispatch the first frontier wave?

After Round A, load [`../cmux-orchestrate/SKILL.md`](../cmux-orchestrate/SKILL.md) and its fleet/self-steering reference as applicable. Load [`../orch-master/SKILL.md`](../orch-master/SKILL.md) only after the user selects an existing DAG/store.

## 2. Inspect after authority is known

Determine without mutation:

- target repository, branch, dirty state, and project context;
- `orch resolve-store --json`, `orch brief`, and `orch frontier --json`;
- existing cmux workspaces and project lane registry;
- installed `corch`, `orch`, `cmux-fleet`, Codex, Claude, and Serena status;
- configured routes for candidate nodes and stages;
- current `max_lanes`, occupied leases, and physical agent processes.

Do not mistake claims for panes or an idle pane for free capacity. Surface contradictions before setup.

## 3. Ask the remaining setup questions

Use the harness's blocking question tool. Ask at most three related questions per round and wait for every answer. Never silently choose or auto-configure. Recommend one option based on inspection.

Round B — fleet shape:

1. Which full control invocation should run (`corch` by default), including model, effort, and permission mode?
2. How many worker lanes, and which stages may each own: `plan`, `impl`, `variant-analysis`, `review`, `compound`?
3. Which complete coding-agent invocation should each role use? Expand and show shell functions or aliases such as `cm`, `cy`, `codexm`, and `codexy`; never persist or launch an alias.

Round C — execution policy:

1. Choose nodes automatically from the current frontier or use explicit node IDs?
2. Confirm isolation and mutation authority: writable worktree root, generated paths, browser/render authority. Never ask for or impose a changed-file count limit.
3. Confirm review topology: independent review lane, mandatory Variant Analysis before ordinary review, and whether one review lane serializes completed tips.

Ask follow-ups when answers conflict—for example, four implementation lanes plus one review lane against `max_lanes: 4`. Present the final topology table and obtain a last confirmation before creating anything.

The user's confirmed model, effort, and full invocation choices are authoritative for this project. Tier names select workflow and evidence stages; they do not reserve particular models. Never compare a confirmed choice against the packaged `routing.json` as though the package default were policy.

## 4. Materialize project-local routing

Before route preflight, write the confirmed stage-to-agent mapping to `<repository>/.orchestration/routing.json`. This project-local file intentionally and completely overrides packaged routing defaults.

- Preserve unrelated valid route keys when updating an existing project file.
- Replace every selected `<class-template>.<stage>` entry with the confirmed full invocation, model, and effort.
- Expand aliases before writing; persist only complete `codex ...` or `claude ...` invocations.
- Write atomically with owner-only permissions and validate against the routing schema.
- Report the exact local path and the changed route keys.

After writing, run `orch route` from the target repository for every selected class/stage. Validate against the live lanes and the project-local result only. If resolution names the packaged routing path or returns a different invocation, stop and repair precedence; do not ask the user to conform to package defaults.

## 5. Preflight

Require:

- resolved, non-parked store and current frontier snapshot;
- assigned class templates for nodes intended for routing;
- full project-local `orch route NODE --stage STAGE` agent invocations matching the confirmed setup choices;
- ready Serena, `rg`, ast-grep, and OpenGrep toolchain;
- Serena registered through the stable `~/.serena/bin/serena-mcp-proxy`
  launcher, never through a versioned plugin-cache path;
- successful normal Serena MCP initialize and lease-bound read-only contract;
- authenticated providers for every selected invocation;
- for every Codex worker, the current `cmux-orchestrate` Codex plugin is
  installed and enabled, native hooks are enabled, and the exact routed
  invocation permits the vetted plugin hooks with
  `--dangerously-bypass-hook-trust`; never confuse healthy Claude hooks with
  Codex lane protection;
- one unique worker session/launch identity per surface;
- one isolated lease worktree per active worker;
- physical capacity and store capacity both within the approved ceiling.

Stop on missing authentication, route aliases, stale registry identities, overlapping checkout ownership, or missing templates. A mismatch with packaged routing defaults is never a blocker after a valid project-local override exists.

Treat every recorded `execution.orch_executable` as release-bound evidence, not
as a reusable path hint. Before dispatch, resolve it and compare it with the
current installed plugin cache's `bin/orch`. Refresh the registry atomically
when setup owns an unambiguous current installation; otherwise refuse and name
both paths. Never dispatch through a missing, non-executable, or older cache.

`corch` startup is protected only after its fail-closed launcher has attested
the current cache, enabled the exact installed plugin identity in the generated
session profile, and validated exact SessionStart, PreToolUse, and Stop hook
registrations. File presence alone is not activation evidence. Missing, stale,
or inert registrations are a startup refusal, not a warning.

Role activation is explicit, never inferred from the current repository or a
surface's history. The `corch` launcher alone exports `ORCH_MASTER=1`. A worker
is active only when the routed fresh-process launcher supplies `ORCH_LANE` plus
the exact current `ORCH_SESSION_ID`, `ORCH_LEASE_ID`, `ORCH_STORE`,
`CMUX_WORKSPACE_ID`, and `CMUX_SURFACE_ID`, and those values match the active
session binding. A normal `codex`/`cy` or `claude` session remains ordinary and
hook-inert even inside a store-bound project such as TCT. Never add these role
variables to shell profiles, aliases, repository environment files, or a
surface merely because it was previously used as a lane.

## 6. Create the workspace safely

Create one new workspace with a plain terminal. Add worker terminals before launching TUIs. Prefer full-width surfaces/tabs in one pane over repeatedly splitting right into unreadably narrow panes.

Launch commands only from fresh shells:

1. send the complete process command as text;
2. send Enter as a separate key event;
3. verify the expected model/provider on screen once.

Never use `respawn-pane --command` against a running Claude or Codex TUI; it may paste the command into the chat composer. Never raw-send a work prompt. Work prompts go through `cmux-fleet` only.

Start the control surface without `ORCH_LANE`. Start workers with the approved complete `codex ...` or `claude ...` invocation. If authentication requires human interaction, focus that surface, tell the user the exact login action, and pause setup.

For Codex lanes, install/update this repository's Codex plugin through its
configured marketplace before creating worker surfaces. Validate the
`.codex-plugin/plugin.json` manifest and require `codex plugin list --json` to
show exactly one installed, enabled `cmux-orchestrate` entry at the current
version. The fleet adds `--enable hooks --dangerously-bypass-hook-trust` only
after that attestation; this is the automation path that makes the vetted
PreToolUse policy active without a per-lane trust ceremony.

## 7. Register lanes

Run `cmux-fleet discover` after the final layout and before adding worker metadata. Inspect the result. Promote only intended surfaces from `control` to `worker` with:

- exact workspace/surface/pane topology;
- stable `session.id` and `session.launch_id`;
- `execution.mode` (`writable` for implementation, `read-only` for review);
- absolute repository root;
- absolute resolved `orch` executable;
- worktree root only where the registry contract permits it.

Create named groups for control, implementation, review, and the whole new workspace. Do not run discovery again after promotion unless prepared to restore and revalidate worker metadata.

Validate JSON and run `cmux-fleet sweep <new-group>`. Report topology as setup, not completed work.

## 8. Start orchestration with a guarded handoff

The setup controller is the guard and must remain open. Never close, replace, exit, or resume it into another surface. Setup mode never dispatches DAG work itself.

After topology confirmation and registration:

1. Create a separate fresh terminal surface for the ordinary controller.
2. Generate a new UUID and launch one complete command in that terminal: `corch --session-id <uuid> '<handoff prompt>'`. Do not use `--setup` on the ordinary controller. The setup PreToolUse guard permits only this narrowly shaped raw `cmux send`; send Enter separately.
3. The handoff prompt must contain the complete confirmed contract, not instructions to rediscover or renegotiate it: repository, local routing path, store, base revision, workspace/group, lane roles, full invocations, templates, nodes, mutation policy, review sequence, and whether first-wave dispatch was authorized.
4. Read the new controller screen and require positive evidence that it loaded the contract and sees the intended lanes. If authentication or startup fails, keep the setup guard open and repair the new controller.
5. When initial dispatch was authorized, the ordinary controller performs it. The setup guard watches until capture evidence exists for every intended first-wave dispatch.
6. Open a dedicated control terminal and run `cmux-fleet monitor --orch-store <store>` there. Keep this foreground monitor visible and open for the lifetime of the orchestration. It auto-discovers every schema-v2 worker lane across all registered workspaces; do not maintain a copied surface list or replace it with an unobserved shell background job.

Do not declare setup complete merely because terminals or registry entries exist. Completion requires a live ordinary `corch` controller plus acknowledged handoff; when dispatch was authorized, it additionally requires captured first-wave dispatches.

The ordinary controller must:

- use the resolved store;
- load `$cmux-orchestrate` and `$orch-master`;
- re-check brief/frontier and physical capacity;
- assign missing class templates before routing;
- use only the approved workspace group and lane roles;
- require Variant Analysis then review on the independent review lane;
- stop before dispatch if any route resolves to an alias or provider authentication is missing.
- treat physical pane state as capacity authority and DAG state as eligibility authority; investigate every `capacity_divergence` monitor event before dispatching more work.

When initial dispatch is also authorized, perform it only from the fresh ordinary `corch` session. Refresh `orch frontier --json` immediately beforehand and use its persisted `snapshot_id`. Dispatch each independent node with a unique worker lane, exact base revision, explicit policy, and capture-before-send. Never infer that `plan` and `impl` can run concurrently for the same node; advance stages through evidence.

## 9. Closeout

Return:

- workspace and surface IDs;
- control and worker full invocations;
- registry path and groups;
- DAG/store and frontier snapshot;
- node-to-lane/stage mapping, if dispatched;
- authentication or template blockers;
- exact next user action.
- monitor surface ID and confirmation that the foreground process is live.

Keep the setup guard open after closeout so it can audit or repair the handoff. Only the user may explicitly close it.

If setup created an abandoned empty workspace during recovery, close it and remove its stale registry entries before declaring success.
