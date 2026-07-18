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
3. Inspect the resulting registry. Lane and group names must be unique; a name
   cannot represent both. Confirm the configured launcher profile and working
   directory for every dispatchable lane.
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

For captured DAG work, bind lanes to node ids and specify the stage:

First run `orch frontier --json` and retain its persisted `snapshot_id`. The
similarly named `orch snapshot` command is a read-only graph view, not a
frontier reference.

```sh
cmux-fleet send \
  --lanes <lane> \
  --node <lane>=<node-id> \
  --stage <plan|impl|review|compound> \
  --orch-store <store> \
  --snapshot <frontier-snapshot-id>
```

The stage route must exist, and capture happens before terminal dispatch. A
capture or routing failure means no send. Use `--new` only when the registry is
configured to create or start the lane; omit `--no-verify` during normal work.

For lane-specific independent prompts, provide a JSON spec:

```json
{
  "lanes": {
    "lane-a": "Implement unit A and run its focused gate.",
    "lane-b": "Review unit B and report severity-ordered findings."
  },
  "nodes": {
    "lane-a": ["unit-a"],
    "lane-b": ["unit-b"]
  }
}
```

Then dispatch it with:

```sh
cmux-fleet send-each <spec.json> --stage <stage> --orch-store <store> \
  --snapshot <frontier-snapshot-id>
```

Use only one stage per invocation. If lanes need different stages or routing,
split the spec into separate dispatches.

## Monitor by events and dispositions

After dispatch, verify once that the prompt landed. Then rely on worker
closeouts, the durable run ledger, and periodic `cmux-fleet sweep`; do not
continuously scrape screens. Use `cmux-fleet read <lane>` only when a state is
ambiguous, a lane appears stuck, or evidence conflicts with the closeout.

Classify each observed lane:

- **WORKING:** leave ownership in place.
- **IDLE with verified closeout:** collect evidence and move the unit to review
  or integration.
- **IDLE without a closeout:** inspect once, then request an explicit
  disposition rather than guessing.
- **BLOCKED:** record the blocker, free unrelated work, and escalate only when
  the dependency or authority lies outside the fleet.
- **STALE or dead:** preserve artifacts, close its open dispatch through the
  reconciler, and bounce the remaining unit to a fresh lane.

For a bound store, reconcile idle observations with:

```sh
cmux-fleet sweep <lane-or-group> --reconcile --orch-store <store>
```

Use the immediate fresh-idle path only through the corresponding explicit
`orch reconcile-observed` operator command after confirming the lane has
stopped. Detailed reconciliation semantics remain in the orch master skill.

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
