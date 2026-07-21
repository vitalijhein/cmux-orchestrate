---
title: "Fix: Auditable Operator Request Cancellation"
date: 2026-07-21
status: implementation-ready
artifact_contract: ce-unified-plan/v1
artifact_readiness: implementation-ready
execution: code
product_contract_source: ce-plan-bootstrap
---

# Auditable Operator Request Cancellation

## Goal Capsule

Add a durable terminal cancellation path for pending operator requests so stale requests no longer appear actionable, while preserving their complete append-only audit history. Ship it together with the required 0.10.3 fix-forward release and use the installed command to cancel the six user-identified TCT evidence-waiver requests.

## Key Technical Decisions

- **KTD-1 — Append-only cancellation:** cancellation appends a trusted `operator_cancellation` event; it never deletes or rewrites the original request. *(session-settled: user-directed)*
- **KTD-2 — Terminal lifecycle:** a request projects to exactly one of `pending`, `approved`, or `cancelled`; approval and cancellation are mutually exclusive. *(session-settled: user-approved)*
- **KTD-3 — Master-side revocation:** `orch operator cancel` requires an explicit reason and uses a dedicated verified producer. It reduces pending authority and does not apply the requested privileged action. *(session-settled: user-approved)*
- **KTD-4 — Observable queue:** `orch operator list` reports projected status so automation and future sweeps do not infer liveness from the original `status: pending` field alone. *(session-settled: implementation choice)*

## Scope Boundaries

- Do not erase ledger records or mutate existing events.
- Do not add time-based automatic expiry in this slice.
- Do not weaken interactive control-session approval.
- Do not convert or approve the six obsolete evidence waivers.

## Implementation Units

### U1 — Project request lifecycle

**Goal:** Add trusted cancellation records and a single lifecycle projection used by approval and consumers.

**Files:** `orch/operator_actions.py`, `orch/producers.py`, `orch/tests/test_operator_actions.py`

**Approach:** Introduce `operator_cancellation`, status projection, pending enumeration, idempotent same-reason cancellation, and fail-closed rejection of cancellation after approval or approval after cancellation.

**Execution note:** Proof-first: add focused lifecycle tests and observe the missing capability before production changes.

**Verification:** focused operator-action tests cover pending, cancelled, approved, replay, unknown nonce, and conflicting terminal histories.

### U2 — Expose cancel and list commands

**Goal:** Make cancellation usable and make projected request state machine-readable.

**Dependencies:** U1

**Files:** `orch/commands/evidence_jobs_stages.py`, `orch/tests/test_operator_actions.py`, `README.md`, `skills/orch-master/SKILL.md`

**Approach:** Add `orch operator cancel <nonce> --reason ...` and `orch operator list [--json]`; document that raw request payload status is historical and projected status is authoritative.

**Execution note:** Exercise the real CLI/store chain.

**Verification:** CLI tests prove cancellation output, JSON listing, and approval refusal after cancellation.

### U3 — Release, package, and apply cleanup

**Goal:** Ship a green 0.10.3 package and cancel the exact six stale TCT requests with the installed plugin.

**Dependencies:** U1, U2

**Files:** package manifests/runtime inventory and release-sensitive tests already in the branch.

**Approach:** Retain the 0.10.3 fix-forward corrections, regenerate inventory, run focused and full gates, merge, refresh the Claude plugin cache and launcher, then execute cancellation against the bound TCT store and verify all six project as cancelled.

**Verification:** package validators and full pytest pass; installed `orch operator list --json` reports all six nonces as `cancelled` and none as `pending`.

## Verification Contract

- `uv run pytest orch/tests/test_operator_actions.py`
- `uv run pytest orch/tests/test_variant_rules.py orch/tests/test_plugin_package.py orch/tests/test_corch_launcher.py orch/tests/test_profile.py orch/tests/test_installed_workflow.py`
- `uv run pytest orch/tests/`
- package runtime inventory regeneration/check and repository status review
- remote PR checks green before merge
- installed-cache command proves the six exact TCT nonces terminally cancelled

## Definition of Done

- Every trusted operator request has an unambiguous projected lifecycle state.
- Cancelled requests cannot be approved or applied and are excluded from pending enumeration.
- CLI and documentation expose cancellation and lifecycle-aware listing.
- Version 0.10.3 is validated, merged, and installed.
- The six user-specified evidence-waiver requests remain auditable but are no longer live.
