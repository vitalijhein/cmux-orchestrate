# Residual review findings: per-project orchestration config (plan 004)

Source: `ce-code-review mode:agent` over commits `cfa0c6e..a73c22c` on
`refactor/orch-plugin-packaging` (plan
`docs/plans/2026-07-17-004-feat-per-project-orchestration-config-plan.md`), 8
reviewers. All applied fixes landed in the `fix(review)` commit that follows the
five U-commits; the items below were deliberately NOT applied and are recorded
here as durable follow-ups (no PR was opened; the user pushes themselves).

## Deferred (out of plan-004 extraction scope)

1. **Dispatch-time cwd threading for multi-project batches** (agent-native,
   critical). `cmux-fleet.py::_orch` shells out to `orch route` / `orch template
   render` with no `cwd=`, so the subprocess inherits the orchestrator's shell
   cwd, not the target lane's project directory. `orch route` / `orch template
   render` hardcode `Path.cwd()` and expose no `--cwd`; `lanes.json` records carry
   only cmux handles (`pane:`, `workspace:`), no filesystem path. Consequence: a
   single `send`/`send-each` batch that spans two programs (tct + mirror-os)
   resolves most lanes' routing/prompts against the wrong project or the plugin
   default, silently. Today this is benign because the orchestrator runs from
   inside one program's tree at a time (inherited cwd is that program's), but the
   feature's stated cross-program goal needs: a per-lane project path in
   `lanes.json`, a `--cwd` flag on `orch route` / `orch template render`, and
   cmux-fleet threading the lane's project dir. This is a new unit, not a review
   fix; plan 004 explicitly scoped itself to extraction (config resolution), not
   dispatch wiring.

2. **`_config_surface` validates only store/job-api, not routing/lanes/prompts**
   (agent-native, reliability, adversarial). The store and job-api rows surface a
   parse error because their resolvers read the file; routing/lanes/prompts rows
   report the resolved *source path* only, so a malformed project `routing.json`
   still prints as a healthy `project` row until the next real `orch route` fails.
   Partially addressed: the surface now prints an honest caveat ("routing/lanes/
   prompts rows show the resolved source; validity is enforced at use") and the
   prompts row names the stages actually overridden. Full fix: give each resolver
   a `(layer, value, valid)` self-report and have `_config_surface` call those
   instead of reproducing precedence inline (which would also retire the store /
   lanes precedence duplication in `orch/cli.py`).

3. **`orch/cli.py` size** (maintainability, P2). Already ~1300 LOC at BASE; this
   feature added `_config_surface`. Report-shaped code (export / brief / snapshot /
   config-surface) could move to its own module. Pre-existing structural debt, not
   introduced by this change.

## Intentional, no change (recorded for the next reviewer)

4. **Wrong-FS-kind override treated as ABSENT, not MALFORMED** (adversarial, P3;
   correctness concurred it is safe). A directory named `routing.json` (or a file
   named `prompts`) fails the `is_file()`/`is_dir()` check, the walk continues, and
   the consumer uses the plugin default. This falls to a SAFE legitimate default,
   not a permissive fabricated value, so it is not a RULE-1 fail-open; it is
   tested as intended behavior. Left as-is by design.

5. **`cwd` is required in jobs resolvers, optional in routing/render resolvers**
   (project-standards, P3, conf 50). `resolve_job_api`/`job_api_source` take `cwd`
   positionally; `load_routing`/`render_prompt` make it optional (omitting it skips
   the project-override lookup and uses the plugin default). The asymmetry reflects
   call-site reality: the jobs resolvers are only ever called with a cwd, while the
   routing/render resolvers have many callers (tests pass explicit `path`/
   `prompts_dir`) that legitimately omit it. Documented in the docstrings; not
   unified.

## Doc staleness (separate follow-up)

6. `skills/cmux-orchestrate/SKILL.md` "Same-slice pull" paragraph still references
   the dissolved `lane-hooks` plugin-dir and a `~/.claude/orchestrate/tct` store
   default, both removed by plans 002/003. The new per-project config-resolution
   note was added; a broader SKILL.md refresh (dropping the stale lane-hooks/tct
   references, de-tct-ifying the default prompts) remains a separate task, already
   noted in plan 004's Scope Boundaries.
