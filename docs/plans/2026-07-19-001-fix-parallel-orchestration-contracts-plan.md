---
title: Parallel Orchestration Contract Hardening - Plan
type: fix
date: 2026-07-19
artifact_contract: ce-unified-plan/v1
artifact_readiness: implementation-ready
product_contract_source: experiment-findings
execution: code
deepened: 2026-07-19
---

# Parallel Orchestration Contract Hardening - Plan

## Goal Capsule

- **Objective:** Close the cmux-orchestrate defects exposed by the 2026-07-18 parallel experiment: weak worker provenance, same-actor review, forgeable privileged events, shared checkouts, inaccurate fleet state, missing master wakeups, ambiguous CLI/profile behavior, and prose-only dispatch policy.
- **Authority:** The experiment findings are the acceptance source. Repository security invariants, default-off activation, and existing package/release gates remain binding.
- **Execution profile:** High-risk, test-first changes across the event store, fleet transport, worker runtime, hooks, lifecycle automation, launcher, documentation, and package artifacts.
- **Stop conditions:** Stop before any implementation unit if the installed cmux surface cannot expose a stable worker-session identity, deterministic bootstrap acknowledgement, and one-shot idle-master wake seam; also stop if per-worker checkout isolation would require destructive mutation of an operator-owned checkout.
- **Tail ownership:** Update existing PR #1, replace obsolete follow-up notes with implemented outcomes or explicit residual limits, and watch deterministic CI to green.

---

## Product Contract

### Summary

Every stage dispatch will create one immutable execution lease binding node, lane, session, project, base revision, lifecycle epoch, attempt, checkout, role, and policy. Worker claims and review verdicts derive identity from that lease and carry their exact validated subject revision; privileged event names remain dedicated-producer-only; independent review, checkout isolation, truthful observation, master wakeups, and policy limits are enforced by code rather than prompt convention.

### Problem Frame

The live experiment showed that a delivered prompt is not the same fact as a started worker, a missing spinner is not proof of idleness, and a caller-supplied author is not actor identity. The same run also proved that multiple lanes can modify one branch, control prompts can inflate worker capacity, a master can remain asleep after workers finish, and privileged event labels can be forged through generic claim paths. The CLI further makes `corch` and `orch` easy to confuse, hides alias resolution, requires remembered lifecycle choreography, and expresses file/browser authority only in prose.

### Requirements

#### Execution identity and authority

- R1. A stage dispatch to a worker must fail before sending text unless it can bind a registered worker lane, store, stable session identity, project, repository root, isolated checkout and branch, base revision, node, lifecycle epoch, attempt, and structured policy. Multi-lane dispatch must preflight and reserve the complete batch before any prompt is sent.
- R2. The dispatch lease must have one durable identifier. Worker claim, stage completion, non-completion, verdict, gate, and integration records must reference that lease and derive actor, lane, session, project, attempt, and epoch from it; each revision-bearing event must carry an exact subject revision validated against the lease-owned checkout and reviewed tip. Callers may not replace bound fields with arbitrary author text.
- R3. A claim must fail closed when the current worker runtime lacks the matching lane, store, session, or dispatch lease. Generated prompts must name the resolved packaged `orch` executable and the exact lease-bound command.
- R4. Implementation completion must bind the implementing lease and exact tip/artifact revision. Review verdicts must bind a distinct reviewer lease and the reviewed implementation revision; same lane, same session, same actor, wrong project, wrong node, stale epoch, stale attempt, or changed revision is inadmissible.
- R5. Solve admission must require an independent admissible review plus a verified green gate from the same node, epoch, and implementation tip. Before advancing main, integration must run a second verified gate on the exact candidate revision and renew review if conflict resolution changes the reviewed diff.
- R6. Operator-authored waivers and authority-changing actions must use a two-phase contract: an agent may create only a pending request, while approval requires a registered control session, an interactive terminal confirmation outside worker tool execution, and the exact request nonce. The approved event binds operator/control-session identity; reason text or a configurable identity string alone must never project as authorized, verified, or admissible.

#### Privileged event namespace

- R7. Privileged event types, including lifecycle, verified evidence, integration, dispatch-control, and operator-authority events, must be reserved at the single store write boundary and unavailable through generic `claim` or `event append` paths.
- R8. Each privileged producer must supply a registered producer identity, expected authority, and required payload contract. Every privileged consumer must recheck authority, producer, and required binding instead of trusting the event name.
- R9. Historical version-1 stores remain readable through a quiescent producer-policy cutover recorded under store authority. The cutover first proves all legacy workers, watchers, and writers stopped, then atomically publishes a store-format generation that old runtimes refuse and new writers recheck under the append lock. Pre-cutover facts are audited as legacy history; at and after the cutover ordinal, an invalid privileged producer is corruption. Legacy facts must not satisfy new review, solve, lifecycle mutation, or integration gates for a lease-backed epoch.

#### Checkout and integration isolation

- R10. Concurrent writable worker lanes must use distinct per-node worktrees and branches created from an exact base revision below a descriptor-pinned, operator-owned root. Dispatch must refuse symlinked or replaceable roots, duplicate writable checkout inodes, the operator's primary checkout, dirty inherited state, or a branch already leased by another open dispatch; rollback rechecks recorded device/inode identity and removes only namespaced resources created by that batch.
- R11. Dispatch evidence must record the worktree, branch, base revision, and eventual tip. Review lanes receive read-only or separate isolated checkouts pinned to the reviewed revision.
- R12. Integration remains a single serialized master operation in an isolated integration worktree. The master applies one reviewed tip, records the exact candidate revision, runs the verified gate against that candidate, and requires renewed independent review when conflict resolution changes the reviewed diff before advancing main. A worker cannot merge or rewrite another lane's checkout, and failed cleanup must not destroy an operator checkout or uncommitted work.

#### Truthful fleet lifecycle and capacity

- R13. Fleet state must distinguish at least `reserved`, `dispatch_delivered`, `positively_unsent`, `worker_started`, `worker_idle`, `worker_terminal`, and `verification_unknown`. Batch identity plus lease identity make delivery retry idempotent: delivered or unknown targets retain their leases, while only positively unsent targets may be released. Absence or spelling changes of a spinner may only yield unknown, never failed or idle.
- R14. A bounded semantic start handshake must prove that the launched worker can read its lease and invoke its packaged state CLI. Only explicit terminal worker evidence, an operator release, or a liveness check that positively identifies the bound session as gone may free its capacity.
- R15. Lane registry entries must declare `worker` or `control` role. Control surfaces never create product dispatches, nodes, or occupied worker slots. New worker capacity is reserved atomically under the store lock; frontier invariants must enforce `occupied_lanes <= max_lanes`, count each worker lane once, and reconcile WIP with mapped open worker dispatches.
- R16. Shadow mode may report unmapped transport observations, but it must not register or dispatch the synthetic `unattributed` product node.

#### Autonomous master control

- R17. An external, durable, cancellable watcher must bind a master control surface to a store/frontier snapshot and wake it when an open worker dispatch changes semantically or new capacity makes work startable.
- R18. The watcher must survive master context compaction, avoid busy polling through bounded backoff/event fingerprints, record its lease/heartbeat, and stop cleanly when cancelled, paused, superseded, or no actionable/open work remains.

#### CLI, profile, and transition ergonomics

- R19. `corch` must reject `orch` subcommand collisions such as `corch stage` with an exact diagnostic and packaged `orch` path; legitimate Claude arguments keep forwarding unchanged.
- R20. Launch preflight must display requested model/profile token, resolved model, effort, permission mode, and profile source before exec. Corch resolves only its own versioned profiles/aliases; an unknown Claude-owned token is labeled unresolved and forwarded unchanged. A material mismatch introduced by corch's own mapping requires an explicit override, and no undocumented alias may be reported as resolved.
- R21. A high-level deterministic transition command must report the next admissible action and optionally advance only the legal evidence-backed `in-stage -> in-acceptance -> solved` sequence atomically. Errors must name the missing fact and exact next admissible command.

#### Structured dispatch policy

- R22. Dispatch contracts must model source-file ceiling, generated-artifact treatment, permitted checkout paths, browser authority, and named local-renderer authority as closed structured fields with explicit defaults. Local-renderer authority is process classification, not proof of network isolation.
- R23. Worker pre-tool hooks must deny provably disallowed browser, renderer, raw-dispatch, and out-of-checkout actions before execution across Bash and every available file-mutating/browser/computer tool matcher. Mutating targets are descriptor/canonical-path checked against the lease checkout; unclassifiable actions fail closed when the active policy forbids that capability.
- R24. Stage completion must compare the bound policy to the final changed-path/artifact evidence and refuse over-ceiling or undeclared exemptions. Policy overrides require a separately bound operator action recorded before the prohibited work.

#### Compatibility and release parity

- R25. Plain Claude sessions without an orchestration binding remain inert. Existing read-only inspection, historical export/replay, plugin activation, package installation, and supported raw transport behavior remain compatible unless they conflict with a fail-closed requirement above.
- R26. Runtime inventory, schemas, prompts, documentation, installed-package behavior, manifests, and canonical version must ship as one release identity.

### Acceptance Examples

- AE1. Given a real worker surface without lane or session binding, a stage dispatch refuses before sending a prompt and records no open dispatch.
- AE2. Given a bound worker dispatch, the real worker bootstrap records `worker_started`, commits work, and writes a claim whose actor fields exactly match the dispatch lease without accepting `--author` overrides.
- AE3. Given an implementation lease and a review lease on the same lane or session, verdict recording is rejected; a distinct review lease pinned to the implementation tip is accepted.
- AE4. Given a claim-authority `gate_result`, `state`, or `integration(on_main=true)` inserted through a generic path, the write is rejected and no solve/lifecycle/integration projection changes.
- AE5. Given two implementation nodes dispatched concurrently, each worker sees a distinct clean worktree and branch; attempting to map both to one writable checkout refuses before either prompt is sent. If target three fails after targets one and two receive prompts, their delivered/unknown leases remain occupied and only target three is marked positively unsent and released.
- AE6. Given prompt delivery while the spinner text changes or disappears, the ledger records delivered or verification unknown, never terminal failure or idle; an explicit worker handshake moves the state to started.
- AE7. Given a master control prompt without a node map, fleet transport does not create `unattributed`, occupied capacity remains at or below the worker ceiling, and WIP remains consistent.
- AE8. Given an idle master and an open worker that records terminal evidence, the external watcher wakes the bound master once, persists its cursor across compaction, and can be cancelled without leaving a live lease.
- AE9. Given `corch stage`, the launcher refuses without starting nested Claude and prints the packaged `orch` command. Given `corch --model opusplan`, preflight identifies the alias, resolved model, effort, permission mode, and source.
- AE10. Given an in-stage node with the required claim but no independent verdict, the transition helper stops at in-acceptance and names the verdict command; once independent verdict and green gate exist, retry solves exactly once.
- AE11. Given a policy with five source files, generated outputs excluded, and browser forbidden, a sixth source edit or Chromium launch is denied; a named local-renderer allowance permits only that classified renderer and makes no network-isolation claim.

### Scope Boundaries

In scope are the cmux-orchestrate portions of EXP-001, EXP-002, EXP-003, EXP-004, EXP-005, EXP-008, EXP-009, EXP-010, EXP-011, EXP-023, EXP-024, EXP-027, and EXP-043, including schemas, runtime, tests, docs, packaging, and PR evidence.

#### Deferred to Follow-Up Work

- Reach Engineering content-schema, renderer, source-map, and publishing changes remain in their owning repository.
- Reach-owned compute-authority and process-level zero-network enforcement from EXP-006 and EXP-032 remain outside this repository; this release does not claim those guarantees.
- Multi-host scheduling, remote worktree provisioning, cryptographic dispatch signing, and hostile same-user protection remain outside this local single-host contract.
- Arbitrary natural-language policy interpretation remains human-owned; only structured fields and mechanically classifiable actions are enforced.

---

## Planning Contract

### Settled Decisions

- The write scope is this repository only. (session-settled: user-directed — the user explicitly requested fixes “für dein repo”; cross-repository Reach changes are rejected for this run.)
- All listed findings whose primary or shared fix surface includes cmux-orchestrate are handled in one coherent release rather than left as undocumented P2 notes. (session-settled: user-directed — the explicit LFG invocation authorizes full implementation and shipping.)
- If repository or runtime evidence proves either decision cannot work, report the contradiction rather than suppressing it.

### Key Technical Decisions

- KTD1. Treat dispatch as an immutable execution lease, not a prompt-send record. All identity-bearing records reference that lease and derive actor fields from it. This centralizes provenance and makes retries, epochs, sessions, and revisions comparable.
- KTD2. Maintain a closed privileged-event producer registry at the store boundary and duplicate validation in privileged projections. Boundary prevention stops normal forgery; consumer validation keeps imported or legacy-corrupt logs fail-closed.
- KTD3. Make semantic worker events authoritative and terminal glyphs advisory. Text/spinner inspection remains useful diagnostics but can only move state to `verification_unknown`.
- KTD4. Extend the existing closed lane registry with role and execution metadata rather than maintain a second routing file. Registry validation can then reject control/worker ambiguity and shared mutable checkouts before transport.
- KTD5. Create per-node Git worktree leases through one stdlib/subprocess owner, then build and verify one serialized integration candidate in a separate integration worktree before advancing main. Shared event-store access remains intentional; mutable source checkout access does not.
- KTD6. Implement master wake as an external store/frontier watcher with a durable cursor and cancellable lease. Prompt promises and Stop hooks cannot wake a process that is already idle.
- KTD7. Expose one high-level transition planner/advancer while retaining low-level verbs for explicit operation and tests. The high-level path never fabricates missing evidence or skips legal lifecycle transitions.
- KTD8. Express dispatch policy as validated data included in the lease and consumed by hooks and completion gates. Prompt rendering mirrors the contract but is not its authority.
- KTD9. Split operator action into an agent-accessible pending request and an agent-inaccessible interactive approval bound to a registered control session and nonce. Preserve claim-versus-verified language: a reasoned request or configured identity without interactive approval remains a claim, never authorization proof.
- KTD10. Activate strict privileged-producer validation with an audited cutover ordinal instead of silently grandfathering event names forever or rewriting history. This preserves forensic reads while making every post-cutover privileged event uniformly enforceable.

### Assumptions

- The installed cmux CLI is expected to identify stable workspaces/surfaces, accept a deterministic worker bootstrap/handshake, and wake an idle master once. U11 proves these seams on the production entrypoint before any schema or runtime implementation begins.
- Git is available for stage dispatches that request writable work; non-code plan/compound lanes may declare read-only checkouts but still require distinct session identity.
- Existing version-1 stores are valuable history and will be read rather than rewritten. New enforcement keys off a fresh execution-lease marker so old history can be displayed without silently becoming new authority.
- The packaged `bin/orch` path is stable within an attested plugin installation and is safer in generated prompts than relying on the user's `PATH`.
- Material model mismatch means a literal requested model token resolves to a different model identifier; only corch-owned routing profiles and aliases may produce a resolved model. Unknown Claude tokens remain explicitly unresolved.
- Browser, renderer, file-ceiling, and checkout enforcement applies only to actions visible to plugin hooks and final Git/artifact evidence. Human actions, opaque external tools, network isolation, and broad compute policy remain outside machine proof and must not be described as enforced.

### Agent-Native Capability Assessment

- **Must support now:** lease/context parity for master and workers; agent-accessible claim/verdict/transition actions; isolated shared-store but non-shared-checkout execution; explicit approval/override boundaries; deterministic failure messages; checkpoint/resume through store-backed dispatch and watcher cursors.
- **Can follow later:** multi-host agents, remote worktree executors, cryptographic lease attestation, and richer tool-specific policy adapters.
- **Human-only:** granting an override through the interactive pending-request confirmation, choosing a materially different model, resolving an unclassifiable policy exception, and deciding whether a dirty operator checkout may be preserved elsewhere. Agents may request these decisions but cannot complete the approval verb through the worker tool surface; hostile same-user impersonation remains outside the threat model.
- **Parity proof:** tests must exercise the same installed worker command and injected context that generated prompts use, not helper-only fabricated events.

### High-Level Technical Design

```mermaid
flowchart LR
    M[Master] -->|stage dispatch| P[Preflight]
    P -->|validated lane, worktree, policy| L[Execution lease]
    L -->|resolved orch path + lease context| W[Worker session]
    W -->|worker_started / claim / terminal| S[(Event store)]
    S --> F[Frontier + capacity]
    S --> X[External wake watcher]
    X -->|semantic change| M
    W -->|tip-bound implementation| R[Independent review lease]
    R -->|revision-bound verdict| G[Solve gate]
    G -->|verified gate + distinct actor| I[Serialized integration]
```

| Layer | Accepted authority | Rejected shortcut |
|---|---|---|
| Transport | Delivered/unknown observation | Spinner absence as failure or idle |
| Worker provenance | Open lease plus matching runtime session | Caller-supplied author string |
| Review | Distinct reviewer lease and exact implementation revision | Same actor/lane/session or stale tip |
| Lifecycle and solve | Dedicated producer, authority, epoch/revision binding | Generic claim with privileged type |
| Capacity | Unique mapped worker lanes with open semantic dispatch | Control surfaces or `unattributed` |
| Policy | Closed dispatch fields plus pre-tool/completion checks | Natural-language ceiling or implied renderer permission |

### Sequencing

Run U11 as a production-entrypoint go/no-go before any other unit. On green, land the event/lease authority floor, lane bootstrap and checkout isolation, worker/reviewer identity, the lifecycle next-action helper, semantic fleet state/capacity, the wake loop, CLI ergonomics, structured policy, and finally installed/package/release parity. Later units may consume earlier schemas; no unit may temporarily make a generic claim authoritative.

### System-Wide Impact

- **Event store:** new reserved namespace, producer validation, execution-lease payloads, legacy-read behavior, and stricter projections.
- **Fleet and lane registry:** role metadata, worker bootstrap/handshake, worktree leases, semantic outcomes, control-surface exclusion, and wake routing.
- **Lifecycle/evidence:** revision- and actor-bound claims/verdicts/gates, independent review, next-action planning, and atomic legal advancement.
- **Hooks/prompts:** injected packaged CLI/context, structured pre-tool policy, stop behavior, and exact remediation commands.
- **Launcher/profile:** collision rejection and launch-intent preflight while preserving default-off plugin selection and ordinary Claude argument forwarding.
- **Operations:** existing unbound stage-dispatch automation will fail closed until lane roles/session/worktree bindings are configured. Read-only history and ordinary non-orchestrated Claude sessions remain usable.
- **Hook coverage:** lane policy enforcement expands beyond the current master-only Bash dispatch gate; SessionStart establishes worker binding, while Bash, file mutation, browser, and computer tool hooks consult the same active lease policy.

### Risks and Mitigations

- **Mixed-version cutover:** Refuse cutover until legacy writers are quiescent, publish a generation old runtimes reject, and make new appends recheck it under lock; keep legacy history readable without allowing it to authorize a fresh epoch.
- **False identity confidence:** Bind what the runtime can actually observe and never label a prompt-carried value as cryptographic proof. Refuse stage dispatch when the stable session seam is absent.
- **Worktree data loss:** Never clean or reset an operator checkout; create only namespaced worktrees, record ownership, require clean lease release, and surface leftovers for manual recovery.
- **Partial batch delivery:** Persist target-level delivery state; retain delivered/unknown leases and release only positively unsent targets so retries cannot overwrite live work.
- **Watcher storms:** Fingerprint frontier/dispatch state, use bounded backoff, coalesce changes, and persist the last wake cursor.
- **Policy overreach:** Enforce only closed, tool-visible capabilities; fail clearly on unclassifiable prohibited actions and leave true exceptions to bound operators.
- **Breaking CLI compatibility:** Reserve collision names narrowly, characterize pass-through arguments, and keep low-level lifecycle verbs available with stronger errors.
- **Package drift:** Regenerate schemas and runtime inventory only after code settles, then validate source, archive, wheel, sdist, and installed behavior independently.

### Sources and Research

- `reach-engineering-dispatch-template/docs/agent-runs/2026-07-18-corch-reach-parallel-experiment-findings.md` supplies the real-run failures and required regression behavior.
- `docs/brainstorms/2026-07-16-stateful-dag-orchestration-requirements.md` supplies the original append-only, claim/verified, shared-store, and independent-evidence boundaries.
- `docs/brainstorms/2026-07-17-lane-evidence-enforcement-requirements.md` supplies lane-stop isolation, current-epoch evidence, and explicit escape-hatch constraints.
- Existing `orch/store.py`, `orch/capture.py`, `orch/frontier.py`, `orch/hooks.py`, `orch/lanes_contract.py`, and `orch/launcher.py` provide the single-write-path, capture-before-dispatch, closed-schema, hook, and pre-activation patterns to extend.
- No repository `CONCEPTS.md` or `docs/solutions/` corpus exists; the experiment artifact is the primary local learning source for this plan.

### Experiment Trace

| Finding | Requirements | Primary units |
|---|---|---|
| EXP-001 worker identity | R1-R3 | U11, U1-U3, U9 |
| EXP-002 independent review | R2, R4-R5 | U1-U2, U6, U9 |
| EXP-003 fleet observation | R13-R14 | U4, U9 |
| EXP-004 master wake | R17-R18 | U11, U5, U9 |
| EXP-005 control/capacity pollution | R15-R16 | U3-U4, U9 |
| EXP-008 corch/orch collision | R3, R19 | U2, U7, U9 |
| EXP-009 launch intent | R20 | U7, U9 |
| EXP-010 transition sequencing | R21 | U6, U9 |
| EXP-011 worker-owned completion | R1-R3 | U1-U3, U9 |
| EXP-023 reserved events | R7-R9 | U1, U6, U9 |
| EXP-024 shared checkout | R10-R12 | U3, U9 |
| EXP-027 dispatch policy | R22-R24 | U8-U9 |
| EXP-043 operator binding | R6, R9 | U1, U8-U10 |

---

## Implementation Units

### U11. Production cmux capability gate

- **Goal:** Prove the load-bearing session, bootstrap, and wake seams before any persistent contract is designed around them.
- **Requirements:** R1, R3, R14, R17-R18.
- **Dependencies:** None.
- **Files:** Production `cmux-fleet.py` adapter seam and a focused capability-probe test/harness only; no event-schema or store-format mutation.
- **Approach:** Exercise the installed cmux entrypoint to bind a stable worker session across reset/compaction, receive a deterministic bootstrap acknowledgement, and wake an already-idle master exactly once. Record a machine-readable green/red capability report consumed by later units.
- **Test scenarios:** Stable identity survives the supported session reset path; missing identity or bootstrap acknowledgement returns red; an idle master receives one nudge; an unsupported cmux version/capability returns an exact deficit without mutating a store.
- **Verification:** A green report proves all three production seams; a red report triggers the plan stop condition before U1-U10 begins.

### U1. Execution lease and privileged event authority floor

- **Goal:** Introduce the immutable dispatch identity and make privileged event semantics producer-owned.
- **Requirements:** R1-R9, R25; KTD1-KTD2, KTD9-KTD10.
- **Dependencies:** U11.
- **Files:** `orch/schema.py`, `orch/store.py`, `orch/capture.py`, `orch/graph.py`, `orch/lifecycle.py`, `orch/integration.py`, `orch/solve.py`, `orch/commands/store_graph.py`, `orch/commands/dispatch_read_models.py`, focused store/lifecycle/integration/solve tests.
- **Approach:** Define a closed execution-lease payload and producer specification table; quiesce legacy writers, publish the immutable store-format generation and audited strict-producer cutover ordinal, and make every append recheck it under lock; have capture create the lease under the store lock; block reserved names in generic append/claim; require authority, producer verb, and binding in lifecycle, integration, gate, and solve projections. Operator actions use pending-request plus interactive control-session approval.
- **Test scenarios:** Reject forged claim-authority `state`, green `gate_result`, integration true, verdict, dispatch result, and operator override through both generic CLIs and direct store append; accept each dedicated producer; prove a worker can request but not approve an override; read and audit pre-cutover legacy logs; reject a live old writer across cutover and malformed post-cutover logs; prove legacy facts cannot satisfy a new lease-backed epoch.
- **Verification:** No event label alone changes privileged state, and every lease identifier resolves to exactly one node/lane/session/project/attempt/epoch tuple.

### U2. Lease-bound worker claims and independent review

- **Goal:** Make the real worker own its claims and make reviewer independence a solve invariant.
- **Requirements:** R2-R6, R11; KTD1, KTD7, KTD9.
- **Dependencies:** U1, U3.
- **Files:** `orch/evidence.py`, `orch/stages.py`, `orch/lane_stop.py`, `orch/hooks.py`, `orch/render.py`, CLI command modules, `prompts/impl.md`, `prompts/review.md`, `prompts/plan.md`, `prompts/compound.md`, evidence/stage/solve/hook tests.
- **Approach:** Replace caller-authored worker claims with lease-derived identity; bind implementation tips and reviewed revisions; require review leases to be actor/lane/session-distinct; have stop and solve gates explain missing or colliding identity fields.
- **Test scenarios:** Real prompt context produces exact-lane claim; absent/mismatched runtime context refuses; master backfill is distinguishable reconstruction and cannot satisfy worker ownership; same-lane/session review refuses; independent pinned-tip review passes; changed tip invalidates the verdict.
- **Verification:** A complete impl-to-review-to-solve trace can be audited without interpreting author strings or prose.

### U3. Lane roles, worker bootstrap, and isolated Git worktrees

- **Goal:** Dispatch every writable node into one registered worker session and private checkout.
- **Requirements:** R1-R3, R10-R12, R15; KTD4-KTD5.
- **Dependencies:** U1.
- **Files:** `orch/lanes_contract.py`, generated lane schema/default, `orch/lanes_registry.py`, a focused worktree-lease module, `cmux-fleet.py`, registry/fleet/worktree tests.
- **Approach:** Extend lane entries with role and bootstrap/execution metadata; register/verify worker identity through SessionStart; validate an operator-owned worktree root component-by-component without following symlinks; derive argument-safe names from validated identifiers; create namespaced per-node worktrees/branches; record base, ownership, device, and inode in the lease; refuse shared writable paths, primary checkout mutation, dirty inheritance, and double leases. A batch prepares every owned resource before sending any prompt and rolls back only identity-matching resources it created if preparation fails.
- **Test scenarios:** Two nodes receive distinct branches/worktrees; duplicate inode or branch refuses before send; symlink/ancestor replacement refuses; one invalid target aborts the whole unsent batch; control lane cannot receive a stage dispatch; dirty primary checkout remains untouched; review checkout is pinned to the implementation tip; abandoned namespaced worktree is surfaced, not destructively removed; integration builds and gates an exact candidate revision and re-reviews conflict-resolved diffs.
- **Verification:** Concurrent workers never share a mutable working directory, tool-visible cross-checkout mutation is denied, and every dispatch reports its exact base/checkout/branch. Worktrees are not claimed as an OS confidentiality or integrity boundary against another same-user process.

### U4. Semantic dispatch lifecycle and capacity invariants

- **Goal:** Replace spinner authority and synthetic unattributed work with truthful semantic states.
- **Requirements:** R13-R16; KTD3-KTD4.
- **Dependencies:** U1, U3.
- **Files:** `orch/capture.py`, `orch/frontier.py`, `orch/brief.py`, `orch/snapshot.py`, `cmux-fleet.py`, capture/frontier/brief/fleet/installed workflow tests.
- **Approach:** Reserve batch capacity atomically with lease creation under the store lock; persist per-target reserved, delivered, unknown, and positively-unsent states; retain delivered/unknown leases and release only positively-unsent targets; make retries idempotent by batch/lease id; record started, idle, and terminal events separately; make a lease-aware CLI handshake the start authority; keep screen classifiers diagnostic-only; exclude control/unmapped transports from product projections; assert unique worker-lane capacity.
- **Test scenarios:** Multiple spinner strings and no spinner stay nonterminal; delivered handshake becomes started; failures before, between, and after target sends preserve exact target-level state; retry never duplicates or overwrites delivered/unknown work; stale-but-unproven lane remains occupied/unknown; explicit terminal or dead-session proof frees once; control prompts do not create nodes; occupied never exceeds configured worker lanes and WIP remains coherent.
- **Verification:** Live and deterministic tests agree on the same ledger states without manual result overwrites.

### U5. Durable master wake watcher

- **Goal:** Reactivate the master on meaningful store/frontier changes without prompt promises or busy polling.
- **Requirements:** R17-R18; KTD6.
- **Dependencies:** U4.
- **Files:** `orch/brief.py` or a focused monitor module, `orch/hooks.py`, `cmux-fleet.py`, monitor CLI/tests, installed workflow tests.
- **Approach:** Run a cancellable external watcher bound to control lane/store/snapshot; persist owner token, heartbeat, and event cursor; coalesce fingerprints; wake through the narrow cmux nudge path only when terminal evidence or newly free actionable capacity appears.
- **Test scenarios:** Terminal worker evidence wakes an idle master once; unchanged state does not re-wake; compaction/session restart retains cursor; pause/cancel/supersede exits; stale owner is detected without stealing a live lease.
- **Verification:** An unattended master progresses after worker completion, and no monitor remains live after explicit cancellation.

### U6. Lifecycle next-action and atomic accept/solve workflow

- **Goal:** Remove memorized transition choreography without weakening evidence gates.
- **Requirements:** R4-R5, R21; KTD7.
- **Dependencies:** U1-U2.
- **Files:** `orch/lifecycle.py`, `orch/solve.py`, CLI command modules, lifecycle/solve/end-to-end tests.
- **Approach:** Add a pure next-admissible-action projection and a locked high-level advancer that performs only legal transitions whose evidence is already present; stop at the first missing fact and print the exact dedicated command.
- **Test scenarios:** Dispatchable/in-stage/in-acceptance/held/solved states return deterministic next actions; missing implementation, independent verdict, or green gate stops without partial illegal state; complete evidence advances exactly once; concurrent retry stays idempotent.
- **Verification:** The master can safely invoke one high-level command after each pulse and cannot skip the evidence floor.

### U7. Launcher collision guard and transparent model/profile preflight

- **Goal:** Prevent nested `corch` mistakes and explain launch intent before Claude starts.
- **Requirements:** R19-R20, R25.
- **Dependencies:** U11.
- **Files:** `orch/launcher.py`, routing/profile contract modules as needed, `scripts/corch-launcher.sh.tmpl`, launcher/profile/installed workflow tests, `README.md`.
- **Approach:** Maintain a narrow collision set derived from real orch verbs; report the attested packaged CLI path; parse model/profile request intent; resolve only versioned corch-owned aliases/profiles; emit a stable preflight record; label unknown Claude tokens unresolved and forward them unchanged; require override only for a material mismatch introduced by corch's mapping.
- **Test scenarios:** `corch stage` and other collisions never exec Claude; ordinary positional/passthrough args remain unchanged; owned alias preflight labels alias and resolved model; unknown alias never fabricates a resolution and still forwards; corch-introduced literal mismatch refuses without override; permission/effort/profile source are always present.
- **Verification:** Operators can predict the exact launch configuration and workers cannot accidentally recurse into Claude.

### U8. Structured dispatch policy and hook enforcement

- **Goal:** Turn checkout, file-ceiling, browser, and named-renderer limits into enforceable lease data.
- **Requirements:** R6, R22-R24; KTD8-KTD9.
- **Dependencies:** U1-U3.
- **Files:** policy schema/model, `orch/hooks.py`, `orch/capture.py`, stage completion/evidence modules, prompt rendering, policy/hook/fleet tests.
- **Approach:** Validate a closed policy at dispatch; render agent-produced text as delimited untrusted data; make SessionStart attach policy to the bound worker; classify Bash, Write/Edit/MultiEdit/notebook/file, browser, and computer tool actions against explicit capabilities; descriptor/canonical-path check every mutation target; capture pre-work operator approvals through the pending-request interactive path; compare final Git/artifact evidence to source/output ceilings before stage completion.
- **Test scenarios:** Browser forbidden denies Chromium including cached Playwright paths; a named local renderer is classified without implying network isolation; source-file ceiling distinguishes declared generated outputs; Write/Edit and unclassifiable mutating tools deny out-of-checkout paths; symlink targets cannot escape the checkout; opaque command fails closed only where the capability is forbidden; late self-waiver is inadmissible and worker-side approval fails.
- **Verification:** The EXP-027 command/file violations stop before the prohibited action or before stage completion, with no prose reinterpretation or file-tool bypass path.

### U9. Installed end-to-end regression harness

- **Goal:** Prove the contracts across the packaged launcher, real fleet adapter, worker CLI, store, hooks, and Git worktrees.
- **Requirements:** R1-R26.
- **Dependencies:** U1-U8.
- **Files:** `orch/tests/test_installed_workflow.py`, live e2e harness, focused fixtures/fakes for cmux and Claude, package tests.
- **Approach:** Extend the clean installed workflow to launch a master/control surface and at least two worker roles through the production entrypoints, exercising lease injection, semantic handshake, independent review, policy denial, wakeup, and isolated commits.
- **Test scenarios:** AE1-AE11, including real start-to-claim and implementation-to-independent-review flows; verify no helper-only fabricated event can substitute for the installed path.
- **Verification:** One installed scenario reproduces each original cmux-orchestrate failure as red-before/green-after evidence.

### U10. Documentation, schemas, runtime inventory, and release parity

- **Goal:** Ship one coherent operator contract and package identity.
- **Requirements:** R25-R26.
- **Dependencies:** U1-U9, U11.
- **Files:** `README.md`, checked-in schemas/defaults, runtime manifests, plugin manifests, canonical version, PR body, validation tests.
- **Approach:** Document migration/configuration, lane roles, worktree ownership, semantic fleet states, watcher lifecycle, launch preflight, transition helper, policy fields, interactive operator approval and same-user limits, and exact legacy behavior; regenerate derived artifacts only after runtime code settles.
- **Test scenarios:** Source/archive/wheel/sdist/install expose identical schemas/prompts/runtime inventory and version; fresh config works; legacy config receives an actionable refusal or safe normalization; PR no longer lists implemented findings as future work.
- **Verification:** A clean install can follow the README without hidden PATH, identity, checkout, or profile assumptions.

---

## Verification Contract

| Gate | Coverage | Done signal |
|---|---|---|
| Production cmux capability gate | U11 | Stable worker identity, bootstrap acknowledgement, and idle-master wake pass before persistent changes begin. |
| Focused authority and identity tests | U1-U2, U6 | Forged privileged events and same-actor review fail; lease-bound positive flow solves. |
| Fleet, registry, worktree, and monitor tests | U3-U5, U11 | Semantic state, capacity, isolation, and one-shot durable wake behavior pass. |
| Launcher and policy tests | U7-U8 | Collision, preflight, capability denial, ceiling, and override boundaries pass. |
| Installed end-to-end workflow | U9 | Production entrypoints prove exact worker claim, independent review, isolated commits, policy denial, and wakeup. |
| Full Python/static suite | U1-U11 | All tests, formatting, compilation, shell syntax, and whitespace gates pass without xfail/xpass drift. |
| Package validation | U10 | Runtime inventory, manifests, source tree, git archive, wheel, sdist, and clean install agree. |
| CI | U1-U11 | Push and pull-request deterministic release gates complete successfully. |

---

## Definition of Done

- Every listed cmux-orchestrate experiment finding has a production-seam fix and regression evidence, or a precisely documented tool-visibility limit that does not overclaim enforcement.
- Worker identity, implementation ownership, independent review, operator action, project, session, base revision, subject revision, attempt, and epoch are machine-comparable through one lease-linked trace.
- Generic claims cannot forge privileged event semantics, and privileged projections validate producer authority.
- Parallel writable lanes use distinct mutable worktrees/branches, deny tool-visible cross-checkout mutation, and gate one exact serialized integration candidate; no OS-level isolation against hostile same-user processes is claimed.
- Fleet state and capacity remain truthful without spinner authority, control-plane pollution, or `unattributed` product nodes.
- An external cancellable watcher wakes an idle master on meaningful terminal/frontier changes.
- `corch`/`orch` confusion, model/profile ambiguity, and lifecycle sequencing have deterministic safe paths.
- Structured dispatch policy blocks or withholds completion for unauthorized checkout, file-ceiling, browser, and named-renderer behavior; network and broad-compute enforcement are explicitly not claimed.
- Plain Claude sessions remain inert; historical stores remain readable without becoming fresh authority.
- Version, manifests, schemas, inventory, docs, installed artifacts, PR body, and CI describe the same shipped contract.
- Compatibility branches or experimental paths introduced or explicitly superseded by U1-U11 are removed; pre-existing paths outside named unit files remain untouched unless a requirement explicitly names them.
