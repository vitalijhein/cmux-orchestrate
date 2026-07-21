# Fleet operations

Load this reference for concurrent work across persistent cmux lanes. The goal
is continuous useful progress with bounded ownership, observable dispatch, and
verification that survives worker turnover.

## Establish the fleet

1. Identify the repository and the workspaces or panes intended to become
   lanes. Do not rediscover unrelated tabs.
2. Discover them explicitly:

   ```sh
   cmux-fleet discover <workspace-ref> [<workspace-ref> ...]
   ```

   Use `--config <path>` before the subcommand for an explicit registry and
   `--replace` only when replacement, rather than merge, is intentional.
3. Inspect the resulting schema-v2 registry. Discovery is deliberately
   control-only. Before dispatch, promote only intended workers with `role:
   worker`, exact `session.id` / `session.launch_id`, and an `execution` object
   containing mode, repository root, isolated writable worktree (when
   applicable), and the absolute `orch` executable. Lane and group names must
   be unique; a name cannot represent both.
4. Observe current state:

   ```sh
   cmux-fleet sweep [<lane-or-group> ...]
   cmux-fleet read <lane> -n 40
   ```

   `sweep` is the fleet-wide state view. `read` is a targeted diagnostic, not a
   license to poll every worker terminal.

## Slice work before scaling

Build units around product boundaries and dependencies, not around an arbitrary
lane count. Each unit needs:

- one outcome and completion bar;
- an exclusive file or subsystem lease;
- named predecessors and consumers;
- a narrow evidence command;
- a closeout format that includes branch, exact tip, changes, gates, and
  blockers.

Keep review separate from implementation. Do not dispatch a dependent unit
until its predecessor's result is verified and, when required, integrated.
When the graph is authoritative, use `orch frontier` for eligibility and load
`skills/orch-master/SKILL.md` for lifecycle or evidence details.

## Dispatch

Send one prompt to one or more lanes:

```sh
cmux-fleet send --lanes <lane-or-group> --prompt-file <prompt-file>
```

Message an already-running lane without creating another dispatch or lease:

```sh
cmux-fleet notify --lanes <lane-or-group> --prompt-file <message-file>
```

Use `notify` for mid-flight corrections and stand-down requests. It preserves
the active lease and sends the message exactly once; it does not render a stage
prompt, require a node mapping, or append a new dispatch attempt.

To stop active agent generation before superseding a bad lease, use the
sanctioned interrupt path and then record the truthful operator supersession:

```sh
cmux-fleet interrupt --lanes <lane>
orch dispatch supersede --node <node-id> --lane <lane> \
  --reason "replace incorrect immutable policy" --store <store>
```

For captured DAG work, bind lanes to node ids and specify the stage:

First run `orch frontier --json` and retain its persisted `snapshot_id`. The
similarly named `orch snapshot` command is a read-only graph view, not a
frontier reference.

```sh
IMPL_POLICY='{"schema_version":1,"source_file_ceiling":12,"generated_artifact_treatment":"count","allowed_generated_paths":[],"permitted_checkout_paths":[],"browser_authority":"deny","local_renderer_authority":[]}'
cmux-fleet send \
  --lanes <lane> \
  --node <lane>=<node-id> \
  --stage impl \
  --base-revision <implementation-base-sha> \
  --policy "$IMPL_POLICY" \
  --orch-store <store> \
  --snapshot <frontier-snapshot-id>
```

Each worker surface accepts one active node lease. Use distinct worker lanes
for parallel nodes; comma-separated multi-node slices on one surface are
refused because the hook bootstrap can bind only one immutable checkout and
policy. Dispatch `variant-analysis` first, then ordinary `review`; both are
independent read-only stages bound to the exact implementation lease:

```sh
cmux-fleet send --lanes <review-lane> --node <review-lane>=<node-id> \
  --stage variant-analysis --reviewed-lease <implementation-lease-id> \
  --base-revision <reviewed-tip> \
  --policy '{"schema_version":1,"source_file_ceiling":0,"generated_artifact_treatment":"count","allowed_generated_paths":[],"permitted_checkout_paths":[],"browser_authority":"deny","local_renderer_authority":[]}' \
  --orch-store <store> --snapshot <frontier-snapshot-id>
```

After a passing variant-analysis verdict, repeat the dispatch with `--stage
review`. Variant findings return to a fix-forward implementation round and a
fresh exact-tip sweep before diff review.

Variant preparation is fail-closed unless the pinned Serena, `rg`, `ast-grep`,
and OpenGrep environment is ready, the durable guard fixtures pass, and a fresh
full `codex ...` or `claude ...` process produces the lease-bound Serena
receipt. Shell aliases are never accepted as agent identity.

`<review-lane>` must be independent of the implementation lane. An empty
`permitted_checkout_paths` array is closed input: lease preparation attaches
the exact isolated checkout and rejects a caller-supplied path that omits it.
Changed-file cardinality is unlimited. The legacy `source_file_ceiling` field
is accepted for compatibility but does not constrain implementation scope.
`generated_artifact_treatment`,
`allowed_generated_paths`, browser authority, and each permitted local renderer
must also be explicit in dispatch examples so the operational envelope is
reviewable.

The stage route must exist, and capture happens before terminal dispatch. A
capture, execution-lease, or routing failure means no send. A writable worker
lane must have a unique isolated checkout and exact session/launch identity in
the schema-v2 registry. Fleet publishes the exact owner-controlled session
binding before capture/send so the first worker tool sees its lease policy;
that first lease-bound PreToolUse call records one idempotent `worker_started`
acknowledgement. SessionStart may happen before fleet publishes the binding and
is therefore not start authority. Plain unbound sessions stay inert. Use
`--new` only when the registry is configured to create or start the lane; omit
`--no-verify` during normal work.

For lane-specific independent prompts, provide a JSON spec:

```json
{
  "lanes": {
    "lane-a": "Implement unit A and run its focused gate.",
    "lane-b": "Implement independent unit B and run its focused gate."
  },
  "nodes": {
    "lane-a": ["unit-a"],
    "lane-b": ["unit-b"]
  }
}
```

Then dispatch it with:

```sh
cmux-fleet send-each <spec.json> --stage impl \
  --base-revision <implementation-base-sha> --policy "$IMPL_POLICY" \
  --orch-store <store> \
  --snapshot <frontier-snapshot-id>
```

Use only one stage per invocation. If lanes need different stages or routing,
split the spec into separate dispatches.

## Monitor by events and dispositions

For every ongoing fleet, keep the portable foreground monitor running in a
dedicated, visible control surface:

```sh
cmux-fleet monitor --orch-store <store>
```

With no lane filter it discovers all schema-v2 worker lanes in `lanes.json`,
including workers spread across multiple workspaces; control surfaces are
excluded. It deliberately keeps two independent signals:

- branch-tip changes are high-trust progress facts and emit only when the
  observed branch or commit changes;
- full-screen pane reads report process activity, require two consecutive
  matching samples before a transition, and recognize both `esc to interrupt`
  and animated `WorkingX(<elapsed>)` frames.

The monitor emits JSON lines only for transitions, tip changes, and newly
observed physical-vs-DAG capacity divergence. It remains in the foreground so
a crash or terminal closure is visible; do not hide it in an unobserved shell
background job. Initial samples establish the baseline and never manufacture
an idle event. Physical pane state is the capacity authority, while DAG state
is the eligibility authority. Stop new dispatch and investigate a
`capacity_divergence` event instead of trusting `orch frontier` alone.

It also observes every distinct shared `repository_root` independently from
the leased worktrees. A branch change or dirty status emits one
`shared_root_breach` observation; an unchanged breach is deduplicated and a
return to the baseline emits `shared_root_recovered`. Probe failures emit
`shared_root_probe_error` and recovery explicitly—failure is never translated
into a clean root or a guessed cause.

After dispatch, verify once that the prompt landed. Then rely on monitor
events, worker closeouts, and the durable run ledger. Use `cmux-fleet read
<lane>` only when a state is ambiguous, a lane appears stuck, or evidence
conflicts with the closeout. `cmux-fleet sweep` remains a manual point-in-time
diagnostic and reconciliation command; it is not the default ongoing monitor.

Classify each observed lane without treating terminal UI glyphs as truth:

- **worker_started / dispatch_delivered:** leave ownership in place.
- **worker_idle with verified closeout:** collect evidence and move the unit to review
  or integration.
- **worker_idle or verification_unknown without a closeout:** retain capacity,
  inspect once, then request an explicit
  disposition rather than guessing.
- **worker_terminal / positively_unsent:** the dispatch is closed; reconcile
  the node before reuse.
- **BLOCKED:** record the blocker, free unrelated work, and escalate only when
  the dependency or authority lies outside the fleet.
- **STALE:** retain capacity and investigate the exact session; staleness is a
  wake/diagnostic signal, not terminal proof.
- **dead with explicit terminal proof:** preserve artifacts, record
  `worker_terminal`, and bounce the remaining unit to a fresh lane.

For a bound store, reconcile idle observations with:

```sh
cmux-fleet sweep <lane-or-group> --reconcile --orch-store <store>
```

The reconciliation records `worker_idle` but keeps the dispatch open. Record
explicit terminal proof separately before reusing the capacity. Detailed
reconciliation semantics remain in the orch master skill.

## Verify, integrate, and fix forward

Worker prose is a claim. The orchestrator or a fresh review lane must inspect
the actual diff and run the unit's focused gates. For generated job specs,
review the exact spec before submission. For inexpensive-model documentation,
check every factual statement against current code and commands.

When the selected workflow allows integration:

1. verify the unit on its exact branch tip;
2. integrate only that reviewed tip;
3. run the post-integration gate;
4. send the merged diff to a fresh-context review lane;
5. fix forward in a different lane when practical;
6. repeat until no blocking findings remain.

Do not overwrite another lane's branch or working tree. If a unit has coupled
files, narrow its lease or serialize it. A bounce transfers the remaining goal
and evidence pointer, not an invitation to repeat already verified work.

## Scale responsibly

Increase concurrency only when the frontier contains independent units and the
orchestrator can still verify outcomes. Reserve capacity for review and repair.
Before filling a free lane, re-sweep, re-check dependencies, and prefer a
ready high-impact unit over speculative work.

Before compaction or handoff, write the active lane map, unit ownership,
verified tips, pending evidence, blockers, and next actions to the durable
ledger or orch store. A new orchestrator should recover without reading every
terminal transcript.
