---
name: "orch-master"
description: "Operate an orch DAG: orient, dispatch, record evidence, solve, reconcile, and control a bound orchestration store."
---

# Master Agent Guide: orchestrating the orch DAG

This is the complete functional reference for the **master agent** (the
orchestrator) driving the `orch` program store. It covers every verb, the
lifecycle model, the evidence gates, dispatch, enforcement hooks, and the
operating loop. `orch` is an event-sourced scheduler-oracle: the DAG state is a
projection of an append-only event log, so you never edit state directly, you
**record events**, and every fact carries provenance.

Invoke the installed CLI as `orch <verb>`. Store-touching verbs accept an
explicit `--store <dir>` or `--project <name>`. Without either, the resolver
checks `ORCH_STORE`, the nearest project binding, then the machine binding and
reports a resolved, absent, parked, or broken outcome. Bind deliberately with
`orch use <store>`; do not assume a hidden default store.

Repository onboarding is separate from store creation. Use `orch project
inspect`, `orch project onboard`, and `orch project check` to persist discovered
command sources and a managed `AGENTS.md` entrypoint without creating a store,
lane registry, or routing override.

---

## 1. Activation and roles

For Claude Code, the system is one default-off plugin. **Plugin enabled = orch
mode on** (its hooks are armed); **disabled = off**. Within an armed Claude
session, `ORCH_LANE` decides the role:

- **Orchestrator session** (no `ORCH_LANE`): gets the SessionStart brief, the
  Stop liveness gate, and the PreToolUse dispatch gate. This is you, the master.
- **Lane / worker session** (`ORCH_LANE` set by the launcher): gets only the
  lane-stop evidence gate. The orchestrator hooks are inert.

The two roles are mutually exclusive. The master session must **never** carry
`ORCH_LANE` (all three orchestrator hooks go inert if it does).

Codex does not run Claude Code lifecycle hooks. In Codex lanes, the dispatch
prompt and recorded `orch` evidence enforce the corresponding completion
contract; the orchestrator must verify that evidence explicitly.

---

## 2. The operating loop

```
orient  ->  dispatch  ->  monitor  ->  record evidence  ->  solve  ->  reconcile  ->  repeat
brief/     cmux-fleet     fleet        stage complete /     auto-     reconcile-
frontier   --stage        monitor      verdict / gate       solve     observed/integration
```

1. **Orient.** `orch brief` and `orch frontier` tell you what is startable and
   what is blocked, and why.
2. **Dispatch.** Send startable nodes to lanes through `cmux-fleet` (never
   raw `cmux send`; the PreToolUse gate blocks that).
3. **Monitor.** Keep `cmux-fleet monitor --orch-store <store>` running in a
   visible, dedicated control surface for the whole orchestration. It watches
   every registered worker across workspaces, reports debounced physical pane
   transitions separately from exact active-lease branch-tip changes, and
   warns when physical occupancy disagrees with DAG capacity. Use `sweep
   --reconcile` only as the explicit reconciliation action; it is not the
   ongoing monitor.
4. **Record evidence.** As stages complete, record the verdict/gate/stage facts.
5. **Solve.** Use `orch accept-and-solve` to advance only legal transitions and
   stop at the exact missing evidence command; the master owns the solved
   judgment.
6. **Reconcile.** Detect on-main integration, free stranded lanes, keep the DAG
   honest.

The Stop hook enforces this loop: it blocks your session from idling while
there is startable work with free lane capacity.

---

## 3. Orient: read the DAG

| Verb | What it does |
|---|---|
| `orch brief` | Five-block state-recovery payload: baseline, lanes, settled, open work, next actions. Your fastest orientation. |
| `orch frontier` | Ranked startable nodes (by fan-out, critical path, tier) plus every excluded node with the reason (backlog / blocked / dead-blocker). |
| `orch watch` | Live Textual TUI: execution forest (hard-blocker run order) + containment forest (spawned-from), with solved/blocked/dead badges. `--once` for a one-shot render. |
| `orch show <node>` | Full node detail: state, epoch, edges, recent events. |
| `orch next --lane <lane>` | The next startable node in that lane's dispatched slice. |
| `orch export` | Deterministic full-program markdown dump (every node + event). |
| `orch snapshot [--node <id>] [--json]` | Emit the current read-only JSON graph model, optionally for one node. It does not create or retrieve a persisted snapshot id. |

Start every session with `orch brief`; use `orch frontier` before each dispatch
decision.

---

## 4. Build the DAG: nodes, edges, structure

| Verb | What it does |
|---|---|
| `orch spawn <node> [--parent <p>] [--state <s>]` | Create a node (node-file-first, crash-safe). Spawn states: draft, backlog, dispatchable. |
| `orch ingest <graph-doc> --diff` | Validate and show a graph-doc diff without mutation. Use `--apply` instead to apply additions; exactly one mode is required. |
| `orch node register <id>` | Register a bare node id (low-level). |
| `orch edge add --kind <k> --src <a> --dst <b>` | Add a typed edge. Kinds: `hard-blocker` (run order + gate), `soft-ordering`, `file-collision`, `spawned-from`, `superseded-by`. |
| `orch block <node> --on <other>` | Shorthand for a hard-blocker edge (node is blocked on other). |

Hard-blocker edges are the run-order backbone: a node is startable only when
every hard-blocker predecessor is **solved AND on main** (see the two-part gate
below).

---

## 5. Lifecycle: states and transitions

The state machine (projected from events). A node with no lifecycle events is
`unknown/incomplete`.

```
draft -> backlog -> dispatchable -> in-stage -> in-acceptance -> held/solved
                         |              |            |
                    superseded       blocked      (reopen -> in-stage, bumps epoch)
                                  transferred
                                  cancelled
```

| State | Meaning |
|---|---|
| `draft` | not yet ready to pin |
| `backlog` | defined but not activated (needs a positive pin to become dispatchable) |
| `dispatchable` | startable (frontier material if unblocked) |
| `in-stage` | a lane is (or was) working it |
| `blocked` | a blocker was discovered while in-stage |
| `in-acceptance` | work done locally, awaiting the master's judgment |
| `held` | acceptance satisfied, merge held pending an external gate |
| `solved` | the master's completion judgment (evidence-gated; the only path is `orch solve`) |
| `transferred` / `superseded` / `abandoned` / `cancelled` | terminal, non-solved (dead states) |

`orch state <node> --to <state> --reason <r>` records a transition (the reason
is required). It is legal-gated (illegal transitions are refused) and **`--to
solved` is refused**:
solved is only reachable through the evidence-gated `orch solve`.

**Epoch.** Reopening a node (a transition into `in-stage` from `in-acceptance` /
`held` / `solved`) bumps its lifecycle epoch. Evidence is epoch-scoped, so
reworked work needs fresh evidence, and stale pre-reopen evidence cannot
re-certify it.

---

## 6. Dispatch: send work to lanes

Dispatch always goes through `cmux-fleet`, never raw `cmux send` (the
PreToolUse gate blocks raw dispatches). The `--stage` flag renders the stage
prompt template, resolves routing, and captures the dispatch in one step.
Run `orch frontier --json` immediately before dispatch, choose only candidates
from that result, and copy its persisted `snapshot_id` into `--snapshot`.
`orch snapshot --json` is a read-only graph view and cannot supply this id.

```sh
IMPL_POLICY='{"schema_version":1,"source_file_ceiling":12,"generated_artifact_treatment":"count","allowed_generated_paths":[],"permitted_checkout_paths":[],"browser_authority":"deny","local_renderer_authority":[]}'
cmux-fleet send --node <lane>=<node> --stage impl \
                   --lanes <lane> --base-revision <implementation-base-sha> \
                   --policy "$IMPL_POLICY" --orch-store "$ORCH_STORE" \
                   --snapshot <frontier-snapshot-id>
```

Variant analysis runs first on an independent read-only lane. It abstracts the
fixed mechanism into a search signature, runs the mandatory pinned Serena,
`rg`, `ast-grep`, and OpenGrep modes over one exact tree, dispositions every
match, and requires a tested class-level guard committed before review:

```sh
cmux-fleet send --node <independent-review-lane>=<node> \
                   --stage variant-analysis \
                   --lanes <independent-review-lane> \
                   --reviewed-lease <implementation-lease-id> \
                   --base-revision <reviewed-tip> \
                   --policy '{"schema_version":1,"source_file_ceiling":0,"generated_artifact_treatment":"count","allowed_generated_paths":[],"permitted_checkout_paths":[],"browser_authority":"deny","local_renderer_authority":[]}' \
                   --orch-store "$ORCH_STORE" \
                   --snapshot <frontier-snapshot-id>
```

Any affected-unfixed match produces a findings verdict and a fix-forward round.
Only after a passing variant-analysis verdict does ordinary diff review run,
also pinned to the implementation lease and exact reviewed subject:

```sh
cmux-fleet send --node <independent-review-lane>=<node> --stage review \
                   --lanes <independent-review-lane> \
                   --reviewed-lease <implementation-lease-id> \
                   --base-revision <reviewed-tip> \
                   --policy '{"schema_version":1,"source_file_ceiling":0,"generated_artifact_treatment":"count","allowed_generated_paths":[],"permitted_checkout_paths":[],"browser_authority":"deny","local_renderer_authority":[]}' \
                   --orch-store "$ORCH_STORE" \
                   --snapshot <frontier-snapshot-id>
```

The dispatch is **captured before it is sent** (capture-before-dispatch is
fail-closed: the send aborts if lease preparation or capture fails). Every
worker must be a schema-v2 worker lane with exact session, launch, transport,
repository, checkout, and resolved `orch` bindings. The immutable execution
lease also binds lifecycle epoch, attempt, base revision, and structured
dispatch policy; implementation and both review-class stages use isolated
checkouts.
The fleet publishes one private session binding per worker surface before the
first prompt transport, so hooks recover the lease and policy without relying
on post-launch environment mutation. One surface cannot carry multiple active
node leases. An empty `permitted_checkout_paths` list means lease preparation
attaches the exact isolated checkout; it is not open path authority. The
legacy `source_file_ceiling` field is accepted but never limits changed-file
cardinality. Generated-artifact treatment and allowed paths, browser authority, and named local renderer
authority remain explicit parts of the closed policy. Variant-analysis and
ordinary review dispatches additionally require
`--reviewed-lease <implementation-lease-id>`, exact `--base-revision
<reviewed-tip>`, and a lane independent from implementation.

| Verb | What it does |
|---|---|
| `orch route <node> --stage <s>` | Resolve the full coding-agent invocation for a node+stage; aliases and model/effort mismatches fail closed. |
| `orch template assign <node> <template>` | Assign a stage template (tier1-impl, tier2-impl, measurement, docs, gate-only). |
| `orch template render <node> --stage <s>` | Render the stage prompt with the context slot filled. |
| `orch capture dispatch --node <n> --lane <l> --stage <s> [--slice ...]` | Low-level dispatch capture (cmux-fleet calls this). |
| `orch capture result --node <n> --lane <l> --attempt <a> --outcome <o>` | Reconcile a semantic outcome: delivered, positively unsent, verification unknown, worker started/idle/terminal. Idle and unknown remain capacity-owning. |
| `orch claim <node> --type <t>` | Lease-bound lane claim. Worker identity comes from the launch environment; copied `--author` text is refused for protected claims. |

---

## 7. Record evidence

Evidence is what gates completion. Each stage has a predicate; the evidence
engine re-reads primary sources and fails closed (a `state=done` job or a "DONE"
line is terminality, never pass evidence).

| Verb | What it does |
|---|---|
| `orch stage complete <node> <stage>` | Complete a stage iff its evidence predicate is satisfied (idempotent per epoch). Raises if evidence is missing. |
| `orch verdict <node> --stage <s> --verdict <v> --reason <r>` | Record a verified review verdict (needs a non-empty reason). |
| `orch gate <node> <stage>` | Evaluate the stage predicate now and record a verified gate_result (pass or fail, with the evidence reason). |
| `orch job submit <node> --stage <s> --spec <file> --tree-sha <sha> --purpose <text>` | Submit a job to the Mac Mini job service and capture the binding. |
| `orch job poll <node> --stage <s>` | Poll the bound job once (two-step poll: terminality from state, pass from the exact sentinel). |
| `orch adjudicate <node> --subject <s> --verdict <v> --reason <r>` | Record a verified adjudication (a reasoned judgment call). |
| `orch override <node> --stage <s> --class <c> --reason <r>` | Create a pending override request; it changes no evidence until exact interactive control-session approval. |
| `orch lane-outcome <node> --outcome <o> --reason <r>` | A lane's explicit non-completion (blocked / transferred / cancelled). Lets a lane account for why it could not finish. |

---

## 8. Solve: the master's completion judgment

`solved` is the master's call, and it is evidence-gated and git-decoupled from
`on_main` (observed integration).

| Verb | What it does |
|---|---|
| `orch solve <node> [--reason <text>] [--tip <sha>]` | Solve the node iff it has passing variant-analysis and ordinary review verdicts plus a green gate on the exact implementation tip in the current epoch. `--tip` seeds the work-head SHA so a later reconciling sweep can detect when it lands on main. Fail-closed: refuses without evidence. |
| `orch accept-and-solve <node>` | Advance the currently legal acceptance sequence, stop with the exact next verdict/gate command when evidence is missing, and solve only on green bound evidence. |
| `orch auto-solve` | Solve every in-acceptance node that already has full green evidence (runs in the sweep). |
| `orch merge-record <node> --tip <sha> --base <b>` | Record a verified merge fact (ancestry-checked; draft merges read as non-completion). |
| `orch reconcile-integration` | Detect, per git, which solved nodes have landed on main (`commits_ahead(main, tip) == 0`) and record the observed on-main fact. |

**Two-part unblock gate.** A hard-blocker is satisfied only when its source is
`solved` **AND** observed `on_main`. Unknown integration reads as not-on-main
(fail-closed), so a successor never unblocks on a judgment that has not actually
landed.

---

## 9. Reconcile and sync: keep the DAG honest

The DAG does not update itself from git activity. You reconcile it.

| Verb | What it does |
|---|---|
| `orch reconcile-observed --idle <lanes>` | Record a diagnostic `worker_idle` observation. It never releases capacity; only positive non-delivery or explicit worker terminality closes a dispatch. |
| `orch reconcile-integration` | Git-sync solved -> on-main (section 8). |
| `orch reconcile historical-completion <node> --tip <sha> --base <canonical-ref> --repo <root> --reason <why>` | Request an operator-approved backfill for work completed outside the lease era. Resolves exact commits and requires the tip to be contained in canon; it changes no state until control-TTY approval. |
| `orch auto-solve` | Evidence-sync in-acceptance -> solved (section 8). |
| `orch reconstruct ledger <file.md>` | Parse a dated markdown ledger (H2/H3 sections) and emit candidates; you map them to events. |
| `orch reconstruct ingest <events.json>` | Validate and append LLM-mapped reconstructed events. Every event is marked `reconstructed` + `ledger-transcribed` with a source pointer; unrepresentable items become explicit findings, nothing is dropped, no fabricated timestamps. |

**Reconstruct pattern (nachsourcen).** Use `reconstruct ledger` and
`reconstruct ingest` to preserve dated ledger claims and source pointers. These
claims do not carry live producer authority and therefore never close a node.
For work that verifiably landed before lease-bound orchestration, follow with
`reconcile historical-completion`; approval records a distinct historical
completion (`review_floor=not-asserted-historical`) and observed integration.
It does not fabricate an implementation lease or modern review evidence.

Note: the live store can be modified by a running orchestrator in parallel
(events with `author=orchestrator`). Reconcile in a quiet window to avoid a
stale snapshot; the lock and event-sourcing prevent corruption, not logical
races.

---

## 10. Control, authority, and integrity

| Verb | What it does |
|---|---|
| `orch pause --reason <r>` | Suspend enforcement (the Stop hook goes inert; deliberate break). |
| `orch resume` | Lift the enforcement pause. |
| `orch authority bind --proof-report <ref> --reason <r>` | Create a pending shadow-to-binding request. It does not flip authority before interactive approval. |
| `orch operator approve <nonce> --lane <control> --session <id> --lanes-config <file>` | From an actual TTY, load the registered control identity and apply exactly one request after the exact `APPROVE <nonce>` confirmation. |
| `orch operator cancel <nonce> --reason <r>` | Append a verified terminal cancellation without applying or deleting the pending request. |
| `orch operator list [--status pending|approved|cancelled] [--json]` | Project the authoritative lifecycle of operator requests; do not infer liveness from the original request payload. |
| `orch authority unbind --reason <r>` | Roll back to shadow mode. |
| `orch conformance` | Read-only deviation report in every authority mode: shadow reports without refusing; binding additionally enforces. Includes a compensating detector for uninstrumented observed-WORKING/no-capture activity. |
| `orch findings` | Surface store-integrity findings (dangling edges, unattributed activity, stale anchors). |
| `orch config show` / `orch config set <k> <v>` | Read / set validated config (e.g. `max_lanes`, `lane_stale_seconds`). |
| `orch monitor wake-arm/status/cancel/supersede/run ...` | Operate a durable, owner-bound semantic watcher outside the master session; wakeups survive compaction without busy screen polling. |
| `orch event append ...` | Low-level raw event append (the trusted single-writer escape hatch; backstopped by conformance's unattributed-activity detection). |

Transport-only control lanes are valid routing entries but cannot approve.
Approval requires operator-registered `session.id` and `session.launch_id`
metadata on the selected control lane. That metadata is an audit label, not a
claim of live cmux attestation; missing metadata and identity mismatches fail
separately.

**Shadow vs binding.** Shadow (default) records what you do and reports
deviations without refusing them. Binding refuses off-frontier dispatches
without a reasoned override. Flip to binding only after the reconstruction
proof passes.

---

## 11. Enforcement hooks (what runs automatically)

While the plugin is enabled, three hooks enforce the loop. They are env-gated
by role (section 1).

- **SessionStart (orchestrator).** Injects the brief + frontier WIP so a fresh
  session recovers state.
- **Stop (orchestrator).** Blocks your session from idling while startable work
  exists with free lane capacity; nudges a reconciling sweep when a lane has
  gone stale. Suspend with `orch pause`.
- **PreToolUse (orchestrator).** Denies raw `cmux send` / `send-key` dispatches
  (they bypass capture-before-dispatch); routes you to `cmux-fleet`.
- **PreToolUse (lane).** Resolves the owner-published session binding, records
  the first lease-bound tool call as one idempotent `worker_started`
  acknowledgement, and enforces checkout, mutation, browser, and renderer
  policy. SessionStart may precede fleet binding and is not start authority.
- **Stop (lane).** Blocks a worker lane from stopping until, for its dispatched
  node in the current epoch, it recorded either a stage-completion for its
  dispatch stage OR an explicit non-completion (`orch lane-outcome`). A silent
  walk-away is blocked with exactly what is missing named.

**Escape hatches** (never permanently trapped): `ORCH_LANE_STOP=force` (env,
immediate, logged) lets a wedged lane stop; releasing the dispatch via the
reconcile path is the durable release.

---

## 12. Full verb reference

```
Setup       project inspect/onboard/check · init · resolve-store · use ·
            profile write · config check/show/set
Orient      brief · frontier · watch · show · next · export · snapshot
Build       spawn · ingest · node register · edge add · block · event append
Lifecycle   state (--to; solved refused)
Dispatch    route · template assign/render · capture dispatch/result · claim
Evidence    stage complete · verdict · gate · job submit/poll · adjudicate ·
            override request · lane-outcome
Solve       accept-and-solve · solve · auto-solve · merge-record ·
            reconcile-integration
Reconcile   reconcile-observed · reconcile-integration · auto-solve ·
            reconstruct ledger/ingest
Control     pause · resume · authority bind/unbind · operator approve/cancel/list ·
            conformance · findings · monitor wake-arm/status/cancel/supersede/run
Hooks       hook session-start/stop/pretool/lane-stop (wired via the plugin)
```

Everything is event-sourced: state is a projection, provenance is on every
event, and the frontier, evidence gates, and enforcement hooks all fail closed.
When in doubt, `orch brief` to orient and `orch frontier` to see what is
actually startable.
