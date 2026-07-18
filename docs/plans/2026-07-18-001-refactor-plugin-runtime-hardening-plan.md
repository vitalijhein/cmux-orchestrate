---
title: Plugin Runtime Hardening and Module Boundaries - Plan
type: refactor
date: 2026-07-18
artifact_contract: ce-unified-plan/v1
artifact_readiness: implementation-ready
product_contract_source: ce-plan-bootstrap
execution: code
deepened: 2026-07-18
---

# Plugin Runtime Hardening and Module Boundaries - Plan

## Goal Capsule

- **Objective:** Ship cryptographic byte attestation for the installed plugin cache, collision-free per-launch `corch` profiles, and focused CLI/launcher modules without changing established orchestration behavior.
- **Authority:** The three user-approved improvements outrank implementation convenience. Existing command, output, failure, hook, store-resolution, and release contracts remain authoritative unless this plan names an intentional launcher change.
- **Execution profile:** Deep, security-sensitive refactor. Add red behavioral contracts before changing attestation, profile, or update behavior; characterize CLI compatibility before moving code.
- **Stop conditions:** Stop if the external launcher cannot remain the independent trust anchor, if profile isolation would weaken shrink detection, or if a module extraction requires changing documented CLI behavior outside the named launcher contracts.
- **Tail ownership:** The LFG caller owns review fixes, commit, push, PR refresh, and CI-to-green after the implementation units and verification contract pass.

---

## Product Contract

### Summary

Harden the already-shipped default-off plugin by anchoring the selected cache's runtime bytes in the external `corch` shim, separating durable plugin-enumeration history from unique launch settings, and turning `orch.cli` plus the generated launcher into compatibility facades over focused modules.

### Problem Frame

The current cache preflight proves identity, version, path type, inventory completeness, symlink safety, and executable mode, but it does not prove that the required runtime bytes still match the released artifact. Because `.claude-plugin/runtime.json` lives inside the same mutable cache as the code it describes, adding hashes only to that file would let a coordinated mutation replace both payload and metadata.

Every `corch` invocation also writes the same settings path. Atomic replacement prevents torn JSON but does not isolate two overlapping sessions: a later launch can replace the profile path already passed to an earlier Claude process. A fresh profile per launch would solve that race, but it would erase the current shrink-history guard unless historical enumeration becomes a separately locked artifact.

Finally, `orch/cli.py` combines command handlers, parser registration, dispatch, error adaptation, and auto-export in one 1,610-line module, while `bin/corch-internal` embeds the generated external launcher as a large string beside cache preflight and launch orchestration. The behavior is tested; the boundaries are harder than necessary for future agents to understand and change safely.

### Requirements

#### Cache attestation

- R1. The release runtime inventory records deterministic SHA-256 and byte-length evidence for every required runtime file except the inventory file itself, whose exact bytes are anchored externally.
- R2. A launcher installer run from trusted reviewed release source `S` pins the expected plugin identity, canonical release version, and runtime-inventory SHA-256 into the external `corch` shim; it verifies the Claude-selected cache `C` against those source-owned anchors without executing or importing anything from `C`, and installs the shim only in an operator-controlled path outside Claude-managed/cache-update trees.
- R3. Before executing or importing any cache-owned code, the external shim verifies the selected record, cache root, pinned inventory bytes, every listed file's bytes, path safety, file kind, and executable-mode contract. The stable entrypoint is a single POSIX-shell template with an embedded Python verifier: it execs the absolute real interpreter pinned during trusted installation with `-I -S` before Python code starts, and the verifier invokes `corch-internal` through that same absolute interpreter and flags. Thus `PYTHONPATH`, `.pth`, `sitecustomize`, or `usercustomize` cannot execute cache bytes first.
- R4. Any identity, version, inventory, size, digest, path, symlink, or mode mismatch fails closed before baseline/profile mutation, bootstrap, or Claude execution and directs the operator to reinstall or refresh instead of repairing cache bytes in place.
- R5. Source validation, extracted-archive validation, installed-cache tests, and the stable shim use one canonical inventory contract and prove byte parity for the complete runtime set.

#### Isolated launcher profiles

- R6. Each successful `corch` launch writes a unique owner-only settings file and passes only that immutable path to its Claude child.
- R7. A separate owner-only baseline preserves the last accepted authoritative plugin map under an fd-pinned mode-0600 sibling lock using bounded waiting `flock` semantics: equal or expanded enumerations advance it, shrink refuses without mutation, and `CORCH_ALLOW_PROFILE_SHRINK=1` remains the only intentional replacement path. Contention waits up to the validated `CORCH_PROFILE_LOCK_TIMEOUT_SECONDS` (default 30, range 1-300) and then fails with code 2 rather than racing or waiting forever.
- R8. Concurrent launches cannot observe partial baseline/profile bytes, reuse one launch profile, leak one process's plugin map into another, or expose a replaced baseline without its already durably published unique profile. Successful baseline replacement is the logical commit point; the required second parent-directory fsync confirms baseline durability, and its failure reports an indeterminate committed outcome without rolling either visible file back.
- R9. `CORCH_PROFILE_PATH` remains the customization anchor but becomes a base/stem for the fixed baseline, lock, and unique sibling launch files. Their parent must be a real non-symlink directory owned by the invoking user and not group- or world-writable; the default parent is created mode 0700 and unsafe custom parents fail before mutation. `orch profile write --out` remains the explicit static profile-export surface.
- R10. Launch profiles are not automatically deleted while a Claude process may still depend on them; documentation provides safe, explicit cleanup guidance and removal behavior.

#### Behavior-preserving decomposition

- R11. `orch.cli:main`, `orch.cli.build_parser`, `orch.cli._job_client`, `python -m orch`, `bin/orch`, and all current subcommands retain their flags, defaults, parse errors, exit codes, stdout/stderr, JSON shapes, store resolution, and auto-export behavior.
- R12. `orch/cli.py` becomes a thin composition, error, dispatch, and compatibility boundary over command-family modules with no reverse import cycle.
- R13. `bin/corch-internal` retains only a bounded stdlib pre-import verifier before becoming a thin cache-entry facade over tracked launcher/profile modules, while the external stable shim remains a separate complete, pinned, stdlib-only trust-root verifier.
- R14. The generated shim moves from an embedded multiline program to tracked `scripts/corch-launcher.sh.tmpl`, whose POSIX wrapper contains the stdlib verifier and whose rendered substitutions are restricted to the absolute trusted interpreter plus trusted identity, version, and digest literals.
- R15. Existing compatibility imports and test-established patch seams continue to affect the real call path; structural movement alone does not create a second implementation.
- R16. Every new runtime module/template is covered by package inventory, source/archive validation, compilation, and installed-workflow tests.

### Acceptance Examples

- AE1. Given a valid plugin-list record and unchanged versions, when one byte in a required Python, shell, skill, prompt, schema, manifest, or launcher file changes, then the external shim exits with code 2 before cache-owned Python, a profile write, or Claude execution.
- AE2. Given an attacker changes both one runtime payload and its in-cache digest entry, when the old external shim launches, then the pinned inventory digest still rejects the cache before its marker code can run.
- AE3. Given Claude selects a new plugin version after an update, when the previously installed shim launches, then it rejects the version/digest change with reinstall guidance; after rerunning the installer from trusted source `S`, the new shim accepts only byte-identical cache `C`. If `C` changes payload and inventory together before reinstall, `S` refuses and preserves the old shim.
- AE4. Given two `corch` processes start together with equal or monotonically expanding valid plugin sets, then each Claude child receives a different mode-0600 settings path with its own complete payload and both commits serialize through one durable baseline. A concurrent non-monotonic/shrinking listing follows AE5 instead of being promised success.
- AE5. Given a previous baseline contains plugin X and a concurrent listing omits X, when shrink is not approved, then the shrinking launch fails without changing the baseline or another launch's profile; with the existing opt-in it publishes and directory-fsyncs a unique profile before advancing the baseline under the same lock. Failures or process death before baseline replacement may leave only an unreachable unique-profile orphan. Once replacement succeeds, the new baseline always has its durably published unique profile; a following second directory-fsync failure retains both and reports the outcome as indeterminate rather than rolling back.
- AE6. Given the pre-refactor CLI contract corpus, when the command handlers and parser registrars move behind the facade, then help, representative success and failure paths, JSON output, exception mapping, and post-success auto-export remain byte/semantics compatible.

### Success Criteria

- Cache byte changes that current version/completeness checks miss are rejected at the external trust boundary.
- Parallel `corch` sessions never share a settings artifact and retain fail-closed shrink history.
- `orch/cli.py` holds composition, orchestration policy, and compatibility only; `bin/corch-internal` additionally retains its intentionally bounded stdlib pre-import verifier. Reusable parsing, command, attestation, profile, and launcher mechanics live in focused tested modules.
- The complete source, archive, installed, and GitHub release gate remains deterministic and green.

### Scope Boundaries

#### In scope

- SHA-256/length evidence for the plugin cache's declared runtime files.
- An inventory digest pinned outside the cache by the tracked launcher installer.
- The intentional update-contract change requiring launcher reinstall after every new release.
- Locked enumeration baseline state and persistent unique per-launch settings files.
- `orch.cli` command-family extraction and tracked launcher-template/runtime extraction behind compatibility facades.

#### Deferred to Follow-Up Work

- Public-key release signing, key rotation, transparency logs, or adopting the complete TUF/SLSA protocol family.
- Attesting the prepared dependency environment and `.orch-ready` contents to the plugin release digest.
- Automatic launch-profile garbage collection or active-session liveness tracking.
- A new public `corch verify --json` command; this release verifies automatically on every install and launch.
- Further `cmux-fleet.py` decomposition; its lock/path/atomic backend already lives in `orch/lanes_registry.py`, and its remaining facade exports are compatibility seams.

#### Outside this product's identity

- Claim protection against a malicious local writer racing after successful verification and before process execution.
- A flag, environment variable, or agent action that bypasses or weakens cache attestation.
- Automatic in-place repair, deletion, or rewriting of a cache that fails attestation.
- Replacing atomic CLI primitives with a judgment-heavy workflow command.

---

## Planning Contract

### Key Technical Decisions

- KTD1. **Cryptographic cache evidence replaces metadata-only trust.** The launcher verifies SHA-256 and length for all runtime payloads in addition to identity, version, type, symlink, and mode checks. (session-settled: user-approved — chosen over retaining completeness/version-only cache checks: byte substitution must fail before cache code runs.)
- KTD2. **Every launch owns one settings artifact.** A fixed locked baseline retains shrink history while a unique mode-0600 sibling is the only path passed to that launch's Claude child. (session-settled: user-approved — chosen over continuing to atomically replace one shared settings path: parallel launches must not overwrite one another's activation context.)
- KTD3. **Compatibility facades replace monoliths.** `orch.cli` and `bin/corch-internal` keep their entry points and public/test-established seams while command, parser, launcher, attestation, and profile mechanics move into focused modules. (session-settled: user-approved — chosen over retaining the working monolithic modules: future changes need clear single-owner mechanics without interface churn.)
- KTD4. **Trusted source and selected cache are separate roots.** Runtime inventory schema version 2 contains a sorted digest/length map for every required path except `.claude-plugin/runtime.json`. The installer derives identity, version, inventory digest, and shim template only from trusted reviewed release source `S`, byte-verifies selected cache `C` against them without executing `C`, and renders the external trust-root shim with the raw inventory digest. Installing from an already-untrusted cache provides continuity only, not release authenticity.
- KTD5. **Updates require re-anchoring.** The shim pins identity, canonical version, and inventory digest. It rejects a newly selected release until the tracked installer verifies that cache and atomically replaces the shim, matching the documented update sequence rather than silently following registry metadata.
- KTD6. **Shrink history is transactional state with a named commit point.** After attestation, prepare and fsync a mode-0600 unique profile; under an fd-pinned bounded-wait `flock`, re-read and compare the baseline, publish the unique file with no-clobber semantics, and fsync the parent directory before baseline replacement. Only after that first durability boundary does the transaction fsync the prepared baseline and atomically replace it. Successful baseline replacement is the logical commit point; a second parent-directory fsync confirms its durability. If the first directory fsync fails, the baseline remains unchanged and an unreachable unique orphan may remain. If the second fails, retain both visible files and report an indeterminate committed outcome. Lock release precedes unchanged `execvp`, so successful exec is not part of the cross-file claim.
- KTD7. **Pre-trust duplication is intentional and bounded.** Neither the external shim nor `bin/corch-internal` may import cache helpers before their respective preflight. The external shim contains the complete source-anchored verifier; `bin/corch-internal` retains a small stdlib bootstrap verifier for direct activation, then imports `orch.launcher`. Shared parsing and hashing helpers serve release generation and post-attestation code, while parity tests constrain both standalone boundaries and remove the third duplicate from `orch.profile`.
- KTD8. **Command families own mechanics, the facade owns policy and patch-sensitive dependencies.** Domain modules register their parser subtree beside their handlers and depend on a small shared CLI-support layer. `orch.cli` composes those registrars, injects a facade-owned dependency context/callable for `_job_client`, store resolution, and other observed patch seams, adapts domain errors, and retains auto-export plus compatibility exports. Command modules never import `orch.cli`.

### Assumptions

- The security claim covers accidental or adversarial cache drift present before launch; a concurrently malicious local writer after verification is outside the threat boundary and remains documented as a time-of-check/time-of-use limitation.
- The attested boundary is the plugin cache runtime inventory, not the separately fingerprinted dependency environment.
- `CORCH_PROFILE_PATH` may intentionally change from an exact Claude settings filename to a naming base whose canonical file remains the locked historical baseline and whose unique siblings are launch artifacts.
- Persistent mode-0600 launch profiles are safer than replacing `os.execvp` with a supervising parent solely for cleanup, because the latter would change terminal, signal, and exit semantics.
- No undocumented consumer relies on private implementation names beyond the imports and monkeypatch targets exercised by the repository tests; those observed seams are preserved or forwarded.
- Trusted launcher installation begins from reviewed source/release bytes distinct from the selected Claude cache. A user who runs an installer obtained only from the mutable cache receives continuity checking, not an authenticity claim.
- The authenticated launch contract begins at the operator-controlled stable `corch` shim. Direct execution of cache-owned `bin/corch-internal` retains defense-in-depth completeness checks but cannot claim source-root authenticity after cache code has already started.

### High-Level Technical Design

#### Attestation trust chain

```mermaid
flowchart TB
  S[Trusted reviewed release source S] --> G[Deterministic inventory generation]
  G --> A[Archive and source validation]
  G --> I[Trusted launcher installer]
  C[Claude selected cache C] --> I
  I --> V{C byte-identical to S anchors?}
  V -->|no| FI[Fail closed and preserve old shim]
  V -->|yes| X[External standalone shim with pinned ID version and inventory digest]
  X --> R[Claude plugin-list record and selected cache]
  R --> M{Pinned inventory bytes match?}
  M -->|no| FL[Fail closed before cache execution]
  M -->|yes| H{Every path size digest and mode match?}
  H -->|no| FL
  H -->|yes| E[Exec cache-owned corch-internal]
```

#### Concurrent profile lifecycle

```mermaid
sequenceDiagram
  participant A as corch launch A
  participant B as corch launch B
  participant L as Baseline lock
  participant P as Unique profiles
  participant C as Claude children
  A->>P: prepare and fsync profile A
  B->>P: prepare and fsync profile B
  A->>L: bounded-wait flock and compare accepted plugin map
  B->>L: wait
  A->>P: no-clobber publish profile A
  A->>P: fsync parent for profile A
  A->>L: atomically replace baseline (commit), fsync parent
  L-->>A: unlock
  A->>C: exec with profile A
  L-->>B: lock and compare updated baseline
  B->>P: no-clobber publish distinct profile B
  B->>P: fsync parent for profile B
  B->>L: replace baseline (commit), fsync parent, unlock
  B->>C: exec with profile B
```

#### Module ownership

```mermaid
flowchart TB
  E[orch.cli facade and dependency context] --> Q[Command-family registrars and handlers]
  E --> Z[Error adaptation and auto-export]
  N[bin corch-internal stdlib bootstrap facade] --> L[Launcher orchestration]
  L --> R[Plugin registry]
  L --> P[Profile state]
  R --> A[Runtime attestation]
  P --> D[Private-file primitives]
  A --> D
  R --> K[Launcher contracts and types]
  P --> K
  S[Trusted source installer] --> T[Tracked shim renderer]
  T --> X[Standalone external shim]
  V[Package validator] --> A
  X -. parity tests only .-> A
  N -. parity tests only .-> A
```

### Sequencing

Establish U1's red and characterization contracts first. U2 defines schema, generator, check mechanics, leaf attestation contracts, and the tracked shim template before U3 can pin and render them; U3 creates the launcher orchestration modules. U3-U5 must regenerate then check inventory evidence after every shipped runtime-file change. U3 establishes the independent trust boundary before U4 mutates profile state. U5 is deliberately last among code units so its mechanical movement occurs only after the new security and concurrency behavior is green. U6 performs check-only package/documentation parity and the installed workflow.

### System-Wide Impact

- **Agent context:** Cache tampering can no longer change skills, prompts, hooks, schemas, or Python behavior without launcher refusal; every Claude child receives the exact authoritative plugin map accepted for that launch.
- **Trust boundary:** The stable shim outside the versioned cache becomes the first code allowed to trust cache bytes. Cache-owned preflight remains defense in depth, not the root of trust.
- **Persistent state:** The former shared profile becomes the durable shrink baseline. Unique launch files accumulate until explicit cleanup; all are owner-only and must never be rewritten for another session.
- **Compatibility:** `orch` command behavior, JSON contracts, hook integration, `python -m orch`, installed wrappers, and explicit static profile export remain unchanged. The launcher update and `CORCH_PROFILE_PATH` contracts change only as named above.
- **Release operations:** Every runtime-byte change regenerates inventory evidence, requires the canonical version/release gate, and requires reinstalling the external shim after plugin update.

### Risks and Mitigations

- **False attestation from a mutable manifest:** Pin the raw manifest digest into the external shim and verify it before trusting its file map.
- **Impossible inventory self-hash:** Exclude only the inventory itself from its internal digest map; require the external pin and exact key equality for all other required paths.
- **TOCTOU over cache files:** Keep the claim limited to pre-launch drift, validate real non-symlink regular files, and exec immediately after verification without claiming protection from an active local adversary.
- **Shrink-guard regression:** Separate baseline history from launch files and make the entire comparison/update transaction lock-owned.
- **Profile cleanup harming a live session:** Preserve `os.execvp`, retain unique files, document explicit cleanup, and defer automatic garbage collection until liveness can be proven.
- **Launcher-template drift:** Compile/render the tracked template in tests, constrain substitutions to literals, and require inventory/package coverage for the template.
- **Installer re-anchors a compromised cache:** Derive every anchor and template byte from trusted source `S`, verify cache `C` without importing or executing it, and preserve the previous shim on refusal.
- **Trust-root co-mutation:** Install the stable shim only in an operator-controlled path outside Claude-managed/cache-update trees, and reject source/cache paths that collapse those roots.
- **Python startup bypasses verification:** Render one POSIX wrapper that execs the installer-pinned absolute interpreter with `-I -S`, feed it the embedded verifier, use the same interpreter/flags for the verified internal handoff, and marker-test `PYTHONPATH`, `.pth`, and customization modules.
- **Unsafe custom profile parent:** Require user ownership, non-symlink directory identity, and no group/world write before opening baseline, lock, or unique siblings.
- **Cross-file atomicity overclaim:** Define successful baseline replacement as logical commit, retain both visible files on later fsync uncertainty, fault-inject every boundary, and permit only unreachable orphan profiles before replacement.
- **CLI extraction breaks patches or error semantics:** Characterize the parser/output surface first, keep forwarding exports, and move command families incrementally with focused and full-suite gates.
- **Inventory maintenance errors:** Provide deterministic generation, exact source/archive parity validation, and fail when a runtime path or digest key is missing, extra, malformed, or stale.

### Sources and Research

- Existing package contract and deferred risks: `docs/plans/2026-07-17-002-refactor-orch-plugin-packaging-plan.md`.
- Current cache/profile/launcher seams: `orch/profile.py`, `bin/corch-internal`, `.claude-plugin/runtime.json`, `scripts/validate-plugin-package.py`, `orch/tests/test_corch_launcher.py`, and `orch/tests/test_profile.py`.
- Current CLI and compatibility seams: `orch/cli.py`, `orch/tests/test_plugin_package.py`, `orch/tests/test_jobs.py`, and `orch/tests/test_cmux_fleet_lanes.py`.
- SHA-256 message digests and change detection: [NIST FIPS 180-4](https://csrc.nist.gov/pubs/fips/180-4/upd1/final).
- Efficient stdlib file hashing for Python 3.12: [Python `hashlib` documentation](https://docs.python.org/3.12/library/hashlib.html#file-hashing).
- Trust-root and target-hash separation that informed the external-pin design: [The Update Framework specification](https://theupdateframework.github.io/specification/v1.0.26/).
- Secure unique temporary-file behavior and cleanup limitations: [Python `tempfile` documentation](https://docs.python.org/3.12/library/tempfile.html).

---

## Output Structure

```text
orch/
  cli.py
  commands/
    __init__.py
    common.py
    configuration_bindings.py
    dispatch_read_models.py
    evidence_jobs_stages.py
    hooks.py
    reconstruction.py
    store_graph.py
  launcher_contract.py
  private_files.py
  launcher.py
  plugin_registry.py
  profile.py
  profile_store.py
  runtime_attestation.py
scripts/
  corch-launcher.sh.tmpl
  generate-runtime-inventory.py
```

The launcher dependency direction is `launcher_contract/private_files <- runtime_attestation <- plugin_registry <- launcher` and `launcher_contract/private_files <- profile_store <- launcher`; `profile` re-exports compatible contract/registry/store names and never imports `launcher`. `orch.lanes_registry` is a pattern source, not a launcher dependency. Command ownership is exhaustive: `store_graph` owns store and graph lifecycle verbs; `evidence_jobs_stages` owns evidence, jobs, gates, and stages; `dispatch_read_models` owns dispatch plus read-model/status surfaces; `configuration_bindings` owns configuration and binding verbs; `hooks` owns hook verbs; `reconstruction` owns reconstruct/replay verbs. `commands/common.py` contains parser helpers and store-resolution plumbing only—no handlers, policy, output formatting, or catch-all utilities. Tiny families may merge only when the resulting module still has one named domain; no `execution.py` or `operations.py` catch-all is allowed.

---

## Implementation Units

### U1. Pin behavioral and compatibility contracts

- **Goal:** Establish red proof for the new security/concurrency behavior and characterization proof for interfaces that must survive structural movement.
- **Requirements:** R1-R16; AE1-AE6; KTD1-KTD8.
- **Dependencies:** None.
- **Files:** `orch/tests/test_corch_launcher.py`, `orch/tests/test_profile.py`, `orch/tests/test_plugin_package.py`, `orch/tests/test_installed_workflow.py`, `orch/tests/test_cli_contracts.py`.
- **Approach:** Extend subprocess helpers so tests can distinguish external-shim work from cache-owned imports and Claude execution. Snapshot the parser/help tree and representative success, JSON, parse-error, domain-error, and auto-export outcomes through `orch.cli.main` rather than internal handler calls. Inventory exact compatibility symbols and prove that patching `orch.cli._job_client` before parsing a real jobs command still controls the executed call path.
- **Execution note:** Add failing contracts for byte tampering, coordinated manifest tampering, old-shim/new-cache refusal, unique concurrent profiles, and locked shrink behavior before implementation. Characterization assertions for unchanged CLI behavior should pass before and after extraction.
- **Patterns to follow:** Temporary fake Claude/cache roots in `orch/tests/test_corch_launcher.py`; archive and entrypoint checks in `orch/tests/test_plugin_package.py`; shared CLI invocation helpers in `orch/tests/e2e_helpers.py`.
- **Test scenarios:**
  - Covers AE1. One-byte mutations across Python, shell, prompt, skill, schema, manifest, and executable classes all fail before a cache-import marker or Claude marker appears.
  - Covers AE2. A payload and its in-cache digest are changed together; the unchanged external shim still refuses on the pinned inventory digest.
  - Covers AE3. The current auto-follow test becomes refusal with an old shim and success after atomic launcher reinstall.
  - Covers AE4-AE5. Barrier-started launches receive different settings paths, serialize baseline updates, and preserve bytes on unapproved shrink.
  - Covers AE6. The complete parser/help tree plus representative success/failure/JSON/auto-export contracts are identical across the refactor.
  - Existing `orch.cli._job_client`, profile APIs, and installed entrypoints remain importable; fresh-process imports and facade monkeypatches affect registered handlers rather than detached aliases.
- **Verification:** The new behavior tests fail for the expected missing attestation/profile-isolation reasons, while the characterization corpus passes on the current implementation.

### U2. Generate and validate canonical runtime byte evidence

- **Goal:** Upgrade the runtime inventory to a deterministic byte-evidence contract shared by source, archive, and installed validation.
- **Requirements:** R1, R3-R5, R16; AE1-AE2; KTD4, KTD7.
- **Dependencies:** U1.
- **Files:** `.claude-plugin/runtime.json`, `orch/launcher_contract.py`, `orch/private_files.py`, `orch/runtime_attestation.py`, `scripts/corch-launcher.sh.tmpl`, `scripts/generate-runtime-inventory.py`, `scripts/validate-plugin-package.py`, `orch/tests/test_plugin_package.py`, `orch/tests/test_corch_launcher.py`.
- **Approach:** Define schema version 2 with the existing unique required/executable sets plus a sorted exact digest/length record for every required path except the inventory itself. Establish leaf contract/private-file ownership and the tracked shim template here so later code units do not invent incompatible roots. Keep path-kind, symlink, mode, and sentinel checks independent. Generation rewrites only canonical inventory fields; validation is check-only, reports drift, and never repairs source, archive, CI, or an installed cache. U3-U5 regenerate intentionally after runtime changes, then run the validator to prove the tracked result is current.
- **Patterns to follow:** Length-prefixed SHA-256 fingerprinting in `scripts/bootstrap-venv.sh`; tracked/archive candidate enumeration and typed validation accumulation in `scripts/validate-plugin-package.py`.
- **Test scenarios:**
  - Generation is deterministic across repeated source and extracted-archive runs.
  - Every required non-inventory path has exactly one lowercase 64-hex SHA-256 and exact non-negative byte length; missing, extra, duplicate, malformed, or Boolean length values fail.
  - Changing one runtime byte without regeneration fails source/archive validation; regeneration changes only the expected inventory evidence.
  - The inventory remains required and externally hashable without carrying an impossible self-digest.
  - New command/launcher modules and the tracked template cannot ship without required-file and digest evidence; CI detects stale generated bytes instead of silently rewriting them.
- **Verification:** Source and clean-archive validators compute the same inventory digest and accept only byte-identical runtime sets.

### U3. Extract and harden the launcher trust boundary

- **Goal:** Make the stable external shim independently authenticate the selected cache before cache-owned execution and move launcher mechanics behind a thin internal facade.
- **Requirements:** R2-R5, R13-R16; AE1-AE3; KTD4-KTD5, KTD7.
- **Dependencies:** U2.
- **Files:** `.claude-plugin/runtime.json`, `scripts/corch-launcher.sh.tmpl`, `bin/corch-internal`, `orch/launcher_contract.py`, `orch/private_files.py`, `orch/launcher.py`, `orch/plugin_registry.py`, `orch/profile.py`, `orch/runtime_attestation.py`, `scripts/install-corch-launcher.sh`, `orch/tests/test_corch_launcher.py`, `orch/tests/test_installed_workflow.py`.
- **Approach:** Run installation from trusted reviewed release source `S`; resolve the chosen trusted Python interpreter to a real absolute path, derive template, identity, version, and inventory digest only from `S`, byte-verify selected cache `C` without importing or executing it, then atomically render one POSIX shim to an operator-controlled path outside Claude-managed/cache-update trees. That wrapper execs the pinned interpreter as `-I -S -` and supplies its embedded stdlib verifier; after complete attestation the verifier invokes `bin/corch-internal` with the same absolute interpreter and `-I -S`, not the file's shebang. `bin/corch-internal` preserves a bounded stdlib bootstrap verifier for direct activation before importing `orch.launcher`; after that boundary it delegates launch behavior and retains compatible help, error formatting, and exit semantics. Parity tests bind the two intentionally standalone verifiers to the canonical schema without creating a runtime import edge.
- **Patterns to follow:** Atomic mode-0755 promotion in `orch.profile._atomic_write_text`; pre-import root validation in the current `bin/corch-internal`; fail-closed listing diagnostics in `orch.profile.load_claude_listing`.
- **Test scenarios:**
  - The rendered shim compiles and contains only expected literal substitutions; malformed template state fails installation without replacing an existing shim.
  - Covers AE1-AE2. File and coordinated inventory tampering are rejected before cache Python, profile state, bootstrap, or Claude.
  - Path traversal, symlinked roots/files, wrong executable modes, missing files, duplicate registry records, enabled plugin state, non-UTF-8 listing output, and timeout failures retain typed code-2 refusal.
  - Covers AE3. A version or digest change requires reinstall; a failed reinstall preserves the last valid shim.
  - A coordinated payload-plus-inventory mutation in `C` before reinstall is rejected by anchors from `S`, with no cache execution and no replacement of the old shim.
  - Direct activation overrides remain rejected and cannot bypass attestation.
  - Untracked `sitecustomize.py`, `usercustomize.py`, `.pth`, and `PYTHONPATH` marker payloads cannot execute before or during the external and internal preflight sequence.
- **Verification:** Launcher subprocess tests prove ordering with marker files, and the clean installed workflow launches only after the external trust check completes.

### U4. Separate shrink history from per-launch profiles

- **Goal:** Give each `corch` process an isolated settings file without weakening authoritative enumeration or process semantics.
- **Requirements:** R6-R10, R13, R15; AE4-AE5; KTD2, KTD6.
- **Dependencies:** U3.
- **Files:** `.claude-plugin/runtime.json`, `orch/profile.py`, `orch/profile_store.py`, `orch/private_files.py`, `orch/launcher.py`, `bin/corch-internal`, `README.md`, `orch/tests/test_profile.py`, `orch/tests/test_corch_launcher.py`, `orch/tests/test_installed_workflow.py`.
- **Approach:** Preserve `orch.profile` as a compatibility facade. First extract one pure normalized-listing-to-profile-payload state machine shared by the compatibility static writer and the launch transaction. Put baseline locking/comparison/publication and unique settings creation in a focused profile-state module over owner-mode private-file primitives. `CORCH_PROFILE_PATH` itself remains the baseline anchor; the lock and immutable unique files are siblings, and the baseline is never passed as `--settings`. Pin the parent directory fd after enforcing real-directory, invoking-user ownership, and non-group/world-writable mode. After attestation, prepare/fsync the unique file, then acquire a mode-0600 sibling `fcntl.flock(LOCK_EX)` with validated 30-second default bounded wait; under that lock re-read/compare, no-clobber publish the unique profile, and fsync the parent directory. Only after that succeeds, fsync the prepared baseline and atomically replace it as the logical commit, then fsync the parent a second time and release. A first-fsync failure leaves baseline unchanged and may retain an unreachable orphan; a second-fsync failure reports an indeterminate committed outcome and never removes the unique profile. Keep `os.execvp` unchanged.
- **Patterns to follow:** Unique same-directory temporary files plus fsync/replace in `orch/profile.py`; lock ownership and stale-safe atomic publication in `orch/lanes_registry.py`; unchanged-byte failure tests in configuration writers.
- **Test scenarios:**
  - Covers AE4. Two barrier-started launches with equal or monotonically expanding valid listings both succeed with different complete settings files and no cross-content; a non-monotonic pair deterministically routes the shrinking contender through AE5.
  - Covers AE5. Equal/superset/shrink listings follow the locked baseline state machine; only `CORCH_ALLOW_PROFILE_SHRINK=1` changes a shrinking baseline.
  - Baseline and profile files are owner-only; no partial JSON becomes visible after exceptions or interrupted writes.
  - The second delayed holder waits and succeeds; a holder exceeding `CORCH_PROFILE_LOCK_TIMEOUT_SECONDS` fails code 2 without mutation. `orch.lanes_registry` supplies path-safety patterns only, not contention semantics.
  - Fault injection before unique publication, at the first parent-directory fsync, at baseline replacement, at the second parent-directory fsync, and at lock release proves that every visible new baseline has a durably published unique profile; post-commit fsync uncertainty retains both, while a pre-replacement orphan is owner-only, unreachable, and cleanup-safe.
  - Custom `CORCH_PROFILE_PATH` places baseline, lock, and unique siblings in the intended directory without reusing the exact baseline as `--settings`.
  - A symlinked, foreign-owned, or group/world-writable custom parent is rejected before publication or Claude execution; the default parent is created mode 0700.
  - `orch profile write --out` retains its current explicit static output behavior and shrink diagnostics.
- **Verification:** Unit and subprocess concurrency tests prove isolated paths, locked history, permission posture, and preserved exec arguments.

### U5. Decompose the orchestration CLI behind stable facades

- **Goal:** Reduce `orch/cli.py` to composition and compatibility responsibilities while preserving every documented and tested command contract.
- **Requirements:** R11-R12, R15-R16; AE6; KTD3, KTD8.
- **Dependencies:** U1, U4.
- **Files:** `.claude-plugin/runtime.json`, `orch/cli.py`, `orch/commands/__init__.py`, `orch/commands/common.py`, `orch/commands/configuration_bindings.py`, `orch/commands/dispatch_read_models.py`, `orch/commands/evidence_jobs_stages.py`, `orch/commands/hooks.py`, `orch/commands/reconstruction.py`, `orch/commands/store_graph.py`, `orch/tests/test_cli_contracts.py`, `orch/tests/test_jobs.py`, `orch/tests/test_plugin_package.py`, and existing command-focused `orch/tests/test_*.py` files.
- **Approach:** Move every top-level verb according to the Output Structure's ownership table, keeping each handler with its parser registrar. Keep `commands/common.py` limited to parser helpers and store-resolution plumbing. Retain facade exports for `build_parser`, `_job_client`, and every observed compatibility name; build a facade-owned dependency context/callable whose lookups occur at command execution so monkeypatching the facade still affects parsed handlers. Leave top-level exception adaptation and auto-export in `orch.cli`, and prohibit command-module imports back into the facade.
- **Execution note:** Move one command family at a time and run its focused tests plus the characterization corpus before continuing. Treat unexpected behavior changes as extraction defects, not opportunities to redesign the CLI.
- **Patterns to follow:** Domain-specific service modules already called by `orch.cli`; the thin `orch.__main__` entrypoint; the code-structure-cleanup rule that reusable mechanics move out while calling policy stays at the boundary.
- **Test scenarios:**
  - Covers AE6. Parser/help, argument defaults, parse failures, domain failures, JSON/text output, and exit codes remain compatible for every command family.
  - `_job_client` and other test-established facade imports still route to the extracted implementation; a real parsed jobs command observes a post-import monkeypatch on `orch.cli._job_client`.
  - Store precedence and absent/parked/resolved/broken behavior remain identical for all store-consuming commands.
  - Successful mutating commands retain their existing auto-export classification, destination, and failure handling; non-exporting commands remain non-exporting.
  - Fresh-process imports, handler identity, and parser registration prove extracted command modules have no import cycle back through `orch.cli`, no duplicate handler implementation, and no second catch-all monolith.
- **Verification:** Focused family tests, the CLI contract corpus, import/compile checks, and the full test suite pass after every extraction stage.

### U6. Close documentation, packaging, and installed-release parity

- **Goal:** Make the new trust, update, profile, and module contracts accurate and reproducible across every shipped surface.
- **Requirements:** R4-R5, R9-R10, R14, R16; AE1-AE6.
- **Dependencies:** U2-U5.
- **Files:** `README.md`, `.claude-plugin/runtime.json`, `scripts/validate-plugin-package.py`, `.github/workflows/validate.yml`, `orch/tests/test_plugin_package.py`, `orch/tests/test_installed_workflow.py`.
- **Approach:** Replace the transparent-cache-update claim with pinned-release/reinstall behavior, document trusted-source installation plus `CORCH_PROFILE_PATH` baseline/sibling semantics and persistent profile cleanup, and make CI check previously generated inventory evidence before source/archive/installed gates. Keep real user/Claude state out of all tests. Assert distribution-specific surfaces: the plugin archive includes the launcher template and all runtime files, while the Hatch wheel includes the intended `orch/*` modules and need not contain plugin-only templates.
- **Patterns to follow:** Clean `git archive` validation and fake-installed workflow in the existing release pipeline; path-specific repair guidance in README; version/tag gates in the package validator.
- **Test scenarios:**
  - README install, update, launch, cleanup, and removal commands match the actual launcher/profile behavior and tracked command surfaces.
  - A clean plugin archive contains the tracked launcher template and all runtime assets; the built wheel contains the intended Python modules. Neither contains developer/cache state or assets belonging only to the other distribution.
  - The installed workflow proves trusted install, attested launch, unique profile use, lifecycle completion, and fail-closed tamper handling entirely under temporary roots.
  - CI fails when inventory evidence is stale, a runtime path is omitted, the canonical version is not advanced for packaged runtime changes, or the archive differs from source expectations.
- **Verification:** All narrow, full-suite, source, archive, strict manifest, build, and installed-workflow gates pass from a clean tree.

---

## Verification Contract

| Gate | Applies to | Required outcome |
|---|---|---|
| Red behavior contracts | U1-U4 | New attestation, update-refusal, and concurrent-profile tests fail for the intended missing behavior before implementation and pass afterward. |
| CLI characterization and focused tests | U1, U5 | Parser/help, facade imports, command families, output/error contracts, and auto-export behavior remain compatible. |
| `uv lock --check` | U2-U6 | Dependency lock metadata remains consistent. |
| `.venv/bin/python -m pytest orch/tests/ -q` | All units | The complete repository suite passes with no unexpected skips or cross-test state leakage. |
| Source package validation | U2-U6 | The live tracked tree has canonical schema-v2 inventory evidence, valid manifests/skills/schemas, version parity, and no developer state. |
| Extracted archive validation | U2-U6 | A real `git archive` validates independently and has byte-identical attestation evidence. |
| Strict Claude plugin validation | U3, U6 | The plugin manifest remains host-valid after new runtime assets and entrypoint changes. |
| POSIX shell syntax and Python compilation | U2-U6 | All tracked shell launchers parse, and all Python modules plus the rendered external shim compile. |
| Clean installed workflow | U3, U4, U6 | A temporary installation proves external trust anchoring, unique profiles, bootstrap/lifecycle behavior, and tamper refusal without real HOME, Claude, or cmux state. |
| Build artifact validation | U2-U6 | Wheel and source distribution build successfully and contain the intended Python/runtime surfaces. |
| `git diff --check` | All units | No whitespace or conflict-marker errors remain. |

---

## Definition of Done

- U1's red tests demonstrate the prior attestation, update, and concurrent-profile gaps, and the unchanged CLI characterization corpus is green.
- U2 produces deterministic schema-v2 runtime evidence with exact source/archive parity and no self-hash ambiguity.
- U3 refuses all tested cache-byte drift before cache-owned execution and requires atomic shim reinstall for a new release.
- U4 gives every launch a unique owner-only settings path while the locked baseline preserves the current shrink contract.
- U5 leaves `orch.cli` and `bin/corch-internal` as clear compatibility facades with one implementation for each extracted mechanic and no reverse cycles.
- U6 aligns README, runtime inventory, validator, installed workflow, and CI with the shipped behavior.
- All Verification Contract gates pass from a clean tree, including the complete pytest suite and real extracted archive.
- The final diff contains no abandoned prototypes, duplicate handlers, stale embedded launcher source, obsolete transparent-update claims, or untracked generated artifacts.
- Review leaves no unresolved P0/P1 finding; any lower-priority residual is made durable through the LFG residual workflow.
