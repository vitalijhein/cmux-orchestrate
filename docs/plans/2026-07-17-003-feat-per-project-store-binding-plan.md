---
title: "feat: Per-project store binding with layered resolution (isolation fix)"
type: feat
date: 2026-07-17
target_repo: cmux-orchestrate
depth: standard
---

# feat: Per-project store binding with layered resolution

**Target repo:** `cmux-orchestrate` (`~/Projects/cmux-orchestrate`, git remote `github.com/vitalijhein/cmux-orchestrate`). All paths below are repo-relative. Verification is local and RULE-0-conformant (`.venv/bin/python -m pytest orch/tests/`, ~19s); there is no Mac Mini gate for this repo.

---

## Context

The plugin's `hooks/hooks.json` currently prefixes all three hook commands with `ORCH_STORE="${ORCH_STORE:-$HOME/.claude/orchestrate/tct}"`. That hardcodes the tct store as the fallback for every plugin-enabled session. It was a convenience ("enable the plugin and orchestrate tct without setting ORCH_STORE"), but it bakes a store VALUE into the plugin, which is the wrong layer.

The store binding (which store a session orchestrates) must live with the PROJECT, and must be overridable in a precedence order the operator controls. One store value in the plugin cannot serve multiple projects: the moment there is a second program, they collide.

## Problem Frame

1. **Isolation break (P1).** With the hardcoded default, a normal Claude session with the plugin enabled and no `ORCH_STORE` set resolves to the tct store. SessionStart injects the tct brief into that normal session; the Stop hook runs the tct orchestrator gate. It is inert *today* only because tct happens to have zero startable nodes. The moment any tct node is pinned dispatchable, every normal session's Stop is blocked with "dispatch this node." This directly defeats the Build-#2 isolation requirement ("a normal session with no DAG must never be falsely stop-hooked"). Empirically confirmed: `env -u ORCH_STORE` + the default renders the tct brief; genuinely-unset `ORCH_STORE` returns `{}` inert.
2. **Wrong layer for the store value.** The store binding lives in the plugin (hooks.json), not in the project. It cannot be per-project, so multiple programs would overwrite a single global value.
3. **No override precedence.** There is no way to say "this project binds store X, that project binds store Y, and a machine default covers the rest."

## Goal

Store resolution becomes a layered, directory-scoped lookup. Highest layer wins:

1. `ORCH_STORE` env (explicit per-session override)
2. **Project level:** the nearest `.orchestration/config.json` found by walking the session cwd upward, its `store` field. This is the override layer the operator sets per project.
3. **Machine default level:** `~/.claude/orchestrate/config.json` `store` field. Ships absent. The plugin provides this fallback layer; the user may set it, project level always overrides it.
4. Nothing resolvable anywhere -> `None` -> all hooks inert.

The plugin carries only the resolution logic plus an `orch use` verb that writes the bindings. No store value is baked into `hooks/hooks.json`. A directory with no `.orchestration` binding (and no machine default and no env) is a normal Claude session: fully isolated.

## Requirements Trace

| ID | Requirement | Source |
|----|-------------|--------|
| R1 | No env AND no project `.orchestration` AND no machine default with a `store` -> `resolve_store` returns `None` -> every hook inert. Fail-closed. | isolation |
| R2 | A project's `.orchestration/config.json` binds ITS store; distinct projects never collide. | user: per-project, no overwrite |
| R3 | Precedence env > project > machine-default; project overrides machine-default. | user: "PROJECT level > default level" |
| R4 | `orch use <store>` writes project-local `.orchestration/config.json`; `--global` writes the machine default; `--clear` removes the chosen layer. | user: "aktiv von der Session gesetzt" |
| R5 | `hooks/hooks.json` carries no hardcoded store default; hook commands are bare `orch hook <event>`. | P1 fix |
| R6 | Resolution is directory-scoped: cwd walk-up from the session's working directory (payload `cwd`, else process cwd). | user: per-project |
| R7 | A malformed/unreadable project or machine `.orchestration/config.json`, or one missing the `store` key, resolves fail-closed (inert + loud stderr), never to a wrong store. | RULE 1 |

## Design

### Store resolver (new `orch/binding.py`)

```
resolve_store(cwd: Path, env: Mapping[str, str]) -> Store | None
```

Order:
1. `env.get("ORCH_STORE")` non-empty -> `Store.open(that)`.
2. Walk `cwd` upward (cwd, parent, ...) to filesystem root. First `.orchestration/config.json` whose parsed `store` is a non-empty path -> `Store.open(store)`. Stop at the first `.orchestration/config.json` found even if its `store` is empty/missing (that is an explicit "bound here, but not to a store" -> treat as inert, do not keep walking; a present config is the authoritative binding for its subtree). Rationale: a project that has an `.orchestration` with no store is deliberately parked, not "keep searching ancestors."
3. Machine default `~/.claude/orchestrate/config.json` `store` -> `Store.open(store)`.
4. Otherwise `None`.

A parse error or unreadable file at layer 2 or 3 raises a typed `BindingError`; the hook adapter catches it, logs to stderr, and treats it as inert (R7: never silently resolve to a wrong or fallback store on a torn binding). `Store.open` failure on a genuinely-configured store path is surfaced (that is a real misconfiguration, not the isolation path).

### Project config schema

`.orchestration/config.json` (repo level):
```json
{ "store": "/Users/example/.claude/orchestrate/tct" }
```
Store path is absolute (a project may sit anywhere; the store lives under `~/.claude/orchestrate/`). Additional operator keys may be added later; unknown keys are ignored at this layer for forward-compat, but `store` must be a string when present.

This is DISTINCT from the existing per-STORE config `<store>/.orchestration/config.json` (`max_lanes`, `lane_stale_seconds`), which is store-internal and unchanged. Same dirname, different location and role; the schemas do not overlap (`store` here, capacity knobs there).

### Hook wiring

- `orch/hooks.py`: replace `store_from_env()` with a thin call into `resolve_store(cwd, os.environ)`. The four hook functions are unchanged; they still receive `store: Store | None` and their existing `store is None -> inert` guards deliver the isolation.
- `orch/cli.py` `_cmd_hook`: derive `cwd` from `payload.get("cwd")` (Claude Code supplies the session cwd in the hook payload) falling back to `os.getcwd()`, and pass it to the resolver. The existing orchestrator-only fail-closed store-open block stays, but now fires only when a store was actually resolved and failed to open (not on the isolation path).
- `hooks/hooks.json`: drop the `ORCH_STORE="${ORCH_STORE:-...}"` prefix from all three commands. They become `"${CLAUDE_PLUGIN_ROOT}"/bin/orch hook session-start | stop | lane-stop | pretool`.

### `orch use` verb (new)

- `orch use <store>` -> writes `./.orchestration/config.json` `{ "store": "<abs>" }` in the current directory (the project root). Validates the store path exists and is an orch store (fail-closed: refuse to bind to a non-store).
- `orch use --global <store>` -> writes `~/.claude/orchestrate/config.json`.
- `orch use --clear [--global]` -> removes the `store` binding at the chosen layer.
- `orch use` (no arg) -> prints the effective resolution (which layer won, which store) for the current cwd.

## Implementation Units

### U1 - Store resolver core (`orch/binding.py`)  [Execution note: test-first; RULE-1-critical]
- **Files:** create `orch/binding.py`; create `orch/tests/test_binding.py`.
- **Approach:** implement `resolve_store(cwd, env)` and `BindingError` per the design. Pure function over an injected cwd + env mapping so it is fully unit-testable without touching real HOME. Tests point cwd/HOME at `tmp_path`.
- **Test scenarios (the fail-closed negatives are the crux):**
  - no env, no project config anywhere up-tree, no machine default -> `None` (R1).
  - project `.orchestration/config.json` with `store` -> resolves it (R2).
  - project config in an ANCESTOR of cwd -> found by walk-up (R6).
  - env `ORCH_STORE` set AND project config present -> env wins (R3).
  - project config present AND machine default present -> project wins (R3).
  - machine default only -> resolves it.
  - project `.orchestration/config.json` present but `store` absent/empty -> inert, does NOT fall through to machine default (deliberate park).
  - malformed JSON / non-dict / unreadable at project or machine layer -> `BindingError` (R7), never a wrong store.
  - `store` points at a path that is not an orch store -> surfaced as open failure (not silently inert).
- **Verification:** `test_binding.py` green.

### U2 - Wire the resolver into the hooks  [Execution note: characterization-first via existing seam tests]
- **Files:** modify `orch/hooks.py` (replace `store_from_env` body with `resolve_store` call), `orch/cli.py` (`_cmd_hook` cwd derivation + pass-through), `orch/tests/test_hooks.py`.
- **Approach:** keep the `store_from_env` name as a compatibility shim delegating to `resolve_store(Path.cwd(), os.environ)` if other call sites use it (grep first); otherwise inline. `_cmd_hook` reads `payload.get("cwd")` else `os.getcwd()`. The orchestrator fail-closed block (`hook_event == "stop" and not ORCH_LANE`) must only fire when a store path was resolved-but-unopenable, not on the pure isolation path.
- **Test scenarios (through the real hook seam):**
  - orchestrator session, cwd under a project bound to store S -> SessionStart brief renders S; Stop gate runs against S.
  - normal session, cwd with no binding, no env, no machine default -> SessionStart `{}`, Stop `{}`, pretool passes (the isolation guarantee, R1).
  - env `ORCH_STORE` still overrides (back-compat with the corch/env launch path).
  - lane session (`ORCH_LANE`) unaffected: still only lane-stop fires (role-gating intact).
- **Verification:** `test_hooks.py` green; full `orch/tests/` green.

### U3 - `orch use` verb + hooks.json default removal
- **Files:** modify `orch/cli.py` (new `use` subparser + `_cmd_use`), `hooks/hooks.json` (strip the `ORCH_STORE=...` prefixes), `orch/tests/test_cli_use.py` (create), and the plan/skill docs note.
- **Approach:** `_cmd_use` writes/clears the project or machine `.orchestration/config.json` via an atomic write (reuse the `_atomic_write_text` pattern from `orch/config.py`). Validate the store path is an orch store before binding (fail-closed). `hooks/hooks.json` commands become bare `orch hook <event>`.
- **Test scenarios:**
  - `orch use <valid-store>` writes project config with the abs store path; re-resolution picks it up.
  - `orch use <non-store>` refused (fail-closed), no file written.
  - `orch use --global <store>` writes the machine default; project still overrides.
  - `orch use --clear` removes the project binding; resolution falls to the next layer.
  - hooks.json has no `$HOME/.claude/orchestrate/tct` literal anywhere (grep assertion in a test or a doc check).
- **Verification:** `test_cli_use.py` green; `grep -r "orchestrate/tct" hooks/` empty.

## Test Scenarios (roll-up: the isolation contract)

The single most important assertion across U1+U2: **a session with no env, no project `.orchestration`, and no machine default is fully inert** (SessionStart `{}`, Stop `{}`, pretool passes). This is the fail-closed negative that proves the P1 is fixed and Build-#2 isolation is restored. It must be exercised through the real hook seam (U2), not only the resolver unit (U1).

## Scope Boundaries

- **self_pin cold-start is a follow-on**, not in this plan. It builds ON this binding (self_pin only makes sense once a project's store is resolved and found all-backlog). Separate plan.
- The per-STORE config (`<store>/.orchestration/config.json`, capacity knobs) is unchanged. This plan does not merge the two configs.
- No change to the orch runtime behavior (frontier, evidence gate, dispatch capture, viewer). Resolution of WHICH store changes; everything downstream is identical.
- The machine-default layer file location is `~/.claude/orchestrate/config.json` (store-independent, resolvable by both hooks and plain CLI without `CLAUDE_PLUGIN_DATA`). Not plugin-data (ephemeral-adjacent, hook-only reliable).

## Verification

- Local, RULE-0-conformant: `.venv/bin/python -m pytest orch/tests/` green after each unit.
- Phased: U1 (resolver + its negatives) verified before U2 wires it into the safety-critical hook seam; U3 last.
- After U2, a manual seam check mirroring the earlier T1-T6 runs: `env -u ORCH_STORE` in a dir with no binding -> `orch hook session-start` and `orch hook stop` both return `{}`.
