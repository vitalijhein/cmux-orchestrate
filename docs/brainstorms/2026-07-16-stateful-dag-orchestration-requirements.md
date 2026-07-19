---
date: 2026-07-16
topic: stateful-dag-orchestration
---

# Stateful DAG Orchestration (`orch`) — Requirements

## Summary

Build a scheduler-oracle CLI (`orch`) backed by an event-sourced store that holds the whole orchestration program as a DAG: work units are nodes with stage templates and fail-closed evidence gates, dependencies are typed edges, and the CLI computes a frontier the LLM orchestrator dispatches from. Deliverable 1 is a thin live layer (`orch brief` state projection plus auto-capturing dispatch and job wrappers) deployed alongside the existing prose process on the next orchestration program. Deliverable 2 reconstructs the 5-day Plan000-009 run into the store and proves the system with a targeted replay: the three named traps plus a sampled, partly user-pinned decision-point set, replayed against point-in-time graph state. The frontier becomes binding only after that proof, and live operation then continues from the store.

---

## Problem Frame

A 5-day, ~250 MB orchestration session over Plan000-009 exposed the cost structure of prose-based state. Every compaction required a hand-written keep-verbatim payload; every wake re-derived the queue from ledger prose, screen reads, and the task board. Most of the transcript volume was re-discovering state the session had already known once.

Adjudications degraded as prose: do-not-re-raise lists, rejected findings with reasons, and review-scope anchors went stale (a rebase invalidated the bounded-review anchor silently). Gate provenance was discipline-dependent rather than structural: the DONE-sentinel trap (job `state=done` proving only the wrapper exited) and the censored-timing trap (pytest-timeout kill times read as measurements for ~6 hours) were both failures of the orchestrator's own reading of its verification, caught only by external correction. A structured record helps against this class only when its predicates re-read the primary sources, making such failures visible on independent re-read.

The executed graph was ~70% emergent: the CU8 perf saga alone spawned roughly 8 unplanned units in 24 hours (control measurement, bisect, COW, COW2, canon attribution, unit-failure split). The static plan DAG existed only as prose docs (critical-path doc, collision matrix, wave plans), so following it, updating it, and proving it was manual every time.

---

## Key Decisions

- **Scheduler-oracle, not recorder, not engine.** The CLI owns state and computes the frontier; the LLM orchestrator keeps adjudication, verdicts, and dispatch prose. Once the frontier is binding, any deviation is an explicit, reasoned override event. An active auto-dispatch engine was rejected: judgment stays with the LLM, determinism comes from store plus frontier.
- **Work units are nodes; dependencies are typed edges.** The rich record ("open it and see everything") attaches to nodes; reprioritization and blocker discovery become pure edge operations that never touch history.
- **Event-sourced, dual-writer, claim/verified split — with structural verified capture.** All writes are append-only events; node state is a projection. Lanes write their own history as `claim` events from their worktrees. `verified` events are not manual appends: they are emitted as a mandatory side effect of the verifying verbs themselves (gate wrapper, merge verb, review-verdict verb, adjudication verb), and their evidence predicates re-read primary sources (job-service logs and exit codes, raw gate output) rather than orchestrator-transcribed lines. Scheduling trusts only `verified`.
- **JSONL per node + `graph.json`, outside the repo.** Lane worktrees sit on diverging branches, so a git-tracked in-repo store would fork per lane; the store lives at a shared per-project path, and the durable PR artifact becomes a rendered export committed to `docs/agent-runs/`. The store path must sit on a local, non-synced filesystem, and projections carry a torn-write guard (R3).
- **Stage templates with fail-closed evidence gates.** Node types (`tier1-impl`, `tier2-impl`, `measurement`, `docs`, `gate-only`) define stage sequences as data; each stage declares required evidence, and stage completion is refused without it. The risk-tier process becomes data instead of dispatch prose.
- **Live-thin-first, validation second.** The thin live layer (brief + auto-capture) deploys on the next program alongside the prose process, delivering value immediately and gathering a forward corpus. The 5-day run is reconstructed as the validation corpus and replayed in a targeted proof: the three named traps, a sampled decision-point set replayed against point-in-time graph state, and an oracle-quality measurement against an authority independent of the historical orchestrator (user-pinned held-out decisions plus forward shadow scoring). Binding frontier authority follows the proof; live operation continues from the store with no separate migration.

```mermaid
flowchart TB
  subgraph sources [Historical sources]
    L[docs/agent-runs ledgers]
    G[git history]
    B[task board]
    J[Mini job service]
    T[transcripts + dispatch files]
  end
  sources --> X[extractors] --> S[(store: JSONL per node + graph.json)]
  S --> O[frontier oracle]
  O --> LLM[LLM orchestrator]
  LLM -->|cmux-fleet dispatch, auto-captured| LN[lanes]
  LN -->|claim events| S
  LLM -->|verifying verbs emit verified events| S
  S --> E[rendered export -> docs/agent-runs/]
  S --> R[targeted replay -> divergence + quality report]
```

---

## Requirements

**State model and store**

- R1. Work units are nodes carrying a stable id, plan origin, stage template, and an append-only event log; dependencies are typed edges (`hard-blocker`, `soft-ordering`, `file-collision`, `spawned-from`).
- R2. Node state (stage, progress, verdicts) is a projection of its event log; no mutable state exists outside events.
- R3. The store lives at a shared per-project path outside any repo worktree: one JSONL event file per node plus `graph.json`; graph mutations go through the CLI under a lock, event appends are atomic single-line appends safe for concurrent lane writers. Two hard preconditions guard this: the store path resides on a local, non-network, non-cloud-synced filesystem (append serialization holds only there), and projection carries a torn-write guard that detects and surfaces a corrupt line instead of silently absorbing it.
- R4. Every event carries timestamp, author, authority (`claim` or `verified`), event type, and source refs where applicable (session id, job id, tree sha, commit sha, doc pointer). A value the writer does not know is explicitly absent, never defaulted (RULE 1 applies to the store).
- R5. A human-readable export of program and node state is rendered from the store and committed to `docs/agent-runs/` as the durable PR artifact; the export is a projection, never an authority.

**Scheduler oracle**

- R6. The CLI computes the frontier: nodes startable now given open edges, lane capacity, and tier rules.
- R7. Frontier ranking: unblock fan-out first, then critical-path length, with tier and lane context-warmth as tiebreakers.
- R8. Once the frontier is binding (post-proof, R26), the orchestrator dispatches from it; any deviation requires an override event with a reason.
- R9. Frontier and ranking are queryable with explanations (why a node ranks first, what blocks a node).

**Capture and writers**

- R10. Dispatches through `cmux-fleet` automatically append a `dispatched` event (prompt text, lane, timestamp) to the target node.
- R11. Mini job submissions go through a CLI wrapper that appends `job_submitted` (job id, tree sha, purpose) and, on terminal state, `job_finished` whose evidence is read from the job service's own log and exit code (gate-own sentinel, result lines), never from an orchestrator-transcribed copy. For timed runs the wrapper also records the measured wall seconds, the configured timeout ceiling, and whether a timeout kill fired.
- R12. Lanes append `claim` events from their worktrees (commits, markers, session ids, intermediate results). `verified` events (gate results, verdicts, merges, adjudications including rejected findings with reasons) are emitted as a mandatory side effect of the verifying verbs themselves; no verified fact exists as a separate manual append.

**Stage machine and evidence gates**

- R13. Stage templates are data: a named template per node type defines its stage sequence (the CE pipeline for `tier1-impl`; reduced sequences for `tier2-impl`, `measurement`, `docs`, `gate-only`). New templates are definable without code changes.
- R14. Each stage declares required evidence as predicates over the event log (e.g. review completion requires a `verdict` event with reviewer session; a Mini gate stage requires job id, tree sha, gate-own sentinel, and the exact recall line). Predicates evaluate against primary sources re-read at evaluation time (the job service's log and exit code, raw gate output); the schema names which sources are authoritative and which are orchestrator-transcribed. A measurement stage's evidence includes measured wall seconds, the configured timeout ceiling, and the kill flag; a duration at or near the ceiling, or a fired kill, fails closed as censored/unknown rather than passing as a measurement. Stage completion is refused when evidence is missing.
- R15. An evidence override verb exists: loud, reason-mandatory, logged; a mis-specified evidence rule can never hard-stall the run, and no silent bypass exists.
- R16. Every completed stage carries a concise result-summary event, so opening a node reads as a precise history without consulting transcripts.

**DAG mutation and subleafs**

- R17. CLI verbs add, block, unblock, and re-edge nodes mid-run; discovering a blocker is one operation that adds the edge and re-ranks the frontier.
- R18. Subleaf spawn creates a child node with a `spawned-from` edge and provenance (finding, file:line, discovering session); subleafs default to the backlog, entering the frontier only via an explicit blocking edge or priority pin.
- R19. Plan ingestion is LLM-extracted and CLI-validated: cycle detection, dangling references, orphan nodes; re-ingesting an updated plan shows a diff against the existing graph.

**Reconstruction and replay proof**

- R20. The full Plan000-009 run is reconstructed into the store from the ledgers, git history, task board, Mini job history, dispatch files, and session transcripts; every reconstructed event is marked `reconstructed` with a source pointer.
- R21. Event-level completeness (units, stages, jobs, shas, verdicts, blockers, merges) is mandatory; prompt- and session-id-level detail is best effort; unknown fields stay unknown.
- R22. The replay harness replays a targeted proof corpus, not the exhaustive run: the three named trap scenarios (R23) plus a sampled decision-point set. Replay reconstructs graph state as of each decision point (nodes and edges visible only from their discovery timestamps; in-ledger retroactive corrections encoded as later events), so the oracle is scored on the partial knowledge the live orchestrator had, and it states how ranking degrades when a startable node's true fan-out is still emergent. Every divergence in the corpus is classified as oracle bug, historical orchestrator error, or legitimate override; classification counts are a coverage metric, not a quality metric.
- R23. The known traps of the run are regression cases: censored-timing measurements, the DONE-sentinel job, and the stale review anchor after a rebase must be provably caught by evidence gates in replay.
- R24. Every occurrence in the historical record must be representable in the schema; unrepresentable occurrences are schema findings that block go-live until resolved.
- R28. Oracle quality is measured against an authority independent of the historical orchestrator: a held-out set of decision points whose correct action the user pins in advance, plus forward scoring from the shadow deployment (R26). The quality result is reported separately from divergence coverage.

**Live operation**

- R25. `orch brief` renders the five-block resume payload (baseline numbers, lane map, settled, queue, traps) from the store at any time, replacing hand-written compact payloads.
- R26. The thin live layer (R25 brief plus R10/R11 capture) deploys on the next orchestration program alongside the prose process before any binding authority. After the targeted proof passes, the frontier becomes binding (R8) and live orchestration continues from the store; no separate migration step exists.
- R27. Armed monitors and watchers are registered in the store so a post-compaction session can re-arm from state instead of memory.

---

## Actors

- A1. Orchestrator LLM session: dispatches from the frontier, verifies, adjudicates, merges; its verifying verbs emit `verified` events.
- A2. Lane agents (Codex in cmux panes, own worktrees): build, self-report `claim` events via the CLI.
- A3. `orch` CLI and store: single source of truth, frontier oracle, evidence gatekeeper.
- A4. User: sets directives, tiers, and priority pins; pins the held-out quality set; receives briefs and proof reports.

---

## Key Flows

- F1. Wake cycle
  - **Trigger:** Monitor event or cron wake.
  - **Steps:** `orch frontier` returns ranked startable nodes with explanations; orchestrator dispatches via `cmux-fleet` (auto-captured); verifying verbs land verified events; export re-rendered and committed.
  - **Covers:** R5, R6, R7, R8, R10, R12.
- F2. Stage completion with evidence
  - **Trigger:** Lane claims a stage done.
  - **Steps:** Claim event lands; orchestrator runs the verifying verb (gate job, review, merge), which emits the verified event from primary sources; `orch stage complete` passes only if the stage's evidence predicates hold, else lists what is missing.
  - **Covers:** R11, R12, R14, R15, R16.
- F3. Blocker discovery and reprioritization
  - **Trigger:** A node turns out to depend on an unfinished node in another plan.
  - **Steps:** One CLI operation adds the `hard-blocker` edge with reason; frontier re-ranks; the blocking node's rank rises via unblock fan-out; the blocked node parks without losing history.
  - **Covers:** R1, R7, R17.
- F4. Subleaf spawn
  - **Trigger:** A review or build surfaces a relevant, non-blocking problem.
  - **Steps:** `orch spawn` creates the child with provenance; it enters the backlog; the main frontier continues undisturbed; the subleaf is scheduled later or into a sub-session.
  - **Covers:** R18.
- F5. Targeted reconstruction replay
  - **Trigger:** Extractors have populated the store from historical sources.
  - **Steps:** Replay walks the trap scenarios and the sampled decision points against point-in-time graph state; divergences are classified; the held-out quality set is scored against the user-pinned actions; the proof report aggregates representability, divergence coverage, trap catches, and the independent quality result.
  - **Covers:** R20, R22, R23, R24, R28.

---

## Acceptance Examples

- AE1. **Covers R14.** Given a `tier1-impl` node whose review stage has no `verdict` event, when `orch stage complete` runs for that stage, then it fails with the missing predicate named; after the review-verdict verb emits a verified `verdict` event with reviewer session id, the same command passes.
- AE2. **Covers R8, R15.** Given the binding frontier ranks node X first, when the orchestrator instead dispatches node Y with `--override "user pinned Y at 09:12"`, then the dispatch proceeds and the override event with reason is visible in the brief and the export.
- AE3. **Covers R12, R14.** Given a lane claims "recall green", when the scheduler evaluates the gate stage, then it stays incomplete until the gate wrapper has emitted a `verified` event whose evidence was read from the job service's own log: job id, tree sha, the gate-own sentinel, and the exact line `22 passed, 1 skipped`.
- AE4. **Covers R11, R14, R22.** Given a reconstructed CU8 candidate probe whose recorded wall seconds sit at the configured 180s ceiling with a fired kill flag, when the measurement stage's evidence predicate evaluates, then the probe fails closed as censored/unknown instead of passing as a measurement, and the divergence report marks the historical candidate-hunting phase as an orchestrator error the gate would have surfaced hours earlier.
- AE5. **Covers R4, R21.** Given a historical dispatch whose prompt text is no longer recoverable, when the event is reconstructed, then the prompt field is absent and the event is marked `reconstructed` with its source pointer; it is never filled with an empty string.
- AE6. **Covers R19.** Given an updated plan doc whose extraction introduces a dependency cycle, when it is ingested, then the CLI refuses with the cycle path and no partial graph mutation occurs.
- AE7. **Covers R22.** Given the decision point immediately before the CU8 saga spawned its child units, when replay reconstructs point-in-time graph state, then the frontier is computed without the not-yet-discovered children and the ranking explanation reflects only edges known at that timestamp.

---

## Success Criteria

- The proof report shows: 100% of historical occurrences representable (R24), the targeted replay corpus fully classified against point-in-time state (R22), all three named traps caught by evidence gates (R23), and an oracle-quality result against the independent authority (R28), reported separately from divergence coverage.
- `orch brief` at the final reconstructed timestamp carries at least the information content of the last hand-written compact payload, verified by side-by-side comparison.
- After cutover, a wake cycle needs no ledger-prose re-derivation and no screen reads for state recovery; state questions are answered by CLI queries.
- Zero unlogged deviations: every frontier departure and every evidence bypass exists as a reasoned event.

---

## Scope Boundaries

- No auto-dispatch engine or daemon: the LLM orchestrator remains the executive; `cmux-fleet` remains the dispatch mechanic and is instrumented, not replaced.
- No UI: visualization is at most a render verb (e.g. mermaid export); the CLI is the product surface.
- No store writes from the Mini: job facts are recorded by the submitting side's wrapper.
- No deterministic plan-markdown parser: the LLM extracts, the CLI validates.
- The CE skills (`ce-plan`, `ce-work`, `ce-code-review`, `ce-compound`) are referenced by stage templates, not rewritten.

---

## Dependencies / Assumptions

- Historical sources are sufficiently retained: ledgers and git are complete; the Mini job service still holds the run's job records; session transcripts exist on disk. Scratchpad dispatch files are session-scoped and partially gone, which the best-effort prompt-level fidelity (R21) absorbs.
- The ledger prose is the primary event-level source and is assumed complete per event for the run (it was committed per event by discipline).
- Concurrent appends from multiple worktree lanes to per-node JSONL files are safe via atomic single-line appends provided the store resides on a local, non-synced filesystem (R3); the torn-write guard at projection time backstops the residual risk. Only `graph.json` needs a lock.
- `cmux-fleet` and the job-submit path can be instrumented without changing lane behavior.

---

## Outstanding Questions

**Deferred to Planning**

- Exact pydantic schema (event taxonomy, node/edge models) and the CLI verb surface.
- Store directory location (constrained by R3 to a local, non-synced filesystem), locking mechanics, and backup strategy (e.g. the store dir as its own git repo).
- Transcript-mining budget: how much prompt/session-level fidelity to extract from the 250 MB transcript versus ledger-plus-git-only reconstruction.
- Replay corpus composition: which decision points enter the sampled set and the user-pinned held-out quality set, and how legitimate historical overrides are seeded.
- Concrete stage-template definitions per tier, aligned with the risk-tiered process amendment in docs/agent-runs/plan000-critical-path.md.
