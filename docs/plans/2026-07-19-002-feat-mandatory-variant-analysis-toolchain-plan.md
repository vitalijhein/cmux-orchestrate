---
title: Mandatory Variant Analysis Toolchain - Plan
type: feat
date: 2026-07-19
artifact_contract: ce-unified-plan/v1
artifact_readiness: implementation-ready
product_contract_source: ce-plan-bootstrap
execution: code
deepened: 2026-07-19
---

# Mandatory Variant Analysis Toolchain - Plan

## Goal Capsule

- **Objective:** Make every orchestrated variant-analysis review run a pinned, auditable four-mode sweep with Serena, `rg`, ast-grep, and OpenGrep, backed by tested defect-class guards and structured exact-revision evidence.
- **Authority:** The user's mandatory-tool and fail-closed requirements override the current optional prompt language. Existing immutable plugin bootstrap, independent review leases, full coding-agent invocations, and package attestation remain binding.
- **Execution profile:** High-risk package, host-configuration, evidence-schema, and review-admission work. Implement test-first and preserve the current `impl -> variant-analysis -> review -> gate -> solve` order.
- **Stop conditions:** Stop if an upstream artifact cannot be pinned for a supported platform, if a detected host exposes no safely inspectable MCP configuration surface, if the fresh review session cannot prove that its live Serena MCP is the managed instance bound to the exact lease tree, or if any mandatory tool leaves unreconciled scope. Do not replace a mandatory tool with another tool or weaken approval to prose-only evidence.
- **Tail ownership:** Update the active branch and existing PR, synchronize all package version surfaces, regenerate runtime inventory, and watch the deterministic release gates to green.

---

## Product Contract

### Summary

The plugin will explicitly install a separate immutable analysis toolchain, register its managed Serena proxy for every detected supported Codex and Claude Code host, and expose readiness as machine-readable states. Variant analysis will materialize an analysis workspace from the exact implementation revision, launch a fresh reviewer session in that workspace, test the durable rule corpus and the current defect-class guard, run all four required search modes to completion, reconcile scope, and require a disposition for every finding. A passing variant verdict will be inadmissible without the resulting lease-bound, replayable evidence bundle.

### Problem Frame

The current stage establishes independent exact-tip review, but its search contract is advisory. `prompts/variant-analysis.md` says Serena is used “where available,” permits an unspecified AST-aware tool or CodeQL, and records only a free-form verdict reason. The plugin neither installs the tools nor proves their versions, rule tests, scope, execution, skipped files, or hit dispositions. A reviewer can therefore record `approve` without demonstrating that the promised sweep occurred.

Serena adds a second boundary problem. A global `--project-from-cwd` registration is fixed when the client starts, while `cmux-fleet` later creates and names a detached review checkout without relaunching the coding-agent process there. Reusing that MCP server can analyze the wrong tree. Serena can also create project state or expose mutation tools, which conflicts with an immutable review lease.

### Requirements

#### Reproducible toolchain

- **R1.** The plugin must install exact pins for ripgrep, ast-grep, OpenGrep, and Serena into a separate content-addressed analysis environment. Every executable must be invoked by a plugin-managed absolute path; ambient `PATH`, aliases such as `sg`, `uvx`, Git branches, and `latest` installers are forbidden fallbacks.
- **R2.** The initial pins are ripgrep `15.2.0`, ast-grep-cli `0.44.1`, OpenGrep `1.25.0`, and Serena `1.6.0`. A tracked manifest or hash lock must bind every supported platform artifact, URL, SHA-256, expected executable, and expected version output.
- **R3.** An explicit setup or upgrade command must stage, verify, readiness-check, and atomically publish one immutable environment keyed by tool manifests, CPython identity, platform, and bootstrap format. A valid cache hit must revalidate manifests, executable bytes, and versions. Interrupted downloads or failed validation must leave the prior ready environment untouched. SessionStart and ordinary `corch` preflight are read-only and may only report typed remediation; they never download artifacts, install packages, or mutate host configuration.
- **R4.** Initial platform support is Darwin arm64/x86_64 and glibc Linux arm64/x86_64, matching the plugin's POSIX runtime and available upstream artifacts. Unsupported OS, architecture, libc, Python, or missing required language backend must produce a typed blocking state rather than a source build or ambient fallback.

#### Serena host registration and readiness

- **R5.** Setup must detect Codex and Claude Code independently through their full executable names and supported MCP capabilities. If both are present, both must be reconciled. A host that is absent is recorded as not detected; a present host with an unsupported or malformed MCP surface blocks setup.
- **R6.** Each detected host must register the same stable plugin-managed Serena MCP proxy with host-specific arguments: `--context=codex` for Codex and `--context=claude-code` for Claude Code. The proxy resolves only the pinned Serena environment, binds Serena to the process working directory, removes mutation tools from the advertised review context, and writes server-side lease receipts. Codex registration is global; Claude registration uses user scope.
- **R7.** Registration must be idempotent and ownership-aware. Exact equivalent entries are accepted, plugin-owned stale entries are transactionally refreshed, unrelated MCP entries are preserved, and a divergent unmanaged `serena` entry is never silently removed or overwritten. Explicit human repair is required for ownership conflicts.
- **R8.** Machine host discovery/reconciliation and active-session identity are distinct checks. Setup reconciles every detected host even when only one is routed. A newly added or changed registration yields `restart-required`; the active routed host must then complete a nonce-bearing Serena tool round trip in a fresh lease session before variant work can pass readiness. Status must distinguish `ready`, `restart-required`, `conflict`, `unsupported-host`, and `health-failed`.

#### Rules and exact-revision analysis

- **R9.** The plugin must ship a versioned baseline rule pack and support an additive project-owned overlay under `.orchestration/variant-analysis/`. Rule identifiers are namespaced and unique; project rules cannot silently shadow shipped rules. Mutable remote rule registries and `--config auto` are forbidden.
- **R10.** Writable implementation work must run the existing corpus, abstract the defect or new invariant, and commit a new or extended defect-class guard with positive and near-negative fixtures before implementation completion. The manifest selects the strongest sound engine for the mechanism, preferring OpenGrep when it can express the class; an inexpressible OpenGrep class is documented rather than represented by a dummy rule. OpenGrep still runs meaningfully on every sweep. If a reviewer must create a candidate in lease-owned scratch to complete enumeration, the verdict is `findings` until fix-forward work commits the guard and a fresh review reruns it.
- **R11.** Variant analysis must not mutate the detached review checkout. It materializes a lease-owned analysis workspace from the exact reviewed Git tree, verifies the tree/revision binding, directs every cache, index, and output outside the source subtree, and launches a fresh full `codex ...` or `claude ...` reviewer process with that workspace as its initial directory. The host-visible MCP proxy is the only authoritative Serena process for the sweep, so agent queries and recorded Serena evidence inspect the same bytes as the other scanners. All report paths are normalized back to repository-relative paths.
- **R12.** The sweep must enumerate the exact tracked-file inventory plus pinned submodule trees. Submodules may use only already available pinned objects; analysis performs no network fetch, and an unavailable object blocks. Fixtures are included in rule tests but excluded from production findings. Symlinks, generated tracked files, vendored files, binary files, ignore behavior, unsupported languages, parse failures, timeouts, and skipped paths must be explicitly reconciled; any unexplained gap blocks approval.

#### Mandatory sweep and evidence admission

- **R13.** Every sweep must perform a non-vacuous, scope-related search with all four modes: Serena symbol/reference traversal, ripgrep lexical/configuration search, ast-grep structural search, and OpenGrep tested rule/data-flow search. CodeQL is excluded and no tool may stand in for another.
- **R14.** Baseline validation and guard tests run first. The reviewer then confirms the mechanism signature and the defect-class guard, executes all planned searches even after findings appear, and deduplicates cross-tool results without losing tool provenance.
- **R15.** Every stable finding receives exactly one disposition: `affected-fixed`, `affected-unfixed`, or `false-positive`. False positives name the preventing invariant. A zero-hit result is admissible only when expected, scanned, skipped, and unsupported inventories reconcile.
- **R16.** The runner must produce a closed, versioned report bound to the node, lifecycle epoch, implementation lease, reviewer lease, exact subject revision, toolchain digest, rule-corpus digest, scope digest, raw result hashes, queries, rule-test results, errors, and dispositions. The report and referenced raw bytes are atomically retained under `<store>/evidence/variant-analysis/<epoch>/<node>/<review-lease>/<report-sha256>/`; the verified event binds that location and digest. Replay fails closed if any retained byte is missing or corrupt, including after process restart.
- **R17.** `orch verdict --stage variant-analysis` must require and validate the canonical report. `approve` is rejected for a missing or stale tool, a missing or stale live Serena receipt, a Serena root/revision/launcher mismatch, failed rule test, incomplete tool run, unsupported coverage, unexplained skip, missing durable guard, affected-unfixed finding, undispositioned finding, report/lease mismatch, corrupt retained evidence, or dirty review checkout.
- **R18.** Operational inability to complete a sweep is `analysis-blocked`, not a code finding and not a completed review stage. A complete sweep with any `affected-unfixed` variant or an inadequate durable guard is `findings` and routes to fix-forward implementation; `affected-fixed` variants may approve when every other admission condition passes. Only `approve` permits ordinary review dispatch for the same exact implementation tip.

#### Agent, project, and package parity

- **R19.** Routing and host detection must continue to use full `codex ...` or `claude ...` invocations. Machine-local coding-agent aliases remain invalid in routing, evidence, documentation, and generated instructions.
- **R20.** Repository onboarding must advertise analysis-tool readiness, Serena project prerequisites, rule-corpus locations, and the exact agent-safe commands in `.orchestration/project-context.json` and the managed `AGENTS.md` block without overwriting user-authored content: `orch analysis-tools status --json`, explicit `orch analysis-tools setup`, `orch variant-rules check`, `orch variant-rules test`, the lease-bound `orch variant-analysis prepare|run|disposition|seal` flow, and report-backed verdict/lane-outcome commands.
- **R21.** Runtime inventory, wheel/sdist/archive contents, schemas, prompts, skills, manifests, locks, launchers, docs, CI, and canonical plugin versions must ship as one release identity.

### Key Flows

- **F1 — First setup:** An explicit setup command installs and attests the analysis toolchain, detects every supported host, registers missing Serena entries, and stops with `restart-required` before claiming the current session is ready. SessionStart only reads this state and prints remediation.
- **F2 — Idempotent setup:** Revalidate a ready immutable environment and exact owned registrations without downloads or config rewrites.
- **F3 — Conflict repair:** Preserve a divergent unmanaged Serena entry, print the exact mismatch and repair command, and wait for a human-authorized adopt/replace action.
- **F4 — Guard preparation:** The implementation lane runs the baseline, writes or extends the strongest sound defect-class guard and fixtures, runs rule tests, commits the guard, and records its rule IDs and any OpenGrep expressibility decision at completion.
- **F5 — Independent sweep:** A distinct reviewer receives the exact implementation tip in a fresh host process rooted at the exact-tree analysis workspace, proves the managed Serena proxy with a lease nonce, runs all four modes, dispositions every finding, and seals the structured evidence bundle.
- **F6 — Fix-forward:** Findings return to writable implementation. The next revision fixes every affected location and promotes or corrects the rule; all old sweep evidence becomes stale and the entire variant stage reruns.
- **F7 — Operational retry:** Tool, language-server, session, or scope failures record `analysis-blocked`; repair and a fresh review lease resume analysis without misclassifying the repository as defective.

### Acceptance Examples

- **AE1.** Given a clean machine with Codex and Claude Code installed, explicit first setup publishes one attested analysis environment, reconciles the managed Serena proxy for both hosts, and returns `restart-required`; SessionStart performs no write. After both stored configurations health-check and the routed fresh session completes a live Serena nonce round trip, status becomes ready.
- **AE2.** Given an exact existing Codex registration and no Claude executable, setup performs no rewrite, records Claude as not detected, and is ready. Given an unrecognized `serena` command in either host, setup preserves it and returns a conflict.
- **AE3.** Given an interrupted OpenGrep download, a wrong SHA-256, a source-only ast-grep artifact, or Serena importing with the wrong version, no readiness marker is published and the previous ready environment remains usable.
- **AE4.** Given an implementation tip without a defect-class guard and positive/near-negative fixtures, variant dispatch refuses approval preparation. A reviewer may construct a scratch candidate to enumerate, but can record only `findings` until a new committed tip contains the guard. If the class is not soundly expressible in OpenGrep, the committed manifest names the selected engine and explanation while the sweep still executes non-vacuous OpenGrep rules.
- **AE5.** Given a pre-existing Serena session bound to the original checkout, variant dispatch refuses to reuse it and launches a fresh reviewer in the exact analysis workspace. The managed proxy logs an actual nonce-bearing Serena tool call with host, context, launcher digest, tool inventory, root, revision, lease, and registration generation. A stale session, hidden tool set, wrong instance, root mismatch, or revision mismatch yields `analysis-blocked`.
- **AE6.** Given OpenGrep findings, ast-grep findings, and Serena references that identify the same location, the report retains all three provenance records but requires one canonical disposition. Any missing disposition rejects `approve`.
- **AE7.** Given an unsupported required language, a parser timeout, an unexplained ignored file, or a truncated JSON result, the sweep is incomplete even when every process exits zero. Ordinary review cannot be dispatched.
- **AE8.** Given complete successful runs from all four tools, green corpus and class-guard fixtures, reconciled inventory, only affected-fixed or justified false-positive dispositions, and a class-level guard, the exact-tip variant verdict is accepted and ordinary review becomes admissible.
- **AE9.** Given a tool manifest upgrade, the environment fingerprint changes, the prior immutable environment remains available to old sessions, the rule corpus runs against the new versions in CI, and owned host registrations point through the stable managed proxy after restart.
- **AE10.** Given a sealed approval followed by process restart, replay revalidates the report and every referenced raw blob. Missing or corrupt evidence blocks replay. Garbage collection refuses while the lifecycle epoch or event ledger still references the bundle.

### Success Criteria

- No passing variant verdict can be created without a valid exact-tip report containing meaningful evidence from Serena, ripgrep, ast-grep, and OpenGrep.
- A clean supported host reaches ready state without manually installing any of the four tools or Serena's Python dependencies.
- Every defect-class review leaves a tested durable rule in the reviewed revision or returns findings; ephemeral reviewer rules never certify approval.
- Review checkout cleanliness, independent reviewer identity, and full coding-agent invocation contracts remain green in existing tests.

### Scope Boundaries

#### In scope now

- Pinned installation of all four mandatory tools, Serena registration for detected Codex and Claude Code hosts, live-session readiness, exact-tree read-only analysis, durable baseline/project rules, structured reports, verdict and dispatch admission, onboarding, packaging, and CI.

#### Explicitly excluded

- CodeQL; ambient executable fallback; coding-agent aliases; mutable remote rules; silent takeover of unmanaged MCP config; review-time source edits; dummy OpenGrep rules; approval from reviewer prose alone; claims of mathematical completeness.

#### Deferred

- Cryptographically signed cache attestations for the complete installed environment remain a later P2. This release verifies committed SHA-256 values on install and cache reuse and verifies upstream OpenGrep signatures during manifest-update CI, but it does not claim a signed local-cache identity.
- Automatic promotion of a project-specific rule into the shipped cross-project baseline remains a separate human-reviewed plugin change. The project overlay is durable immediately.

### Dependencies and Sources

- Repository seams: `scripts/bootstrap-venv.sh`, `scripts/requirements.lock`, `orch/runtime_attestation.py`, `orch/plugin_registry.py`, `orch/launcher.py`, `orch/leases.py`, `orch/evidence.py`, `orch/stages.py`, `orch/solve.py`, `cmux-fleet.py`, and `prompts/variant-analysis.md`.
- Reach Engineering schema comparison:

  | Approach | Example | Decision here |
  | --- | --- | --- |
  | Closed readiness snapshot with enumerated checks | [`profile-readiness.schema.json`](/Users/vhein/Projects/reach-engineering/schemas/profile-readiness.schema.json) | Adopt for machine setup/readiness and the sealed analysis summary. |
  | Hash-bound scheduler record with conditional blockers and record variants | [`reach-scheduler.schema.json`](/Users/vhein/Projects/reach-engineering/schemas/reach-scheduler.schema.json) | Adopt explicit digests, typed blockers, and state-dependent required fields; do not reuse scheduler semantics. |
  | Append-only event and approval history | [`event-ledger.schema.json`](/Users/vhein/Projects/reach-engineering/schemas/event-ledger.schema.json), [`approval-ledger.schema.json`](/Users/vhein/Projects/reach-engineering/schemas/approval-ledger.schema.json) | Reuse the existing orch event store for lifecycle history instead of adding a parallel variant ledger. |
  | Domain-specific object, signal, and publication ledgers | [`linkedin-object-ledger.schema.json`](/Users/vhein/Projects/reach-engineering/schemas/linkedin-object-ledger.schema.json), [`linkedin-signal-ledger.schema.json`](/Users/vhein/Projects/reach-engineering/schemas/linkedin-signal-ledger.schema.json), [`publication-ledger.schema.json`](/Users/vhein/Projects/reach-engineering/schemas/publication-ledger.schema.json) | Do not copy their domain-specific state machines; keep normalized findings inside the immutable bundle and lifecycle transitions in orch events. |
  | Closed registry of owned routes/capabilities | [`reach-skill-routes.schema.json`](/Users/vhein/Projects/reach-engineering/schemas/reach-skill-routes.schema.json) | Apply to the pinned tool/rule manifest: stable IDs, explicit ownership, no silent shadowing. |
  | Typed observations with explicit evidence state and source reference | [`performance-observation.schema.json`](/Users/vhein/Projects/reach-engineering/schemas/performance-observation.schema.json) | Apply the provenance discipline to immutable raw tool blobs; a summary count alone never certifies coverage. |
  | Derived agenda and digest projections over canonical state | [`operations-agenda.schema.json`](/Users/vhein/Projects/reach-engineering/schemas/operations-agenda.schema.json), [`relationship-digest.schema.json`](/Users/vhein/Projects/reach-engineering/schemas/relationship-digest.schema.json) | Use the pattern for a read-only `status --json` projection only; setup status is not authoritative evidence and remains rebuildable from manifests, receipts, and events. |
- [Serena installation](https://oraios.github.io/serena/02-usage/010_installation.html), [client registration and verification](https://oraios.github.io/serena/02-usage/030_clients.html), and [runtime/project behavior](https://oraios.github.io/serena/02-usage/020_running.html).
- [Serena 1.6.0 package metadata](https://pypi.org/pypi/serena-agent/1.6.0/json) declares Python `>=3.11,<3.15`; the repository runtime currently supports Python 3.12, but Serena's exact Pydantic pin conflicts with `scripts/requirements.lock`, motivating a separate environment.
- [ast-grep rule testing](https://ast-grep.github.io/guide/test-rule.html), [`ast-grep test`](https://ast-grep.github.io/reference/cli/test.html), and [`ast-grep scan`](https://ast-grep.github.io/reference/cli/scan.html).
- [OpenGrep v1.25.0 release assets](https://github.com/opengrep/opengrep/releases/tag/v1.25.0), [tagged installer/signature behavior](https://github.com/opengrep/opengrep/blob/v1.25.0/install.sh), and [rule-test implementation](https://github.com/opengrep/opengrep/blob/v1.25.0/src/osemgrep/cli_test/Test_subcommand.ml).
- [ripgrep v15.2.0 release assets](https://github.com/BurntSushi/ripgrep/releases/tag/15.2.0).

---

## Planning Contract

### Settled Decisions

- All four search modes are mandatory for every variant sweep. (session-settled: user-directed — chosen over optional OpenGrep escalation or substituting one static analyzer for another.)
- ast-grep, OpenGrep, ripgrep, and Serena are plugin-installed and pinned. (session-settled: user-directed — chosen over global PATH prerequisites and manual per-repository setup.)
- Serena is reconciled for every detected supported Codex and Claude Code host, and a changed registration requires a fresh live session. (session-settled: user-directed — chosen over assuming Serena is preconfigured or treating stored config as live readiness.)
- Durable rules run before the full sweep, and the current defect class receives a tested rule before approval. (session-settled: user-directed — chosen over ad-hoc search-only reviews.)
- If repository or runtime evidence invalidates a settled decision, stop and surface the contradiction instead of weakening the requirement.

### Key Technical Decisions

- **KTD1 — Separate analysis environment.** Keep the runtime venv small and unchanged. Serena 1.6.0 pins Pydantic 2.12.5 while the runtime lock contains Pydantic 2.13.4; combining them would make orchestration availability depend on analysis dependency resolution. A separate fingerprint and readiness marker isolate upgrades and failures.
- **KTD2 — One manifest, two installation mechanisms.** Install Serena and ast-grep from a fully transitive wheel-only hash lock. Install ripgrep and OpenGrep from exact platform release artifacts. Runtime checks require committed SHA-256 and version output; manifest-update CI additionally verifies OpenGrep's Cosign certificate/signature identity. The upstream mutable `curl | bash` installer is never executed.
- **KTD3 — Stable Serena proxy with server-side receipts.** MCP entries point to a stable absolute proxy under plugin data. The proxy resolves only an attested immutable Serena environment, exposes a read-only review tool allowlist, and records actual tool calls against the lease. A setup receipt records the last plugin-owned host definition, so explicit setup can update its own entry while rejecting an unmanaged collision.
- **KTD4 — Split host reconciliation from active-host proof.** Machine setup discovers and reconciles Codex and Claude Code independently; parsing the validated full routed invocation identifies only the active lease host. Codex uses JSON MCP inspection. Claude uses a version-bounded adapter around its documented MCP CLI and health check; unknown output is unsupported, not guessed. Both detected hosts must be reconciled even when only one is routed.
- **KTD5 — Committed engine-selected guard before independent approval.** The writable implementation lane owns the durable project guard and fixtures. The manifest selects OpenGrep when the mechanism is soundly expressible and another tested engine when it is not; OpenGrep remains a mandatory meaningful sweep mode either way. A read-only reviewer can use lease scratch to improve enumeration, but a scratch-only guard forces findings and fix-forward.
- **KTD6 — One authoritative exact-tree Serena path.** Derive a bounded scratch workspace from the reviewed Git tree and already available pinned submodules, then launch a fresh reviewer process with that workspace as its initial directory. The registered proxy starts and supervises Serena there; no second runner-only or pre-existing global Serena process may contribute approval evidence. The proxy binds agent calls and report evidence to the same root/revision digest used by ripgrep, ast-grep, and OpenGrep.
- **KTD7 — Content-addressed evidence plus existing event ledger.** Follow Reach Engineering's closed readiness and hash-bound artifact patterns: exact tool records, inventories, checks, blockers, and dispositions live in one schema-validated report alongside retained raw bytes. Store the immutable bundle by epoch, node, lease, and report digest; the existing orch event store records its locator and digest. Garbage collection is an explicit lifecycle-aware operation and refuses while any live epoch, node, verdict, or replay reference exists.
- **KTD8 — Machine-run tools, proxy-observed Serena, agent-owned judgment.** The runner owns process invocation for ripgrep, ast-grep, and OpenGrep, timeouts, raw output hashing, inventory reconciliation, and completion state. The Serena proxy owns call receipts. The reviewer supplies the mechanism, targeted queries, and evidence-backed dispositions. This retains semantic judgment while preventing a prose claim from replacing tool execution.
- **KTD9 — Separate blocked from findings.** Tool/session/scope failures keep the stage incomplete and route through the existing lease-bound `orch lane-outcome <node> --outcome blocked --reason ...` producer. A complete enumeration that discovers an affected-unfixed variant or missing durable guard records findings and routes to implementation. This avoids both false approval and needless code changes for setup faults.
- **KTD10 — Explicit setup is the only mutation authority.** Network access, artifact installation, and host MCP configuration transactions occur only through an explicit setup/upgrade command. SessionStart and `corch` preflight perform read-only integrity and registration comparisons, then fail with typed remediation or `restart-required` instead of repairing state implicitly.
- **KTD11 — Live MCP proof is lease-bound, not configuration-derived.** Dispatch creates a nonce and registration generation, launches the fresh full agent process, and requires a real Serena tool round trip observed by the managed proxy. The receipt binds server/tool inventory, pinned launcher digest, host context, project root, subject revision, host, session, and lease. Stored config health alone never satisfies this check, and a changed registration invalidates prior session receipts.
- **KTD12 — One agent-native command grammar.** Setup/status, corpus checks, sweep phases, dispositions, sealing, verdict, and blocked-lane accounting are explicit CLI commands with JSON output and typed exit states. Prompts and the existing project-onboarding skill render those commands from the same contract so a repository does not depend on remembered prose or coding-agent aliases.

### High-Level Technical Design

The diagrams show responsibilities and gates, not implementation signatures.

```mermaid
flowchart LR
    A[Explicit setup or upgrade] --> B[Plugin release manifests]
    B --> C[Separate staged analysis environment]
    C --> D{Hashes, versions, imports, MCP handshake valid?}
    D -- no --> E[setup-blocked; prior env preserved]
    D -- yes --> F[Atomic immutable publish]
    F --> G[Stable managed Serena proxy]
    G --> H[Codex adapter]
    G --> I[Claude Code adapter]
    H --> J{All detected configs exact and routed live session fresh?}
    I --> J
    J -- changed --> K[restart-required]
    J -- conflict --> L[human repair required]
    J -- ready --> M[variant dispatch eligible]
```

```mermaid
flowchart TD
    A[Writable implementation tip] --> B[Baseline rules run]
    B --> C[Mechanism and durable class guard plus fixtures committed]
    C --> D[Independent read-only review lease]
    D --> E[Materialize exact-tree analysis workspace]
    E --> F[Launch fresh full agent process in workspace]
    F --> G[Lease nonce through managed Serena proxy]
    G --> H[Validate baseline and class-guard fixtures]
    H --> I[Run Serena + ripgrep + ast-grep + OpenGrep]
    I --> J[Reconcile expected, scanned, skipped, unsupported]
    J --> K[Deduplicate and disposition every finding]
    K --> L{Canonical report status}
    L -- operational gap --> M[analysis-blocked; repair and fresh lease]
    L -- affected-unfixed or guard gap --> N[findings; fix-forward implementation]
    N --> A
    L -- complete and clean --> O[Seal replayable evidence and approve exact tip]
    O --> P[Ordinary diff review]
```

### System-Wide Impact

- **Plugin lifecycle:** Explicit setup/upgrade owns downloads, installation, and host-config writes. SessionStart and `corch` prelaunch gain read-only analysis readiness checks and typed remediation. First setup can intentionally require one restart.
- **Host configuration:** User-level Codex and Claude MCP config becomes a managed integration surface. Locks, ownership receipts, bounded subprocess timeouts, rollback, and redacted diagnostics are required.
- **Review lifecycle:** Implementation completion gains a class-guard packet. Variant verdicts gain report admission. Ordinary review dispatch gains a passing-variant prerequisite for the same exact tip.
- **Source isolation:** The detached review checkout remains authoritative and clean. The fresh reviewer runs in an exact-tree scratch workspace; all caches and indexes live outside its source subtree. Sealed report and raw evidence move to the store-owned immutable evidence directory and are never treated as disposable plugin cache.
- **Project contract:** Onboarding advertises the project overlay and required commands. Repositories can add rules without modifying the plugin baseline; plugin rules and project rules are both digest-bound.
- **Evidence:** Existing free-form reasons remain summaries, not authority. The canonical report, retained raw bytes, live Serena proxy receipts, and their hashes become the evidence source read by verdict, replay, and solve gates.
- **Agent parity:** Codex and Claude Code use the same tool bytes, corpus, report schema, and approval logic. Only their MCP registration/context adapters differ.

### Implementation Constraints

- Preserve the immutable staged-publish and old-session coexistence behavior of `scripts/bootstrap-venv.sh`.
- Use subprocess argv arrays with bounded timeouts; do not invoke host CLIs or installers through shell composition.
- Keep all runtime and artifact schemas closed with `additionalProperties: false`, exact enums, stable IDs, unique arrays, conditional blockers, and SHA-256 patterns. Generate/check the JSON schema from the Python contract as existing repository tests do.
- Full scan means all planned searches finish even after a finding. Only an operational error may halt; it must preserve partial raw evidence and remain non-passing.
- Do not make a global MCP server `required=true` for every ordinary Codex session. Enforce Serena at orchestration setup and variant dispatch so unrelated non-orchestrated sessions are not bricked by an analysis dependency.
- Treat the same-user local actor as the current trust boundary. This plan strengthens machine evidence but does not claim cryptographic proof that an agent never fabricated judgment text.
- Resolve every runtime cache, language-server index, rule-test output, and scanner output path before the reviewer starts. A tool that cannot keep writes outside the source subtree is unsupported and blocks the sweep.
- Keep manifest refresh online and runtime verification offline-capable: a maintainer command acquires upstream metadata and verifies signatures before committing new pins; setup consumes only pinned artifacts and hashes from the configured artifact cache/source.

### Risks and Mitigations

- **Upstream artifact drift or disappearance:** Keep exact URLs, hashes, signatures, executable contracts, and cached immutable artifacts. A deterministic freshness check reports stale pins; a separate maintainer refresh command performs network discovery and signature acquisition.
- **Serena or language-server dynamic dependency drift:** Pin Serena's complete wheel closure and validate one real symbol/reference query for every supported language fixture, not just `--version` or import success.
- **Host CLI output drift:** Version-bound the Codex and Claude Code adapters and reject unknown output. Do not infer health from exit code alone.
- **Partial user-config mutation:** Serialize explicit setup, snapshot only the owned entry, roll back the current transaction on multi-host failure, preserve unrelated entries, and require human action for unmanaged collisions.
- **Visible but wrong-root Serena:** Require the proxy-observed lease nonce and exact root/revision digest before any semantic query counts. Fresh review process startup is mandatory after registration changes.
- **Evidence loss or unbounded growth:** Retain report and raw blobs while referenced by an epoch, node, verdict, or replay. Make garbage collection explicit, reference-aware, auditable, and incapable of deleting live evidence.
- **False claims of completeness:** Report exact inventory identity and every skip/error/unsupported path. “Comprehensive” means exhaustive against the declared revision, files, languages, queries, and tool contracts—not mathematical proof of no bugs.

### Sequencing

1. Land the isolated toolchain and readiness contracts before any review prompt depends on them.
2. Land host registration, proxy receipts, fresh-process launch, and restart semantics before enforcing live Serena at dispatch.
3. Land rule corpus and project overlay before requiring implementation guard packets.
4. Land the exact-tree runner and report schema before tightening verdict admission.
5. Tighten stage transitions, prompts, onboarding, package parity, and release gates last, once the underlying commands can satisfy them.

---

## Implementation Units

### U1. Build the immutable analysis toolchain

- **Goal:** Install and attest the four mandatory tools without coupling them to the runtime venv or ambient machine state.
- **Dependencies:** None.
- **Requirements:** R1-R4, R21; AE3, AE9; KTD1-KTD2.
- **Files:** `scripts/analysis-requirements.lock` (new), `scripts/analysis-tools.lock.json` (new), `scripts/bootstrap-analysis-tools.sh` (new), `orch/analysis_toolchain.py` (new), `orch/commands/analysis_tools.py` (new), `orch/cli.py`, `scripts/session-start.sh`, `orch/runtime_attestation.py`, `orch/tests/test_analysis_toolchain.py` (new), `orch/tests/test_plugin_bootstrap.py`.
- **Approach:** First prove that every declared artifact has the assumed install form: the ast-grep wheel exposes the required CLI and language support, the Serena wheel closure is complete, and each native archive contains the named executable for its platform. Then add a dedicated fingerprint, lock, staging directory, process lock, atomic publish, readiness document, and stable executable resolver. The explicit analysis setup command may install; SessionStart and ordinary preflight only revalidate and print the exact setup command when absent. Add a deterministic manifest/lock freshness generator and keep online refresh/signature acquisition separate from offline verification.
- **Test scenarios:**
  - Fresh supported-platform install publishes only after all four exact versions and hashes pass.
  - A second install performs no download or mutation and revalidates the ready bytes.
  - Concurrent installers converge on one environment; timeout and stale-lock diagnostics name the owner and recovery path.
  - Wrong platform, wrong hash, sdist fallback, interrupted download, import failure, and wrong version never publish.
  - A manifest or bootstrap-format change selects a new environment while the prior one remains valid for an old session.
  - SessionStart and `corch` preflight perform no network access, package install, host-config write, or implicit repair when the environment is missing.
- **Verification:** Focused tests show deterministic fingerprints, atomic publication, no ambient fallback, and exact executable resolution for every supported platform fixture.

### U2. Reconcile Serena across Codex and Claude Code

- **Goal:** Give every detected supported host one owned, pinned Serena MCP definition and honest live-readiness state.
- **Dependencies:** U1.
- **Requirements:** R5-R8, R11, R19; AE1-AE2, AE5; KTD3-KTD4, KTD6, KTD10-KTD11.
- **Files:** `orch/mcp_hosts.py` (new), `orch/serena_mcp_proxy.py` (new), `orch/commands/analysis_tools.py`, `orch/launcher.py`, `orch/leases.py`, `orch/session_bindings.py`, `scripts/session-start.sh`, `schemas/lanes.schema.json`, `orch/lanes_contract.py`, `cmux-fleet.py`, `orch/tests/test_mcp_hosts.py` (new), `orch/tests/test_installed_workflow.py`, `orch/tests/test_lanes_contract.py`, `orch/tests/test_leases.py`, `orch/tests/test_cmux_fleet_lanes.py`.
- **Approach:** Add explicit-setup host adapters that inspect before mutation, compare canonical argv, preserve unrelated entries, write an ownership receipt, and roll back only current-transaction changes if later reconciliation fails. The stable Serena proxy checks the selected immutable environment before exec, applies the read-only tool allowlist, and logs lease-bound MCP calls. Variant dispatch launches a fresh full coding-agent invocation in the exact-tree workspace with a nonce, subject revision, lease, and registration generation; the proxy's real tool-call receipt—not an agent prose assertion—proves live visibility and root identity.
- **Test scenarios:**
  - Codex-only, Claude-only, both-host, no-host, and unsupported-version matrices return deterministic states.
  - With both hosts installed and only one routed, setup still reconciles both stored registrations while live proof applies only to the routed lease host.
  - Exact definitions are idempotent; plugin-owned stale definitions upgrade; unmanaged collisions block without changes.
  - Partial two-host failure rolls back only changes from the current transaction and never removes unrelated MCP entries.
  - Stored registration without MCP health, changed registration in the current session, and stale session capability yield `health-failed` or `restart-required`, never ready.
  - Hidden tools, a different Serena instance under the same name, a stale registration generation, a replayed nonce, and a successful handshake against the wrong root or revision all refuse.
  - Routing profiles use complete `codex`/`claude` invocations; aliases and mismatched declared host evidence refuse.
- **Verification:** Host fixtures prove configuration parity, ownership boundaries, restart semantics, full-invocation identity, and an actual proxy-observed Serena tool call bound to the lease tree.

### U3. Establish durable baseline and project rule ownership

- **Goal:** Make rule creation and fixture quality a repeatable pre-review deliverable rather than an optional reviewer suggestion.
- **Dependencies:** U1.
- **Requirements:** R9-R10, R14, R20; AE4; KTD5.
- **Files:** `variant-rules/manifest.json` (new), `variant-rules/opengrep/` (new), `variant-rules/ast-grep/` (new), `variant-rules/fixtures/` (new), `orch/variant_rules.py` (new), `schemas/variant-rule-manifest.schema.json` (new), `orch/project_onboard.py`, `schemas/project-context.schema.json`, `orch/evidence.py`, `orch/stages.py`, `orch/leases.py`, `orch/dispatch_policy.py`, `orch/commands/dispatch_read_models.py`, `cmux-fleet.py`, `prompts/impl.md`, `skills/orch-project-onboard/SKILL.md`, `orch/tests/test_variant_rules.py` (new), `orch/tests/test_project_onboard.py`, `orch/tests/test_evidence.py`, `orch/tests/test_stages.py`, `orch/tests/test_cmux_fleet_lanes.py`.
- **Approach:** Define namespaced IDs, selected engine/language ownership, mechanism text, OpenGrep expressibility, lifecycle status, fixture paths, and promotion origin. Resolve the shipped baseline plus `.orchestration/variant-analysis/` overlay without shadowing. Add commands to initialize/check an overlay and test the full corpus. Implementation completion and dispatch admission record the changed or reused class-guard ID and class-level evidence; the guard must already exist in the implementation tip before the read-only review lease is issued.
- **Test scenarios:**
  - Empty or malformed manifests, duplicate IDs, project shadowing, missing fixtures, and non-vacuousness failures refuse.
  - OpenGrep `ruleid`/`ok` fixtures and ast-grep valid/invalid fixtures fail for missing and noisy matches.
  - An honestly inexpressible OpenGrep mechanism uses another tested guard engine with a non-empty rationale while still selecting relevant mandatory OpenGrep searches; dummy OpenGrep rules refuse.
  - Existing rules are extended under the same stable bug-class ID instead of duplicated.
  - Project onboarding preserves user text while advertising exact corpus and tool commands; stale context is detected.
  - A scratch candidate remains usable for enumeration but cannot be marked durable or satisfy approval.
- **Verification:** Corpus validation and fixture tests are deterministic from both a source checkout and extracted plugin archive.

### U4. Run and record the exact-tree four-tool sweep

- **Goal:** Produce machine-verifiable complete sweep evidence from the reviewed Git tree while leaving the review checkout untouched.
- **Dependencies:** U1, U2, and U3.
- **Requirements:** R11-R16; AE5-AE7, AE10; KTD6-KTD8, KTD11.
- **Files:** `orch/variant_analysis.py` (new), `orch/commands/variant_analysis.py` (new), `orch/cli.py`, `schemas/variant-analysis-report.schema.json` (new), `orch/private_files.py`, `orch/store_resolve.py`, `orch/store.py`, `orch/replay.py`, `orch/worktrees.py`, `orch/hooks.py`, `orch/leases.py`, `orch/session_bindings.py`, `orch/tests/test_variant_analysis.py` (new), `orch/tests/test_private_files.py`, `orch/tests/test_store.py`, `orch/tests/test_replay.py`, `orch/tests/test_dispatch_policy_hooks.py`, `orch/tests/test_worktrees.py`.
- **Approach:** Implement an explicit state machine: prepare exact tree -> resolve every external cache/index/output path -> launch the fresh lease session and prove Serena -> test baseline/current guard -> run all four tools -> draft findings -> collect dispositions -> reconcile inventory -> seal evidence. Materialize the exact commit and only already available pinned submodule objects, with no analysis-time network. The proxy-observed Serena call stream and runner-owned ripgrep/ast-grep/OpenGrep outputs all bind to one root/revision digest. Normalize findings into stable IDs and atomically seal the report plus raw bytes into the store-owned immutable evidence path.
- **Test scenarios:**
  - Each tool must perform a relevant non-empty query or rule run; a version-only call and irrelevant zero-file query do not count.
  - The materialized workspace matches the subject tree; wrong revision, unavailable submodule object, attempted submodule fetch, symlink escape, or source mutation blocks sealing.
  - Ignore differences, hidden files, generated files, fixtures, binaries, parse errors, timeouts, OOM, truncated output, and unsupported languages are represented and reconciled.
  - Cross-tool duplicates retain provenance but accept exactly one canonical disposition; false positives require a non-empty invariant.
  - The detached review checkout remains clean before and after Serena initialization, cache writes, rule tests, and scans.
  - Every tool cache/index/output path is outside the source subtree before launch; a late redirect or write-then-clean strategy refuses.
  - Repeated runs on identical inputs produce the same semantic report and digests apart from explicitly non-semantic timestamps.
  - After process restart, replay accepts intact retained evidence and rejects a missing report, missing raw blob, hash mismatch, path escape, or premature garbage-collection request.
- **Verification:** Schema validation, raw-byte hash checks, inventory identity, four-tool execution receipts, live Serena root identity, clean-checkout revalidation, and restart replay all succeed on one exact revision.

### U5. Enforce report-backed review admission and fix-forward routing

- **Goal:** Make the structured sweep report the authority for variant verdicts and prevent ordinary review from bypassing it.
- **Dependencies:** U4.
- **Requirements:** R17-R18; AE7-AE8; KTD9.
- **Files:** `orch/evidence.py`, `orch/stages.py`, `orch/solve.py`, `orch/leases.py`, `orch/stage_vocab.py`, `orch/commands/evidence_jobs_stages.py`, `cmux-fleet.py`, `prompts/variant-analysis.md`, `orch/tests/test_evidence.py`, `orch/tests/test_stages.py`, `orch/tests/test_solve.py`, `orch/tests/test_leases.py`, `orch/tests/test_cmux_fleet_lanes.py`, `orch/tests/test_e2e_lifecycle.py`.
- **Approach:** Require the store-owned report locator/digest for variant `approve` and `findings`, read it through the existing safe private-file boundary, revalidate its schema, raw blobs, and lease/tip bindings at event append, and persist its canonical digest in the verdict. Operational failure records the existing lease-bound `orch lane-outcome <node> --outcome blocked --reason ...` fact and does not complete the stage. Enforce the passing exact-tip variant prerequisite inside `prepare_execution_lease` before any ordinary review capture or dispatch. Route findings to fresh writable implementation, blocked runs to tool/session repair, and only approve to ordinary review.
- **Test scenarios:**
  - Free-form reason alone, forged report path, stale digest, wrong lease/tip/epoch, wrong reviewer, or dirty checkout cannot record approve.
  - Missing tool, live Serena failure, failed fixture, unexplained skip, incomplete scan, affected-unfixed hit, and missing disposition each pin an independent refusal.
  - A complete findings report closes lane accounting but the next action is fix-forward implementation, not ordinary review or a rewritten approve command.
  - `analysis-blocked` does not create a passing/non-passing code verdict and retries on a fresh review lease after operational repair.
  - Manual ordinary review dispatch before exact-tip variant approval refuses before capture or prompt send.
  - A complete passing report permits review, gate, and solve exactly once; any new implementation revision invalidates it.
- **Verification:** End-to-end lifecycle tests prove `impl -> passing variant report -> review -> gate -> solve`, plus the blocked and findings loops, through real CLI entry points.

### U6. Ship package, documentation, and upgrade parity

- **Goal:** Make clean installed behavior, guidance, and release identity match the enforced runtime contract.
- **Dependencies:** U1-U5.
- **Requirements:** R20-R21; AE1, AE9.
- **Files:** `pyproject.toml`, `uv.lock`, `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `.claude-plugin/runtime.json`, `.github/workflows/validate.yml`, `scripts/generate-runtime-inventory.py`, `scripts/validate-plugin-package.py`, `orch/runtime_attestation.py`, `README.md`, `docs/solutions/best-practices/variant-analysis-review-stage.md`, `skills/orch-master/SKILL.md`, `skills/cmux-orchestrate/SKILL.md`, `skills/cmux-orchestrate/references/handoff-and-review.md`, `skills/cmux-orchestrate/references/self-steering.md`, `skills/cmux-orchestrate/references/fleet-operations.md`, `orch/__about__.py`, `orch/tests/test_plugin_package.py`, `orch/tests/test_render.py`.
- **Approach:** Package locks, tool manifests, rule corpus, Serena read-only context, report schemas, commands, and prompts in every source/wheel/archive surface. Replace optional Serena/AST/CodeQL language with the mandatory four-tool contract. Add CI fixtures for artifact digests, OpenGrep signature verification at manifest-update time, full corpus tests on pinned tools, clean install, first-session restart, fresh-session readiness, and extracted archive parity. Bump the pre-1.0 feature release consistently.
- **Test scenarios:**
  - Wheel, sdist, Git archive, marketplace cache, and runtime inventory contain identical required assets and executable modes.
  - Documentation and rendered prompts name `serena`, `rg`, `ast-grep`, and `opengrep`, exclude CodeQL substitution and aliases, and state every blocking condition.
  - Tool/rule manifest changes require a canonical version bump and regeneration of runtime inventory.
  - Deterministic CI freshness checks run without network; the explicit maintainer refresh job verifies upstream metadata and OpenGrep signatures before proposing changed pins.
  - Clean CI bootstrap exercises the separate environment without a global uv, ripgrep, ast-grep, OpenGrep, or Serena installation.
  - An extracted archive validates rule schemas and fixtures without relying on source-only `.serena` state.
- **Verification:** All deterministic release gates pass from live source and extracted archive, and the three version surfaces match the canonical package version.

---

## Verification Contract

### Focused gates

- `uv run pytest orch/tests/test_analysis_toolchain.py orch/tests/test_plugin_bootstrap.py`
- `uv run pytest orch/tests/test_mcp_hosts.py orch/tests/test_installed_workflow.py orch/tests/test_lanes_contract.py`
- `uv run pytest orch/tests/test_variant_rules.py orch/tests/test_project_onboard.py`
- `uv run pytest orch/tests/test_variant_analysis.py orch/tests/test_dispatch_policy_hooks.py orch/tests/test_worktrees.py`
- `uv run pytest orch/tests/test_evidence.py orch/tests/test_stages.py orch/tests/test_solve.py orch/tests/test_leases.py orch/tests/test_cmux_fleet_lanes.py orch/tests/test_e2e_lifecycle.py`
- Run the managed ast-grep and OpenGrep corpus-test commands through the new orch command, not ambient executables.

### Full repository and package gates

- `uv lock --check`
- `uv sync --frozen --group dev`
- `uv run python scripts/generate-runtime-inventory.py --check`
- `uv run pytest orch/tests/`
- `uv run python scripts/validate-plugin-package.py --source .`
- `uv run python scripts/validate-plugin-package.py --source . --base-ref origin/master`
- Exercise a clean bootstrap and first/fresh SessionStart in the CI workflow.
- Validate an extracted `git archive` with the same package validator.
- `git diff --check origin/master...HEAD`

### Behavioral proof matrix

- **Install integrity:** fresh, cached, concurrent, interrupted, wrong-hash, wrong-version, wrong-platform, offline-cache, and upgrade paths.
- **Host parity:** Codex-only, Claude-only, both, absent, unsupported, exact, plugin-owned stale, unmanaged conflict, partial rollback, restart required, and fresh live session.
- **Coverage:** one successful meaningful run per mandatory tool; exact file-inventory reconciliation; explicit skip/error/unsupported behavior; non-vacuous positive and near-negative fixtures.
- **Evidence:** exact lease/tip/epoch/report digests, stable finding identities, one disposition per finding, no free-form approval bypass, and no stale evidence reuse.
- **Lifecycle:** operational retry, findings/fix-forward/rerun, approval to ordinary review, and exact-tip solve.
- **Isolation:** zero source changes in the detached review checkout and no Serena mutation tools in the review process.

---

## Definition of Done

- U1 is done when all four pinned tools install into a separate immutable environment with verified cache reuse and no ambient fallback.
- U2 is done when detected Codex and Claude Code hosts reconcile idempotently, conflicts preserve user config, and changed registrations remain restart-required until a fresh session proves Serena availability.
- U3 is done when baseline and project overlays are schema-validated, fixture-tested, non-shadowing, onboarding-visible, and implementation completion names a durable class guard.
- U4 is done when one exact reviewed tree can be analyzed by all four tools into a sealed report while the detached checkout remains clean.
- U5 is done when variant approval is impossible without that report, findings force fix-forward, operational failures remain blocked, and ordinary review cannot bypass a passing exact-tip sweep.
- U6 is done when all runtime, archive, wheel, schema, prompt, skill, documentation, inventory, CI, and version surfaces agree.
- The complete verification contract passes on the supported CI platform and focused platform fixtures cover the remaining manifest matrix.
- No abandoned downloader, parser, rule format, host adapter, duplicate command path, temporary compatibility shim, or experimental report field remains in the final diff.
- The active branch is pushed, the existing PR describes the new setup/restart/rule workflow and trust boundaries, and deterministic CI is green.
