---
title: "feat: Self-steering DAG execution layer (orch plugin, hooks, templates, routing)"
type: feat
date: 2026-07-16
origin: docs/brainstorms/2026-07-16-self-steering-dag-execution-requirements.md
---

# feat: Self-Steering DAG Execution Layer

**Target repo:** cmux-orchestrate skill repo (github.com/vitalijhein/cmux-orchestrate, checked out at the user-level skills directory). All paths below are relative to that repo root unless prefixed `tct:` (the tct project repo, where plan/brainstorm docs live) or `~` (user dotfiles the launcher touches).

## Summary

Turn the orch scheduler-oracle into a self-steering execution layer: package cmux-orchestrate as a default-off Claude Code plugin with blocking hooks (Stop liveness, PreToolUse dispatch gate, SessionStart brief), per-stage prompt templates with one dynamic slot, static task-class routing, slice dispatch with same-slice lane pull, and an auto-generated ledger. A `corch` launcher starts orchestrator sessions with exactly the orchestration and compound-engineering plugins enabled. Bookkeeping activates immediately; frontier decision authority stays behind the existing U10 proof and `orch authority bind`.

---

## Problem Frame

The orch store (predecessor plan, shipped 2026-07-16) holds the DAG, evidence-gated stages, and a ranked frontier, but every interaction is a manual CLI call: nothing triggers the orchestrator when a blocker falls, dispatch prompts are hand-composed, the ledger is hand-written, and nothing enforces the work -> review -> compound chain. The 250 MB session showed the cost: micro-dispatches, neglected `ce-work` chains, repeated reviews, idle parallel work (see origin doc, Problem Frame).

---

## Stage Vocabularies

Two stage vocabularies exist and must never be conflated (they collided in review; this section is the single mapping):

- **Evidence stages** — per class template in `orch/templates/*.json` (`tier2-impl`: impl/review/merge; `tier1-impl`: impl/review/gate/merge; `measurement`: measure; `docs`: docs; `gate-only`: gate). They are the store's progression vocabulary; `evaluate_stage` gates them on evidence. Unchanged by this plan.
- **Dispatch stages** — what a lane is sent to do: `plan`, `impl`, `review`, `compound`. Prompt template files and routing keys use exactly this vocabulary. `--stage` on any new verb or fleet flag always means a dispatch stage.

Mapping: an `impl` dispatch produces the claims that satisfy the class template's `impl`/`measure`/`docs` evidence stage; a `review` dispatch produces the verdict for `review`; `gate`/`merge` are orchestrator/Mini actions, never lane dispatches; `plan` precedes evidence; `compound` follows `merge` and produces knowledge, not evidence.

---

## Requirements

Carried from origin (R-IDs below are plan-local; origin trace in parentheses).

**Packaging and launch**

- R1. Skills-dir plugin: `.claude-plugin/plugin.json` with `"defaultEnabled": false` plus `hooks/hooks.json`, loading as `cmux-orchestrate@skills-dir`; ordinary sessions load none of it. (origin R1, R2)
- R2. `corch` launcher starts a session with exactly `cmux-orchestrate@skills-dir` and `compound-engineering@compound-engineering-plugin` enabled, every other installed plugin off. (origin R3)
- R3. Enforcement hooks stay user-overridable; `managed` scope is out of scope. (origin R4)
- R4. Hooks are thin adapters over `orch` subcommands so Codex/Pi adapters can come later. (origin R5)

**Enforcement**

- R5. Stop hook: while the frontier has startable nodes that are not already in flight and no pause is active, stopping is blocked and the top frontier action is injected; before bind it enforces liveness only (free node choice), after bind deviation requires the override verb. (origin R6, R22)
- R6. PreToolUse gate: raw `cmux send`/`send-key` dispatches to lanes are denied with a reason naming cmux-fleet; cmux-fleet, the bare `send-key ... enter` recovery nudge, and non-dispatch cmux verbs pass. The gate is cooperative drift-prevention backstopped by conformance reporting, not a sandbox. (origin R7)
- R7. Stage completion refuses without store evidence; this remains CLI-level (already shipped in `orch/stages.py`, which also satisfies origin AE4 — no new test needed) and hooks do not duplicate it. (origin R8)
- R8. Enforcement is suspended only by a logged pause verb (with reason, epochal resume); hook scripts fail closed, blocking with a diagnostic reason when the store is unreadable. (origin R9)
- R9. Codex lanes: dispatch templates contractually require `orch claim` milestones; the orchestrator verifies claims against primaries before stage transitions. (origin R10)

**Templates and routing**

- R10. Each dispatch stage (`plan`, `impl`, `review`, `compound`) has a versioned prompt template file: hardcoded invocation plus standing instructions, exactly one dynamic context slot. (origin R11)
- R11. Routing is a static config lookup keyed by (class template, dispatch stage) resolving to a launcher profile (lane group, model, effort); unknown keys refuse (no default model). (origin R12)
- R12. Dispatch records the rendered prompt template's version (content hash) so outcome quality per template version is measurable. (origin R13)

**Dispatch, parallelism, anti-drift**

- R13. Dispatch grain is a slice (parallel-safe node bundle); the dispatch capture records slice membership; lanes claim per node. (origin R14)
- R14. `orch next` returns the next startable, not-in-flight node within the calling lane's dispatched slice and refuses cross-plan pulls. (origin R15)
- R15. The frontier computes a justified lane count (cap 5; critical-path bottleneck yields 1). (origin R16)
- R16. Review policy stays class-template data: tier2 one impl round plus wave review, tier1 full ceremony; compound once per plan/wave. (origin R17)
- R17. Discovered problems spawn as backlog nodes with `spawned-from` edges; the frontier serves only in-scope nodes. Already shipped in `orch/graph.py`/`orch/frontier.py`; this plan only documents it in templates. (origin R18)

**Auto-ledger**

- R18. Store-changing verbs regenerate a store-side ledger export automatically (high-frequency capture verbs excluded); committed doc exports remain an explicit command. (origin R19, R20)

**Authority**

- R19. All of the above activates immediately as bookkeeping; frontier authority flips only via the existing `orch authority bind` after the U10 proof. Hook behavior branches on the bind state recorded in the store. (origin R21, R22)

---

## Key Technical Decisions

- **Two stage vocabularies, one explicit mapping.** Evidence stages (class templates, store progression) and dispatch stages (`plan`/`impl`/`review`/`compound`; prompt files, routing keys, `--stage` flags) are distinct domains; the Stage Vocabularies section is the authoritative mapping. Routing validates against the dispatch-stage enum plus `routing.json` keys, never against a class template's evidence stages — this is what makes `docs.impl` a valid routing key even though the docs class template's only evidence stage is `docs`.
- **Stop hook is the liveness primitive; stage-gating stays in the CLI.** `Stop` returning `{"decision":"block","reason":...}` is the only contract that forces continuation with an injected instruction. `TaskCreated`/`TaskCompleted` exist but have no documented block contract, so no enforcement depends on them; stage-skip prevention lives where it already is, in `evaluate_stage` refusing transitions without evidence (fail-closed, RULE-1 style).
- **Liveness counts only nodes that are startable AND not in flight.** A node with an open `dispatch_attempted` (no terminal dispatch result, no claim yet) is in flight: the Stop hook and `orch next` subtract it, so dispatching work genuinely quiets the hook. Without this subtraction the hook would re-inject just-dispatched nodes and recreate the micro-dispatch loop this plan exists to kill. A dispatched-but-never-claimed node is surfaced by conformance reporting, not by re-blocking the orchestrator; reconciling the dispatch as NOT-WORKING reopens it.
- **Hooks call `orch hook <event>` subcommands.** All hook logic lives in the Python package (readable stdin JSON in, decision JSON out), so it is unit-testable with fixtures and portable to other harnesses; `hooks/hooks.json` entries are one-liners invoking the package via `${CLAUDE_PLUGIN_ROOT}`.
- **corch = `--settings` profile with a complete authoritative `enabledPlugins` map, generated not hand-written.** `enabledPlugins` overrides wholesale across scopes, and any installed plugin missing from the map falls back to its own `defaultEnabled: true` — so enumeration completeness is a fail-closed contract: the generator refuses when the registry read yields an empty or shrunken plugin set rather than emitting a valid-looking partial profile. Pattern proven by the existing `claudepk` launcher.
- **Lane identity is one vocabulary, cross-checked against the store.** `ORCH_LANE`, the fleet's `--node <lane>=...` token, and the lane key in `dispatch_attempted` captures are byte-equal by contract (the cmux-fleet lane token). The lane-stop hook trusts the env var only after finding a matching dispatch capture; no match means loud-inert (stderr diagnostic, stop allowed), never acting on someone else's slice.
- **PreToolUse gate is cooperative drift-prevention, not a sandbox.** Matching tokenizes the command (first token resolves to `cmux`, subcommand `send`/`send-key` with prompt payload) instead of substring-matching; `cmux-fleet.py` and the bare `send-key ... enter` recovery nudge pass. Bypass shapes exist for a determined agent; the backstop is `conformance_report`'s unattributed-activity detection, and the gate's job is making the sanctioned path the path of least resistance.
- **Routing key is (class template, dispatch stage), not per-node model fields.** The class template already encodes tier; routing config maps `template.dispatch_stage` to a launcher profile. Missing mapping refuses the dispatch (fail-closed) rather than defaulting to any model.
- **Prompt template version = content hash recorded at capture time.** No registry service; the prompt file's hash lands in the dispatch event, making template-vs-outcome measurable from the store alone.
- **Auto-export writes store-side, excluding the per-lane capture path.** Mutating verbs regenerate `ledger.md` next to the store, except `capture dispatch`/`capture result`, which fire in per-lane bursts (a 5-lane batch would trigger ~10 full-store scans); those carry little standalone documentation value and the next non-capture verb picks them up. Committing an export into a repo stays a deliberate `orch export --out` call, never a hook side effect.
- **Hook failure blocks loudly with a diagnostic reason.** An unreadable store blocks the stop with "store unreadable: fix or orch pause" rather than silently allowing idle; the user interrupt remains the ultimate escape. Fail-closed over fail-open, matching the store's design language.

---

## High-Level Technical Design

Component wiring (plugin boundary and enforcement points):

```mermaid
flowchart TB
  subgraph plugin [cmux-orchestrate@skills-dir, defaultEnabled false]
    HJ[hooks/hooks.json] --> HK[orch hook subcommands]
    PR[prompts/ dispatch-stage templates]
    RT[routing.json]
    BIN[bin/orch on PATH]
  end
  CORCH[corch: claude --settings profiles/orchestration.json] -->|enables plugin| plugin
  HK -->|SessionStart: brief| ORC[orchestrator session]
  HK -->|Stop: block while frontier has non-in-flight work| ORC
  HK -->|PreToolUse: deny raw cmux dispatch| ORC
  ORC -->|prompt render + routing| FLEET[cmux-fleet send, auto-captured, slice + template hash]
  FLEET --> CL[Claude lane --plugin-dir lane-hooks, ORCH_LANE set]
  FLEET --> CX[Codex lane, template contract only]
  CL -->|orch claim / orch next same-slice| S[(orch store)]
  CX -->|orch claim| S
  S --> FRO[frontier + WIP count + in-flight subtraction] --> HK
  S -->|stage gates: no evidence, no done| S
  S -->|auto ledger.md, capture verbs excluded| LED[store-side ledger]
```

Stop-hook decision logic (branching gate, directional guidance):

```mermaid
flowchart TB
  A[Stop event, stdin JSON] --> B{store readable?}
  B -->|no| X[block: store unreadable, fix or orch pause]
  B -->|yes| C{pause active?}
  C -->|yes| OK[allow stop]
  C -->|no| D{startable nodes minus in-flight?}
  D -->|none| OK
  D -->|some| E{authority bound?}
  E -->|no| F[block: liveness - inject top frontier actions, free choice]
  E -->|yes| G[block: conformance - inject top pick, deviation needs override]
```

---

## Implementation Units

### Phase A — substrate verbs (CLI only, no behavior change for existing sessions)

### U1. Plugin scaffold and corch launcher profile

- **Goal:** cmux-orchestrate loads as a default-off skills-dir plugin; `corch` starts a session with exactly the two wanted plugins.
- **Requirements:** R1, R2, R3
- **Dependencies:** none
- **Files:** `.claude-plugin/plugin.json` (create), `bin/orch` (create; thin exec of the repo venv's `python -m orch.cli`), `orch/profile.py` (create; profile generator), `orch/cli.py` (modify; `orch profile write` verb), `orch/tests/test_profile.py` (create), `~/.zshrc` (append `corch()` function; user dotfile, done once at the end of the unit), `~/.claude/settings.json` (add explicit `"cmux-orchestrate@skills-dir": false`; belt-and-suspenders for pre-2.1.154 clients)
- **Approach:** `plugin.json` carries `"defaultEnabled": false`. The profile generator reads the user settings' `enabledPlugins` plus the plugin registry, emits `~/.claude/profiles/orchestration.json` with the two wanted plugins true and every other installed plugin explicitly false (wholesale-override semantics); it refuses to write when the enumerated plugin set is empty or smaller than the previously generated map (fail-closed against partial enumeration silently enabling extras). The one-key edit to `~/.claude/settings.json` is a read-modify-write that changes only `enabledPlugins["cmux-orchestrate@skills-dir"]`, preserves every other key verbatim, and lands via the tmp-fsync-replace pattern of `_atomic_write_text` — this file is global state for every Claude session on the machine, so a torn or lossy write is the worst failure mode in this unit. `corch()` mirrors `claudepk()`: `claude --dangerously-skip-permissions --settings ~/.claude/profiles/orchestration.json`, regenerating the profile before launch so it never goes stale. `hooks/hooks.json` is created empty-valid here; U7 fills it.
- **Patterns to follow:** `claudepk()` in `~/.zshrc` (settings-overlay launcher); `_atomic_write_text` in `orch/store.py`; `orch/cli.py` subparser conventions.
- **Test scenarios:**
  - Happy path: generator output enables exactly the two wanted plugins, disables every other plugin found in a fixture settings/registry, and is stable JSON.
  - Edge: a plugin installed after the last generation appears as false on regeneration (fixture with an extra plugin); a plugin present in the registry but absent from the settings map still lands as explicit false.
  - Error: unreadable settings file refuses generation with a typed error (no partial profile written); an enumeration smaller than the previous map refuses with a diagnostic.
  - Error: the settings.json one-key edit preserves unrelated keys byte-for-byte in a fixture carrying `env`, `hooks`, and `permissions` blocks.
  - Covers AE1 (config half): a fixture "ordinary" settings map leaves the orchestration plugin disabled.
- **Verification:** `orch profile write` produces the profile; `claude --settings` smoke launch shows the plugin enabled only under corch (manual, documented in SKILL.md).

### U2. Store additions: pause/resume, slice identity, task-class surface

- **Goal:** the store can express enforcement suspension and slice membership so hooks and pull have facts to read.
- **Requirements:** R8 (pause), R13 (slice)
- **Dependencies:** none
- **Files:** `orch/lifecycle.py` (modify; pause projection), `orch/cli.py` (modify; `orch pause` / `orch resume` verbs), `orch/capture.py` (modify; slice membership on dispatch capture), `cmux-fleet.py` (modify; multi-node slice grammar), `orch/tests/test_lifecycle.py`, `orch/tests/test_capture.py` (modify)
- **Approach:** `pause` appends a store-scoped event with mandatory reason; `resume` closes it; a projection answers `is_paused()`. Slice dispatch needs new fleet grammar: today `--node <lane>=<node>` builds `node_map[lane] = node_id` single-node last-wins, so a >1-node slice is currently inexpressible. Extend to `--node <lane>=<nodeA>,<nodeB>` (and accumulate repeated flags) with `node_map: {lane: [nodes]}`; `capture_dispatch_attempted` accepts the node list and persists it as `slice` on the `dispatch_attempted` event, latest-dispatch-wins per lane. The lane key recorded here is the canonical lane token (see KTD on lane identity). Task class needs no new field: the assigned class-template name (existing `template_assigned` events) is the class surface routing keys on.
- **Execution note:** test-first; these are enforcement facts (RULE-1 class).
- **Patterns to follow:** existing event emission in `orch/capture.py`; projection style in `orch/lifecycle.py`.
- **Test scenarios:**
  - Happy: pause with reason projects `is_paused() == True`; resume flips it; both events carry emitter verbs.
  - Error: pause without reason refuses (typed error).
  - Happy: `--node cm=u13,u14` captures a two-node slice on lane cm; latest-dispatch-wins for a lane's active slice.
  - Edge: re-dispatch to the same lane replaces the active slice (older slice not merged); single-node grammar `--node cm=u13` still works unchanged.
- **Verification:** new tests green in the existing suite (`orch/tests/`, local, seconds).

### U3. Frontier: WIP count, in-flight subtraction, and `orch next`

- **Goal:** the frontier reports how many lanes are justified, liveness excludes in-flight nodes, and a lane can pull its next in-slice node.
- **Requirements:** R5 (in-flight subtraction), R14, R15
- **Dependencies:** U2 (slice identity)
- **Files:** `orch/frontier.py` (modify), `orch/cli.py` (modify; `orch next --lane <lane>` verb, `frontier` gains `wip` and in-flight marking in output), `orch/tests/test_frontier.py` (modify)
- **Approach:** in-flight = nodes whose latest `dispatch_attempted` has no terminal dispatch result and no claim yet; the liveness view (consumed by the Stop hook) and `orch next` subtract them from the startable set, while the full frontier output still lists them marked in-flight (visibility without re-injection). WIP = min(5, count of startable non-in-flight candidates), degraded to 1 when a single critical-path head dominates (reuse existing `_critical_path`/fan-out data; exact heuristic is implementation-time). `orch next` resolves the lane's active slice from its latest dispatch capture (U2), intersects with startable non-in-flight frontier nodes, returns the top-ranked match or an explicit empty result; nodes outside the dispatched slice are never returned (cross-plan refusal falls out of slice membership).
- **Patterns to follow:** `compute_frontier` ranking and snapshot persistence in `orch/frontier.py`; `logical_dispatches` reconciliation in `orch/capture.py` for the open-dispatch predicate.
- **Test scenarios:**
  - Covers AE5 (origin AE5): lane with slice {u13, u14} finishing u13 gets u14; exhausted slice returns empty; a startable node from another plan is never returned.
  - Happy: a node with a fresh `dispatch_attempted` and no claim disappears from the liveness set and from `orch next` results; after its dispatch is reconciled NOT-WORKING it reappears.
  - Happy: wide frontier reports wip 5-cap; single-chain graph reports 1.
  - Edge: lane with no dispatch history gets a typed refusal (not an empty success).
  - Error: paused store still answers `next` (pull is bookkeeping, pause gates enforcement, not reads) — assert explicitly.
- **Verification:** frontier tests green; `orch next` output shape documented in SKILL.md (U9).

### U4. Routing config and `orch route`

- **Goal:** (class template, dispatch stage) resolves to a launcher profile deterministically, refusing unknowns.
- **Requirements:** R11
- **Dependencies:** none
- **Files:** `routing.json` (create, repo root; versioned), `orch/routing.py` (create), `orch/cli.py` (modify; `orch route <node> --stage <dispatch-stage>` verb), `orch/tests/test_routing.py` (create)
- **Approach:** config maps `<class-template>.<dispatch-stage>` keys to `{lane_group, model, effort}` (e.g. `tier2-impl.impl` -> cm/cy group; `tier2-impl.review` -> review profile with a different model than impl; `docs.impl` -> cheap profile — valid because routing keys use the dispatch-stage vocabulary, never a class template's evidence stages; see Stage Vocabularies). Resolution reads the node's assigned class template from the store and the requested dispatch stage; the stage must be in the dispatch-stage enum and the key present in config, else a typed refusal — no fabricated default profile (RULE 1). Concrete model strings live only in `routing.json` so model churn never touches code or DAG.
- **Execution note:** test-first on the refusal path.
- **Patterns to follow:** `load_template` fail-closed loading in `orch/stages.py`.
- **Test scenarios:**
  - Covers AE6 (origin AE6): docs template resolves to the cheap profile; review stage resolves to a model different from impl in the shipped config (assert inequality from the real `routing.json`).
  - Error: unknown class template, unknown dispatch stage, or a stage outside the enum refuses with the known-keys list.
  - Edge: config file missing or invalid JSON refuses loudly (no empty-map fallback).
- **Verification:** routing tests green against the shipped `routing.json`.

### U5. Dispatch-stage prompt templates and `orch template render`

- **Goal:** pre-formulated prompts per dispatch stage with exactly one dynamic slot; rendered output carries a version hash.
- **Requirements:** R10, R12, R9 (claim contract text), R16 (tier policy text)
- **Dependencies:** U2 (capture carries the hash), U4 (render output names the routed profile)
- **Files:** `prompts/plan.md`, `prompts/impl.md`, `prompts/review.md`, `prompts/compound.md` (create), `orch/render.py` (create), `orch/cli.py` (modify; `orch template render <node> --stage <dispatch-stage>` verb), `orch/capture.py` (modify; `template_version` on dispatch capture), `orch/tests/test_render.py` (create)
- **Approach:** each prompt file is the hardcoded stage part (skill invocation, standing instructions: continuous unit-to-unit ce-work, no inline code review during work, Serena usage, `orch claim` milestone contract, tier review caps) plus one `{{context}}` slot. Render = file content + context assembled from the store (node id, goal from ledger events, slice, branch, gate expectations) with the orchestrator free to append task-specific prose before sending. Version = sha256 of the prompt file content, recorded by capture. Content of the prompts starts as a distillation of the existing SKILL.md dispatch contract; tuning is explicitly deferred (origin scope boundary). Naming discipline: these are *prompt templates* (dispatch-stage vocabulary); the JSON files in `orch/templates/` are *class templates* — code and docs use the two names consistently.
- **Patterns to follow:** dispatch message contract section in `SKILL.md` (lines ~308ff) as the source text; `orch brief` assembly in `orch/brief.py` for context building.
- **Test scenarios:**
  - Happy: render for a fixture node produces the hardcoded part verbatim plus the context block; hash matches the file's sha256.
  - Error: unknown dispatch stage refuses with known stages; prompt file with zero or two `{{context}}` slots refuses at load.
  - Happy: capture after render records `template_version`; two dispatches after a template edit record different hashes.
- **Verification:** render tests green; a rendered impl-prompt visually spot-checked against the SKILL.md contract once (manual).

### U6. Auto-export of the ledger view

- **Goal:** documentation exists without agent action: mutating verbs regenerate the store-side ledger.
- **Requirements:** R18
- **Dependencies:** none
- **Files:** `orch/export.py` (modify; write-target helper), `orch/cli.py` (modify; post-verb regeneration on mutating verbs), `orch/tests/test_export.py` (modify)
- **Approach:** after a store-mutating CLI verb completes, regenerate `ledger.md` inside the store directory (atomic write, same `_atomic_write_text` pattern). The trigger set is an explicit allowlist of mutating verbs that excludes the high-frequency capture pair (`capture dispatch`, `capture result`): the export renders via `project_all()` (full event scan), and a 5-lane dispatch batch fires ~10 capture verbs as separate CLI processes, so including them would put an O(events) scan on the dispatch hot path per lane; the next non-capture mutating verb folds their events in. `orch export --out <path>` remains the explicit path for committed artifacts.
- **Patterns to follow:** `_atomic_write_text` in `orch/store.py`; existing `orch export` renderer.
- **Test scenarios:**
  - Covers AE7 (origin AE7): after a merge-record verb, `ledger.md` in the store dir contains the transition without any explicit export call.
  - Happy: read-only verbs (brief, frontier) do not rewrite `ledger.md` (mtime unchanged); a multi-lane capture batch does not regenerate it either.
  - Edge: export failure surfaces a warning but does not fail the verb that triggered it (the mutation itself is already durable; assert the event landed).
- **Verification:** export tests green; `ledger.md` present in the live store after the first non-capture mutating verb.

### Phase B — enforcement and integration

### U7. Orchestrator hooks: SessionStart, Stop, PreToolUse

- **Goal:** the orchestrator session boots briefed, cannot idle-drift while non-in-flight work exists, and is steered away from dispatching around the sanctioned CLI.
- **Requirements:** R4, R5, R6, R8, R19
- **Dependencies:** U2 (pause), U3 (frontier/wip/in-flight), U1 (plugin shell)
- **Files:** `hooks/hooks.json` (fill), `orch/hooks.py` (create), `orch/cli.py` (modify; `orch hook session-start|stop|pretool` verbs reading stdin JSON), `orch/tests/test_hooks.py` (create)
- **Approach:** hooks.json wires three events to `bin/orch hook ...` via `${CLAUDE_PLUGIN_ROOT}`. `session-start` emits `additionalContext` from `orch brief` plus the wip count. `stop` implements the decision tree in the HTD: store unreadable -> block with diagnostic; paused -> allow; no startable non-in-flight nodes -> allow; else block, with the reason listing top frontier actions — pre-bind phrased as liveness (choose freely, dispatch via cmux-fleet), post-bind phrased as conformance (top pick or override verb). `pretool` tokenizes the Bash command rather than substring-matching: deny when the first token resolves to `cmux` (bare, absolute path, or env-prefixed) with subcommand `send`/`send-key` carrying prompt payload; allow `cmux-fleet.py`, the bare `send-key <target> enter` recovery nudge, and non-dispatch cmux verbs (`read-screen`, `list`, ...); the deny reason names the sanctioned path. The hooks.json `if` filter narrows Bash matching cheaply before Python runs. The gate is cooperative drift-prevention (see KTD) — precision matters more than airtightness.
- **Execution note:** test-first with stdin JSON fixtures per event (the contracts are pure functions from stdin+store to decision JSON).
- **Patterns to follow:** stdin-fixture style used in `orch/tests/test_jobs.py` (FakeHttp injection); hook JSON contracts from the official hooks reference (documented in the guide research: Stop `decision:block`, PreToolUse `permissionDecision`).
- **Test scenarios:**
  - Covers AE2 (origin AE2): open frontier + stop -> block with top action in reason; pause event active -> allow, pause visible in store.
  - Happy: a node with a fresh `dispatch_attempted` and no claim is NOT re-injected as a liveness action (stop allowed when all startable nodes are in flight).
  - Covers AE3 (origin AE3): tool_input `cmux send --workspace ... "text"` -> deny naming cmux-fleet; `/opt/homebrew/bin/cmux  send ...` (path + whitespace) -> deny; `cmux-fleet.py send --lanes cm` -> allow; `cmux read-screen` -> allow; `cmux send-key surface:314 enter` -> allow (recovery nudge).
  - Covers AE8 (origin AE8): same open-frontier stop with authority bound -> reason demands conformance/override; unbound -> reason offers free choice.
  - Error: corrupt store (torn line fixture) -> stop blocks with the diagnostic reason, never allows silently.
  - Edge: SubagentStop events are not wired (only the orchestrator's own Stop), asserted by hooks.json content test.
- **Verification:** hook tests green; one manual corch session smoke: idle attempt with a startable fixture node gets blocked and the injected reason names it; AE1's SessionStart-brief half is observed in the same smoke.

### U8. Lane-side: lane-hooks plugin and claim/pull contract

- **Goal:** Claude lanes drain their slice without orchestrator pings; every lane documents per-node progress.
- **Requirements:** R9, R13, R14
- **Dependencies:** U3 (`orch next`), U5 (templates carry the contract)
- **Files:** `lane-hooks/.claude-plugin/plugin.json` (create), `lane-hooks/hooks/hooks.json` (create; Stop -> `orch hook lane-stop`), `orch/hooks.py` (modify; lane-stop logic), `orch/tests/test_hooks.py` (modify), `SKILL.md` (modify; lane launch line gains `--plugin-dir <skill-repo>/lane-hooks` and `ORCH_LANE=<lane-token>`)
- **Approach:** lane-stop reads the lane token from `ORCH_LANE` and calls the same code path as `orch next`. Identity contract (see KTD): `ORCH_LANE` must byte-equal the lane key under which cmux-fleet recorded the dispatch capture — one vocabulary, the fleet lane token, threaded from dispatch through env to hook. The hook cross-checks: a lane token with no dispatch capture in the store is loud-inert (stderr diagnostic, stop allowed) — trust the store fact, not the hand-set env var. A startable in-slice node blocks the stop and injects "continue with node X, render via orch template render"; an exhausted slice allows the stop (the lane's final claim signals done). Missing `ORCH_LANE` entirely -> silently inert (fail-safe for accidental plugin loads). Codex lanes (cm/cy) get nothing here; their contract lives in the U5 prompt template text and orchestrator-side verification (existing conformance/claim verbs).
- **Patterns to follow:** the additive `--plugin-dir` session-plugin pattern from the guide research; `claim` verb registration checks in `orch/capture.py`.
- **Test scenarios:**
  - Covers AE5 (hook half): lane-stop with an in-slice startable node blocks with the node named; exhausted slice allows.
  - Happy: end-to-end token identity — a dispatch captured under lane token `cm` is pulled by a hook whose `ORCH_LANE=cm`; a hook with `ORCH_LANE=241` (surface number instead of token) finds no capture and goes loud-inert.
  - Edge: missing `ORCH_LANE` env -> allow silently (inert), asserted.
  - Error: lane with no dispatch capture -> allow with a stderr warning (a lane cannot be trapped by someone else's store state).
- **Verification:** hook tests green; documented lane launch line in SKILL.md.

### U9. Fleet dispatch integration and docs closeout

- **Goal:** one dispatch path renders, routes, captures, and the SKILL.md describes the new operating mode end to end.
- **Requirements:** R12, R13, R15, R16, R17 — plus doc closure for all units
- **Dependencies:** U1-U8
- **Files:** `cmux-fleet.py` (modify; `send`/`send-each` gain `--stage <dispatch-stage>`, auto-render via `orch template render`, routing check via `orch route`, slice + `template_version` into capture, `ORCH_LANE` threading guidance), `SKILL.md` (modify; corch operating mode, verbs, hook behavior, lane contract, routing table pointer, stage-vocabulary section), `orch/tests/test_capture.py` (modify)
- **Approach:** when `--node` and `--stage` are present, the fleet renders the dispatch-stage prompt template (orchestrator appends its dynamic prose via `--prompt` as today, injected into the `{{context}}` slot), resolves routing, and warns (pre-bind) or refuses (post-bind) when the target lane's group mismatches the routed profile. Capture events gain `template_version` and routed profile facts. SKILL.md gets a new "self-steering mode (corch)" section replacing the manual dispatch prose where superseded, with the two-stage authority posture and the stage-vocabulary mapping stated plainly.
- **Test scenarios:**
  - Happy: send with `--node cm=u13 --stage impl` produces a prompt beginning with the impl prompt template's hardcoded part and a capture event carrying slice, template_version, and routed profile.
  - Edge: send without `--stage` behaves exactly as today (no rendering, no routing) — regression guard.
  - Error: routed-profile/lane-group mismatch refuses post-bind (fixture with bound authority), warns pre-bind.
- **Verification:** full `orch/tests/` suite green locally (seconds, RULE-0 compliant — this repo has no Mini gate); SKILL.md sections read coherently against the shipped verbs (manual pass).

---

## Scope Boundaries

Carried from origin: **Deferred for later** — external daemon/headless operation, cross-plan worker-pull, `managed`-scope lockdown, concrete Codex/Pi hook adapters, template content tuning. **Outside identity** — auto-dispatch engine without LLM judgment, swarm/consensus machinery, LLM-classifier routing.

**Deferred to Follow-Up Work**

- `TaskCreated`/`TaskCompleted` hook experiments (block contract undocumented; revisit when documented).
- Monitors (`monitors/monitors.json`) for out-of-band store watching — the wake loop plus Stop hook covers v1; a store-watcher monitor is a natural follow-up.
- Profile hardening for Codex lanes (routing enforcement is warn-only pre-bind there).
- Orchestrator-issued lane identity tokens (dispatch hands the lane a token it echoes on claim) — the durable fix if lane-token collisions show up live; v1 ships the one-vocabulary contract plus store cross-check.

---

## Risks & Dependencies

- **`defaultEnabled: false` needs Claude Code >= 2.1.154.** Mitigated in U1 by also writing an explicit `false` entry into user-scope `enabledPlugins` (atomically, one key, preserving the rest).
- **`--settings` override semantics for `enabledPlugins` are wholesale-replace.** Mitigated by generating the complete map at launch (U1) with fail-closed enumeration; a stale hand-edited profile is the failure mode the generator removes.
- **Stop-hook blocking is powerful enough to annoy.** A wedged loop blocks every stop; mitigations are the in-flight subtraction (dispatching genuinely quiets the hook), the pause verb (logged), and the injected reason always naming the shortest way out. Watch the first live sessions.
- **Re-dispatch race on an active lane.** Latest-dispatch-wins slice resolution is lock-atomic, but re-dispatching a lane whose Stop hook is concurrently pulling can double-prompt the pane (old-slice injection over a fresh paste). Low frequency, partly masked by `/new` resets; revisit if observed live.
- **Template-hash fragmentation.** A whitespace edit forks the version and splits outcome-vs-template joins; immaterial while content tuning is deferred, worth a normalization pass when tuning starts.
- **Two-repo seam.** The plan/brainstorm docs live in tct; all code lives in the skill repo. Commits land in the skill repo (user pushes); tct only gains the plan/brainstorm docs already written.
- **Enforcement asymmetry (Codex lanes)** is accepted and documented, not solved (origin call-out).

---

## Assumptions

- corch inherits `--dangerously-skip-permissions` like the sibling launchers.
- The installed Claude Code version supports skills-dir plugins with `defaultEnabled`; verified during U1 smoke, with the settings-entry fallback either way.
- Store-side `ledger.md` satisfies the auto-ledger requirement; committed exports to `tct:docs/agent-runs/` stay deliberate commands (no repo writes as hook side effects).
- The existing five class templates (`tier1-impl`, `tier2-impl`, `measurement`, `docs`, `gate-only`) are the task-class vocabulary; no new class taxonomy is introduced.
- The canonical lane token (used by `--node`, dispatch captures, and `ORCH_LANE`) is the cmux-fleet lane name; threading it through cmux launch commands is acceptable (documented in SKILL.md).

---

## Sources / Research

- Origin: `docs/brainstorms/2026-07-16-self-steering-dag-execution-requirements.md` (tct repo).
- Predecessor plan: `docs/plans/2026-07-16-001-feat-orch-scheduler-oracle-plan.md` (tct repo) — store, stages, frontier, authority substrate this plan builds on.
- Code seams verified in-repo: `orch/stages.py` (Template/StageSpec, five class templates with evidence stages impl/review/gate/merge/measure/docs), `orch/frontier.py` (ranking, critical path, authority bind/unbind, snapshots), `orch/capture.py` (dispatch capture, `logical_dispatches` reconciliation), `cmux-fleet.py` (send/send-each with single-node `--node lane=node` grammar — extended by U2), `orch/store.py` (`_atomic_write_text`).
- Claude Code mechanics (official docs via guide research, 2026-07-16): hooks reference (Stop/PreToolUse/SessionStart contracts, exit-2 semantics, stdin JSON, `if` command matchers), plugins reference (skills-dir plugins, `defaultEnabled`, `${CLAUDE_PLUGIN_ROOT}`, `bin/` on PATH, additive `--plugin-dir`, monitors), settings/cli reference (`--settings` precedence, wholesale key override), all at code.claude.com/docs.
- Launcher pattern: `claudepk()` in `~/.zshrc` (settings-overlay plugin swap, proven on this machine).
- Doc-review round (2026-07-16, five personas): stage-vocabulary split, in-flight subtraction, slice grammar, settings.json atomic edit, lane-token contract, capture-verb export exclusion, and gate posture were integrated from confirmed findings.
