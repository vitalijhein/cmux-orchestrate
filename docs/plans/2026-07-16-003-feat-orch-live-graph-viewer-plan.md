---
type: feat
origin: none
title: "feat: orch live graph viewer (Textual TUI pane)"
date: 2026-07-16
---

# feat: orch live graph viewer (Textual TUI pane)

**Target repo:** `cmux-orchestrate` (the skill package at `~/.claude/skills/cmux-orchestrate/`, public GitHub `vitalijhein/cmux-orchestrate`). All paths below are repo-relative to that package. The plan document itself lives in the `tct` repo under `docs/plans/`, following the same split used by the self-steering plan.

---

## Summary

A read-only, live-refreshing Textual TUI that renders the orch DAG in a dedicated cmux pane, so the operator can watch the graph fill, see what is blocked and why, and inspect any node's full detail on selection. It reads the append-only JSONL store through one side-effect-free read-model seam (`build_snapshot`), exposed both as a stable `orch snapshot --json` verb and consumed in-process by the viewer. The graph is shown as an interactive dependency tree (node-link edges rendered parent -> children, e.g. `u1 -> u2, u3`), with lifecycle status per node, a frontier/lanes header, and a node-detail panel. Nothing in the UI mutates the store; orchestration stays with the CLI and hooks.

---

## Problem Frame

The orch store is event-sourced and correct, but its state is only legible through point queries: `orch frontier`, `orch show <node>`, `orch export`, `ledger.md`. To answer "where do we stand right now, and what is blocking what" the operator has to run several commands and reconstruct the shape in their head. There is no single living view of the graph as it fills and blocks.

The operator wants a ledger they can *watch*: a dedicated pane that always shows the current graph structure, the blocking relationships, the dispatch/lanes state, and (on demand) everything known about a single node, updating on its own as the store changes.

**In scope:** a live, read-only terminal viewer of one program's store (the DAG structure, lifecycle status, dependency edges, frontier/lanes/capacity, pause/authority mode, and per-node detail).

**Out of scope (non-goals):**
- Any mutation or orchestration action from the UI. The viewer never writes to the store, never dispatches, never claims. Control stays with `orch` verbs, `cmux-fleet.py`, and the hooks.
- A web UI or any renderer outside the terminal.
- A hand-drawn box-and-line ASCII graph with routed edges (rejected in KTD-2 for robustness; the dependency tree carries the node-link structure instead).
- Multi-program / multi-store dashboards. The viewer targets one store (the standard `ORCH_STORE` / `--store` resolution), matching every other orch verb.

---

## Requirements

- **R1** A single read-model function assembles the entire viewable state of one store into an immutable value, with no writes to the store (side-effect-free).
- **R2** The read-model is exposed as `orch snapshot --json` with a stable, documented JSON shape, reusable by other tools (codex/pi, future viewers).
- **R3** A Textual TUI (`orch watch`) renders that snapshot and refreshes automatically as the store changes, without the operator re-running anything.
- **R4** The primary view shows the DAG as a dependency tree: each node's node-link relationships to its successors are visible (`n1 -> n2, n3`), including DAG cross-edges (multiple blockers) without hiding any edge.
- **R5** Each node in the tree carries its lifecycle status (draft, dispatchable, in-stage, blocked, merged, ...), and blocked nodes show what blocks them.
- **R6** Selecting a node shows all known info for it: title, state + epoch, full `blocks` / `blocked-by` adjacency, assigned template + stage, routing/assignment, recent events, and any node-level findings.
- **R7** A header/summary region shows the frontier state: wip, lanes busy/free/stale, binding-vs-shadow authority, and a loud banner when the program is paused.
- **R8** Missing or unrecorded facts render as an explicit "unknown" and never as a fabricated valid-looking value (RULE 1, applied to the read side).
- **R9** The viewer degrades safely on a torn/partial store read: it surfaces the problem in-pane and keeps running, rather than crashing the pane.

**Success criteria:** running `orch watch` in a cmux pane shows the live graph; spawning a node or recording a transition in another pane is reflected within one refresh interval; selecting a node shows its full detail; the store gains no new frontier snapshots or events merely from watching.

---

## Key Technical Decisions

**KTD-1: Textual TUI, not Rich-live or hand-rolled ANSI.** (User selection.) The "select a node -> see all its info" requirement needs real keyboard-driven selection and a focus/detail split, which is Textual's core competency. Cost: a new dependency (`textual`, which pulls `rich`), added to `pyproject.toml` and `uv.lock`. Accepted because the interactivity requirement (R6) is central, not incidental.

**KTD-2: Dependency tree (node-link via parent -> children), not a routed ASCII graph.** (Resolves the user's "ich will auch die node-link Abhaengigkeiten, n1 -> n2,3, n4 -> n5" note.) A Textual `Tree` renders the real edge structure as parent -> children expansion, which *is* the node-link relationship, and stays legible at 200+ nodes. A hand-drawn box-and-arrow layout is a layout-engine rabbit hole and collapses visually on dense DAGs in a terminal. DAG cross-edges (a node with multiple blockers) are handled by rooting the node under one blocker and annotating the others inline (`also blocked-by: uX`), so no edge is hidden; the node-detail panel (R6) is the authoritative full-adjacency source.

**KTD-3: One side-effect-free read-model seam.** All viewable state is assembled by `build_snapshot(store) -> Snapshot` (a frozen dataclass). It calls `compute_frontier(store, persist=False)` so that *watching never persists frontier snapshots* and never appends events. This is the RULE-1 read-side guarantee: a read-only viewer that quietly mutated the store would be a defect. The same function backs both `orch snapshot --json` and the in-process viewer, so the JSON contract and the UI can never drift.

**KTD-4: Poll with mtime short-circuit and a threaded worker, not inotify.** The store is small append-only JSONL. A `set_interval` (default ~1s) fires a `@work(exclusive=True, thread=True)` worker that first checks the max mtime of `graph.json` + `nodes/*.jsonl`; if unchanged since the last build, it skips the rebuild entirely. This keeps the UI responsive (file I/O off the UI thread), avoids a filesystem-watch dependency, and stays idle-cheap (no busy CPU) so it is fine to leave running locally (RULE 0). The interval is configurable.

**KTD-5: Reactive snapshot drives a diff-based repaint that preserves UI state.** The App holds a `reactive` `snapshot`; a `watch_snapshot` handler rebuilds the tree/detail/header from the new value. Rebuilds preserve the currently selected node id and the set of expanded nodes across refreshes, so the view does not jump or collapse under the operator while they read.

---

## High-Level Technical Design

Component and data flow. The store is the only source of truth; everything to the right is projection.

```mermaid
flowchart LR
    subgraph store["orch store (append-only JSONL)"]
        G[graph.json<br/>nodes + edges + authority + pause]
        N[nodes/*.jsonl<br/>per-node events]
    end
    G --> BS
    N --> BS
    BS["build_snapshot(store)<br/>side-effect-free read-model<br/>compute_frontier(persist=False)"] --> SNAP[[Snapshot<br/>frozen dataclass]]
    SNAP --> CLI["orch snapshot --json<br/>(stable contract)"]
    SNAP --> APP
    subgraph APP["Textual App: orch watch"]
        POLL["poll worker<br/>set_interval + @work(thread)<br/>mtime short-circuit"] -->|reactive snapshot| WATCH[watch_snapshot]
        WATCH --> TREE["dependency Tree<br/>node-link edges + status"]
        WATCH --> DET["node-detail panel<br/>full adjacency + events"]
        WATCH --> HEAD["header: frontier / lanes / pause / authority"]
        TREE -->|selection| DET
    end
```

Poll lifecycle (per interval):

```mermaid
sequenceDiagram
    participant T as set_interval tick
    participant W as poll worker (thread)
    participant FS as store files
    participant A as App (reactive)
    T->>W: fire
    W->>FS: max mtime(graph.json, nodes/*.jsonl)
    alt unchanged since last build
        W-->>A: no-op (skip rebuild)
    else changed (or first run)
        W->>FS: build_snapshot(store)  [read-only]
        W-->>A: set snapshot = new value
        A->>A: watch_snapshot -> rebuild tree/detail/header,<br/>restore selection + expansion
    end
```

---

## Output Structure

New viewer subpackage plus one new read-model module and one CLI verb. Existing files gain small additions (CLI parser, docs).

```
orch/
  snapshot.py            # NEW: Snapshot dataclass + build_snapshot (read-model)
  viewer/                # NEW: Textual TUI
    __init__.py
    app.py               # OrchWatchApp: layout, poll worker, reactive snapshot
    tree.py              # dependency-tree builder (edges -> Tree, status, annotations)
    detail.py            # node-detail panel renderer
    header.py            # frontier / lanes / pause / authority summary
  cli.py                 # MODIFIED: `orch snapshot` + `orch watch` verbs
  tests/
    test_snapshot.py     # NEW: read-model assembly + fail-closed + no-side-effect
    test_viewer.py       # NEW: run_test() smoke, tree structure, detail, refresh
pyproject.toml           # MODIFIED: add textual dependency
SKILL.md                 # MODIFIED: viewer launch + cmux-pane section
```

The `viewer/` split (tree/detail/header as separate widget modules) is a scope declaration; the implementer may collapse `header.py` into `app.py` if it stays tiny. Per-unit **Files** are authoritative.

---

## Implementation Units

### U1. Snapshot read-model (`orch/snapshot.py`)

**Goal:** One immutable, side-effect-free assembly of a store's entire viewable state.

**Requirements:** R1, R8, R9.

**Dependencies:** none (builds on existing `store`, `graph`, `lifecycle`, `frontier`).

**Files:** `orch/snapshot.py`, `orch/tests/test_snapshot.py`.

**Approach:** Define frozen dataclasses: `NodeView` (id, title, state, epoch, template, stage, routing/assignment, recent events tail, node findings, `blocks`/`blocked_by`/`spawned_from` adjacency) and `Snapshot` (ordered `NodeView`s, edges, the `FrontierView`, pause state, authority/binding, plus a `read_findings` list for torn-read/integrity problems). `build_snapshot(store)` reads `graph.json`, projects each node's lifecycle via `project_lifecycle`, derives adjacency from `graph["edges"]`, and calls `compute_frontier(store, persist=False)`. Absent optional facts (no template assigned, no routing, unknown lifecycle) are represented as an explicit sentinel/`None`-that-renders-"unknown", never coerced to a passing value (RULE 1). A torn or unreadable node log is caught and recorded in `read_findings`, not raised past the boundary (R9). Reuse the projection/finding types already in `schema.py`; do not re-implement decoding.

**Patterns to follow:** `orch/export.py` (`render_export` already assembles per-node state + edges + events from `project_all` / `project_lifecycle`) is the closest existing assembler; mirror its projection approach. `orch/frontier.py` `compute_frontier(..., persist=False)` for the frontier. `orch/graph.py` `graph_findings` for structural findings.

**Test scenarios (`test_snapshot.py`):**
- Happy path: a fixture store with spawned nodes, a hard-blocker edge, and one transition -> `build_snapshot` returns the expected node count, each `NodeView.state`/`epoch` matches `project_lifecycle`, and `blocks`/`blocked_by` adjacency matches the edges. Covers R1, R4.
- Adjacency direction: for edge `hard-blocker src=A dst=B`, `A.blocks` contains `B` and `B.blocked_by` contains `A` (verify the direction is not swapped).
- Multi-parent DAG: node with two hard-blockers lists both in `blocked_by`.
- Fail-closed (RULE 1): a node with no lifecycle events surfaces state as the explicit unknown sentinel, not a defaulted `draft`/`dispatchable`; a node with no assigned template surfaces template as unknown/None, not `""`.
- **No side effects:** snapshot the store directory tree (files + mtimes) before and after `build_snapshot`; assert byte-for-byte unchanged (no `frontier/` files created, no events appended). This is the load-bearing read-only proof.
- Torn read (R9): a deliberately corrupted node log line yields a `read_findings` entry and a still-constructed `Snapshot`, not an exception.

**Verification:** `test_snapshot.py` green; the no-side-effect test passes; running `build_snapshot` twice on a static store yields equal snapshots (determinism).

---

### U2. `orch snapshot --json` verb (`orch/cli.py`)

**Goal:** Expose the read-model as a stable JSON contract.

**Requirements:** R2.

**Dependencies:** U1.

**Files:** `orch/cli.py` (new `_cmd_snapshot` + subparser), `orch/tests/test_snapshot.py` (or a `test_cli_snapshot.py`).

**Approach:** Add a `snapshot` subparser with the standard store-resolution args and a `--json` flag (default on, matching `frontier`/`show`), plus an optional `--node <id>` to emit just one node's `NodeView`. Serialize the `Snapshot` via `dataclasses.asdict` + `json.dumps(indent=2, sort_keys=True)`, exactly as `_cmd_frontier` already does for `FrontierView`. Register it in the auto-export allowlist as read-only (must NOT trigger `ledger.md` regeneration; snapshot is a pure read, like `frontier`/`show`).

**Patterns to follow:** `_cmd_frontier` (`orch/cli.py` ~line 409) for the `--json` + `asdict` shape; `_cmd_show` for `--node` focus and store resolution.

**Test scenarios:**
- `orch snapshot --json` on a fixture store emits parseable JSON whose top-level keys match the `Snapshot` fields; round-trips (parse -> re-serialize) stably.
- `orch snapshot --json --node <id>` emits just that node's view; unknown node id exits non-zero with a typed error, not a fabricated empty node.
- Determinism: two invocations on a static store emit identical bytes.
- Auto-export guard: invoking `snapshot` does not create or modify `ledger.md` (assert mtime unchanged), proving it is on the read-only side of the allowlist.

**Verification:** verb present in `--help`; JSON parses; auto-export mtime test green.

---

### U3. Textual app skeleton, layout, live-poll worker, launcher (`orch/viewer/app.py`, `orch watch`)

**Goal:** A running Textual app that mounts the three regions and refreshes from the store on its own.

**Requirements:** R3, R9. Partial R7 (header mount point).

**Dependencies:** U1.

**Files:** `orch/viewer/__init__.py`, `orch/viewer/app.py`, `orch/cli.py` (new `_cmd_watch` + subparser), `pyproject.toml` (add `textual`), `orch/tests/test_viewer.py`.

**Approach:** Add `textual` to `pyproject.toml` dependencies and refresh `uv.lock`. `OrchWatchApp(App)` composes a header region, a left `Tree` container, and a right detail container (concrete widgets land in U4-U6; here they are empty placeholders wired to reactive state). Hold `snapshot: reactive[Snapshot | None]`. On mount, `set_interval(interval, self._poll)`; `_poll` is `@work(exclusive=True, thread=True)` and calls `build_snapshot`, but first short-circuits on the store's max mtime (KTD-4). A `watch_snapshot` handler (stub in U3, filled by U4-U6) triggers the repaint. `orch watch` (`_cmd_watch`) resolves the store, constructs the app, and calls `app.run()`; add a `--interval` flag (default 1.0) and a `--once` flag that renders one frame and exits (useful for smoke/CI and for non-TTY contexts). Wrap store-read failures so the pane shows an error line instead of crashing (R9).

**Execution note:** start with a failing `run_test()` that asserts the app mounts and exposes the reactive snapshot, before wiring the poll worker.

**Patterns to follow:** Textual `App` + `compose` + `set_interval` + `@work(thread=True)` (see Sources); `_resolve_store` / `store_from_env` in `orch/cli.py` for store resolution; `_cmd_frontier` for the subparser shape.

**Test scenarios (`test_viewer.py`, via `App.run_test()` Pilot, headless):**
- App mounts against a fixture store and exposes a non-None `snapshot` after the first poll.
- Refresh: mutate the fixture store (spawn a node) between frames; after the next poll tick the app's `snapshot` reflects the new node. Covers R3.
- mtime short-circuit: with no store change, the worker does not rebuild (spy/counter on `build_snapshot`); with a change, it does.
- `orch watch --once` renders a single frame and exits 0 without requiring an interactive TTY.
- Store-read failure: point the app at an unreadable/torn store; the app mounts and shows an error region rather than raising (R9).

**Verification:** `test_viewer.py` mount + refresh tests green; `orch watch --once` exits 0 in CI; `textual` present in `uv.lock`.

---

### U4. Dependency-graph Tree widget (`orch/viewer/tree.py`)

**Goal:** Render the DAG as an interactive dependency tree that shows node-link edges and per-node status.

**Requirements:** R4, R5.

**Dependencies:** U3.

**Files:** `orch/viewer/tree.py`, `orch/tests/test_viewer.py`.

**Approach:** A pure builder `build_tree(snapshot) -> tree model` maps the snapshot's edges to a Textual `Tree`: roots are nodes with no open hard-blocker/soft-ordering predecessor (unblocked heads); children are successors along ordering edges (`n1 -> n2, n3`). Each tree label carries a status badge/color keyed on `NodeState` (dispatchable, in-stage, blocked, merged, retired, ...) and, for blocked nodes, the blocker name(s). DAG cross-edges: a node reachable from multiple parents is rooted under one and annotated `also blocked-by: uX` under the others, so no edge is hidden (KTD-2). Keep the builder a pure function of the snapshot (testable without a live app); the widget only renders its output. Preserve expansion + selection across rebuilds (KTD-5) by keying on node id.

**Patterns to follow:** Textual `Tree` (`root`, `add`, `add_leaf`, `TreeNode.refresh`); `NodeState` enum in `orch/lifecycle.py` for the status vocabulary and retired-state grouping; `frontier._successors` for the adjacency derivation.

**Test scenarios:**
- Structure: edges `A -> B`, `A -> C`, `D -> E` produce a tree with `A` (children `B`, `C`) and `D` (child `E`) as roots; assert the parent -> children shape. Covers R4.
- Multi-parent annotation: `A -> C`, `B -> C` shows `C` once under a primary parent with an inline `also blocked-by`/second-parent annotation; the second edge is visible, not dropped.
- Status badges: nodes in `dispatchable`, `blocked`, `merged` render distinct status markers; a `blocked` node shows its blocker name(s). Covers R5.
- Selection/expansion preserved: with node `C` selected and root `A` expanded, a refresh that adds an unrelated node keeps `C` selected and `A` expanded.
- Empty graph: a store with zero nodes renders an empty-state line, not a crash.

**Verification:** tree-structure and multi-parent tests green; visual check in a real pane shows the `n1 -> n2, n3` shape.

---

### U5. Node-detail panel (`orch/viewer/detail.py`)

**Goal:** On selection, show everything known about one node.

**Requirements:** R6, R8.

**Dependencies:** U3, U4 (selection source).

**Files:** `orch/viewer/detail.py`, `orch/tests/test_viewer.py`.

**Approach:** A pure `render_detail(node_view) -> renderable` produces the detail body: title, state + epoch, full `blocks` / `blocked_by` / `spawned_from` adjacency (the authoritative full-DAG view per KTD-2), assigned template + current stage, routing/assignment (lane/model if present), the recent event tail (type, ts, authority, compact data), and any node-level findings. The tree's selection message updates a `reactive` selected-node id on the app; `watch` re-renders the detail panel from the current snapshot's matching `NodeView`. Absent facts render literally as `unknown` (no template -> "template: unknown", not blank), enforcing R8 on the display layer.

**Patterns to follow:** `orch/export.py` per-node block (state/epoch/edges/events) is the exact field set to surface; `_compact` in `export.py` for event-data formatting.

**Test scenarios:**
- Selecting a node renders its title, state+epoch, and full `blocks`/`blocked_by` adjacency (both directions). Covers R6.
- Recent events: the panel shows the node's latest events with type + authority.
- Fail-closed display (R8): a node with no template/routing renders explicit "unknown", never an empty-but-valid-looking field; a node with unknown lifecycle renders "unknown", not a defaulted state.
- Selection change: selecting a different node swaps the panel to that node's data within the same frame.
- Stale selection: if the selected node disappears from the snapshot (e.g. store rebuilt), the panel shows a "node no longer present" line rather than erroring.

**Verification:** detail-render tests green; manual: selecting nodes in a live pane shows correct adjacency and events.

---

### U6. Frontier / lanes / pause / authority header (`orch/viewer/header.py`)

**Goal:** Always-visible summary of dispatch capacity and program mode.

**Requirements:** R7.

**Dependencies:** U3.

**Files:** `orch/viewer/header.py`, `orch/tests/test_viewer.py`.

**Approach:** A pure `render_header(snapshot) -> renderable` shows: wip, lanes `occupied/max` with free and stale counts, `BINDING` vs `shadow` authority, and a loud, high-contrast banner when the program is paused (with the pause reason). The data comes straight from the snapshot's embedded `FrontierView` + pause/authority fields (already assembled in U1). Also surface `read_findings` (torn-read / integrity problems) as a warning line so store trouble is never silent (ties into R9).

**Patterns to follow:** `_cmd_frontier`'s human-format line (`orch/cli.py` ~line 415) for the exact wip/lanes/mode vocabulary; `graph.is_paused` / `is_binding` semantics (absent section -> not paused / shadow, never fabricated).

**Test scenarios:**
- Header reflects the snapshot's frontier: given a frontier with `occupied_lanes=2, max_lanes=5, wip=1, stale_lanes=1`, the header shows `2/5`, `1` free-derived, `1` stale, and the wip.
- Authority: a shadow store shows `shadow`; a bound store shows `BINDING`.
- Pause banner: a paused store shows the banner + reason; an unpaused store shows no banner (absent pause section does not fabricate a banner).
- Read findings: a snapshot carrying a `read_findings` entry shows a warning line.

**Verification:** header tests green; manual: pausing the program in another pane flips the banner within one refresh.

---

### U7. Docs: SKILL.md viewer section + cmux-pane launch guidance

**Goal:** Document how to run the viewer in a dedicated cmux pane and what it shows.

**Requirements:** supports R3 (operator can actually launch it).

**Dependencies:** U1-U6.

**Files:** `SKILL.md` (new additive section), optionally a short note in the `corch` launch flow.

**Approach:** Add an additive SKILL.md section: what `orch watch` is, how to launch it in a dedicated cmux pane (the long-lived TUI needs a real TTY, which a cmux pane provides), the `--interval` / `--once` flags, the read-only guarantee (watching never mutates the store), the keybindings (navigate tree, select node, quit), and the `orch snapshot --json` contract for other tools. Keep existing SKILL.md content intact (additive only, per the backward-compat discipline used in the self-steering work). Note explicitly that the viewer is a projection: authority stays with the CLI/hooks.

**Test expectation: none -- docs only.** Verification is a human read-through plus confirming the documented commands and flags match the shipped `--help`.

**Verification:** SKILL.md renders; documented flags/keybindings match U2/U3 implementation; existing SKILL sections unchanged (diff is purely additive).

---

## Risks & Dependencies

- **New dependency (`textual`).** Pulls `rich` and a few transitive deps into a package that currently only needs `pydantic`. Mitigation: pin in `pyproject.toml`, commit the refreshed `uv.lock`, keep `textual` imports confined to `orch/viewer/` and `_cmd_watch` so the core CLI and hooks never import it on their hot path (a missing `textual` must not break `orch hook`/`orch frontier`). Add a fail-fast, friendly error if `orch watch` is run without `textual` installed.
- **Large graphs (200+ nodes).** The live store already has ~249 nodes. Mitigation: build the tree from adjacency once per *change* (mtime-gated, KTD-4), not per frame; default-collapse retired states (merged/superseded/abandoned/cancelled) so the active frontier is what is expanded; the tree builder is O(nodes + edges).
- **DAG-as-tree duplication.** A tree cannot show multiple parents without duplication or annotation. Mitigation: annotate (KTD-2), and make the detail panel the authoritative full-adjacency view (R6). Never silently drop the second edge.
- **TTY requirement.** A Textual app needs a real terminal; it cannot run in a non-TTY CI shell interactively. Mitigation: all automated tests use `App.run_test()` (headless Pilot); `orch watch --once` provides a non-interactive single-frame path.
- **Read-only invariant is load-bearing.** If any read path accidentally persists (e.g. a stray `compute_frontier` with default `persist=True`), watching would spam the store. Mitigation: U1's no-side-effect test is the guard; `build_snapshot` is the single seam and always passes `persist=False`.
- **RULE 0 (local compute).** The viewer is an idle event loop (no sustained CPU), so leaving it running locally is fine. The test suite uses `run_test()` and stays well under the fast-local threshold; the existing repo has no Mini gate and runs tests locally.

---

## Sources & Research

External research was explicitly requested ("search web wie man das baut") and ran; it shaped KTD-1/2/4/5:

- [Textual - Home](https://textual.textualize.io/) and [Tree widget](https://textual.textualize.io/widgets/tree/) - the `Tree` widget (root/add/add_leaf, `TreeNode.refresh`) is the node-link rendering primitive (KTD-2).
- [Textual - Reactivity](https://textual.textualize.io/guide/reactivity/) - reactive attributes + `watch_` handlers drive the diff-based repaint (KTD-5).
- [Textual - Workers](https://textual.textualize.io/guide/workers/) and [Updating DataTable data (discussion #3328)](https://github.com/Textualize/textual/discussions/3328) - `set_interval` + `@work(thread=True)` is the recommended pattern for polling file changes without blocking the UI (KTD-4).
- [Stayin' live polling datatables (QuayTech)](https://quaytechsystems.co.uk/stayin-live-polling-datatables/) - live-poll cadence and update-in-place vs recompose guidance.
- [py-dagviz](https://github.com/ctongfei/py-dagviz) - considered for pure-text DAG rendering; rejected in favor of the interactive `Tree` (KTD-2) because it produces a static, non-interactive render with no node selection.

Internal grounding (existing read surface reused, no re-implementation): `orch/frontier.py` `compute_frontier(persist=False)`, `orch/export.py` `render_export`, `orch/graph.py` `graph_findings` / `is_paused` / `is_binding`, `orch/lifecycle.py` `NodeState` + `project_lifecycle`, `orch/cli.py` `_cmd_frontier` / `_cmd_show` (`--json` + `asdict` shape).
