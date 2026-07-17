---
date: 2026-07-16
topic: self-steering-dag-execution
---

# Self-Steering DAG Execution Layer — Requirements

## Summary

Build the automation layer on top of the `orch` DAG store: package cmux-orchestrate as a default-off Claude Code plugin, activated only in dedicated orchestrator sessions launched via a `corch` alias, whose blocking hooks, per-stage prompt templates, task-class model routing, and store-generated ledger turn the orchestration program into a self-steering implementation chain. The full surface ships in v1; activation is phased by risk, not by feature: bookkeeping automation goes live immediately, frontier decision authority stays behind the existing U10 proof and `orch authority bind`.

---

## Problem Frame

The 5-day 250 MB orchestration session spent most of its intelligence on manual bookkeeping: hand-written ledger prose, hand-composed dispatch prompts, state re-derivation on every wake. The ledger record shows work was cut far too fine-grained (many micro-dispatches instead of continuous `ce-work` runs), the work -> code-review -> compound chain was neglected, and reviews repeated well past the point of value. Parallel-capable tasks sat idle because dispatch depended on orchestrator attention, while discovered side problems pulled sessions into subleafs.

The `orch` store (shipped 2026-07-16) now holds the DAG, evidence-gated stages, and a ranked frontier — but every interaction is a manual CLI invocation. Nothing triggers the orchestrator when a blocker falls, nothing renders dispatch prompts, nothing enforces the chain, and the ledger is still written by hand.

---

## Key Decisions

- **Two-stage activation, preserving the shadow program.** Bookkeeping automation (auto-ledger, capture, templates, routing, claims) activates immediately; it carries no decision authority. The layer that decides *what runs next* stays advisory until the U10 proof passes and `orch authority bind` flips it. The proof program built earlier the same day is unchanged.
- **Claude Code plugin as the delivery vehicle, default OFF.** The cmux-orchestrate skill directory gains a plugin manifest and `hooks.json` (zero-install skills-dir plugin form), so hooks auto-register on load and the whole system is one versioned unit. The plugin is disabled by default: blocking hooks must never leak into ordinary coding sessions (a Stop hook reading an open frontier would otherwise trap every normal session). A dedicated `corch` launcher alias (sibling of the existing `claudep`/`claudepk` launchers) starts an orchestrator session with exactly the orchestration and compound-engineering plugins enabled and everything else off. `managed`-scope lockdown (non-overridable hooks) is deferred: it would lock us out while we still develop the system. Later Codex/Pi support reuses the CLI and templates behind thin adapters.
- **Blocking hooks, not advisory ones (maximum enforcement).** The orchestrator's Stop hook blocks idle while the frontier has startable nodes; a PreToolUse gate denies work dispatches outside the sanctioned CLI and injects the routed model/effort; stage completion is refused without store evidence. Everything fails closed. The only escape hatch is a logged verb (`pause`/`override` with reason), never hook removal.
- **Plan-clocked push with same-slice pull.** Dispatch grain is a plan slice (bundle of parallel-safe nodes), not a node: lanes run continuously unit-to-unit (the 245 pacing standard) and report per-node via `orch claim`. A lane may pull the next startable node of its *own* slice via hook; cross-plan pull is refused. This buries the too-fine-grained failure mode without importing merge races, and keeps the bind question clean (lanes only pull what the frontier already released).
- **Ledger inversion.** The store is the single source of documentation truth; ledger artifacts are generated via `orch export`. Hand-written ledger prose is retired. Granularity becomes export policy: node lifecycle transitions and stage results, not micro-entries.
- **Chain as data, review policy as tier.** The stage sequence plan -> work -> gate -> review -> compound is enforced by the existing evidence-gated stage machinery. Review policy codifies the risk-tier model: Tier-2 gets one implementation round plus a wave review (cap 2); Tier-1 full ceremony only on money/RULE-1 paths. The node's `task_class` selects template, tier, and model route.
- **Static routing table, no classifier.** `task_class` -> launcher profile (lane launcher, model, effort) is a versioned config lookup. The stage already names the class deterministically, so an LLM router adds nothing (code-over-LLM routing per OpenAI Agents SDK guidance; LiteLLM-style static map). The DAG stores the class; config stores the mapping, because models change faster than the DAG.
- **The orchestrator delegates only.** It reads, plans, and dispatches; it never implements (Factory.ai delegator pattern, already our orchestration/implementation split). Its intelligence goes into sequencing, slice cuts, and the dynamic prompt part — the static parts are pre-formulated.

```mermaid
flowchart TB
  CORCH[corch launcher: orchestration + CE plugins only] --> SS
  subgraph orchestrator [Orchestrator session]
    SS[SessionStart hook: inject brief] --> LLM[orchestrator]
    STOP[Stop hook: block idle while frontier open] --> LLM
    LLM -->|render stage template + dynamic slot| DP[dispatch]
  end
  DP -->|PreToolUse gate: sanctioned CLI only, model routed| FLEET[cmux-fleet send, auto-captured]
  FLEET --> LANE[lane: continuous ce-work over slice]
  LANE -->|orch claim per node| S[(orch store)]
  LANE -->|lane Stop hook: pull next node, same slice only| S
  S --> FR[frontier + WIP governor] --> STOP
  S -->|stage gates: no evidence, no done| S
  S -->|orch export auto| LEDGER[generated ledger docs]
```

---

## Actors

- A1. **Orchestrator session** — Claude Code session launched via `corch` with plugin hooks active; sequencing, slice cuts, dynamic prompt parts, exceptions.
- A2. **Claude Code lanes** — implementation/review sessions with lane-side hooks (claim contract, same-slice pull).
- A3. **Codex lanes (cm/cy/cyd)** — same template contract, but no hook enforcement; compensated by orchestrator-side verification.
- A4. **orch CLI** — store, frontier, gates, export; the only sanctioned mutation path.
- A5. **User** — launches orchestrator sessions, interrupts, owns authority decisions (bind, held-out pinning) and tier policy changes.

---

## Requirements

**Plugin packaging and launch**

- R1. cmux-orchestrate ships as a Claude Code plugin in skills-dir form: plugin manifest plus `hooks.json` alongside the existing skill, with hooks auto-registered on load.
- R2. The plugin is default off: ordinary Claude Code sessions load neither its hooks nor its enforcement; activation is per-session and deliberate.
- R3. A `corch` launcher alias starts an orchestrator session with exactly the orchestration and compound-engineering plugins enabled and all other plugins off, ready to work the program.
- R4. Enforcement hooks remain user-overridable during development; a later hardening step may move them to `managed` scope.
- R5. All intelligence lives in the orch CLI and the template files; hooks are thin adapters, so Codex/Pi equivalents can be added later without redesign.

**Enforcement (blocking, fail-closed)**

- R6. Orchestrator Stop hook: while the frontier has startable nodes and no pause is active, ending the turn is blocked and the top frontier action is injected as the continuation reason.
- R7. PreToolUse dispatch gate: work dispatches to lanes must go through the sanctioned CLI (cmux-fleet); raw sends are denied with a reason naming the sanctioned path.
- R8. Stage completion is refused without the stage's required store evidence; skipping the review stage is structurally impossible.
- R9. Enforcement is suspended only by a logged verb (pause or override with reason) recorded in the store, never silently and never by removing hooks.
- R10. Codex lanes: the dispatch template contractually requires `orch claim` milestones, and the orchestrator verifies claims against primary sources before stage transitions (compensating for absent hook enforcement).

**Templates and routing**

- R11. Each stage (plan, work, review, compound) has a versioned prompt template in the plugin repo: a hardcoded invocation-plus-standing-instructions part and exactly one dynamic context slot the orchestrator fills (rendered from `orch brief`).
- R12. Each node carries a `task_class`; a versioned routing config maps it to a launcher profile (lane launcher, model, effort) as a static lookup — docs tasks route to cheap models, review routes to a different model than implementation.
- R13. Template versions are recorded on dispatch so outcome quality per template version is measurable from the store.

**Dispatch, parallelism, anti-drift**

- R14. Dispatch grain is the plan slice (parallel-safe node bundle respecting file-collision edges); lanes run unit-to-unit continuously and claim per node; per-node dispatches are the exception, not the default.
- R15. Same-slice pull: a lane may pull the next startable node within its dispatched slice; pulls across plan boundaries are refused.
- R16. WIP governor: the frontier computes justified lane count (cap 5; a critical-path bottleneck yields 1) and slice cuts follow it.
- R17. The review chain runs per slice/wave: work -> code-review -> compound, with review rounds capped by tier policy (Tier-2 cap 2) and compound once per plan/wave.
- R18. Discovered problems become backlog nodes with a `spawned-from` edge by default; the frontier serves only in-scope nodes, so side problems cannot displace planned work without an explicit decision.

**Auto-ledger**

- R19. Ledger artifacts are generated from the store via `orch export`; hand-written ledger prose is retired.
- R20. Export runs automatically on store-changing verbs, so documentation exists without agent action and can always be read back via `brief`/`export`.

**Authority (two-stage)**

- R21. All bookkeeping automation (capture, claims, templates, routing, export, hooks) activates immediately, in shadow mode with respect to decisions.
- R22. Before bind, the Stop hook enforces liveness (no idle while work exists) but the orchestrator freely chooses among startable nodes, with divergences captured; after `orch authority bind`, deviating from the frontier requires the override verb.

---

## Acceptance Examples

- AE1. **Covers R2, R3.** An ordinary `claude` session in the tct repo loads no orch hooks and is never idle-blocked; a `corch` session has the hooks active and receives the frontier brief at SessionStart.
- AE2. **Covers R6, R9.** Frontier has three startable nodes and the orchestrator tries to end its turn: the Stop hook blocks and injects the top action. With `orch pause` active, the turn ends normally and the pause event is in the store.
- AE3. **Covers R7.** The orchestrator issues a raw `cmux send` to a lane: the call is denied with a reason naming cmux-fleet; the same dispatch through cmux-fleet passes and is auto-captured.
- AE4. **Covers R8.** A node in stage review with no verdict event receives a stage-completion attempt: refused; after the verdict verb records evidence, the transition passes.
- AE5. **Covers R14, R15.** Lane cm finishes node u13 of its slice: pull returns u14 from the same slice; when the slice is exhausted, pull returns nothing and the lane reports done; a startable node from another plan is never returned.
- AE6. **Covers R12.** A node with `task_class: docs` resolves to the cheap-model profile; `task_class: review` resolves to a model different from the implementation profile; the mapping changes by editing config, not the DAG.
- AE7. **Covers R19, R20.** After a merge-record verb, the exported ledger contains the transition without any agent writing prose.
- AE8. **Covers R21, R22.** Before bind: the orchestrator picks frontier rank 3 over rank 1 without an override, and the divergence is captured. After bind: the same deviation is refused until an override with reason is recorded.

---

## Scope Boundaries

**Deferred for later**
- External daemon / headless operation without a live session (candidate post-bind extension; until then, no session means the flow deliberately stands still).
- Cross-plan worker-pull (frontier as a global job queue).
- `managed`-scope hook lockdown.
- Concrete Codex/Pi hook adapters (portability is a design constraint now, adapters come later).
- Template content tuning (mechanics and versioning now, optimization over time).

**Outside this system's identity**
- An auto-dispatch engine without LLM judgment: orch stays a scheduler-oracle; the orchestrator's intelligence drives the project.
- Swarm/consensus machinery (single-operator fleet).
- LLM-classifier routing (the stage names the class deterministically).

---

## Dependencies / Assumptions

- The orch store and verbs shipped 2026-07-16 (frontier, brief, export, capture, claim, template assign, authority bind) are the substrate; this layer adds no second store.
- Claude Code hook contracts as officially documented: Stop `decision:"block"` with injected reason, PreToolUse `permissionDecision:"deny"` and `updatedInput`, SessionStart `additionalContext`, plugin `hooks.json` auto-registration in skills-dir plugins.
- Claude Code supports per-session plugin enable/disable so `corch` can activate exactly two plugins (verify the concrete mechanism during planning: launcher flags vs settings profile).
- The U10 proof program and the parked review findings (A1/A2/A3) proceed unchanged and are not part of this scope.
- cmux-fleet.py remains the sanctioned dispatch path.
- Assumption: lane-side hooks can be installed per lane session without interfering with the tct project's own hooks (verify during planning).

---

## Outstanding Questions

**Deferred to Planning**
- Which hook event carries the stage-gate on the orchestrator side (TaskCompleted vs PostToolUse) given plugin hook capabilities.
- Concrete per-session plugin activation mechanism for `corch` (launcher flags vs settings profile vs env), and where the alias lives.
- How lane-side hooks are installed per lane pane without polluting tct repo settings.
- Export trigger points: per store-changing verb vs debounced.
- Routing config location and schema within the plugin.
- Who assigns `task_class` at node creation (ingest default plus orchestrator override is the working assumption).

---

## Sources / Research

- Predecessor artifacts: `docs/brainstorms/2026-07-16-stateful-dag-orchestration-requirements.md`, `docs/plans/2026-07-16-001-feat-orch-scheduler-oracle-plan.md` (store, stages, frontier, shadow/bind program).
- Web research (2026-07-16): Claude Code hooks reference (blocking contracts: Stop/SubagentStop block, PreToolUse deny/updatedInput, SessionStart inject) — code.claude.com/docs/en/hooks; plugins reference (skills-dir plugin, `hooks.json` auto-registration, `managed` scope, agents cannot carry hooks) — code.claude.com/docs/en/plugins-reference; claude-flow (event store as single source of truth; avoid consensus machinery); Factory.ai (delegator-only orchestrator); OpenAI Agents SDK (code-over-LLM routing, guardrails); LiteLLM routing (static task-class map, avoid usage-based routing); PromptLayer/LangSmith (versioned per-stage templates with release labels).
