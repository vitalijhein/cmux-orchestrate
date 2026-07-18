---
title: "Claude Plugin Release Readiness - Plan"
type: refactor
date: 2026-07-17
deepened: 2026-07-18
artifact_contract: ce-unified-plan/v1
artifact_readiness: implementation-ready
product_contract_source: ce-plan-bootstrap
execution: code
target_repo: cmux-orchestrate
depth: deep
---

# Claude Plugin Release Readiness - Plan

## Goal Capsule

- **Objective:** Make `refactor/orch-plugin-packaging` installable from a clean GitHub checkout as one opt-in Claude Code plugin plus its tracked launcher installer, with profile, hooks, skills, runtime dependencies, configuration contracts, lifecycle instructions, and release identity in agreement.
- **Authority hierarchy:** User-directed LFG shipping request; verified packaging review findings; this plan's product and planning contracts; existing repository behavior and tests; current official Claude Code plugin contracts.
- **Execution profile:** Harden the existing implementation in place, prove behavior at the hook CLI and clean-package seams, and preserve the event-store and scheduler semantics outside the named configuration validation changes.
- **Stop conditions:** Stop if host behavior contradicts an official contract, a required compatibility migration cannot be made fail-closed, or verification would require weakening an enforcement gate.
- **Tail ownership:** The LFG caller owns simplification, review follow-up, commits, push, PR creation, and CI after implementation returns.

---

## Product Contract

### Summary

The product will ship as a tracked-only, clean-installable Claude Code plugin plus its tracked external launcher installer, with one canonical plugin identity, serialized startup, valid progressively disclosed skills, strict configuration contracts, and automated release gates. Installed behavior must be equivalent whether the plugin source is a developer checkout, a GitHub archive, or Claude's plugin cache, and the launcher surface must have explicit install, update, disable, and removal instructions.

### Problem Frame

The packaging refactor consolidated two plugin surfaces, relocated the repository, and introduced per-project orchestration configuration, but the release seams remain inconsistent. The launcher enables the retired loose-skill identifier instead of the installed marketplace plugin, two matching SessionStart handlers race a partially built virtual environment, and the installed skill still teaches deleted paths. A local marketplace copy also contains ignored workstation state that a clean GitHub archive omits, so local smoke tests do not represent the artifact users install.

The runtime validation posture is similarly uneven. Hooks promise unbound sessions are inert but PreToolUse can still deny raw dispatch, present configuration silently accepts unknown keys, and routing accepts extra or incorrectly typed values. The Python suite is green because it exercises internal functions rather than the installed identity, clean tracked inventory, parallel hook lifecycle, or skill discovery contract.

### Requirements

#### Plugin identity and isolation

- R1. The repository exposes one canonical installed plugin identity, and generated orchestration profiles enable that identity plus the named Compound Engineering companion plugin while disabling every other installed plugin.
- R2. Enabling the plugin arms all packaged hooks; disabling it leaves no loose-skill or secondary-plugin enforcement behind.
- R3. A session with no orchestration binding is inert, while a malformed binding remains distinguishable and preserves the existing fail-closed dispatch and Stop behavior.
- R4. Orchestrator and lane roles remain mutually exclusive under the consolidated hook set.

#### Startup and tracked package

- R5. SessionStart serializes environment preparation before invoking the orch session-start handler; no correctness depends on matching hook declaration order.
- R6. First install, concurrent session starts, dependency changes, and failed rebuilds never expose a partially prepared interpreter.
- R7. Bootstrap works with a compatible system `python3` without requiring a preinstalled global `uv`; the preferred build remains reproducible from the committed dependency lock.
- R8. Every runtime default claimed by the plugin is tracked and present in a clean archive; private lane topology and developer caches are excluded.
- R9. Fleet discovery writes only to an explicit or project-owned mutable registry, never into the installed plugin cache.

#### Skills and contracts

- R10. Every shipped skill has valid frontmatter, a concise discovery description, existing references, and no instruction that names removed commands, plugin identifiers, or installation paths.
- R11. The main skill uses progressive disclosure and delegates DAG/CLI detail to the canonical `orch-master` skill instead of duplicating it.
- R12. Project/store configuration, routing profiles, and lane registries reject unknown keys, wrong scalar types, and malformed nested values with path-specific errors.
- R13. Machine-readable schemas describe the same bounded contracts enforced by runtime loaders, while cross-record and graph semantics remain Python responsibilities.
- R18. Every command taught to an agent is available through a documented installed surface: `orch` and `cmux-fleet` while the plugin is enabled, and a separately installed `corch` launcher that can activate the default-off plugin profile.
- R19. Explicit CLI store flags override one shared layered resolver; absent, parked, resolved, and malformed bindings have the same meaning for ordinary verbs and hooks.

#### Release confidence

- R14. One release version policy covers the plugin manifest, Python package, runtime version surface, lockfile, and installed cache expectations.
- R15. A clean-package validator checks tracked inventory, manifests, hooks, skills, schemas, forbidden legacy strings, startup smoke, and version parity.
- R16. CI runs deterministic tests and the clean-package gate from a clean checkout; local rollout additionally verifies Claude's manifest validator and installed cache parity.
- R17. Existing orch scheduler, lifecycle, evidence, solve, replay, snapshot, and viewer behavior remains unchanged.

### Acceptance Examples

- AE1. Given a registry containing `cmux-orchestrate@cmux-orchestrate` and other plugins, when the orchestration profile is generated, then the real cmux plugin and Compound Engineering are enabled, every unrelated plugin is disabled, and no `@skills-dir` entry is emitted.
- AE2. Given a plugin-enabled session with no project, environment, or machine store binding, when Claude proposes a raw `cmux send`, then the PreToolUse hook returns no decision; given a present malformed binding, the same dispatch remains denied with the existing diagnostic posture.
- AE3. Given an empty plugin-data directory and two concurrent SessionStart invocations, when bootstrap completes, then both invocations use one fully prepared environment and neither observes an interpreter before its readiness contract is satisfied.
- AE4. Given a clean archive of the branch, when package validation runs, then the sanitized lane default, skills, hooks, schemas, and runtime files exist while `.venv`, caches, and private `lanes.json` do not.
- AE5. Given a configuration or route profile with a typo, extra field, Boolean masquerading as an integer, or non-string launcher field, when its loader runs, then it fails closed and names the invalid artifact and field.
- AE6. Given the packaged skills, when skill and Claude plugin validation run, then all frontmatter parses, every package-local path exists in tracked content, and every taught command resolves through its documented packaged, host-provided, or separately installed surface.
- AE7. Given a clean machine with the marketplace added and the plugin installed default-off, when the tracked launcher installer and then `corch` run, then the launcher discovers the installed marketplace-qualified ID, writes an authoritative profile, and the first SessionStart prepares the plugin before emitting context.
- AE8. Given only `ORCH_STORE`, and separately only a project binding, when representative read and write commands copied from `orch-master` run, then they resolve the same store as SessionStart, Stop, dispatch capture, and lane-stop.
- AE9. Given an isolated clean-install harness, when a user installs and launches the plugin, creates or selects a minimal project-owned lane registry, binds a temporary store, dispatches one controlled unit through the fake-cmux boundary, records its outcome, and reads the next brief, then every step observes the same dispatch and updated state without touching real lane or Claude configuration.

### Scope Boundaries

#### In scope

- Harden the existing one-Claude-plugin architecture and its launcher/profile behavior.
- Repair hook isolation and SessionStart sequencing without weakening torn-binding or lane enforcement.
- Make dependency bootstrap serialized, atomic, reproducible, and usable without global `uv`.
- Establish a sanitized tracked lane default and an explicit writable discovery target.
- Split and repair active skill instructions.
- Add strict bounded schemas for user-edited configuration, routing, and lane artifacts.
- Add tracked-only validation, release version parity, contributor documentation, and CI.
- Add a tracked launcher installation path and canonical installed `orch`/`cmux-fleet` command surfaces.

#### Deferred to Follow-Up Work

- Replace the generic core `Event.type` and `Event.data` surface with a discriminated union and migrate existing event logs.
- Add a centralized historical store validator beyond the integrity and semantic checks already present in projection and lifecycle code.
- Add `.codex-plugin/plugin.json` or claim Codex hook-enforcement parity; Codex may receive skills/CLI packaging only in a separately reviewed capability-tier release.
- Automate live cmux lane dispatch in CI; the existing live harness remains an explicit operator-run test.

#### Outside this product's identity

- Bundle a Python interpreter or package manager inside the repository.
- Store private workspace, surface, lane, or target-person state in the plugin source.
- Make installed plugin-cache files the editable source of truth.

---

## Planning Contract

### Key Technical Decisions

- KTD1. **One discovered installed identity.** Manifests own the stable plugin and marketplace names. Profile and launcher code discover the fully qualified installed ID from Claude's registry/listing and verify those base names instead of duplicating `plugin@marketplace` as a runtime constant; the profile intentionally allowlists the named Compound Engineering companion plugin and disables all others. Legacy identifiers are forbidden in active package content.
- KTD2. **Four binding-resolution outcomes.** Hook dispatch and ordinary CLI commands distinguish absent, parked, resolved, and broken binding intent. Malformed bindings and bindings that name a missing store are broken cases. This preserves inert normal sessions without turning malformed orchestration configuration into a fail-open bypass.
- KTD3. **One SessionStart entrypoint.** `hooks/hooks.json` invokes a wrapper that prepares dependencies and only then executes `orch hook session-start`, because matching handlers run concurrently under Claude Code.
- KTD4. **Immutable prepared environments.** Bootstrap keys environments on the invoking plugin root's normalized production lock export, Python implementation and major/minor version, platform/ABI, and a bootstrap-format version. It builds under a bounded lock and verifies readiness in staging. `bin/orch` resolves the environment for its own plugin-root fingerprint directly rather than following a global latest pointer, so old and new cache roots cannot cross-select dependencies. This release never deletes promoted ready environments automatically; cleanup is an explicit maintenance operation performed only when no Claude sessions are running.
- KTD5. **Python-first fallback with lock verification.** The installed path can create a venv and install a committed pip-consumable lock export using `python3`; development and release tooling verify that export against `uv.lock`. Global `uv` remains an optimization and maintainer tool, not a runtime prerequisite.
- KTD6. **Private mutable topology, tracked immutable default.** The current ignored `lanes.json` remains private runtime state. A sanitized tracked default is read-only, while discovery requires an explicit/project-owned write destination.
- KTD7. **One owner per small closed contract.** A shared composite orchestration-config model covers binding, job, and store-tuning keys that may coexist in the same `.orchestration/config.json`; Pydantic models generate the config and routing schemas. A small stdlib declarative lane specification generates both fleet validation and its schema. Semantic precedence, target, and history checks remain Python responsibilities.
- KTD8. **Shared skills with progressive disclosure.** The main skill contains discovery, routing, and hard rules; fleet, handoff, review, and self-steering detail moves to referenced files. `orch-master` remains the single CLI/DAG operating reference.
- KTD9. **The clean archive is the release truth.** Validation runs against tracked content or an extracted archive and treats source/cache hash comparison as rollout evidence, not as proof from a developer directory that may contain ignored files.
- KTD10. **One canonical release version.** `orch/__about__.py` owns the version; Python package metadata derives from it, while the Claude manifest is a generated or mechanically verified mirror. A versioned plugin Git tag is the immutable released version-to-tree baseline: validation rejects a candidate whose version tag already exists with different packaged content. CI also compares an enumerated set of packaged runtime paths with the PR merge base and rejects unreleased changes to that set when the canonical version is unchanged; archive validation checks only current-artifact parity and inventory.
- KTD11. **One installed command surface per role.** Claude's documented `bin/` PATH supplies `orch` and a `cmux-fleet` wrapper. A small external `corch` shim installed by a tracked installer discovers the current cache path through `claude plugin list --json`, so default-off startup does not depend on already loaded plugin code.
- KTD12. **Writers never repair by erasure.** Configuration and lane writers validate the complete existing and candidate document before atomic replacement. Malformed or unknown state leaves the original bytes unchanged and returns an actionable path-specific error.

### Assumptions

- Existing external configuration may use the current unversioned object shapes; readers should interpret that shape as contract version 1 while all writers emit the version marker.
- A CPython interpreter satisfying the package's declared `>=3.12` requirement is available wherever this Python plugin is installed; absence or an older interpreter produces an actionable startup failure rather than silent fallback.
- Claude remains the enforcement host for this release. Shared skill portability does not imply automatic hook parity on another host.

### Sequencing

Execute U1 first, then U3 before U2 so readiness semantics exist before the hook wrapper depends on them. U5 and U6 establish the launcher and fleet command surfaces before U4 reconciles the final skill instructions; U7 follows U1 and U6. U8 is the final clean-artifact and release gate.

### High-Level Technical Design

#### Session startup and hook intent

```mermaid
sequenceDiagram
  participant C as Claude SessionStart
  participant W as Session wrapper
  participant B as Bootstrap lock
  participant V as Staged environment
  participant H as Orch session hook
  C->>W: hook payload on stdin
  W->>B: acquire bounded lock
  B->>V: build or reuse fingerprinted ready env
  V-->>B: readiness verified and pointer promoted
  B-->>W: release lock
  W->>H: exec with original payload
  H-->>C: context or inert result
```

#### Closed artifact contracts

```mermaid
flowchart TB
  J[User-edited JSON] --> S[Bounded JSON Schema]
  J --> L[Runtime loader]
  S --> P[Schema parity tests]
  L --> P
  L --> T{Artifact kind}
  T -->|project/store config| C[Typed Python model]
  T -->|routing| R[Typed route profiles plus target checks]
  T -->|lanes| F[Stdlib fleet validator plus writable-target rules]
  C --> O[Orch behavior]
  R --> O
  F --> O
```

#### Release evidence flow

```mermaid
flowchart TB
  S[Working source] --> U[Unit and integration tests]
  S --> A[Tracked archive]
  A --> V[Package validator]
  V --> M[Manifest and skill validation]
  V --> B[Fresh and concurrent bootstrap smoke]
  V --> I[Required inventory and forbidden-state scan]
  M --> G{All gates pass?}
  B --> G
  I --> G
  U --> G
  G -->|yes| C[Install or refresh cache]
  C --> P[Manifest, skill-set, version, and hash parity]
```

### System-Wide Impact

- **Agents and users:** Agent instructions, launcher profile, and hook enforcement converge on the same plugin identity and commands.
- **Shared workspace:** Orchestrator hooks, ordinary CLI verbs, fleet dispatch, Claude lane hooks, and advisory Codex lane prompts must resolve the same store, node, stage, attempt, and role context across different processes and working directories.
- **Persistent state:** Existing event stores are not migrated. Configuration writers may add schema-version metadata but must preserve current values and atomic-write behavior.
- **Concurrency:** Session startup adds a bounded cross-process lock and immutable environment promotion; failures must leave the previous ready environment untouched.
- **Operations:** Plugin updates become versioned release events requiring a clean archive and cache-parity check instead of copying a dirty local directory.
- **Host parity:** Claude retains enforcement. Other hosts remain explicitly advisory until they expose equivalent lifecycle hooks.

### Risks and Mitigations

- **Compatibility risk:** Strict loaders can reject previously tolerated typos or extra keys. Mitigate with path-specific diagnostics, tests for existing shipped/current shapes, and a narrow unversioned-v1 compatibility rule.
- **Bootstrap deadlock or stale lock:** A killed process can strand a lock. Use bounded acquisition, owner metadata or stale-lock recovery, and failure-path tests.
- **Atomic directory replacement differences:** Directory rename semantics can vary. Promote an immutable versioned directory through an atomic pointer rather than replacing a populated live directory.
- **Pip/uv lock drift:** A committed fallback export can diverge. Regenerate deterministically and make drift a release-gate failure.
- **Skill split drift:** Extracted references can disappear or duplicate commands. Validate reference existence, forbid retired terms, and keep one canonical CLI reference.
- **Cache false confidence:** A local marketplace may still copy ignored files. Keep clean-archive validation mandatory and perform cache parity only after installing that release revision.
- **Default-off bootstrap loop:** A plugin cannot generate its own activation profile before it is active. Ship and test a small external launcher shim that discovers the installed cache without importing plugin dependencies.
- **Shared-store split brain:** Different resolver paths can capture and reconcile in different stores. Route all ordinary verbs and hooks through the same layered resolution contract and exercise the full lifecycle across distinct working directories.
- **Destructive config repair:** Current writers can replace malformed JSON with an empty object. Require unchanged-byte failure before any migration or atomic replacement.

---

## Implementation Units

### U1. Correct plugin identity and hook isolation

- **Goal:** Make launcher output, ordinary CLI verbs, and hooks agree with the installed plugin and one shared absent/parked/resolved/broken binding contract.
- **Requirements:** R1-R4, R19; AE1-AE2, AE8; KTD1-KTD2.
- **Dependencies:** None.
- **Files:** `orch/profile.py`, `orch/cli.py`, `orch/hooks.py`, `orch/store_resolve.py`, `orch/tests/test_profile.py`, `orch/tests/test_cli.py`, `orch/tests/test_hooks.py`, `orch/tests/test_e2e_hooks.py`.
- **Approach:** Discover and verify the real installed identity against both manifests. Introduce one layered CLI resolution result that preserves explicit flag precedence and binding intent, then pass it to hooks and ordinary store-consuming verbs; do not infer absent and broken states from `Store | None`. Expose the same result through a read-only `orch resolve-store --json` command so stdlib-only fleet tooling can consume the authoritative resolution without importing plugin dependencies.
- **Execution note:** Start from failing CLI-seam tests for the real installed identifier and unbound raw dispatch; retain the existing torn-config dispatch test as the non-regression boundary.
- **Patterns to follow:** Typed domain errors in `orch/store_resolve.py`; role guards and pure hook functions in `orch/hooks.py`; authoritative profile enumeration in `orch/profile.py`.
- **Test scenarios:**
  - Covers AE1. A realistic registry containing the actual marketplace-qualified ID enables that ID and the named Compound Engineering companion plugin, disables every other plugin, and never emits `@skills-dir`.
  - Covers AE2. No binding plus a raw dispatch command is inert through the CLI hook seam.
  - Covers AE2. A malformed present binding plus raw dispatch remains denied, while benign Bash remains inert according to the existing contract.
  - Lane sessions remain inert for orchestrator hooks and active for lane-stop only.
  - Covers AE8. Representative read/write verbs resolve `ORCH_STORE` and project binding without an explicit store flag and reach the same store as hooks.
  - `orch resolve-store --json` reports absent, parked, resolved, and broken outcomes without mutating configuration and uses the same precedence as hooks and ordinary verbs.
  - The role-by-binding matrix covers orchestrator and lane sessions across absent, parked, resolved, malformed, and missing-store bindings for SessionStart, Stop, PreToolUse, and lane-stop.
- **Verification:** Profile tests prove manifest identity parity; hook unit and e2e tests prove all three resolution states without weakening role gates.

### U3. Make dependency bootstrap atomic and reproducible

- **Goal:** Produce a fully ready plugin-data environment under concurrency without a hidden global-`uv` prerequisite.
- **Requirements:** R6-R7, R14; AE3; KTD4-KTD5.
- **Dependencies:** U1.
- **Files:** `scripts/bootstrap-venv.sh`, `scripts/requirements.lock`, `bin/orch`, `pyproject.toml`, `uv.lock`, `orch/tests/test_plugin_bootstrap.py`.
- **Approach:** Build a plugin-root/Python/platform/bootstrap-format/fallback-lock fingerprint-addressed temporary environment under a bounded inter-process lock, install from a committed lock-faithful fallback export using `python3`, validate readiness, then atomically publish that immutable fingerprint directory. `bin/orch` computes the invoking root's fingerprint and selects that directory directly. Retain every published ready environment across updates in this release and make timeout, stale-lock, interpreter, export-drift, and explicit offline-cleanup diagnostics actionable.
- **Execution note:** Use fresh-data shell characterization before changing the script, then add deterministic subprocess tests for concurrency and promotion.
- **Patterns to follow:** Atomic write, lock, fsync, and fail-closed conventions in `orch/store.py`; self-resolving root logic in `bin/orch`.
- **Test scenarios:**
  - Fresh plugin data builds a usable environment and `orch --help` succeeds.
  - An unchanged fingerprint is a fast no-op.
  - Two concurrent starts converge on one ready environment without partial-import failures.
  - A failed install never promotes the staged directory and leaves the prior environment usable.
  - Bootstrap succeeds when `uv` is absent from `PATH` but compatible `python3` and the committed fallback lock are available.
  - A dependency change selects a new fingerprint and updates the promoted pointer only after readiness.
  - A Python implementation/version, platform, or bootstrap-format change selects a new environment.
  - An update during an active session leaves the old environment available while new sessions select the promoted environment.
  - Multiple sequential updates leave every previously selected environment usable until an operator performs documented cleanup while no Claude sessions are running.
  - Old and new plugin cache roots launched concurrently select their own dependency fingerprints even after the newer root finishes bootstrap.
- **Verification:** Bootstrap integration tests cover success, no-op, concurrency, failure, missing `uv`, and dependency-change behavior; the exported fallback is proven in sync with `uv.lock`.

### U2. Serialize the SessionStart hook lifecycle

- **Goal:** Ensure Claude invokes one startup command that completes preparation before the orch session-start handler reads the environment.
- **Requirements:** R2, R4-R6; AE3; KTD3.
- **Dependencies:** U1, U3.
- **Files:** `hooks/hooks.json`, `scripts/session-start.sh`, `orch/tests/test_hooks.py`, `orch/tests/test_e2e_hooks.py`.
- **Approach:** Replace the two matching SessionStart handlers with one tracked wrapper. Preserve stdin and relevant Claude plugin environment variables, run the U3 readiness contract synchronously, and exec the session hook only after bootstrap returns a ready result; otherwise report the recovery action without invoking an unready interpreter.
- **Execution note:** Treat this as host integration behavior: test the actual hook JSON and wrapper process rather than only inspecting command strings.
- **Patterns to follow:** Existing one-line hook adapters and JSON stdin/stdout behavior in `bin/orch` and `orch/cli.py`.
- **Test scenarios:**
  - Hook JSON contains exactly one SessionStart command.
  - The wrapper forwards the original payload unchanged to the session-start handler.
  - Bootstrap failure cannot cause the handler to execute through an unready plugin-data interpreter.
  - Stop and PreToolUse registrations remain unchanged and role-gated.
- **Verification:** A subprocess-level test demonstrates serial order and payload preservation from the packaged hook definition.

### U4. Repair and progressively disclose the skills

- **Goal:** Make both skills discoverable, valid, concise, and operationally accurate after the plugin move.
- **Requirements:** R10-R11, R18-R19; AE6, AE8; KTD8, KTD11.
- **Dependencies:** U1-U3, U5, and U6 so final identifiers and every documented command surface are known.
- **Files:** `skills/cmux-orchestrate/SKILL.md`, `skills/cmux-orchestrate/references/fleet-operations.md`, `skills/cmux-orchestrate/references/handoff-and-review.md`, `skills/cmux-orchestrate/references/self-steering.md`, `skills/orch-master/SKILL.md`, `orch/tests/test_plugin_package.py`.
- **Approach:** Keep discovery, routing, and hard rules in the entry skill; extract existing operational sections without duplicating the orch CLI guide. Quote or fold all frontmatter safely, shorten descriptions, replace retired paths and plugin IDs, and give each referenced topic an explicit load condition. Reconcile every documented command, outcome, option, snapshot meaning, and store-resolution promise against the real parser and installed command surfaces.
- **Execution note:** Preserve operational meaning while moving prose; use mechanical residual-string and reference-existence checks to prevent silent drift.
- **Patterns to follow:** `orch-master` as the canonical CLI/DAG reference; progressive-disclosure guidance in the current Claude Skills documentation.
- **Test scenarios:**
  - Both frontmatters parse and satisfy name/description constraints.
  - Every local reference named by an entry skill exists in the tracked package.
  - Active skills contain no `orch-cli`, `@skills-dir`, `lane-hooks`, or retired `~/.claude/skills/cmux-orchestrate` path.
  - The main entry skill remains below the chosen concise-entry threshold and routes detailed tasks to the correct reference.
  - The orch CLI operating loop exists in `orch-master` only.
  - Canonical skill command examples parse or execute against the real CLI; unsupported outcomes, options, or snapshot semantics fail the package test.
  - With only layered store context, copied read/write examples reach the same durable store used by hooks.
  - Codex lane instructions remain prompt-enforced and evidence-audited and never claim Claude-equivalent lifecycle hooks.
- **Verification:** Host validation and repository package tests discover both skills with non-empty metadata and no stale executable instruction.

### U5. Align release identity and manifests

- **Goal:** Establish one release train and a bootstrappable `corch` journey, then make source, profile, package metadata, and cache expectations auditable.
- **Requirements:** R1, R14, R18; AE1, AE7; KTD1, KTD9-KTD11.
- **Dependencies:** U1-U3.
- **Files:** `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `pyproject.toml`, `orch/__about__.py`, `orch/__init__.py`, `uv.lock`, `orch/profile.py`, `bin/corch-internal`, `scripts/install-corch-launcher.sh`, `README.md`, `orch/tests/test_profile.py`, `orch/tests/test_plugin_package.py`.
- **Approach:** Make `orch/__about__.py` the canonical release version and derive/verify every mirror. Keep installed-plugin discovery and profile generation in a stdlib-only module shared by `bin/corch-internal` and the normal orch command. Add a tracked launcher installer whose stable external shim preflights `claude plugin list --json`, requires exactly one matching record with valid `id`, `version`, and `installPath`, then invokes the versioned internal launcher, writes the authoritative profile, and starts Claude without globally enabling unrelated hooks. Failed capability or record validation writes neither launcher nor profile. Perform the release bump only after behavior and package content settles.
- **Patterns to follow:** Manifest/marketplace separation already present; Reach Engineering's source/archive/cache parity discipline without copying its Codex cachebuster into a Claude-only release.
- **Test scenarios:**
  - Manifest, Python package, and runtime version surfaces satisfy the documented parity policy.
  - Marketplace and plugin names derive the same identity used by profile generation and documentation.
  - Default enablement remains false.
  - Update documentation names the required refresh/reinstall/new-session and cache-parity steps.
  - Covers AE7. A clean default-off install can generate the profile and reach first SessionStart through the tracked launcher flow.
  - The installer and launcher run with no plugin-data venv, repository venv, or global `uv`.
  - Unsupported Claude clients, missing JSON fields, duplicate matching records, and invalid cache roots fail before the launcher or profile is written.
  - The CI version gate compares the canonical version and enumerated package paths against the PR merge base and rejects package-content changes without a version change; current-archive validation proves only mirror parity and inventory integrity.
  - A versioned update selects the new cache root while already-running sessions retain the old root until reload/restart.
- **Verification:** Package tests reject any future identity or release-version drift.

### U6. Define tracked and writable lane registries

- **Goal:** Make clean installs functional without packaging private topology or mutating the installed cache.
- **Requirements:** R8-R9, R12-R13, R18; AE4-AE5; KTD6-KTD7, KTD11-KTD12.
- **Dependencies:** U1.
- **Files:** `.gitignore`, `lanes.default.json`, `bin/cmux-fleet`, `cmux-fleet.py`, `orch/lanes_contract.py`, `orch/cli.py`, `schemas/lanes.schema.json`, `orch/tests/test_cmux_fleet_lanes.py`, `orch/tests/test_contract_schemas.py`.
- **Approach:** Keep private `lanes.json` ignored and ship a versioned empty default that can support inspection/help but can never authorize dispatch. Expose fleet operations through `bin/cmux-fleet`. When `--orch-store` is absent, the fleet wrapper calls `orch resolve-store --json` once and propagates a resolved path to capture and reconciliation; absent or parked results remain non-orchestrated fleet use, while broken intent fails closed. Discovery uses an explicit or project-owned writable registry, refuses resolved or symlinked plugin/cache destinations, validates the whole candidate, and promotes it atomically under a lock or explicit concurrent-write refusal.
- **Execution note:** Characterize current discover/read behavior before changing destinations; test from an extracted tracked-only package.
- **Patterns to follow:** Directory-scoped override lookup in `orch/store_resolve.py`; typed fail-closed errors in `cmux-fleet.py` while retaining its stdlib-only boundary.
- **Test scenarios:**
  - Covers AE4. The sanitized default is tracked, schema-valid, and present in an archive; private `lanes.json` is absent.
  - Missing project override reads the immutable default.
  - The immutable empty default cannot authorize dispatch or discovery mutation.
  - Malformed/extra lane or group fields fail closed with the artifact path.
  - Discovery without a writable target refuses action and never changes the plugin default.
  - Explicit and project-owned registries retain precedence and remain writable.
  - Interrupted or concurrent discovery leaves the prior registry and package default unchanged.
  - An extracted plugin exposes `cmux-fleet` through Claude's installed `bin/` PATH contract.
  - Project-bound fleet capture and reconciliation consume the same resolved store as hooks; absent and parked use remains non-orchestrated, and broken intent is rejected.
- **Verification:** Fleet tests and archive validation prove separate immutable-read and mutable-write contracts.

### U7. Add strict bounded configuration and routing contracts

- **Goal:** Make all user-edited orchestration JSON fail closed on structural drift while preserving intended precedence and current values, with a non-mutating upgrade preflight and recovery path.
- **Requirements:** R12-R13, R17, R19; AE5, AE8; KTD7, KTD12.
- **Dependencies:** U1, U6.
- **Files:** `orch/config_contract.py`, `orch/config.py`, `orch/store_resolve.py`, `orch/jobs.py`, `orch/routing.py`, `routing.json`, `schemas/orchestration-config.schema.json`, `schemas/routing.schema.json`, `pyproject.toml`, `uv.lock`, `orch/tests/test_config.py`, `orch/tests/test_store_resolve.py`, `orch/tests/test_jobs.py`, `orch/tests/test_routing.py`, `orch/tests/test_contract_schemas.py`.
- **Approach:** Centralize duplicate config parsing in one composite model because project binding, job settings, and store tuning can physically share `.orchestration/config.json`. Generate its schema and the routing schema from canonical typed models. Add a read-only `orch config check --json` preflight that inventories resolved machine, project, and store artifacts, reports every rejected field with a repair hint, and never writes. Validate existing and candidate documents before atomic writes, then perform semantic checks such as dispatch stage, target existence, precedence, and parked-project behavior in Python.
- **Execution note:** Add red tests for silent-acceptance cases before tightening readers; preserve current atomic writers and precedence tests.
- **Patterns to follow:** Frozen Pydantic envelope models in `orch/schema.py`; Reach Engineering's route schema plus semantic coverage validator; existing directory-scoped resolution semantics.
- **Test scenarios:**
  - Covers AE5. Unknown config keys, Boolean integer values, extra profile keys, and non-string route fields are rejected.
  - Shipped configuration examples satisfy their schemas and runtime loaders.
  - Legacy unversioned v1 input follows the explicit compatibility rule; writers emit the current version without dropping unrelated valid fields.
  - A project root that is also the store root accepts binding, job, and tuning fields in one document; updating one view preserves every other valid field.
  - Malformed, non-object, or unknown existing state causes `orch use`, config mutation, and schema migration to fail with byte-for-byte unchanged content.
  - Project override, plugin fallback, machine default, and parked-project precedence remain unchanged.
  - Schema files themselves pass Draft 2020-12 validation and representative invalid fixtures fail both schema and runtime validation.
  - `orch config check --json` reports every incompatible resolved config before strict readers are enabled and leaves all input bytes unchanged; README documents the guided repair journey.
- **Verification:** Focused config, jobs, store-resolution, routing, and schema-parity tests prove structural and semantic enforcement.

### U8. Automate clean-package and CI release gates

- **Goal:** Turn the review's previously manual checks into one repeatable tracked-only release gate and contributor workflow.
- **Requirements:** R14-R19; AE3-AE8; KTD9-KTD12.
- **Dependencies:** U1-U7.
- **Files:** `scripts/validate-plugin-package.py`, `.github/workflows/validate.yml`, `README.md`, `orch/tests/test_plugin_package.py`, `orch/tests/test_plugin_bootstrap.py`, `orch/tests/test_contract_schemas.py`, `orch/tests/test_installed_workflow.py`.
- **Approach:** Validate a clean checkout/archive inventory, executable modes, JSON/YAML/schema syntax, identity and version parity, reference existence, forbidden legacy strings in active manifests, hooks, executable instructions, skills, and runtime documentation, one serialized SessionStart command, canonical command examples, and fresh/concurrent bootstrap smoke. Dedicated negative-test fixtures and planning/history documents may quote legacy strings. CI runs deterministic gates without private cmux state; the installed-workflow harness performs marketplace installation, profile generation, `corch`, and a noninteractive first session under temporary `HOME` and `CLAUDE_CONFIG_DIR` roots. Real user state is limited to a separate read-only installed-cache parity check.
- **Execution note:** Prefer package/runtime smoke over more helper-only unit assertions; prove the artifact users install.
- **Patterns to follow:** Existing pytest suite and live-harness separation; official Claude manifest validation; tracked-source/cache parity operations proven in Reach Engineering.
- **Test scenarios:**
  - Covers AE4. A clean archive passes and a fixture missing any required runtime file fails with the missing path.
  - A package containing ignored developer state or retired identifiers fails.
  - Covers AE6. Invalid skill YAML or a missing reference fails even when marketplace JSON is valid.
  - Parallel SessionStart smoke cannot import from an unready environment.
  - From an extracted package with only its `bin/` directory added to PATH, agent-taught `orch` and `cmux-fleet` commands resolve and use the same store context as hooks.
  - Marketplace add, default-off install, launcher installation, profile generation, `corch`, and first SessionStart form one verified clean-machine flow.
  - Covers AE9. A deterministic fake-cmux first-value journey creates a temporary lane registry and store, dispatches one controlled unit, records its outcome, and observes the updated brief under isolated Claude state.
  - Version update, plugin reload/new session, cache-root transition, and environment-fingerprint transition preserve an existing session while selecting the new artifact for new sessions.
  - Across distinct orchestrator and lane working directories, SessionStart context, dispatch capture, lane next/result, lane-stop, and the next orchestrator brief observe one store and one dispatch identity.
  - CI exercises all deterministic gates without a live cmux lane or private store.
- **Verification:** The local full gate and GitHub workflow agree on package validity; Claude's explicit plugin-manifest validator passes during rollout.

---

## Verification Contract

| Gate | Applies to | Done signal |
|---|---|---|
| `.venv/bin/python -m pytest orch/tests/` | U1-U8 | Entire deterministic suite passes with no unexpected skips or xpasses. |
| `.venv/bin/python scripts/validate-plugin-package.py --source .` | U4-U8 during implementation | Working package inventory, skills, schemas, identity, and versions validate. |
| Clean `git archive` extraction plus package validation | U3-U8 after commit candidate exists | The tracked artifact passes without ignored workstation files. |
| `claude plugin validate .claude-plugin/plugin.json --strict` | U2, U4-U5, U8 local rollout | Manifest and discovered plugin components validate explicitly. |
| Fresh and concurrent bootstrap smoke | U2-U3, U8 | Help/session-start succeeds without partial imports, global `uv`, or cache mutation. |
| Installed command and shared-store workflow | U1, U4-U8 | Commands copied from skills resolve from the packaged PATH and observe one durable store across orchestrator/lane processes and working directories. |
| `git diff --check` | U1-U8 | No whitespace errors. |
| Installed cache parity check | U5, U8 rollout only | Installed manifest version, skill set, and tracked hashes match the release revision. |

The live cmux dispatch harness remains optional for this packaging release because it mutates real lane state. Any change that reaches live dispatch semantics rather than path/config validation must run it on an explicitly idle lane before ship.

---

## Definition of Done

- The real marketplace-qualified plugin identity is enabled by `corch`, and no active package content contains the retired identity or deleted surfaces.
- A default-off clean install can reach `corch` through the tracked launcher installer without requiring the plugin to have loaded first.
- Unbound, resolved, broken-binding, orchestrator, and lane hook states have explicit regression coverage.
- SessionStart is serialized; bootstrap is atomic under concurrency, leaves prior readiness intact on failure, and works without global `uv`.
- A clean tracked archive contains every claimed runtime default and none of the user's private lane topology or developer environment.
- Both skills validate, the main entry skill is progressively disclosed, and operational references name only existing packaged commands and paths.
- Config, routing, and lane loaders enforce closed bounded contracts with schema/runtime parity and preserved precedence.
- Agent-taught commands match the real parser and resolve one shared store/context contract; `orch` and `cmux-fleet` are available from the installed plugin PATH.
- Release identity/version policy is documented and mechanically enforced.
- The deterministic pytest, package, archive, explicit Claude manifest, bootstrap, and diff gates pass.
- CI runs the deterministic release gates from a clean checkout.
- README documents install, enable/disable, update, troubleshooting, clean validation, and cache verification.
- README documents launcher installation, update, disablement, removal, and strict-config preflight/recovery as separate lifecycle steps.
- Dead-end helpers, duplicated instructions, obsolete artifacts, and abandoned implementation attempts are absent from the final diff.

---

## Appendix

### Sources and Research

- Official Claude Code Hooks reference, verified 2026-07-18: matching handlers run concurrently; plugin hooks are active only while the plugin is enabled.
- Official Claude Code Plugin Marketplace and Plugins references, verified 2026-07-18: installed plugins are cached artifacts and plugin component paths must stay within the package root.
- Official Claude Code Skills reference, verified 2026-07-18: concise entry skills should load detailed references progressively.
- Reach Engineering local comparison at SHA `de8d285179c329e9deaba0d5920f43659b86aaef`: small closed schemas plus semantic validators, shared skill sources across host manifests, and source/archive/cache parity gates.
- No repository-local `docs/solutions/` corpus or `CONCEPTS.md` existed for this topic at planning time.
