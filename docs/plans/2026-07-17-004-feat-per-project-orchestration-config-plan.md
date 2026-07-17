---
title: "feat: Per-project orchestration config (routing, lanes, prompts, job-api)"
type: feat
date: 2026-07-17
target_repo: cmux-orchestrate
depth: standard
---

# feat: Per-project orchestration config

**Target repo:** `cmux-orchestrate` (`~/Projects/cmux-orchestrate`). Repo-relative paths. Verification is local and RULE-0-conformant (`.venv/bin/python -m pytest orch/tests/`, ~19s); no Mac Mini gate for this repo.

---

## Context

Plan 003 moved the store value out of the plugin into a per-project `<repo>/.orchestration/config.json`, resolved layered + directory-scoped (env > project > machine default > inert). The same plugin-baked hardcoding remains for four more config-relevant values, and they are exactly the ones that differ per program. The user runs multiple programs from one plugin: `tct` dispatches only to lane `cm`; `mirror-os` dispatches only to `claudep` with `opus-4.8`. A single plugin-global routing/lanes/prompts/endpoint cannot serve both.

## Problem Frame

Four values are baked into the plugin with a hardcoded default, each with a loader parameter already present but no per-project resolution:

1. **routing** (`orch/routing.py:25` `ROUTING_PATH = <plugin>/routing.json`): task-class -> (lane_group, model, effort). Models (`luna`, `MiniMax-M3`, `gpt-5.6-sol`), lane groups (`cy`, `cm`, `cyk`), and task classes are program-specific. `load_routing(path)` is parameterized; nothing resolves a project path.
2. **lanes** (`cmux-fleet.py:57` `CONFIG = CMUX_LANES env or <plugin>/lanes.json`): the cmux topology (workspace/surface/pane ids, lane numbers). Machine + program specific. `CMUX_LANES` env is a partial override; no per-project resolution.
3. **prompts** (`orch/render.py:21` `PROMPTS_DIR = <plugin>/prompts`): dispatch-stage templates. They encode program-specific workflow (CE skills `/ce-plan`/`/ce-work`/`/review`/`/ce-compound`, Serena, `docs/` layout, RULE 0 / RULE 1, the "245 standard" idiom). `render_prompt(..., prompts_dir=None)` is parameterized but `_cmd_template_render` never passes a project dir.
4. **job-api** (`orch/jobs.py:29` `MINI_API_BASE_URL = "http://100.76.235.13:9100"`): the Mac Mini compute endpoint. Program-specific (mirror-os may use a different host or none). `base_url` param + `MONITOR_TOKEN` env exist; the URL default is hardcoded.

## Goal

Each of {routing, lanes, prompts, job-api} resolves layered + directory-scoped, mirroring `resolve_store`:

- **project** override: `<repo>/.orchestration/<thing>` found by walking the session cwd upward
- **machine default**: under `~/.claude/orchestrate/` (where applicable)
- **plugin default**: the generic file shipped with the plugin

The plugin ships generic defaults; each program overrides only what it needs via its own `.orchestration/`. `tct` and `mirror-os` each carry their own `.orchestration/routing.json` and `.orchestration/lanes.json`; neither touches the other.

## Requirements Trace

| ID | Requirement | Source |
|----|-------------|--------|
| R1 | `<repo>/.orchestration/routing.json`, if present up-tree from cwd, overrides the plugin routing; else the plugin default is used. | user: routing per-project |
| R2 | `<repo>/.orchestration/lanes.json` (or `CMUX_LANES` env) overrides the plugin lanes; else plugin default. Env still wins over project file. | user: lanes per-project |
| R3 | `<repo>/.orchestration/prompts/<stage>.md`, if present, overrides that ONE stage's prompt; stages without an override fall to the plugin default (per-stage granularity). | prompts per-project |
| R4 | job-api endpoint resolves `ORCH_JOB_API` env > project `.orchestration/config.json` `job_api` > plugin default. | job-api per-project |
| R5 | Absent project config at every layer -> the plugin's own generic default is used (never a crash, never another program's config). | isolation / no cross-program bleed |
| R6 | A malformed project override fails closed (loud, typed error), never silently resolves to the plugin default masking a broken file. | RULE 1 |

## Design

### Generalize the resolver (`orch/store_resolve.py`)

Add two directory-scoped helpers next to `resolve_store`, reusing its cwd walk-up:

```
resolve_project_file(cwd, relname) -> Path | None     # nearest <dir>/.orchestration/<relname> that is a file
resolve_project_dir(cwd, relname)  -> Path | None     # nearest <dir>/.orchestration/<relname> that is a dir
```

Both walk `cwd` upward and return the first `.orchestration/<relname>` of the right kind, else None. The caller falls back to its own plugin default when None. (Same walk, same authoritative-subtree semantics as `project_store_config`.)

### Wire each consumer to prefer the project override

- **routing** (`orch/routing.py`): `load_routing(path=None, *, cwd=None)` -> if `path` is None, use `resolve_project_file(cwd, "routing.json")` else `ROUTING_PATH`. `_cmd_route` passes `cwd=Path.cwd()`.
- **prompts** (`orch/render.py`): `_load_prompt(stage, prompts_dir)` -> per-stage: prefer `resolve_project_dir(cwd, "prompts")/<stage>.md` when it exists, else `PROMPTS_DIR/<stage>.md`. `render_prompt` gains `cwd` and threads it. `_cmd_template_render` passes `cwd=Path.cwd()`.
- **lanes** (`cmux-fleet.py`): resolution order `CMUX_LANES` env > project `.orchestration/lanes.json` (cwd walk) > `<script-dir>/lanes.json`. A small self-contained walk in cmux-fleet (it is a standalone script, must not import orch heavily); factor the walk so it matches `resolve_project_file` semantics.
- **job-api** (`orch/jobs.py` + call sites): the effective base url = `ORCH_JOB_API` env, else project `.orchestration/config.json` `job_api`, else `MINI_API_BASE_URL`. Add a resolver `resolve_job_api(cwd, env)`; job submission reads it rather than the constant. Keep `MINI_API_BASE_URL` as the shipped default constant.

### Plugin defaults stay, but are the fallback only

The plugin's current `routing.json`, `lanes.json`, `prompts/` remain as the shipped generic defaults. De-tct-ifying the default prompts (dropping the "245 standard" idiom, generalizing the CE/Serena/RULE-0-1 references) is noted in Scope Boundaries as a follow-up; extraction does not require it.

## Implementation Units

### U1 - Generalized project-config resolvers (`orch/store_resolve.py`)  [test-first]
- **Files:** modify `orch/store_resolve.py`; modify `orch/tests/test_store_resolve.py`.
- **Approach:** add `resolve_project_file` / `resolve_project_dir` reusing the existing cwd walk. Pure functions over injected cwd.
- **Test scenarios:** file present up-tree -> returns it; absent -> None; dir vs file kind respected; ancestor walk; a `.orchestration` with the sibling absent -> None (does not invent).

### U2 - routing per-project (`orch/routing.py`)
- **Files:** `orch/routing.py`, `orch/cli.py` (`_cmd_route` passes cwd), `orch/tests/test_routing.py`.
- **Test scenarios:** project `.orchestration/routing.json` overrides; absent -> plugin default; malformed project routing -> fail-closed error (not silent fallback); explicit `path` arg still wins for tests.

### U3 - prompts per-stage per-project (`orch/render.py`)
- **Files:** `orch/render.py`, `orch/cli.py` (`_cmd_template_render` passes cwd), `orch/tests/test_render.py`.
- **Test scenarios:** project overrides `impl.md` only -> impl uses project, plan/review/compound use plugin default (per-stage granularity, R3); no project prompts dir -> all plugin defaults; template_version reflects the file actually used.

### U4 - lanes + job-api per-project (`cmux-fleet.py`, `orch/jobs.py`)
- **Files:** `cmux-fleet.py`, `orch/jobs.py`, `orch/tests/test_jobs.py` (job-api resolution), `orch/tests/test_cmux_fleet_lanes.py` (create; lanes resolution order).
- **Test scenarios:** lanes: `CMUX_LANES` env wins; else project `.orchestration/lanes.json`; else plugin default. job-api: `ORCH_JOB_API` env > project `.orchestration/config.json` `job_api` > `MINI_API_BASE_URL`; malformed project config -> fail-closed.

### U5 - `orch use` surfaces the resolved config surface (optional, small)
- **Files:** `orch/cli.py` (`_cmd_use` no-arg output), `orch/tests/test_cli_use.py`.
- **Approach:** extend the no-arg `orch use` printout to list which layer each of {store, routing, lanes, prompts, job-api} resolves from, so an operator can see a program's effective config at a glance.

## Scope Boundaries

- **Extraction only, not content rewrite.** De-tct-ifying the shipped default prompts (removing "245 standard", generalizing CE/Serena/RULE-0-1) is a follow-up, noted not done here.
- **No migration of tct's / mirror-os's actual config** into their `.orchestration/` dirs; that is per-program operator work (`orch use` + dropping the override files), done outside this plan.
- **self_pin cold-start** remains a separate follow-on (plan 003 scope note).
- The per-STORE config (`<store>/.orchestration/config.json`, capacity knobs) is unchanged.

## Verification

- Local, RULE-0-conformant: `.venv/bin/python -m pytest orch/tests/` green after each unit.
- Phased U1 -> U5; U1 (the shared resolver) verified before its consumers.
- Manual seam check: a project `.orchestration/routing.json` changes `orch route` output; removing it restores the plugin default; a second project dir with a different `.orchestration/routing.json` resolves independently (the tct-vs-mirror-os isolation).
