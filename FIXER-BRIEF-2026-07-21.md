# Fixer brief: dispatch is fully blocked on the assigned lanes

Two independent defects. Either one alone blocks half the pipeline; together they
block all of it. Both were reproduced today on `workspace84` with lanes 387-391.

---

## Defect 1: `variant-analysis` dispatch crashes on every invocation

### Symptom

```
File "/Users/vhein/Projects/cmux-orchestrate/cmux-fleet.py", line 962, in _attach_lease_context
    f" {lease['serena_registration_generation']}`",
        ~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
KeyError: 'serena_registration_generation'
```

A Python traceback, not a handled abort. The dispatch dies before sending.

### Cause: phase ordering in `send_cmd`

```
cmux-fleet.py:1673   targets = _attach_lease_context(targets, node_map, leases, orch_store)
cmux-fleet.py:1693   if stage and not _launch_fresh_worker_sessions(leases, orch_store):
```

- `_attach_lease_context` **reads** `lease["serena_registration_generation"]` at
  line 962, inside the block that builds the `variant prepare command` string.
- `_launch_fresh_worker_sessions` is the **only writer** of that key
  (`lease["serena_registration_generation"] = generation`).
- The writer runs at line 1693, twenty lines **after** the reader at 1673.

So the key is guaranteed absent when read. Every `--stage variant-analysis`
dispatch raises `KeyError`. There is no ordering of external conditions that
avoids it.

### Why this matters beyond the crash

This is also the true explanation for a symptom previously attributed to the
respawn transport: leases were observed with no `serena_registration_generation`,
which read as "the respawn never ran". The field is simply never present at that
point in the flow, independent of whether any respawn happened.

### Reproduction

Dispatch any node with `--stage variant-analysis`. Confirmed on a lane whose
execution-lease preflight had already succeeded, so it is not transport,
not environment, and not lane registration.

### Suggested fix

Move the `_attach_lease_context` call to **after** `_launch_fresh_worker_sessions`,
so the generation exists when the prompt is rendered. If some other consumer
requires context attachment first, then instead have the variant block read the
field defensively and raise a named, fail-closed error naming the missing
generation, rather than dying on a bare `KeyError`. The reorder is preferable:
the value is real and the variant prompt legitimately needs it.

---

## Defect 2: writable Codex dispatch is refused, Codex plugin not installed

### Symptom

```
ABORT: writable Codex dispatch has no attested native hook carrier:
cmux-orchestrate is not installed exactly once in Codex;
install/update and enable the Codex plugin
```

This is a clean fail-closed abort, and the check is correct. It fires on a
properly registered writable lane with a valid execution lease.

### What it means

Writable (implementation-stage) dispatch to a Codex lane requires the
cmux-orchestrate **Codex plugin** to be installed exactly once and enabled, so
the lane has a native hook carrier. Without it, the fleet refuses to hand a
writable lease to a lane it cannot police.

### Why this is the important one

The plugin's absence explains two P1 isolation failures observed today, both of
which were previously and wrongly attributed to Codex being structurally
hookless:

- **Lane 389** spent ~30 minutes editing the shared repository
  `/Users/vhein/Projects/tct` directly (uncommitted changes to
  `tct/engine/selection/evidence.py` and `policy.py`, plus guard fixtures written
  into the primary `.orchestration/variant-analysis/`) while three sibling lanes
  and an unrelated session were live on that tree. Its own lease worktree sat at
  base with zero commits.
- **Lane 388** force-checked-out its own branch
  `orch/2026-07-10-plan005-u23-8dc4389fba4d` inside that same shared repo,
  moving the tree off `feat/mentor-primitive-selection-wiring` while another
  session was committing to it. This recurred later in the session.

A lane-side hook carrier is exactly what would have refused those writes. The
mechanism exists in the design; it is not installed.

### Suggested fix

Install and enable the cmux-orchestrate Codex plugin, exactly once (the error
text stresses "exactly once", so a duplicate install is also a failure mode).
Expected to restore writable dispatch and close both isolation bugs at source.

---

## What is NOT the problem, so the fixer does not chase it

Each of these was investigated and ruled out with evidence:

1. **Lane registration / topology.** Lanes 387-391 are correctly registered
   schema-v2 workers with exact session and launch identity.
2. **`orch` executable version.** The registry now points at the current release
   `/Users/vhein/Projects/cmux-orchestrate/bin/orch`. An earlier attempt to pin
   the plugin-cache `0.10.12` path was correctly rejected by
   `lanes_contract.require_current_orch_executable`, which is working.
3. **`source_file_ceiling`.** In 0.10.8 it counts *changed* paths at
   completion-evidence time, so it cannot fire on a read-only scan, and it would
   raise `PolicyViolation`, not a parse error or a `KeyError`.
4. **Network / Mini reachability.** Job Service `/api/health` returns 200 in
   0.25s and a minimal rsync completes in 0.359s.
5. **OpenGrep being broken.** It runs and returns correct findings. A separate
   issue (one unparseable file, `tct/engine/pipeline/orchestrator.py`, 8342 lines,
   aborts the whole inventory) is documented in `BUGS.md` B1a and is NOT what
   blocks dispatch.

---

## Secondary issue, related to Defect 1's original misdiagnosis

`cmux respawn-pane` is documented as *"Send a command (or default shell restart
command) to a surface"*. It sends text. When the target surface is already
running an interactive Codex agent, the respawn command lands in that agent's
composer rather than replacing the process. Directly observed: a lane left with
`[Pasted Content 1282 chars]` unsent in its composer, and separately the literal
flags `--workspace workspace:84 --surface surface:390` typed into an agent when
`respawn-pane` was invoked with no `--command`.

Consequence: any stage requiring a fresh routed process cannot respawn a lane
that is already running an agent, which is every worker lane after its first
dispatch. This is worth a decision even after Defects 1 and 2 are fixed:
either exit the agent to a shell before respawning, use a transport that can
replace a running process, or detect "surface is running an agent" during
preflight and refuse with that specific message.

---

## Current state, for whoever picks this up

- Store: `/Users/vhein/.claude/orchestrate/tct`, **paused** with the blocker
  recorded. Lift with `orch resume`.
- Lanes 387-391 as assigned; registry untouched apart from the executable path.
- Two dispatch prompts are written and ready to send the moment either defect is
  fixed: `2026-07-10-plan009-u19` variant-analysis (23 transitive successors),
  and `2026-07-10-plan008-u15` investigation.
- No work is lost. Lanes 387, 388, 389 hold completed-but-ungated work on their
  lease branches.
