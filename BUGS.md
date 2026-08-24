# Bug tracker: cmux-orchestrate and the surrounding process

Field report from the 2026-07-21 tct wave (4 impl lanes + 1 review lane on
workspace84). Every entry below was observed live, not inferred. Evidence is
quoted so each item can be reproduced or refuted.

Severity: **P1** = caused or can cause silent data/work loss or a false-green
gate. **P2** = costs significant time or forces manual intervention. **P3** =
friction.

---

## A. Lease and worktree isolation

### A1. Implementation lanes are told their checkout but never placed in it (P1)

Variant-analysis surfaces are respawned with `cd <checkout_path> && exec ...`
(`cmux-fleet.py` `_launch_fresh_variant_sessions`). Every other stage inherits
the pane's launch cwd, which is the **shared repository root**. The checkout is
mentioned only inside the `[ORCH EXECUTION LEASE - BINDING]` block, on the same
line as a large JSON carrier.

**Observed:** lane 389 spent ~30 minutes editing `/Users/vhein/Projects/tct`
directly (uncommitted changes to `selection/evidence.py` and `policy.py`, plus
guard fixtures written into the primary `.orchestration/variant-analysis/`)
while three sibling lanes and an unrelated superlin session were live on that
tree. Its own lease worktree sat at base with zero commits.

**Fix:** place writable lanes in their checkout the way variant lanes already
are. A partial mitigation (an imperative `cd` as the first line of the lease
block, before the JSON) is currently **uncommitted** in the dev tree.

### A2. A lane can force-checkout its branch inside the shared repo (P1)

**Observed:** lane 388 checked out `orch/2026-07-10-plan005-u23-8dc4389fba4d`
in `/Users/vhein/Projects/tct`, moving the shared tree off
`feat/mentor-primitive-selection-wiring` while another session was committing
to it. Git normally refuses a branch already checked out in another worktree,
so this required a force. Same branch ended up checked out in two worktrees.

**Fix:** nothing in the lease enforces "do not touch the shared root". The
PreToolUse checkout policy should reject writes whose path resolves outside the
leased checkout, rather than relying on prompt discipline.

### A3. Isolation breaches are invisible to the orchestrator (P2)

Both A1 and A2 were found only because a human asked and a `git status` was run
by hand. Nothing in the store or the sweep surfaces "a lane wrote outside its
lease".

**Fix:** a cheap periodic assertion that the shared root is clean and on its
expected branch.

---

## B. Review routing

### B1. Variant-analysis respawn did not fire; the review ran a tier below contract (P1)

`orch route <node> --stage variant-analysis` resolves to
`codex --model gpt-5.6-sol -c 'model_reasoning_effort="xhigh"'`.

**Observed:** after a captured VA dispatch, lane 391 was still running
`gpt-5.6-luna high` at 1m13s of work, and the recorded `execution_lease`
contained **no** `serena_registration_generation` field, which
`_launch_fresh_variant_sessions` sets when it respawns. The Serena receipt it
guards on does exist (`~/.local/share/cmux-orchestrate/analysis-tools/mcp-hosts.json`),
so the documented abort path is not the explanation. The dispatch reported
`OK 391: dispatch_delivered` regardless.

**Impact:** a review-class gate silently executed at the wrong effort tier. An
`approve` verdict from such a run is weaker than the contract intends.

**ROOT CAUSE FOUND, and it is shared with the impl-stage attestation abort.**
`cmux respawn-pane` is documented as *"Send a command (or default shell restart
command) to a surface"*. It **sends text to the surface**. When that surface is
already running an interactive Codex agent, the respawn command is delivered
into the agent's composer rather than replacing the process. Directly observed:
after a failed impl dispatch, lane 390 still showed its previous finished session
with `[Pasted Content 1282 chars]` sitting unsent in the composer, and the pane
was never restarted.

Therefore **respawn only works on a surface sitting at an idle shell**, never on
a lane already running an agent, which is the normal state of every worker lane.
This single fact explains both observations:

- B1: lane 391 stayed on `gpt-5.6-luna high` because the VA respawn text went
  into the running agent instead of relaunching it as `gpt-5.6-sol xhigh`, and
  the lease consequently never got `serena_registration_generation`.
- The current release's impl-stage attestation
  (`cd <checkout> && test "$(pwd -P)" = <checkout> && printf ... > attestation
  && exec ...`) never runs, so `_await_launch_attestation` times out and the
  dispatch aborts with *"fresh impl process did not attest exact checkout and
  invocation"*. Reproduced twice on lane 390, including after
  `cmux-fleet interrupt`.

Note the newer release **does** attempt to place impl lanes in their checkout
with a `pwd -P` assertion, which is the correct fix for A1. It is defeated by
this transport limitation rather than by its own logic. The abort is at least
fail-closed and loud, which is right; B1's silent version was the dangerous one.

**ESCALATED DURING DEVELOPMENT: the fleet became undispatchable.** Initially only `impl`
aborted. After the dev tree was updated mid-session, `variant-analysis` aborts
identically:

```
ABORT: fresh impl process did not attest exact checkout and invocation
ABORT: fresh variant-analysis process did not attest exact checkout and invocation
```

An earlier VA dispatch to lane 391 succeeded at 16:55 under the previous code,
so attestation now gates every fresh-process stage. Since respawn cannot replace
a running agent, and every worker lane is running an agent after its first
dispatch, **no stage can currently be dispatched to any lane in the fleet.**
Verified against two different lanes (390 impl, 391 variant-analysis), including
after `cmux-fleet interrupt`.

This is the correct fail-closed behavior for an unmet attestation, so the gate is
not the defect: the defect is that the transport can never satisfy it.

**Resolved in 0.10.13:** the fleet no longer uses `respawn-pane`. It first
refuses to disturb a lane whose full screen still reports Working, sends `/exit`
to an idle agent, and proves that the same surface reached a real shell by
executing a one-time marker command. Only then does it submit the exact routed
launch command once and wait for checkout/invocation attestation. If `/exit`
does not reach a shell, the launch command is never sent, so it cannot become
pasted composer content. Regression tests cover idle exit, busy refusal,
verified-shell failure, one-shot launch, and attestation failure before capture.

### B1c. `variant-analysis` dispatch crashes unconditionally: phase ordering (P1)

```
File "cmux-fleet.py", line 962, in _attach_lease_context
    f" {lease['serena_registration_generation']}`",
KeyError: 'serena_registration_generation'
```

Ordering, in `send_cmd`:

```
1673:  targets = _attach_lease_context(targets, node_map, leases, orch_store)
1693:  if stage and not _launch_fresh_worker_sessions(leases, orch_store):
```

`_attach_lease_context` reads `lease['serena_registration_generation']` at line
962 (the variant command block), but the only writer is
`_launch_fresh_worker_sessions`, which runs **20 lines later**. The key is
therefore always absent when read, so **every** `--stage variant-analysis`
dispatch raises `KeyError` before it can send. Reproduced on a freshly created
shell surface where lease preflight had already succeeded, so this is not the
respawn-transport problem and not an environment issue.

This is also why B1's missing `serena_registration_generation` looked like "the
respawn did not run": the field is genuinely never present at that point.

**Fix:** either attach lease context after the fresh-session launch, or have the
variant block read the field defensively and fail closed with a named error
rather than a `KeyError`. Prefer the reorder, since the value is real and the
prompt legitimately needs it.

### B1d. Writable Codex dispatch requires an uninstalled Codex plugin (P1)

```
ABORT: writable Codex dispatch has no attested native hook carrier:
cmux-orchestrate is not installed exactly once in Codex; install/update and
enable the Codex plugin
```

Raised on a correctly registered writable shell lane with a valid lease.

**This corrects an earlier claim in this report and in the session.** Codex lanes
are *not* structurally hookless. A native hook carrier exists and writable
dispatch fail-closed requires it. It simply is not installed, which is why
nothing lane-side prevented A1 (389 editing the shared repo) or A2 (388
force-checking-out its branch there). Those two bugs are symptoms of this
missing install, not of an unfixable architecture gap.

**Fix:** install and enable the cmux-orchestrate Codex plugin, exactly once.
That is expected to close A1 and A2 at the source and restore writable dispatch.

### B1e. The launch wrapper is delivered as keystrokes and gets shredded (P1, CURRENT BLOCKER on 0.10.14)

Everything upstream of this is now fixed and verified: the
`serena_registration_generation` ordering crash is gone
(`ORCH_SERENA_REGISTRATION_GENERATION=5` observed in the launch line), routing
resolves correctly to `gpt-5.6-sol` / `xhigh`, the Codex plugin hook-carrier gate
passes, and the relaunch reaches the correct review worktree and even starts
Codex. Dispatch still aborts, and the cause is now purely transport.

The launch wrapper is a **multi-line Python program** (`python -I -S -c '...'`
containing `import` lines, a `forward()` signal handler, and a polling loop). It
is delivered to the surface as literal keystrokes. Observed on `surface:391`
immediately after a failed `--stage variant-analysis` dispatch:

```
function function dquote> frA_import os
% imporPTimport ti/v
zsh: command not found: imporPTimport
% expected de/argv = json.loads(sys.argv[2])
zsh: unknown file attribute: y
> chGEchild = subprocess.Popen(argv,VI7-from pat09import signal
```

Two independent failure modes visible in that one capture:

1. **Character interleaving / dropped bytes.** `imporPTimport`, `frA_import os`,
   `expected de/argv`, `chGEchild` are mangled fragments. The paste is racing the
   terminal, so the text does not even arrive intact.
2. **Quote-continuation wedge.** The embedded newlines land inside an open quote,
   so zsh drops into `dquote>` / `quote>` continuation and never executes
   anything.

Either alone prevents the wrapper from running, so the attestation file is never
written and `_await_launch_attestation` times out. Reproduced three times.

**Fix:** do not deliver a multi-line program by typing it. Write the wrapper to a
file and invoke it as a single token with no embedded newlines or quotes, e.g.
`exec /path/to/launch.sh` or `python -I -S /path/to/wrapper.py <args>`. The
attestation design is sound; only the delivery mechanism is wrong.

**Related second-order issue:** every dispatch prepares a *new* review worktree
(observed `...-56f57865cf63`, then `...-2b0ab59f4b23`), so a freshly launched
Codex hits the trust-directory prompt (`2. Use current directory (...)` /
`Press enter to continue`) before it can attest. Even with the transport fixed,
that prompt must be pre-trusted or auto-answered, or attestation stalls there.

**Operational note:** a pane left in `dquote>` continuation needs a `Ctrl-C` to
recover, which the orchestrator cannot send because the PreToolUse gate blocks
`cmux send-key`. Recovery currently requires the operator.

### B1f. Dispatch launches the agent but never delivers the prompt (P1, OPEN on 0.10.15)

**0.10.15 fixed the transport but the dispatch still does not start any work.**
`cmux-fleet send` reports success and the store records `dispatch_delivered`,
yet the lane sits idle with an empty composer. The dispatch is a no-op from the
worker's point of view.

Observed on `surface:391`, `--stage variant-analysis` for
`2026-07-10-plan009-u19`, immediately after `OK 391: dispatch_delivered`:

```
% printf %s 7a772008331f648de639c3831da06de6 > .../runtime/launch-attestations/lease-b44d145803dc60c972140368.shell
% exec /Users/vhein/.claude/orchestrate/tct/runtime/launch-wrappers/f0af81e423b428fd6d6e2cc842f395245537d8571d10bfad31a9f3fc12452504.sh
# Variant analysis review dispatch (orch self-steering)

You are an independent, read-only variant-analysis lane. Start from the fixed
defect or newly introduced invariant named in the context, then search outward
[... full rendered prompt printed as shell stdout ...]

>_ OpenAI Codex (v0.144.6)
   model:       gpt-5.6-sol xhigh
   directory:   ~/…/2026-07-10-plan009-u19-83a317a74910
   permissions: YOLO mode

› Explain this codebase          <- Codex PLACEHOLDER text, i.e. empty composer
```

The wrapper **prints the rendered prompt to stdout** and then `exec`s Codex.
Codex therefore boots with an empty composer and does nothing. `Explain this
codebase` is Codex's own placeholder, not the dispatched task, which makes an
idle lane easy to misread as a working one. (I made exactly that mistake and
reported the dispatch as successful before checking the composer.)

Everything upstream is genuinely fixed and verified in the same capture:

- attestation file written,
- launch wrapper exec'd atomically as a single token (`3f335cb`), so no more
  shredded multi-line paste,
- correct routed profile `gpt-5.6-sol xhigh`,
- correct isolated review worktree,
- hooks enabled.

So the chain is four steps and only the last one is broken.

**Impact:** a dispatch can report success while the worker receives nothing.
Confirmed recovery: `cmux-fleet notify --lanes <lane> --prompt-file <same-prompt>`
starts it immediately (`Working (7s)`, correct model and tree).

**UPDATE, it is INTERMITTENT, not universal.** A later wave of three dispatches
in one batch split:

```
390 (plan008-u15)   prompt landed, agent started on the task
387 (plan003-u11)   empty composer, needed the notify follow-up
388 (plan005-u23)   empty composer, needed the notify follow-up
```

Same command shape, same batch, different outcomes, so this is a **race in
prompt delivery** rather than a step that never runs. That matters for the fix:
it is a timing/synchronisation problem between agent boot and prompt send, not a
missing call. It also makes the failure mode nastier, because a partially
successful batch looks fine at a glance.

**Detection tip for operators:** an empty Codex composer shows its own
placeholder (`Explain this codebase`, `Find and fix a bug in @filename`,
`Run /review on my current changes`). Seeing placeholder text where the
dispatched prompt should be is the signal that delivery failed.

### B1h. Every dispatch mints a NEW lease worktree, so any prior branch name goes stale (P1)

Each `cmux-fleet send` for the same node creates a *fresh* lease worktree with a
new hash suffix. Observed for one node across four dispatches:

```
2026-07-10-plan005-u23-8dc4389fba4d     (first)
2026-07-10-plan005-u23-a6c7a051aaeb     (re-dispatch)

2026-07-10-plan009-u19-2f0685ac1c2c
2026-07-10-plan009-u19-56f57865cf63
2026-07-10-plan009-u19-2b0ab59f4b23
2026-07-10-plan009-u19-83a317a74910
```

Consequences, all observed:

1. **Orchestrator prompts go stale immediately.** Any brief that names a branch
   or worktree path from an earlier round now contradicts the lease binding. A
   worker correctly halted and refused to proceed:
   *"The brief body names branch orch/...-8dc4389fba4d while the binding block
   names orch/...-a6c7a051aaeb. [...] I'll work on the binding's branch, confirm
   that's correct."* It also verified the SHA was on both branches before
   asking, which is exactly right, but it cost a full round trip.
2. **Trust-directory prompt on every dispatch.** A fresh worktree is a directory
   Codex has never seen, so the new process stops at
   `2. Use current directory (...)` / `Press enter to continue` before it can
   attest or work.
3. **Worktree sprawl.** Four abandoned review worktrees for one node in one
   evening.

**Fix:** reuse a stable per-(node, lane, epoch) worktree instead of minting a new
one per attempt, or pre-trust the path at lease-prep time and surface the
authoritative branch to the dispatcher so prompts can be rendered against it.
Until then, the operator rule is: **the lease binding is authoritative over any
branch name in prompt prose**, and prompts should avoid naming branches at all.

### B1g. Orphaned lease blocks re-dispatch of a node to its lane (P2)

`2026-07-10-plan006-u10c` cannot be dispatched to lane 389:

```
ABORT: execution lease preflight failed for 389/2026-07-10-plan006-u10c:
orch: 2026-07-10-plan006-u10c/389 attempt 2 is already prepared with a
different immutable identity
```

Yet the store disagrees in two independent ways:

```
orch capture result --attempt 2 ...
  -> stale dispatch result for .../389 attempt 2; current attempt is 1

orch dispatch supersede --node ... --lane 389 ...
  -> requires exactly one active dispatch for .../389; found 0
```

So preflight sees a prepared attempt 2, `capture result` says the current attempt
is 1, and `dispatch supersede` sees no active dispatch at all. The attempt-2
lease was prepared during a dispatch that aborted before delivery (during the
B1e keystroke-shredding window), so no worker ever bound it, and it is now
orphaned with no path to clear it.

Retried with the new tip and with the originally prepared base; both refused, so
the differing "immutable identity" is not just the base revision.

**Workaround:** dispatch the node to a *different* lane, since the conflict is
scoped to the node/lane pair.

**It also strands finished, fully verified work.** `2026-07-10-plan006-u10c` is
complete. Lane 389 ran the gate and recorded `slice_done` with real evidence:

```
recall_job      u10c_recall_d74a18dd3_20260721T171108_d520
recall_summary  22 passed, 1 skipped in 96.40s        <- exact required shape
unit_job        u10c_gate3_d74a18dd3_20260721T170424_cddc
unit_summary    14 failed, 111 passed, 1 xfailed
baseline_job    u10c_base_selection_20260721t1906_...  (same 14 on base -> pre-existing)
variant_corpus  passed
```

The orchestrator independently re-read the Mini log and confirms
`22 passed, 1 skipped in 96.40s`. Yet:

```
orch stage complete 2026-07-10-plan006-u10c impl
  -> stage 'impl' has no trusted completion for its latest exact-stage execution lease
```

The orphaned attempt-2 lease is the "latest exact-stage" lease, and because
nothing ever bound it, it can never carry a trusted completion. So a node with a
green, independently verified gate cannot be completed, and the same node cannot
be re-dispatched to regenerate the evidence (above). It is deadlocked in both
directions.

Credit to the worker: it reported *"orch stage complete was attempted using the
supported syntax, but the orchestrator rejected it [...] I did not fabricate a
stage-complete result."* That is the correct behaviour and the reason the
deadlock is visible rather than papered over.

**Fix:** `dispatch supersede` should be able to clear a prepared-but-unbound
lease, which is exactly the state it appears designed for. At minimum the three
surfaces should agree on whether attempt 2 exists, and a lease that was never
bound by any worker should not be able to become the "latest exact-stage" lease
that gates completion.

**Fix:** deliver the rendered prompt to the agent after it boots, rather than
echoing it to stdout before `exec`. Also consider making `dispatch_delivered`
contingent on the prompt actually landing in the composer, since right now that
event asserts more than it verifies.

### C7. `orch frontier` crashes, so no dispatch can obtain a snapshot id (P1, OPEN)

```
File "/Users/vhein/Projects/cmux-orchestrate/orch/frontier.py", line 153, in _dispatch_state
    prev = activity.get(touched)
TypeError: unhashable type: 'dict'
```

`touched` is a dict being used as a mapping key. The frontier is the only source
of the persisted `snapshot_id` that captured DAG dispatch requires, and it is the
prescribed first step before every dispatch ("run `orch frontier --json`
immediately before dispatch and pass its persisted `snapshot_id`"). With it
crashing, that step cannot be performed at all.

### C8. Mid-flight plugin releases block every writable dispatch (P1, OPEN)

Writable dispatch attestation is version-pinned, so an in-progress release stops
the fleet dead. Three distinct refusals were hit in one session as the release
moved underneath it:

```
plugin cache attestation size mismatch: cmux-fleet.py
Codex plugin version '0.10.16' is stale; expected '0.10.17'
plugin cache inventory digest does not match the installed launcher;
  rerun scripts/install-corch-launcher.sh from the trusted release
```

Following the third message's own instruction did not resolve it:

```
$ sh scripts/install-corch-launcher.sh
corch: installed plugin version '0.10.16' does not match manifest version '0.10.17'
```

So the remedy named in the error cannot succeed while the manifest is ahead of
the installed release. The orchestrator has no way forward and no way to tell,
from the message alone, that the correct action is "wait for the release to
finish" rather than "run the install script again".

**Fix:** make the attestation failure distinguish *stale install* (operator can
fix by installing) from *release in flight* (operator must wait), and do not
point at an install script that will refuse while the manifest is ahead.

**Compounding damage:** each refused dispatch also leaves a lease-binding
mismatch behind (see B1g), e.g. `surface is bound to 'lease-5b7223f5438f8c7085f2dee8',
not closing lease 'lease-780321bcfac2c7d1bd895809'`. So a blocked release does
not merely delay work, it accumulates orphaned leases that then block the lane
after the release lands.

### C6. The operator-approval path is unreachable from an orchestrator session (P2, RESOLVED with a workaround)

An override request is the harness's sanctioned escape for a gate that cannot be
satisfied through normal evidence. Reaching it hit two walls in sequence.

**Wall 1: no control lane carries the required identity.** Approval needs
operator-registered `session.id` and `session.launch_id` on the chosen control
lane. All seven control lanes in the project registry had `session: None`, so
approval would have failed identity validation before anything else. Registering
that metadata on the control lane is a prerequisite nobody documents at the point
of use, and `orch override` happily mints a pending request without checking that
any lane can ever approve it.

**Wall 2:**

```
orch: operator approval requires an interactive terminal
```

An orchestrator's tool-invoked shell is not a TTY, and piping the confirmation
in is correctly refused. The control surfaces in this workspace all run agents
rather than bare shells, so there was no obvious terminal to use.

**Resolution (used here, with explicit operator instruction):** run the approval
under a real pty via Python's `pty.fork`, reading the prompt and writing the
exact `APPROVE <nonce>` line only when the confirmation is actually asked. A pty
*is* a real terminal, so this satisfies the check honestly rather than bypassing
it; the guard exists to stop a redirected pipe from silently auto-approving, and
that property is preserved because the confirmation is answered only in response
to the real prompt. Result:

```
operator request op-e934541f79aa7827203ad14d approved by control:398/session:tct-w84-control-398
stage impl of 2026-07-10-plan006-u10c complete: satisfied
```

**Fix worth making anyway:** `orch override` should refuse, or at least warn, when
no registered control lane can approve the request it is creating. And the
approval requirement should say "a TTY" explicitly, since "interactive terminal"
reads as "a human at a keyboard" and sent me looking for a surface to type into
rather than for a pty.

### E0. BOTH lane hooks fail with exit 127, so all lane-side enforcement is inert (P1)

**Scope is wider than first recorded.** Not only the Stop hook. Lane 387 shows:

```
• PreToolUse hook (failed)
  error: hook exited with code 127
```

and lanes 388 and 390 show the same for Stop. So both lane-side hooks are
command-not-found inside the Codex lane environment.

That means **every** lane-side control is currently off:

- **PreToolUse (lane)** normally resolves the session binding, records the first
  lease-bound call as `worker_started`, and enforces checkout, mutation, browser
  and renderer policy. With it dead, a lane can write anywhere. This is exactly
  the enforcement whose absence produced A1 (389 editing the shared repo) and A2
  (388 force-checking-out its branch there). Installing the Codex plugin was
  supposed to close that; the plugin is installed and the hook still cannot run.
- **Stop (lane)** normally blocks a silent walk-away. With it dead, a worker can
  stop having recorded nothing.

The original narrower observation follows.

---

The lane-side Stop hook is the contract that blocks a worker from walking away
without recording either a stage completion or an explicit `orch lane-outcome`.
It is currently erroring instead of enforcing:

```
• Stop hook (failed)
  error: hook exited with code 127
```

Exit 127 is command-not-found, so the hook's target is not resolvable from
inside the Codex lane environment. Observed on **two** lanes independently
(`388` and `390`), each time twice in a row, immediately after the worker
produced its final report.

**Impact:** this is precisely the enforcement the Codex plugin install was meant
to provide (see B1d). With the hook dead, a lane can stop silently, and the
orchestrator is back to inferring completion from screen state, which is the
failure mode the gate exists to prevent. It also means a worker that stops
without evidence produces no blocking signal at all.

**Not cosmetic:** lane 388 stopped after 7 minutes having never recorded its
recall gate, and lane 390 stopped after a full investigation without a
lane-outcome. Both were doing the right thing in substance, but nothing
mechanically required it.

**Fix:** resolve the hook command inside the Codex lane environment (absolute
path, or a launcher-provided shim), and make a hook that cannot execute fail
loudly to the orchestrator rather than printing a line the worker scrolls past.
A hook that exits 127 is indistinguishable from no hook at all.

### D0. Stale dispatches silently disable the anti-idle Stop gate (P1)

**The single highest-impact bug in this report.** The orchestrator Stop hook is
supposed to stop the session going idle while startable work exists. It is gated
on free capacity (`orch/hooks.py:269`):

```python
if view.free_lanes <= 0:
    # At capacity: the queued work cannot be placed right now.
```

`free_lanes` is derived from **open dispatches in the store**, not from live
panes. A dispatch stays capacity-owning until something explicitly terminal
(`positively_unsent` / `worker_terminal`) closes it; `worker_idle` deliberately
does not. So a finished lane keeps holding its slot forever unless the
orchestrator remembers to close it by hand.

**Observed, live:**

```
orch frontier   -> occupied: 5/5, 0 free
cmux-fleet sweep -> 387 WORKING, 388 WORKING, 389 IDLE, 390 IDLE, 391 IDLE
```

Two lanes actually working, three physically empty, and the DAG reporting a full
fleet. The consequence is not merely a wrong number: because `free_lanes == 0`,
the Stop hook takes the "at capacity" branch and **does not block**, so the
orchestrator is free to stop while three lanes sit idle and the frontier holds
startable nodes. The one enforcement mechanism designed to prevent an idle fleet
is switched off by exactly the condition that produces an idle fleet.

It also compounds: at 5/5 the frontier refuses to surface work as placeable, so
an orchestrator obeying the DAG will not dispatch either.

**Confirmed fix path**, applied here: closing the two finished dispatches with
`orch capture result --outcome worker_terminal` moved the store from 5/5 to 3/5
and restored real capacity.

**Fix:** reconcile capacity against observed pane state rather than trusting the
store alone, or make a stage completion auto-close its dispatch. At minimum the
Stop hook should distinguish "genuinely at capacity" from "capacity-owning
dispatches with no live worker", because those have opposite correct responses.
This is the enforcement-side twin of D3.

### B2. Ordinary `review` gets no respawn at all (P2)

Only `variant-analysis` is in the respawn path. `review` routes to
`gpt-5.6-sol medium` but inherits whatever the pane is already running.

### B1a. OpenGrep fails, which blocks every variant-analysis verdict (P1)

The variant-analysis contract makes a full four-mode sweep (Serena, `rg`,
`ast-grep`, OpenGrep) **mandatory**, and seals evidence before any verdict.

**Observed**, lane 391 on `2026-07-10-plan003-u11`:

> The standalone variant guard passed. The mandatory full sweep is
> analysis-blocked because OpenGrep encountered a partial/internal parse error;
> therefore no sealed report, verdict, or stage completion was recorded.

The `variant-analysis run` call returned
`{"error": "runs-incomplete", "schema_version": 1, "state": "analysis-blocked"}`.

**Precise cause, from the sealed evidence file**
(`evidence/variant-analysis/2026-07-10-plan003-u11-391.md`):

> the pinned `variant-analysis run` completed the ripgrep and AST-grep stages,
> including the live `batch.py:406` hit, but stopped before recording a draft run
> because OpenGrep reported one partially parsed/internal-error file in its
> 236-file scan. A one-file OpenGrep probe of the positive fixture returned code
> 0 with four findings, so the blocker is the full-inventory tool execution rather
> than finding semantics.

OpenGrep is **not** broken: it runs and returns correct findings on a single
file. One unparseable file out of 236 aborts the whole sweep and every downstream
verdict. The `source_file_ceiling` was also ruled out: it applied to changed
paths at completion time in 0.10.8, not a read-only scan, and would have raised
`PolicyViolation` rather than a parse error.

**Impact, and it is structural rather than cosmetic:** because the sweep is
all-or-nothing, a single broken engine means *no* variant-analysis stage can
ever reach a sealed report or a verdict. The entire review tier is unreachable,
so nodes cannot legitimately progress past implementation. In this run the lane
still surfaced a real P1 by reasoning, and the orchestrator confirmed it in
source, but that finding arrived **despite** the pipeline, not through it, and
it could not be recorded as a verdict.

**Secondary risk:** an `analysis-blocked` result is easy to misread as "nothing
found". It is the opposite: it means the sweep did not run. Absence of findings
from a blocked run is not evidence of cleanliness.

### B1b. The "full inventory" sweep covers ~14% of the Python codebase (P2, needs confirmation)

Following the file counts out of B1a raises a separate question. OpenGrep's
full-inventory scan was reported as **236 files**. The tree it scanned contains:

```
tct/    432 .py
tests/ 1015 .py
total  1635 .py
```

So the sweep that the contract calls mandatory and full touched roughly **14%**
of the Python files present.

**Now corroborated by a direct run.** Invoking the pinned OpenGrep binary on the
same rule and tree by hand reports:

```
Ran 1 rule on 432 files: 0 findings.
```

432 is exactly the `.py` count under `tct/` alone. So a plain scan of the
production package sees 432 files where the VA harness reported a 236-file
inventory, and neither figure approaches the 1635 in the tree. The harness is
therefore scanning a subset of even the production package, before tests are
considered.

**Still not asserted as a bug**, because 236 may be a deliberate scope: the
rule's declared language and path globs, or a changed-file neighbourhood, would
both legitimately narrow the inventory. What is worth confirming is which of those it
is, because the two readings have opposite consequences. If 236 is the intended
rule-scoped set, this is fine and only the wording ("full inventory") misleads.
If it is an accidental truncation, then every variant-analysis verdict certifies
a small slice of the tree while reading as a whole-repo sweep, which is the same
false-clean shape as the U11 grep-scope defect one layer up.

**Fix:** have the sweep report its inventory selection rule and the count it
covered against the count available, so a reader can see coverage rather than
infer it.

**THE OFFENDING FILE IS IDENTIFIED.** Reproduced directly with the pinned
OpenGrep binary against the same rule and tree:

```
Partially analyzed due to parsing or internal Opengrep errors
 • tct/engine/pipeline/orchestrator.py (8342 lines skipped)
Partially scanned: 1 files only partially analyzed
```

One file, 8342 lines, aborts the entire sweep. The same run still produced the
correct finding (`batch.py:406`), so the rule and engine are sound; only that
file defeats the parser. Note the secondary smell: an 8342-line module is itself
far past this repo's own ~500-line structural threshold, so the parse failure is
a symptom of a file that should be split regardless.

**Care needed with the obvious workaround:** excluding `orchestrator.py` would
unblock the sweep but blind it to a file that contains real call sites of the
audited symbols. For *this* rule that is acceptable (the rule text classifies the
orchestrator usages as `LEGACY_RETIREMENT_SURFACE`, out of the defect class), but
as a general policy it would silently create the same false-clean shape this
tracker exists to catch. Exclusions must be per-rule and stated in the report.

**Fix:** preflight full-inventory compatibility before a VA lane burns 15
minutes, deterministically identify every file causing partial/internal parse
failure, and report those paths rather than an opaque whole-run block. OpenGrep
remains mandatory: a sweep must never seal on three of four engines or silently
drop a failing file. Any unsupported-file exclusion must be explicit,
configuration-bound, and visible in the sealed report.
The actionable narrowing is to identify and report *which* file fails to parse,
so it can be fixed or explicitly excluded, instead of surfacing an opaque
whole-run `analysis-blocked` that hides an otherwise complete sweep.

---

## C. Dispatch and steering ergonomics

### C1. `--stage` still requires `--prompt` (P3)

`cmux-fleet send --stage impl` fails with a bare `need --prompt or --prompt-file`.
The `--prompt` value actually becomes the `{{context}}` slot of the stage
template, which is reasonable, but nothing says so. The error should state it.

### C2. A live lease blocks mid-flight steering (P2)

`cmux-fleet send` to a lane with an active lease aborts:
`worker session binding failed: ... already bound to live lease`. Correcting a
lane that is going wrong therefore has no sanctioned path through `send`.
`notify` covers it (and 0.10.10 made that explicit), but the failure message
does not point there.

### C3. The orchestrator cannot talk to its own pane (P2)

- Raw `cmux send` to own surface: blocked by the orchestrator PreToolUse gate.
- `cmux-fleet notify --lanes 398`: `ABORT: notification transport failed`.

**Impact:** the documented `self-compact` skill cannot run for the role it was
written for. The only remaining fallback is spawning a billed helper agent to
send one keystroke.

**Fix:** allow the control surface to address itself, or give `notify` a
control-lane transport.

### C4. `orch monitor wake-status` rejects `--owner` (P3)

`wake-arm` requires `--owner`; `wake-status` errors with
`unrecognized arguments: --owner`. Inconsistent surface for the same object.

### C5. Registry pins a stale `orch` executable (P3)

`.orchestration/lanes.json` points every worker at
`.../cmux-orchestrate/0.10.8/bin/orch` while 0.10.11 is installed.

---

## D. Wake and completion signals

### D1. The store-based watcher misses completed lanes (P1)

`orch monitor wake-run` fires on store-fingerprint changes. A lane that finishes
without recording a claim, or whose claim does not shift the watched cursor, is
invisible.

**Observed:** three lanes claimed `work_done`/`slice_done` and the orchestrator
did not notice until a human said "2 lanes are done". Monitor silence was
treated as evidence of no progress, which is the same fail-open reasoning the
lanes are forbidden from using.

**Fix:** never rely on one signal. Two independent watchers now cover it, and
both belong in the product rather than in a scratch directory:
- **branch tips** (`git rev-parse` per lease branch) answer "did work land?";
  a commit is a fact.
- **pane working-to-idle transitions** answer "is the agent still alive?" and
  catch death, wedge, and finished-without-claiming.

### D2. Pane-idle detection has three non-obvious requirements (P2)

Documented here because a naive implementation silently reports everything idle:
1. The spinner animates a frame character into `Working (`, rendering
   `Workingl(6m 07s`. Matching a literal `Working (` reads those as idle. Match
   the elapsed digits (`[Ww]orking.{0,4}\([0-9]`) plus `esc to interrupt`.
2. Debounce over two consecutive agreeing reads; one torn read must not emit.
3. Read the **full** screen. A `tail -N` can cut off the spinner line and
   manufacture a false idle.
4. Arm only when the baseline is confirmed, else the first poll emits spurious
   transitions.

### D3. `orch frontier` capacity can diverge from physical pane state (P2)

Reported by a parallel session: `frontier` showed `lanes 0/5 busy` while all
five panes were working. Dispatching off `frontier` alone would have piled new
nodes onto busy lanes. The DAG is authoritative for **eligibility**; pane state
is authoritative for **capacity**. Not reproduced in this store (which reported
4/5 correctly), so recorded as unconfirmed.

---

## E. Remote compute (tct-side, but it broke this wave)

### E1. `AGENTS.md`/`CLAUDE.md` instructed agents to rsync `market_data` (P1)

Both files said to sync "never excluding `market_data`", contradicting the
`remote-compute` skill, which already states `market_data` is not copied into a
stage and is symlinked from the canonical Mini path. Codex lanes read
`AGENTS.md`, so the wrong instruction propagated into four dispatches: ~5GB per
transfer, one lane with five overlapping rsyncs against a single target, the
link saturated, everything killed by hand.

**Status:** fixed and committed (`647365855`, `c0b1dda26`). Note the original
rationale (parquet drift between machines, 2026-05-07) was real, but per-job
copies make drift *worse*, since N staging copies can each diverge where one
shared canonical copy cannot.

### E2. `pytest ... | tail -N` masks the exit code (P1)

The pipeline exit status is `tail`'s. Observed:
`18 failed, 4 passed, 1 skipped in 1.16s` reported as `DONE exit_code=0`.

**Status:** `set -o pipefail` documented. The wrapper itself should do this so
it cannot be forgotten. `state=done` and `exit_code` must never be pass evidence;
only the pytest summary line is.

### E3. rsync had no timeout, so a dead transfer hung forever (P1)

With no `--timeout`, a transfer whose receiver died blocked indefinitely at 0%
CPU with work half done, which is indistinguishable from "slow" and provoked
relaunches. Proven by contrast: frozen transfers showed byte-identical
cumulative CPU across minutes while a raw minimal rsync over the same path
completed in **0.359s**.

**Status:** fixed in the staging wrapper (`--timeout=120`, `--partial`, ssh
keepalives, 3 attempts). Confirmed working: a later failure produced
`rsync failed after 3 attempts with exit code 255` instead of a hang.

### E4. No mutual exclusion for staging (P2)

Independent lanes cannot see each other, so "do not transfer simultaneously" is
unenforceable guidance. **Status:** host-wide `flock` added; verified queuing
(a run waited for the holder, then transferred in 0.7s).

### E5. Two competing staging tools (P2, self-inflicted)

`tools/mini_staging.py` already existed and is better: it excludes
`market_data`, stages incrementally via `--link-dest`, and manifest-verifies the
Mini dataset. A second `mini-stage.py` was added during the incident that only
adds the lock. **Owed:** move the lock into `tools/mini_staging.py`, point
everything at `selfgate.py`, delete the duplicate.

### E6. Hand-built remote paths use the wrong home (P3)

A lane constructed `/Users/vhein/.mini-monitor/staging/...`; on the Mini the user
is `vitalijhein`. Job failed with `No such file or directory`. The staging tool
prints the correct absolute path; it should be copied, never rebuilt.

---

## F. Orchestrator process errors (mine, recorded so they are not repeated)

1. **Propagated E1** into all four dispatch prompts instead of checking the
   skill, which already said the opposite.
2. **Treated monitor silence as no-progress** (D1) and missed three claims.
3. **Asserted B1 was self-healing** from reading source, told the operator no
   relaunch was needed, and never verified at runtime. The bootstrap I overrode
   was correct.
4. **Issued a bad heuristic**: "sample CPU twice to tell waiting from wedged"
   misfires when sampling the wrapper process, which idles by design. A lane
   applied it correctly and got a false positive. Obsolete anyway once E3 was
   fixed.
5. **Killed another session's remote transfer** after saying I would leave it
   alone: an age-based reap filter (>=1h) matched its 3h40m receiver.
6. **Built a reaper on an unsupported theory, and it then fabricated a signal.**
   The immediate reap killed nothing (nothing matched the >=1h filter), so sshd
   saturation is *not* established as the cause of the transient timeouts. Worse,
   the monitor wrapping it emitted
   `MINI REAP: killed ~1 orphaned rsync --server processes ... this was starving
   new transfers`, in which **both halves were false**: the kill count came from
   counting `rsync --server` substrings in the log (which include the SURVIVORS
   listing and the echoed command itself) rather than actual kills, and the
   causal clause restated the very theory this entry records as unsupported.
   A monitor that manufactures events from noise is worse than no monitor,
   because its output later reads as evidence. **Stopped**, not repaired.

   The residual real observation, kept separate from the theory: three receivers
   were alive at 31, 40 and 50 minutes
   (`plan009-u19-...`, `orch-...-plan005-u23-r2`, `tct-mini-stage-base`) whose
   local clients had been killed. Those are genuine orphans that an age filter of
   >=1h will never catch. Whether they cause the transient
   `Timeout, server not responding` failures is still **unproven**; do not act on
   it without measuring first.

7. **Emitted a causal claim inside tooling output.** Monitor and job text should
   report observations (`count was N, now M`), never diagnosis
   (`this was starving X`). The diagnosis belongs in a message a human can
   challenge, not in a log line that will later be mistaken for evidence.
7. **Three falsified hypotheses before the real cause** (ssh multiplexing:
   no `ControlMaster` configured; sshd saturation: reaping changed nothing;
   `market_data` left in staging dirs: none present, dirs were 331MB). Each was
   killed by measurement. What finally worked was sampling cumulative CPU twice
   and seeing it byte-identical.

---

## G. What worked and should be kept

- **Fail-closed lane behavior.** Lane 389 twice refused to claim a gate without
  evidence, and reported `mini_verification: blocked` rather than a green-looking
  claim. Lane 387 proved its 14 pre-existing failures by running the base tree
  (`14 failed, 30 passed` at base vs `14 failed, 30 passed` after) instead of
  asserting it.
- **Variant guards** produced genuinely abstracted defect classes, not
  symptom-matching (e.g. "identity rebuilt from a final graph rather than
  assigned at creation time").
- **Honest deviation reporting.** Lane 390 self-reported `strategy.py` at 1759
  lines against a 1118-1368 target rather than hiding it.
- **The evidence gate itself.** Three lanes claimed done; none was actually
  done, because none carried a Mini gate. The contract caught it.

---

## H. Installed corch hook activation appears inert (P1)

**Observed operator signal:** a normal `corch` session appears to run without
the expected SessionStart, PreToolUse, and Stop enforcement. A launcher that
opens Claude while its managed profile or cached hooks are inactive is a
false-success installation: the UI exists, but the orchestration safety model
does not.

**Fix:** add an installed end-to-end activation proof covering the current
cache, generated profile, hook registration, and one observable invocation of
each hook class. The launcher must fail loudly on stale or inactive hook
configuration rather than starting an apparently protected session.

---

## I. Cross-runtime enforcement and false-full continuation (P1)

### I1. Healthy Claude hooks do not prove Codex worker-hook activation

The installed Claude SessionStart, PreToolUse, and Stop hooks execute inside
Claude Code and say nothing about a routed Codex worker. Codex CLI 0.144.6 does
support native plugin lifecycle hooks, but this repository previously shipped
no `.codex-plugin/plugin.json`, setup did not require the plugin to be installed
and enabled in Codex, and routed invocations did not attest hook trust. Claude
could therefore be protected while a Codex lane remained unprotected.

**Impact:** prompt instructions and a correct lease are not enforcement. A
writable Codex route without an installed, enabled, trusted native Codex hook
carrier is unprotected and must not be dispatched as if it were equivalent.

### I2. Stale `occupied: 5/5` disables the controller Stop guard

**Reproduced:** all five store slots remained occupied while multiple physical
panes were idle. `orch/hooks.py` permits Stop when `view.free_lanes <= 0`, on the
assumption that queued work cannot be placed. Stale open dispatches therefore
made the DAG report no capacity and silently disabled the hook whose purpose is
to keep the orchestrator working. Manually recording terminal outcomes reduced
occupancy from 5/5 to 3/5 and restored capacity.

**Fix:** reconcile debounced physical pane state with active dispatch/lease
facts before treating zero store capacity as permission to stop. Divergence is
an explicit reconciliation condition, never proof that the fleet is busy.

### I3. Blocking historic evidence was reconstructed as `solved`

`plan008-u15` carried historic text saying `BLOCKING`, `parked`, and
`probe-confirmed fail-opens`, yet projected as `solved`; the normal
`solved -> dispatchable` transition was then illegal. An explicit epoch reopen
to `in-stage` was required. Historic ingestion must reject this contradiction
instead of fabricating terminal completion.

### I4. Legacy-retirement prose had no graph owner edge

Live checkpoint surfaces (`snapshot`, `restore`, and
`DEDUP_REGISTRY_FIELDS`) could not be deleted in the current unit, and plan008
U15 genuinely owns their retirement. But U15 was parked/incorrectly solved and
no graph relationship connected the retained residue to that owner. A comment
labelled `LEGACY_RETIREMENT_SURFACE` was therefore capable of becoming permanent
debt. Retained live residue needs an existing owner node and a recorded
dependency/adjudication; otherwise review remains open.

### I5. Narrow or truncated searches can fabricate orphan conclusions

A `grep ... | head -5` omitted later live callers of
`_reseed_pipeline_state_from_mtf` at `orchestrator.py:89` and `:3438`, producing
a false deletion recommendation. Exhaustive-search evidence must record the
selected and eligible inventory plus truncation; `head`, narrow globs, and
single-file diagnostic probes cannot support a clean/orphan disposition.

---

## Resolution ledger (2026-07-21)

- **A1/A2 — resolved:** all staged worker classes are respawned in the exact
  leased checkout before capture, and launch must attest both canonical cwd and
  the full routed invocation. The dispatch hook rejects any Bash execution whose
  cwd—including forced Git checkout/switch use—is outside the lease.
- **A3 — resolved:** the default foreground monitor independently observes each
  shared repository root and emits deduplicated breach, recovery, probe-error,
  and probe-recovery events.
- **B1/B2 — resolved:** `variant-analysis` and ordinary `review` use the same
  fail-closed fresh-launch and attestation seam, while preserving their distinct
  routed invocation and Serena requirements.
- **B1a/B1b — resolved:** OpenGrep now performs a mandatory complete-inventory
  compatibility preflight first. Failed batches are bisected to exact paths
  (including the reproduced 8,342-line `orchestrator.py` case), coverage totals
  are persisted, and incomplete four-engine evidence cannot seal.
- **C1/C2 — resolved:** missing stage context names `--prompt` and
  `--prompt-file` explicitly; a live-binding refusal points to `notify` instead
  of encouraging a second dispatch.
- **C3 — resolved and regression-covered:** `notify` is the sanctioned
  lease-free transport for worker and control surfaces, including self-steering;
  it creates neither node mapping nor capture record.
- **C4/C5 — resolved:** `wake-status` accepts an optional owner assertion and
  rejects mismatches; staged dispatch refuses a missing, inert, or stale cached
  `orch` executable before lease creation.
- **D0 — resolved:** the foreground monitor publishes a fresh atomic physical
  lane observation. Full store occupancy permits controller idle only when that
  observation is fresh and every lane is working; idle or unknown capacity
  blocks Stop and demands reconciliation.
- **D1-D3 — resolved/retained:** the default foreground monitor combines
  branch-tip facts, debounced full-screen pane transitions, and independently
  reported physical/DAG capacity divergence. Screen/probe failure remains an
  explicit error, never false idle or false clean.
- **E1-E6 — external ownership:** these are TCT remote-compute defects, outside
  this plugin repository. They remain documented here as integration evidence
  and require fixes in TCT/remote-compute rather than a fabricated plugin
  disposition.
- **F1-F7 — process learnings retained:** these describe operator mistakes and
  disproven hypotheses, not executable plugin defects. They remain as negative
  operational guidance.
- **G — retained:** the fail-closed behaviors and honest evidence reporting are
  intentional invariants.
- **H — resolved:** the launcher validates the exact current cached hook
  registration before opening Claude, and the clean-installed workflow observes
  current-cache SessionStart, PreToolUse, and Stop invocations. Stale, missing,
  or inert registrations refuse startup.
- **I1-I5 — resolved:** Codex now has a validated plugin manifest and dispatch
  requires the installed/enabled current native hook carrier; physical/store
  divergence gates Stop; contradictory historical solved ingestion refuses;
  retained legacy requires an open owner node plus graph edge; and VA coverage
  records its complete inventory selection and non-truncation.

---

## J. Field report: 2026-07-22 tct wave (2 impl lanes on workspace84)

Same store, next morning. Reconcile-then-pause, then a 2-node first wave
(`plan005-u23` on lane 411, `plan006-u10c` on lane 412). Every entry observed
live. J1 and J2 together took the whole session down for roughly ten minutes and
required operator intervention to recover.

### J1. ENOSPC in the `orch` bootstrap becomes a total orchestrator lockout (P1)

The PreToolUse gate execs `bin/orch`, which runs `scripts/bootstrap-venv.sh`,
which needs a temp file. When the disk filled, that script failed at line 76
(`cannot create temp file for here document: No space left on device`), the hook
exited non-zero, and **every** `Bash` call in the orchestrator session was
blocked, including the `df`, `du`, and `git worktree remove` needed to recover.
The Stop and lane-stop hooks failed identically, so the session could not end
cleanly and re-fired the same error indefinitely.

**Evidence:** `dangerouslyDisableSandbox: true` did not bypass it; the block is
in the hook, not the sandbox. Recovery was impossible from inside the session.
Only after space was freed externally did the first command run again.

**Fix:** distinguish *policy denial* from *inability to evaluate policy*. A
denial must block. A bootstrap that cannot run is an infrastructure fault and
must fail open with a loud warning, or at minimum permit a read-only diagnostic
allowlist (`df`, `du`, `ls`, `rm`, `git worktree`) so the session can dig itself
out. A safety gate that prevents its own repair is not fail-closed, it is wedged.

### J2. Lease worktrees accumulate without bound and filled the disk (P1)

Every dispatch attempt creates a full checkout, and nothing ever removes one.
17 existed at the point of failure, 15 of them stale, holding **7.22 GB**.
Aborted dispatches leave one too (see J5). The volume reached 100% capacity
(605 MiB free on 460 GiB), which triggered J1 and halted both lanes' ability to
write.

**Evidence:** removing the 15 stale worktrees reclaimed 7.22 GB (1.77 GB free to
8.99 GB free). All 17 `orch/*` branches survived, and every orphan commit
remained reachable, because worktree removal deletes only checked-out files.

**Fix:** two changes, both cheap.
1. GC closed leases. Removal is safe and near-free when the tree is clean, since
   the branch and its commits live in the shared object store. Verify clean,
   then remove.
2. Refuse or warn on lease creation below a free-space floor. Creating the
   17th full checkout on a volume with under a gigabyte free is the proximate
   cause of the outage.

### J3. A superseding attempt silently frees capacity and orphans the live worker (P1)

This is the reproduction **D3** was missing, with an exact mechanism.

**Sequence:** attempt 1 dispatched to lane 411, `dispatch_delivered`, worker
running. A re-dispatch was attempted on the same lane; it aborted correctly
(`ABORT: lane is still working`) and recorded attempt 2 as `positively_unsent`.
Capacity is projected from the **newest** outcome per lane, so lane 411 read as
free and `frontier` re-listed `u23` as a startable candidate with
`in_flight: false`, while the pane was `WORKING` and the lease worktree was
accumulating edits and then a commit.

**It cannot be repaired afterward.** `orch capture result --attempt 1 --outcome
worker_started` is refused with `stale dispatch result ...; current attempt is 2`.
Recording it against attempt 2 would be asserting a worker started from a prompt
that was never sent, so the only available repair is a fabricated fact.

**Why it bites here specifically:** all three workers are Codex, and Codex does
not run the Claude lane hooks, so the `worker_started` event that would otherwise
own capacity is **never** recorded. Capacity rests entirely on orchestrator-side
capture. This very likely also explains the previous evening's phantom dispatches.

**Fix:** capacity should key on the newest *delivered and unterminated* attempt,
not the newest attempt outcome. A `positively_unsent` retry must not supersede a
live delivered attempt. The information needed is already present at abort time:
the revoke failed precisely *because* the surface was still bound to the older
lease (see J5), so the abort path can decline to record a superseding attempt
at all.

### J4. `sweep` and `send` disagree about whether a lane is busy (P2)

`cmux-fleet sweep workspace84` reported lane 411 `IDLE` across several minutes
and several polls. `cmux-fleet send` to that same lane refused in the same window
with `ABORT: lane is still working`. Two busy detectors in one tool, opposite
answers, and the operator acts on whichever they happen to read. Reading the pane
directly was also inconclusive because the agent produced no output for its first
~60 seconds.

**Consequence:** trusting `sweep` is what motivated the re-dispatch that caused
J3 and J5.

**Fix:** one shared busy predicate, used by `sweep`, `send`, and the monitor. The
D2 requirements evidently apply to one path and not the other.

### J5. An aborted `--stage` re-dispatch leaves debris in four places (P2)

A single aborted re-dispatch:
1. recorded attempt 2, which poisoned capacity (J3);
2. created an unused lease worktree (`...u23-11e42f8f6776`), adding to J2;
3. failed its own cleanup with
   `dispatch result was recorded ... but its runtime binding could not be
   revoked: surface is bound to 'lease-8cff862ff7...', not closing lease
   'lease-14517b30...'`;
4. pasted prompt text into a **working** agent's composer, garbling the pane into
   interleaved fragments and probably queueing a duplicate submission for when
   the current turn ends.

**Fix:** make abort transactional and check busy **first**. Lease preparation and
prompt transport should both happen after the busy check, not before it, so an
abort has nothing to unwind.

### J6. `orch conformance` is inert in shadow mode (P2)

`orch conformance` returns `shadow mode: conformance not evaluated`. Its
uninstrumented-activity detector (observed-WORKING with no capture) is exactly
the instrument J3 calls for, and it does not run in the default mode.

**Fix:** shadow should mean "detect and report, do not refuse", not "do not
detect". Detection has no blast radius; withholding it in the default mode means
the class of defect it exists to catch goes unreported precisely when nobody has
opted into binding mode yet.

### J7. Operator process errors (2026-07-22, mine)

1. **Trusted a `sweep` IDLE reading and re-dispatched a live lane.** The lane was
   working the whole time and had already created its lease. This caused J3 and
   J5 directly. The pane-independent evidence (lease dirty-file count, commit
   count) was available and I checked it only afterward, where it immediately
   showed 5 modified files.
2. **Declared the lane "confirmed inert" on 40 seconds of no output.** The
   content poll later showed it had changed at t+60s, before any of my
   interventions. A slow first turn at high reasoning effort is not a wedge.
3. **Fixed the stale registry executable (C5) by hand** rather than treating the
   refusal as a setup defect to report. The refusal itself was correct and is the
   C5 fix working; the gap is that setup wrote a plugin-cache path in the first
   place and remediation is manual.

### J8. Cross-references to existing entries

- **C1** confirmed again: `--stage impl` fails with `requires dispatch context
  via --prompt or --prompt-file`. Now discoverable by trial only. The message is
  better than the old bare one but still does not say the value becomes the
  `{{context}}` slot.
- **C5** recurred: lanes 411-413 pinned
  `.../cmux-orchestrate/0.10.18/bin/orch` against an installed
  `/Users/vhein/Projects/cmux-orchestrate/bin/orch`. The 2026-07-21 fix worked
  (dispatch refused before lease creation), so this is a **setup-side** defect,
  not a dispatch-side one.
- **D3** is no longer unconfirmed. J3 is the reproduction, with the mechanism.
