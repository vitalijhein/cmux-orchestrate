<!-- BEGIN CMUX-ORCHESTRATE PROJECT CONTEXT -->
## cmux-orchestrate project context

- Read `.orchestration/project-context.json` before orchestrated work.
- Discover current commands from live help: `orch --help`,
  `orch COMMAND --help`, `cmux-fleet --help`, and `corch --help`.
  Do not rely on copied command lists or shell-local aliases.
- Run `orch config check --json` and `orch resolve-store --json` before
  using a store. If resolved, orient with `orch brief` and
  `orch frontier --json`.
- Use `$orch-project-onboard` to refresh repository context,
  `$cmux-orchestrate` for lane dispatch, and `$orch-master` for DAG
  lifecycle operations.
- Resolve coding agents with `orch route NODE --stage STAGE` and
  use the returned full `codex ...` or `claude ...` invocation.
<!-- END CMUX-ORCHESTRATE PROJECT CONTEXT -->
