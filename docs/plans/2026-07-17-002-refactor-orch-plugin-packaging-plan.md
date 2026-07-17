---
title: "refactor: Package cmux-orchestrate as one Claude Code plugin (enable = orch mode)"
type: refactor
date: 2026-07-17
target_repo: cmux-orchestrate
depth: standard
---

# refactor: Package cmux-orchestrate as one Claude Code plugin

**Target repo:** `cmux-orchestrate` (currently at `~/.claude/skills/cmux-orchestrate`, git remote `github.com/vitalijhein/cmux-orchestrate`). All paths below are repo-relative to that repo. Verification is local and RULE-0-conformant (`.venv/bin/python -m pytest orch/tests/`, ~18s); there is no Mac Mini gate for this repo.

---

## Context

`cmux-orchestrate` is today a hybrid: a git repo that lives in `~/.claude/skills/` (so its 1634-line `SKILL.md` is auto-loaded as a loose skill) while also carrying a plugin manifest and an embedded `lane-hooks/` sub-plugin. The two hook roles (orchestrator and lane) are two separate plugins, and the lane sub-plugin reaches its CLI through a `../orch-cli` path hack. The user wants one clean, self-contained Claude Code plugin whose enable state is the single master switch: **plugin enabled = orch mode on** (all hooks armed, orchestrator-gate plus lane-enforcement), **plugin disabled = orch mode off** (zero hooks, normal claude use). This rides directly on the plugin anatomy confirmed from the official docs (`code.claude.com/docs/en/plugins*`): components auto-discovered at the plugin root, `defaultEnabled:false` for opt-in, one `hooks/hooks.json` per plugin, `${CLAUDE_PLUGIN_ROOT}` for bundled scripts, `${CLAUDE_PLUGIN_DATA}` for persistent state, and a hard no-`../` constraint because marketplace installs are copied into a cache.

The intended outcome: a plugin the user installs from his own GitHub repo via a marketplace and toggles with `/plugin`, with the orch runtime behavior (dispatch capture, evidence gate, frontier, viewer) completely unchanged. This is a packaging plus hook-consolidation refactor, result-identical by intent.

---

## Problem Frame

Three structural defects block a clean enable/disable story:

1. **Two plugins, not one.** The orchestrator hooks (`hooks/hooks.json`) and the lane hook (`lane-hooks/`) are separate plugins; the lane one is loaded session-only via `--plugin-dir` and reaches the CLI through `../orch-cli`. A marketplace-installed copy drops anything referenced with `../`, so the lane hook would break on install. The user's requirement (one enable switch controls all hooks) cannot hold while the lane hook is a separate plugin.
2. **Loose-skill / plugin duplication.** Living in `~/.claude/skills/` means `SKILL.md` loads as a loose skill regardless of plugin state. The orphaned `enabledPlugins` entry `cmux-orchestrate@skills-dir: false` points at a marketplace no longer registered. Enabling a real plugin from the same directory would double-load the skill.
3. **Role bleed.** `hook_stop` / `hook_session_start` / `hook_pretool` do not check `ORCH_LANE`, so if all hooks live in one plugin, a lane session would also get the orchestrator brief and gate. The roles must be mutually exclusive within the shared hook set.

**In scope:** consolidating the hooks into one plugin, role-gating them, bootstrapping the Python venv into the persistent plugin-data dir, making `SKILL.md` a plugin skill, adding a marketplace manifest, and relocating the repo out of the skills dir.

**Out of scope:** splitting the 1634-line `SKILL.md` into progressive-disclosure reference files (a follow-up), and any change to orch runtime behavior.

---

## Requirements

| Req | Statement | Units |
|-----|-----------|-------|
| R1 | One plugin carries all hooks; the plugin-enable is the master switch (enabled = all hooks armed, disabled = none). | U2, U5 |
| R2 | The plugin is fully self-contained: no `../` outside the plugin root, so a cached marketplace copy works. | U2, U3, U6 |
| R3 | Orchestrator and lane hooks are mutually exclusive by role: in a lane session (`ORCH_LANE` set) only lane-stop fires; in an orchestrator session only the orchestrator hooks fire. | U1, U2 |
| R4 | The Python venv bootstraps into `${CLAUDE_PLUGIN_DATA}` with no manual step; the CLI shim resolves it robustly across install, dev, and plain-Bash contexts. | U3 |
| R5 | `SKILL.md` loads as the plugin's skill, not as a loose skill. | U4, U6 |
| R6 | The plugin installs from the user's GitHub repo via a marketplace manifest and ships disabled (opt-in). | U5 |
| R7 | The repo lives outside `~/.claude/skills/` so it is not double-loaded. | U6 |
| R8 | orch runtime behavior is unchanged (result-identical); the existing `orch/tests/` suite stays green throughout. | all |

---

## Key Technical Decisions

- **KTD1 — One `hooks/hooks.json`, roles gated inside the Python hooks (R1, R3).** The single hook file registers SessionStart, Stop, and PreToolUse. The Stop event carries **two** command entries, `orch hook stop` (orchestrator) and `orch hook lane-stop` (lane); they never both act because each is env-gated. `hook_stop` / `hook_session_start` / `hook_pretool` gain an early `ORCH_LANE`-set inert guard (a lane is not the orchestrator); `hook_lane_stop` is already inert without `ORCH_LANE`. This keeps role dispatch in tested Python rather than shell, mirroring the existing env-gating pattern in `orch/hooks.py`.
- **KTD2 — venv in `${CLAUDE_PLUGIN_DATA}` via a diff-gated SessionStart bootstrap (R4).** A SessionStart hook (ordered before the brief) compares a deps fingerprint (`uv.lock` / `pyproject.toml`) against a copy in `${CLAUDE_PLUGIN_DATA}` and rebuilds the venv there only on first run or a deps change. `bin/orch` becomes a self-resolving shim with a fallback chain: prefer `${CLAUDE_PLUGIN_DATA}/venv`, else a self-resolved repo `.venv` (dev / `--plugin-dir`), else `uv run`. The shim does not depend on `${CLAUDE_PLUGIN_ROOT}` (not guaranteed in plain Bash tool calls); it resolves its own directory. `${CLAUDE_PLUGIN_DATA}` is passed explicitly by the hooks (where it is guaranteed) and probed from the shim's own environment otherwise.
- **KTD3 — `.claude-plugin/marketplace.json` in the same repo, plugin `source: "."` (R6).** A self-contained repo doubles as its own single-plugin marketplace; the user adds it with `/plugin marketplace add vitalijhein/cmux-orchestrate` (github source, so the whole repo is fetched and the relative `.` source resolves). `plugin.json` keeps `defaultEnabled: false`.
- **KTD4 — `SKILL.md` moves to `skills/cmux-orchestrate/SKILL.md` as-is (R5).** It becomes the plugin skill `/cmux-orchestrate:cmux-orchestrate`. Content is unchanged; splitting it is deferred.
- **KTD5 — Relocate the repo out of the skills dir with git history and remote preserved (R7).** `git` is location-independent; moving the working tree to `~/Projects/cmux-orchestrate` keeps `origin` and history. This also resolves the loose-skill duplication.
- **KTD6 — Single CLI entry.** Reconcile `bin/orch` and `orch-cli` into one clean self-resolving entry so hooks and any bare `orch` call route through the same shim; drop the `lane-hooks/../orch-cli` indirection entirely.

---

## High-Level Technical Design

Hook dispatch after consolidation. All hooks live in one plugin; the plugin-enable is the on/off. Within an armed session, `ORCH_LANE` decides which role acts, so the two Stop commands are mutually exclusive.

```mermaid
flowchart TD
    P{plugin enabled?} -- no --> OFF[no hooks -- normal claude use]
    P -- yes --> S[hooks armed in every session]
    S --> L{ORCH_LANE set?}
    L -- yes, lane session --> LANE[SessionStart/Stop-orchestrator/PreToolUse -> inert;<br/>Stop-lane -> evidence gate fires]
    L -- no, orchestrator session --> ORCH[SessionStart brief + Stop gate + PreToolUse cmux-gate fire;<br/>Stop-lane -> inert]
```

venv resolution order in the CLI shim (KTD2):

```mermaid
flowchart LR
    C[orch invoked] --> A{$CLAUDE_PLUGIN_DATA/venv exists?}
    A -- yes --> D1[use it]
    A -- no --> B{self-resolved repo .venv exists?}
    B -- yes --> D2[use it -- dev/--plugin-dir]
    B -- no --> D3[uv run fallback]
```

---

## Output Structure

Target layout after the refactor (plugin root = repo root):

```text
cmux-orchestrate/                      # repo root = plugin root
├── .claude-plugin/
│   ├── plugin.json                    # name, version bump, defaultEnabled:false, author, repository
│   └── marketplace.json               # self-listing, plugin source "."
├── hooks/
│   └── hooks.json                     # ONE file: SessionStart(bootstrap+brief), Stop(orch+lane), PreToolUse
├── skills/
│   └── cmux-orchestrate/
│       └── SKILL.md                   # moved from root, as-is
├── bin/
│   └── orch                           # self-resolving shim (DATA venv -> repo .venv -> uv)
├── scripts/
│   └── bootstrap-venv.sh              # diff-gated venv build into $CLAUDE_PLUGIN_DATA
├── orch/                              # Python package, unchanged (hooks.py gains role gating)
├── cmux-fleet.py, prompts/, routing.json, lanes.json
├── pyproject.toml, uv.lock
└── docs/                              # plans, brainstorms, agent-runs
# removed: lane-hooks/, orch-cli (folded into bin/orch)
```

---

## Implementation Units

Two phases. **Phase A** (U1, U2) touches hook behavior and is RULE-1-adjacent (role gating decides which safety hook fires); it must be verified green before Phase B. **Phase B** (U3-U6) is packaging and the move, which change no orch behavior.

### U1. Role-gate the orchestrator hooks

**Goal:** Make `hook_stop`, `hook_session_start`, and `hook_pretool` inert when `ORCH_LANE` is set, so a lane session gets only the lane hook. This is the precondition for merging both roles into one hook set (R3).

**Requirements:** R3, R8.

**Dependencies:** none.

**Files:** `orch/hooks.py` (add an early `ORCH_LANE`-set inert guard to the three orchestrator hook functions), `orch/tests/test_hooks.py` (add gating tests).

**Approach:** each orchestrator hook returns `{}` immediately when `os.environ.get("ORCH_LANE")` is set, before any store read. `hook_lane_stop` already returns `{}` without `ORCH_LANE`, so the two roles become mutually exclusive. Keep the guard ahead of the existing store-open logic so a lane session never triggers the orchestrator's fail-closed store diagnostics.

**Patterns to follow:** the existing `ORCH_LANE` read in `hook_lane_stop` (`orch/hooks.py`); the existing inert-return style (`if ... : return {}`).

**Test scenarios:**
- Orchestrator session (no `ORCH_LANE`): `hook_stop` / `hook_session_start` / `hook_pretool` behave exactly as today (existing tests stay green).
- Lane session (`ORCH_LANE` set): each of the three returns `{}` (inert), even with open frontier work / a configured store. Covers R3.
- Mutual exclusion through the real seam: with `ORCH_LANE` set and an unsatisfied open dispatch, only `hook_lane_stop` blocks; the orchestrator Stop is inert (so a lane's Stop event resolves to the lane decision alone).
- The store-open resilience tests still pass with the guard in place (a lane session with a broken store is inert, not blocked).

**Verification:** existing `test_hooks.py` green; new gating tests green; a lane session is provably orchestrator-hook-free.

---

### U2. Consolidate hooks into one plugin hook set

**Goal:** Fold the lane Stop hook into the single root `hooks/hooks.json` and delete the `lane-hooks/` sub-plugin and the `../orch-cli` hack (R1, R2, R3).

**Requirements:** R1, R2, R3.

**Dependencies:** U1 (role gating must exist so both Stop commands can coexist).

**Files:** `hooks/hooks.json` (add the lane-stop Stop command alongside the orchestrator Stop command; all commands call `${CLAUDE_PLUGIN_ROOT}/bin/orch`), remove `lane-hooks/` (dir, its `plugin.json`, its `hooks.json`), `orch/tests/test_hooks.py` (the `TestLaneHooksPlugin` / `TestLaneHooksStoreDefault` tests that assert the separate lane-hooks manifest must be updated to assert the consolidated single-plugin shape instead).

**Approach:** the Stop event gets two `{"type":"command"}` entries: `${CLAUDE_PLUGIN_ROOT}/bin/orch hook stop` and `${CLAUDE_PLUGIN_ROOT}/bin/orch hook lane-stop`, both with the `ORCH_STORE` default prefix already used today. SessionStart and PreToolUse keep their single orchestrator commands. No `../` anywhere. The lane hook now ships in the same plugin, so enabling/disabling the plugin arms/disarms it (R1).

**Patterns to follow:** the current `hooks/hooks.json` command shape (`ORCH_STORE="${ORCH_STORE:-...}" "${CLAUDE_PLUGIN_ROOT}"/bin/orch hook <event>`); the existing hooks.json tests in `test_hooks.py` (update, do not just delete, so the wiring stays asserted).

**Test scenarios:**
- The single `hooks/hooks.json` parses and registers SessionStart, Stop (two commands), PreToolUse; no `../` appears in any command.
- A test asserts the lane-stop command is present in the same file as the orchestrator commands (the consolidation invariant), replacing the old separate-plugin assertion.
- No `lane-hooks/` directory remains (a test or a repo-structure check).

**Verification:** `test_hooks.py` green with updated wiring assertions; grep confirms zero `../orch-cli` references remain.

---

### U3. venv bootstrap and a robust CLI shim

**Goal:** Bootstrap the Python venv into `${CLAUDE_PLUGIN_DATA}` and make `bin/orch` a single self-resolving entry with a fallback chain (R2, R4). Fold `orch-cli` into it (KTD6).

**Requirements:** R2, R4, R8.

**Dependencies:** none (independent of U1/U2; can land in Phase B).

**Files:** `scripts/bootstrap-venv.sh` (new, diff-gated venv build), `hooks/hooks.json` (add the bootstrap as the first SessionStart command, before the brief), `bin/orch` (rewrite as the self-resolving shim), remove `orch-cli`.

**Approach:** `bootstrap-venv.sh` fingerprints `uv.lock` (fallback `pyproject.toml`), compares against a stored copy under `${CLAUDE_PLUGIN_DATA}`, and on first-run-or-changed builds `${CLAUDE_PLUGIN_DATA}/venv` (via `uv sync --project` into that dir, or `python -m venv` + `uv pip install`), then stores the fingerprint; a failed build removes the stored fingerprint so the next session retries. `bin/orch` resolves its own directory (no `${CLAUDE_PLUGIN_ROOT}` dependency) and picks the interpreter in order: `${CLAUDE_PLUGIN_DATA}/venv/bin/python` if that env var is set and the venv exists, else a self-resolved repo `.venv/bin/python`, else `uv run --project <self-dir> python -m orch`.

**Technical design (directional):**

```text
bin/orch (sh):
  self=$(resolve dirname of $0 -> repo/plugin root)
  if [ -n "$CLAUDE_PLUGIN_DATA" ] && [ -x "$CLAUDE_PLUGIN_DATA/venv/bin/python" ]; then PY=...
  elif [ -x "$self/.venv/bin/python" ]; then PY=...
  else exec uv run --project "$self" python -m orch "$@"
  exec "$PY" -m orch "$@"
```

**Patterns to follow:** the current `orch-cli` self-resolving `.venv`-then-`uv` logic (extend it, do not rewrite the semantics); the documented `${CLAUDE_PLUGIN_DATA}` deps-bootstrap pattern (diff a manifest, rebuild on change).

**Test scenarios:**
- `Test expectation: shell-level, not pytest.` The venv/shim path is shell plumbing outside the Python test surface. Verify by: (a) a fresh `${CLAUDE_PLUGIN_DATA}` triggers a build and `orch --help` works; (b) an unchanged deps fingerprint makes the bootstrap a no-op (fast second session); (c) with no `${CLAUDE_PLUGIN_DATA}` set, the shim falls back to the repo `.venv`; (d) a bootstrap failure leaves no stored fingerprint (next session retries). These are recorded in the Verification section as manual shell checks.
- `orch/tests/` stays green (the package is unchanged; only its launcher moved).

**Verification:** `orch hook stop` / `orch hook lane-stop` run through the new shim in all three interpreter-resolution paths; the diff-gate is a no-op on an unchanged tree.

---

### U4. Move SKILL.md to the plugin skill location

**Goal:** Relocate `SKILL.md` to `skills/cmux-orchestrate/SKILL.md` so it loads as the plugin skill, not a loose skill (R5).

**Requirements:** R5.

**Dependencies:** none.

**Files:** move `SKILL.md` -> `skills/cmux-orchestrate/SKILL.md` (content unchanged); update any in-repo references to its old path (grep first).

**Approach:** a straight `git mv` preserving content and history. Confirm no code or hook references the root `SKILL.md` path. Splitting the file is explicitly deferred (Scope Boundaries).

**Patterns to follow:** the compound-engineering plugin's `skills/<name>/SKILL.md` layout.

**Test scenarios:** `Test expectation: none -- pure file relocation.` Verified by the skill resolving as `/cmux-orchestrate:cmux-orchestrate` after install (Verification section) and by a grep showing no stale root-`SKILL.md` references.

---

### U5. Update plugin.json and add marketplace.json

**Goal:** Finalize the manifest and add the self-listing marketplace so the plugin installs from GitHub and ships disabled (R1, R6).

**Requirements:** R1, R6.

**Dependencies:** U2, U3, U4 (the manifest should describe the consolidated, self-contained plugin).

**Files:** `.claude-plugin/plugin.json` (bump `version`, keep `defaultEnabled: false`, add `author` / `repository` / `description`; confirm no explicit `hooks` field is needed since the single `hooks/hooks.json` is auto-discovered), `.claude-plugin/marketplace.json` (new: `name`, `owner{name}`, `plugins:[{name:"cmux-orchestrate", source:"."}]`).

**Approach:** mirror the compound-engineering `plugin.json` field set. The marketplace lists exactly one plugin at source `.`; because the user installs via the github source, the whole repo is fetched and the relative source resolves. Do not set `version` in both `plugin.json` and the marketplace entry (manifest wins).

**Test scenarios:** `Test expectation: manifest validation.` Verified by `claude plugin validate . --strict` passing (Verification section): valid JSON, kebab-case name, no unknown-field errors, `defaultEnabled:false` honored.

---

### U6. Relocate the repo and final cleanup

**Goal:** Move the working tree out of `~/.claude/skills/` (history and remote preserved) and remove the now-dead artifacts (R2, R7).

**Requirements:** R2, R7.

**Dependencies:** U2, U4 (lane-hooks removed, SKILL.md moved) so the move carries the final shape.

**Files:** the whole repo (filesystem move to `~/Projects/cmux-orchestrate`); confirm `lane-hooks/` and `orch-cli` are gone; the orphaned `enabledPlugins` entry `cmux-orchestrate@skills-dir` is a user-settings cleanup noted in Verification, not a repo change.

**Approach:** move the directory (git remote and history travel with it). After the move, re-run the suite from the new location to confirm the self-resolving shim and `.venv` still work. The user-facing settings.json steps (add marketplace, install, enable, remove the orphaned entry) are rollout steps, not code.

**Test scenarios:** `Test expectation: none -- relocation + cleanup.` Verified by the suite passing from the new path and a structure check (no `lane-hooks/`, no `orch-cli`, no `../` references).

---

## Scope Boundaries

**In scope:** hook consolidation, role gating, venv bootstrap + shim, SKILL.md relocation, manifest + marketplace, repo move, and dead-artifact cleanup.

### Deferred to Follow-Up Work

- Splitting the 1634-line `skills/cmux-orchestrate/SKILL.md` into a short entry plus progressive-disclosure reference files.
- Any packaging for non-Claude hosts (the repo already carries `.codex-plugin`-style siblings in the CE model; not addressed here).

**Not changing:** orch runtime behavior (dispatch capture, evidence gate, frontier, viewer, templates, routing) and the `orch/` package API.

---

## Risks & Mitigations

- **Risk: role gating changes which safety hook fires (RULE-1-adjacent).** Mitigation: U1 lands first with dedicated tests proving mutual exclusion through the real hook seam, verified green before consolidation (U2) and before any packaging.
- **Risk: the cached marketplace copy drops a `../` path and a hook silently no-ops.** Mitigation: R2 is enforced by a grep check for `../` in hooks and shim, plus `claude plugin validate . --strict`; the `lane-hooks/../orch-cli` hack is removed entirely.
- **Risk: the venv bootstrap fails on install and every session re-tries expensively or the CLI is dead.** Mitigation: the diff-gate makes success a one-time cost; a failed build removes the fingerprint (bounded retry); the shim's three-tier fallback keeps a repo `.venv` and `uv` as backstops.
- **Risk: `SKILL.md` double-loads (loose skill + plugin skill) until the repo leaves the skills dir.** Mitigation: U6 relocates the repo; until then, the plugin stays disabled so only one load path is active.

---

## Verification Strategy

Local, RULE-0-conformant. There is no Mac Mini gate for this repo.

**Automated (per unit and final):** `.venv/bin/python -m pytest orch/tests/` stays green throughout (498 passing today). U1 and U2 add hook-gating and consolidation-wiring tests. Run the full suite after Phase A (U1+U2) and again after the move (U6, from the new path).

**Manual shell checks (U3, U5):**
- `claude plugin validate . --strict` passes.
- `orch --help` / `orch hook stop` run through the shim with a fresh `${CLAUDE_PLUGIN_DATA}` (builds venv), an unchanged tree (no-op bootstrap), and no `${CLAUDE_PLUGIN_DATA}` set (repo `.venv` fallback).
- `grep -R "\.\./orch-cli\|lane-hooks" hooks/ bin/ scripts/` returns nothing.

**Rollout (user-driven, documented, not code):**
1. Move the repo to `~/Projects/cmux-orchestrate` and push.
2. `/plugin marketplace add vitalijhein/cmux-orchestrate`, then `/plugin install cmux-orchestrate@<marketplace>`.
3. Remove the orphaned `cmux-orchestrate@skills-dir: false` entry from `~/.claude/settings.json`.
4. Enable to turn orch mode on (`/plugin enable`); confirm a normal (non-lane) session gets the orchestrator brief and a lane session (`ORCH_LANE` set) gets only the lane-stop gate; disable to confirm all hooks go silent.
