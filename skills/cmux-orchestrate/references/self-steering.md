# Self-steering with corch

Load this reference only when the user explicitly asks for `corch`,
self-steering, driving the DAG, or running a bound frontier. Self-steering is a
default-off Claude Code plugin mode; ordinary cmux handoff does not enable it.

For the detailed DAG lifecycle, evidence gates, and command semantics, load
`skills/orch-master/SKILL.md`. This reference covers activation, store binding,
provider boundaries, and safe dispatch integration.

## Activate deliberately

Install the plugin and the stable external `corch` launcher according to the
repository README. `corch` validates the installed cache and manifests,
regenerates a complete settings profile atomically, keeps the normal user
profile default-off, and launches Claude with only the intended plugin profile
enabled. Do not edit plugin cache files.

Before trusting activation:

```sh
orch profile write --ensure-default-off
orch config check --json
```

The launcher may regenerate the profile itself; the commands above are useful
for explicit diagnosis. If registry, cache, runtime inventory, or plugin
identity validation fails, stop and repair installation rather than bypassing
the check.

## Bind or resolve the store

There is no implicit project store. From the target repository:

```sh
orch resolve-store --json
orch use
```

Resolution is layered: explicit command option, `ORCH_STORE`, nearest project
binding, then machine binding. Treat its outcome exactly:

- **resolved:** the store is usable; continue with `orch brief`.
- **absent:** no binding exists; bind only with user intent using
  `orch use <store>` or create a new store with `orch init <project>`.
- **parked:** orchestration is deliberately disabled for this project; do not
  reactivate it implicitly.
- **broken:** a binding exists but is invalid or inaccessible; report and
  repair the stated artifact rather than falling back elsewhere.

Use `orch use --clear` to remove the project binding and `orch use --global`
only when the user intends a machine-wide default. Explicit `--store` and
`--project` remain available on store-touching commands.

`orch snapshot --json` is a current read-only graph model for viewers and
tools. It is not a persisted frontier id. `orch snapshot --node <id> --json`
narrows that model to one node.

## Lifecycle boundary: Claude and Codex

Claude orchestrator sessions started through `corch` receive the plugin's
SessionStart orientation, Stop liveness, and PreToolUse dispatch protection.
They must not carry `ORCH_LANE`.

Claude lanes receive Claude lifecycle hooks when launched with the same plugin
environment and a valid `ORCH_LANE`; their lane-stop hook requires stage
completion evidence or an explicit non-completion disposition.

Codex lanes do not receive Claude lifecycle hooks. Their contract is enforced
through the dispatch prompt and recorded evidence, and the orchestrator must
verify the prompt and recorded evidence before accepting completion. Never
claim hook coverage merely because a Codex pane was launched from a Claude
orchestrator.

The provider boundary does not change store truth. Both lane types may use the
installed `orch` CLI to record authorized evidence, while the master retains
the solve judgment.

## Dispatch through the captured surface

Orient with `orch brief` and `orch frontier --json`, then dispatch an eligible
node through the installed fleet command. Copy that frontier result's persisted
`snapshot_id`; do not use the unrelated read-only `orch snapshot` output:

```sh
cmux-fleet send \
  --lanes <lane> \
  --node <lane>=<node-id> \
  --stage <plan|impl|review|compound> \
  --orch-store <store> \
  --snapshot <frontier-snapshot-id>
```

The stage selects the configured route and prompt template. Capture occurs
before the terminal send; if capture, route resolution, or prompt rendering
fails, do not dispatch manually. Raw terminal sends bypass provenance and are
denied in a protected Claude orchestrator session.

`orch capture result` is the low-level send-path reconciliation surface and
accepts `WORKING`, `SENT`, or `NOT-WORKING`. Normal operators let
`cmux-fleet` record these outcomes. When a sweep observes an idle lane, use:

```sh
cmux-fleet sweep <lane-or-group> --reconcile --orch-store <store>
```

This closes stale open dispatches so capacity and frontier liveness agree. Do
not infer completion from that closure; stage, verdict, gate, solve, and
integration evidence remain separate.

## Pause, recover, and stop safely

- `orch pause --reason <text>` suspends Claude enforcement loudly; `orch
  resume` restores it. A paused store is not a hidden success state.
- After compaction or session replacement, start with `orch brief`, inspect
  `orch monitor list`, and re-arm only the registered monitors still needed.
- Use `orch findings` and `orch conformance` when store truth and observed lane
  activity disagree.
- Require an explicit `orch lane-outcome <node> --outcome
  <blocked|transferred|cancelled> --reason <text>` when a lane cannot complete.
- Use the documented force-stop environment escape only for a wedged Claude
  lane, and preserve the logged reason. Reconcile its open dispatch afterward.

Self-steering is complete only when the requested frontier outcome is backed by
current evidence and any required integration observation. Plugin activity,
an idle lane, or a terminal external job is never sufficient by itself.
