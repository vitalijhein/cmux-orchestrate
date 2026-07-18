---
title: Launcher Path and Profile Lifecycle Hardening - Plan
type: refactor
date: 2026-07-18
artifact_contract: ce-unified-plan/v1
artifact_readiness: implementation-ready
product_contract_source: ce-plan-bootstrap
execution: code
---

# Launcher Path and Profile Lifecycle Hardening - Plan

## Goal Capsule

- **Objective:** Close the three remaining launcher/profile hardening gaps without changing default-off activation or ordinary Claude argument forwarding.
- **Authority:** The user's requested hardenings override the earlier PR follow-up deferral; repository release gates and fail-closed trust rules remain binding.
- **Execution profile:** Security-sensitive, test-first changes to the stdlib-only pre-activation path.
- **Stop conditions:** Stop if Python 3.12 on supported Unix hosts cannot provide the required descriptor-relative operations, or if active-profile identity cannot be protected without changing Claude's settings contract.
- **Tail ownership:** Update existing PR #1, remove completed follow-ups from its body, and watch deterministic release gates to green.

---

## Product Contract

### Summary

The launcher and profile store will resolve custom paths through pinned directory descriptors, report whether a failed atomic write committed, and reclaim inactive per-launch profiles while preserving every profile held by a live launched process.

### Problem Frame

Leaf and final-parent checks do not prevent a writable or replaceable ancestor from rebinding a custom launcher, interpreter, or profile path during validation and publication. A generic failure after atomic replacement also leaves operators unable to tell whether the installed shim changed. Publish-once profiles eliminate cross-launch mutation but accumulate indefinitely because no lifecycle signal distinguishes active artifacts from abandoned ones.

### Requirements

#### Path trust and publication

- R1. Every custom launcher and profile path must be resolved component-by-component from a pinned root descriptor without following symlinks; interpreter symlinks must be read fd-relatively and their target chain must be revalidated from the pinned root.
- R2. Every created directory and published file must be addressed relative to the pinned parent descriptor after validation.
- R3. Relative profile paths must retain their historical current-working-directory meaning by normalizing to an absolute lexical path before descriptor traversal.
- R4. Trusted ancestors must be real directories owned by the current user or root and not writable by untrusted principals; root-owned sticky temporary roots remain valid traversal anchors.

#### Atomic outcome precision

- R5. Atomic publication must distinguish failure before replacement from failure after replacement but before confirmed directory durability.
- R6. Launcher-facing errors must state whether the old launcher is unchanged or the new launcher is committed with durability unconfirmed.

#### Profile lifecycle

- R7. A launched Claude process must retain a kernel-backed lease on its exact profile across exec.
- R8. Cleanup must never remove a leased profile and must not use PID liveness as its authority.
- R9. Explicit cleanup must provide deterministic, bounded-batch reclamation of inactive artifacts, while dry-run must report the same candidates without deleting them; cleanup never runs automatically.
- R10. Malformed names in the reserved launch-profile namespace, symlinked files, non-owner files, and non-private matching candidates must fail closed with an explicit diagnostic; unrelated names are ignored and cleanup must never traverse outside the pinned profile directory.

#### Release compatibility

- R11. Existing launcher installation, activation suppression, shrink guard, plugin selection, compatibility exports, and help behavior must remain characterized.
- R12. Runtime manifests, inventory, docs, source/archive/wheel/sdist validation, and the canonical version must move together.

### Acceptance Examples

- AE1. Given a custom profile path below a replaceable ancestor, when launch preparation walks the path, then it refuses before creating or replacing any state.
- AE2. Given replacement succeeds and the parent-directory fsync fails, when launcher installation returns, then the error says the new shim was committed but durability is unconfirmed.
- AE3. Given an old profile whose inherited lease is still held by a live process, when explicit cleanup runs, then the profile remains.
- AE4. Given an unlocked stale profile and dry-run mode, when cleanup runs, then the candidate is reported and remains byte-for-byte present.
- AE5. Given two concurrent launches and cleanup, when both exec handoffs occur, then each child retains its own profile and neither live profile is deleted.
- AE6. Given cleanup deletes one or more profiles and a later unlink or parent fsync fails, when the command returns, then its typed error lists the removed paths and says whether deletion durability was confirmed.

### Scope Boundaries

In scope are custom-path traversal, fd-relative file publication, typed commit-state errors, inherited profile leases, explicit bounded cleanup and dry-run discovery, tests, docs, release metadata, and PR description cleanup.

#### Deferred to Follow-Up Work

- Public-key release signing and same-user adversarial mutation after activation remain outside this change.
- Automatic profile garbage collection remains deferred; cleanup is an explicit operator action so launch availability never depends on maintenance success.
- Further decomposition of unrelated scheduler-oracle CLI modules remains outside this change.

---

## Planning Contract

### Key Technical Decisions

- KTD1. Walk and open every path component with descriptor-relative no-follow operations, read required interpreter symlinks fd-relatively and restart validation from the pinned root, then keep the final parent descriptor open through publication. (session-settled: user-directed — chosen over leaf and final-parent-only checks: replaceable ancestors otherwise rebind pre-activation trust anchors.)
- KTD2. Represent atomic publication failure with an explicit committed flag and map it to operator-facing launcher/profile errors. (session-settled: user-directed — chosen over raw or generic OSError propagation: operators must know whether the stable shim changed.)
- KTD3. Hold an advisory lock on the published launch-profile inode in an inheritable descriptor across exec; cleanup decides liveness by non-blocking lock acquisition. (session-settled: user-directed — chosen over indefinite retention and PID-only cleanup: kernel-held ownership survives exec and avoids PID-reuse ambiguity.)
- KTD4. Explicit cleanup removes at most 256 unlocked profiles older than the 24-hour retention boundary per invocation and runs under the existing profile transaction lock; dry-run uses the identical classifier and normal launch never triggers cleanup.
- KTD5. The security boundary excludes another process running as the same user from deliberate mutation, matching the existing cache-attestation threat model; it does protect against symlink/ancestor substitution and untrusted group/world writers.

### Assumptions

- Supported launcher hosts are Unix systems exposing Python 3.12 descriptor-relative filesystem operations and advisory flock semantics.
- Root-owned sticky temporary directories are safe traversal anchors only when every descendant below them is descriptor-pinned and the final private directory is current-user-owned and mode-private.
- A bounded default retention period is preferable to retaining a fixed number because it preserves recent forensic artifacts while giving explicit cleanup a deterministic reclamation boundary.

### High-Level Technical Design

| Path-publication state | Transition | Outcome |
|---|---|---|
| Lexical absolute path | Open root, then each component with no-follow directory operations | Every ancestor inode is pinned and validated. |
| Pinned final parent | Create, write, chmod, and fsync a temporary by directory fd | No pathname lookup can redirect preparation. |
| Prepared temporary | Atomic descriptor-relative replace | Target is committed. |
| Committed target | Parent-directory fsync | Durable success, or committed with durability unconfirmed. |

| Profile lifecycle state | Authority | Cleanup behavior |
|---|---|---|
| Published and leased | Inherited open-file lock | Never remove. |
| Inactive and recent | Lock can be acquired; age below retention | Retain. |
| Inactive and stale | Lock can be acquired; age beyond retention | Report in dry-run or unlink by directory fd. |
| Unsafe candidate | Symlink or wrong owner/mode | Never follow or delete; diagnose. |
| Malformed reserved entry | Name starts with the baseline launch prefix but violates the exact grammar | Refuse cleanup with a diagnostic. |
| Unrelated entry | Name outside the reserved launch-profile namespace | Ignore without opening. |

### Sequencing

Descriptor-safe primitives and commit-state errors land first, profile publication adopts them second, lifecycle cleanup builds on the exact published inode third, and launcher/docs/release parity close the work last.

### System-Wide Impact

The change affects the external stable shim, interpreter trust anchor, settings path handed to Claude, profile history transaction, inherited process descriptors, package inventory, and release version. It does not change orchestration enablement or the set of plugins selected for a launch.

### Risks and Mitigations

- **Platform feature variance:** Check required descriptor APIs once and refuse clearly rather than falling back to pathname publication.
- **Descriptor leak:** Make only the lease descriptor inheritable; all directory and transaction descriptors remain close-on-exec and are closed on every failure path.
- **Cleanup race:** Acquire the existing transaction lock, open candidates without following symlinks, and delete only by pinned directory descriptor after successful non-blocking lease acquisition.
- **Post-commit ambiguity:** Preserve the committed outcome in the typed exception even when cleanup of a temporary artifact also fails; profile cleanup likewise reports removed paths and whether its directory fsync succeeded.

### Sources and Research

- Python 3.12 documents descriptor-relative paths, no-follow support, non-inheritable default descriptors, and atomic descriptor-relative replacement.
- POSIX specifies renameat as the race-resistant directory-relative form and notes that rename durability can require directory fsync.
- Advisory locks associated with open files survive exec on supported Unix hosts, providing the lifecycle signal without PID inference.
- Existing descriptor-relative patterns in orch/lanes_registry.py and failure-injection tests in orch/tests/test_profile.py are the local implementation precedents.

---

## Implementation Units

### U1. Descriptor-pinned path and atomic-publication primitives

- **Goal:** Provide one stdlib-only owner for full ancestor validation, fd-relative preparation/replacement, and committed-state errors.
- **Requirements:** R1-R6; KTD1, KTD2, KTD5.
- **Dependencies:** None.
- **Files:** orch/private_files.py, orch/launcher_contract.py, orch/tests/test_private_files.py.
- **Approach:** Normalize relative inputs without resolving symlinks, traverse from root with no-follow directory opens, validate each opened inode, and publish names only through the pinned final descriptor.
- **Patterns to follow:** Descriptor-relative creation, replacement, unlink, and fsync in orch/lanes_registry.py.
- **Test scenarios:** Reject symlink and writable ancestors; accept root sticky temp anchors with private descendants; preserve relative-path semantics; prove ancestor swap attempts cannot redirect the target; inject write, file-fsync, replace, and parent-fsync failures and assert committed state.
- **Verification:** No mutation occurs before a trusted parent is pinned, and every failure identifies the commit boundary.

### U2. Profile publication on pinned descriptors

- **Goal:** Remove remaining pathname temp/link/replace operations from the launch-profile transaction.
- **Requirements:** R1-R5, R10-R11; KTD1, KTD2.
- **Dependencies:** U1.
- **Files:** orch/profile_store.py, orch/profile.py, orch/tests/test_profile.py.
- **Approach:** Prepare unique and baseline bytes by directory fd, retain rollback behavior before baseline commit, and preserve committed profile state after a failed durability confirmation.
- **Execution note:** Extend the existing fault-injection coverage before replacing the transaction mechanics.
- **Test scenarios:** Equal concurrent launches remain isolated; precommit failure removes the unpublished/unique candidate; postcommit fsync failure retains committed baseline and unique profile; relative profile paths work; unsafe ancestor and symlink races refuse.
- **Verification:** The transaction contains no post-validation pathname mutation and existing profile compatibility imports remain stable.

### U3. Lease-backed profile lifecycle and cleanup

- **Goal:** Protect live profiles across exec and reclaim only inactive stale artifacts.
- **Requirements:** R7-R10; KTD3, KTD4.
- **Dependencies:** U2.
- **Files:** orch/profile_store.py, orch/launcher.py, orch/tests/test_profile.py, orch/tests/test_corch_launcher.py.
- **Approach:** Open and lock the published profile inode, mark only that descriptor inheritable, classify candidates under the transaction lock, and expose explicit cleanup plus dry-run through reserved corch controls.
- **Test scenarios:** An inherited lease survives exec; live old profiles survive cleanup; unlocked stale profiles are reported by dry-run and deleted by real cleanup; recent inactive profiles remain; symlink/non-private candidates are never followed; exec failure closes the lease and removes its new profile; concurrent launch/cleanup preserves both live settings files.
- **Verification:** Cleanup decisions are identical between dry-run and apply except for unlinking, and explicit apply removes at most one bounded batch of stale inactive profiles per invocation.

### U4. Launcher integration and precise operator errors

- **Goal:** Apply ancestor pinning to interpreter and install targets and surface atomic commit state.
- **Requirements:** R1-R6, R11; KTD1, KTD2.
- **Dependencies:** U1, U3.
- **Files:** orch/launcher.py, scripts/corch-launcher.sh.tmpl, orch/tests/test_corch_launcher.py.
- **Approach:** Validate the interpreter's complete ancestor chain, install through the pinned target descriptor, hold the profile lease until exec, and distinguish unchanged from committed-but-not-durable installation failures.
- **Test scenarios:** Unsafe interpreter/launcher ancestors refuse; trusted Homebrew-style interpreter symlink chains resolve descriptor-safely; install-target swap cannot redirect publication; precommit install failure preserves the old shim; postcommit fsync failure reports committed state; normal launch forwards args and only the lease fd crosses exec.
- **Verification:** Stable launcher behavior is unchanged on success and actionable on both failure sides of replacement.

### U5. Documentation and release parity

- **Goal:** Document the new trust/lifecycle contract and ship one coherent release identity.
- **Requirements:** R9, R11-R12.
- **Dependencies:** U1-U4.
- **Files:** README.md, orch/__about__.py, .claude-plugin/plugin.json, .claude-plugin/marketplace.json, .claude-plugin/runtime.json, orch/tests/test_plugin_package.py, orch/tests/test_installed_workflow.py.
- **Approach:** Explain explicit retention cleanup and dry-run discovery, precise post-commit errors, custom-path trust rules, and the need to reinstall the stable shim after the version change.
- **Test scenarios:** Source and both manifests expose one version; runtime inventory covers changed runtime files; wheel, sdist, archive, and clean installed flow all include and exercise the hardened launcher.
- **Verification:** No completed follow-up remains in the PR body and every release boundary passes independently.

---

## Verification Contract

| Gate | Coverage | Done signal |
|---|---|---|
| Focused filesystem/profile/launcher tests | U1-U4 | Race, lifecycle, and fault-injection scenarios pass on the real production seams. |
| Full Python suite | U1-U5 | All orch/tests pass without xfail/xpass drift. |
| Static checks | U1-U5 | Ruff, compileall, shell syntax, and whitespace gates pass. |
| Package validation | U5 | Runtime inventory, manifests, live source, git archive, wheel, and sdist agree. |
| Installed workflow | U3-U5 | Clean installed launcher holds a live lease, cleans only inactive profiles, and launches Claude with the isolated settings path. |
| CI | U1-U5 | Both push and pull-request deterministic release gates complete successfully. |

---

## Definition of Done

- All three user-directed hardenings are implemented on production launcher/profile seams.
- Full ancestor trust is descriptor-pinned and all publication/deletion after validation is fd-relative.
- Precommit and committed-but-durability-unconfirmed failures are distinguishable in types, tests, and user-facing output.
- Live profiles are lease-protected across exec; inactive stale profiles support dry-run discovery and bounded cleanup.
- Existing default-off activation, shrink guard, CLI compatibility, packaging, and installed workflows remain green.
- Version, manifests, inventory, README, PR body, and release artifacts describe the same contract.
- Experimental or superseded code is absent from the final diff.
