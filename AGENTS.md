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
- Before variant analysis, run `orch analysis-tools status --json`,
  then explicit `orch analysis-tools setup` when remediation requires it.
  Validate guards with `orch variant-rules check` and
  `orch variant-rules test`; project guards live under
  `.orchestration/variant-analysis/` and must be committed before review.
- Run the lease-bound `orch variant-analysis prepare|run|disposition|seal`
  flow in a fresh exact-tree session with the managed Serena MCP server.
  Complete it with a report-backed `orch verdict --stage variant-analysis`
  or record operational failure using `orch lane-outcome ... --outcome blocked`.
<!-- END CMUX-ORCHESTRATE PROJECT CONTEXT -->
