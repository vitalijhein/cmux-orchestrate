---
name: "cmux-orchestrate"
description: "Hand off a finished plan from the current cmux orchestration tab to a dedicated implementation tab and maintain a traceable run ledger: retroactively register/rename the current tab as orchestrator, create a run-state file with cmux refs and agent session IDs, open a new terminal in the TCT Implementation workspace, launch an interactive Codex worker (cy = gpt-5.6-sol low for implementation, cm = MiniMax-M3 for cheap docs), name it after the run, kick off the task, and later validate/review in TCT Review. Also covers FLEET MODE: continuous multi-lane orchestration (5-14 persistent lanes at user-directed ceiling, /loop cadence, event-driven monitors, verify-yourself merges, merge-then-review-fix-forward with fresh-context deep reviews per merged diff, cross-assigned fix rounds, bounce protocol, pre-merge sweep gates, pre-submission review of generated job specs, mixed cy+cm scaling waves with factual-grounding audits on cm prose, self-compaction). Use when delegating implementation to cmux, splitting orchestration from implementation, handing a plan to a worker session, or when the user says cmux this / hand off / scale the compute / fan out agents. Hard rule: never claude -p, codex exec, or other headless billed agent invocations; use interactive terminals via cmux send. Routing: Codex lanes only, implementation on gpt-5.6-sol low and reviews on gpt-5.6-luna max; claudep and the pi wrappers are not used. Also covers SELF-STEERING MODE (corch): a default-off Claude Code plugin whose blocking hooks (Stop liveness, PreToolUse dispatch gate, SessionStart brief, lane-side same-slice pull) drive the orch DAG store; use when the user says corch / self-steering / drive the DAG / run the frontier, or launches an orchestrator session via the corch alias."
---

# cmux-orchestrate

## Overview

Run this from the **orchestration** session after a plan is ready. The current tab may
not have been known as "the orchestrator" when the conversation started; the handoff
therefore first retroactively registers the current cmux caller as the orchestrator,
renames it, writes a small run-state file with a session ledger, then creates a separate
implementation tab under the stable **TCT Implementation** workspace. The orchestration
session keeps the high-level thread; the implementation session does the build.
Every lane runs on **Codex** in a cmux pane: implementation on **gpt-5.6-sol low**,
reviews on **gpt-5.6-luna max**. The orchestration session stays in the current Claude
session and drives the fleet; it does not launch a pane for itself. See "Routing" below
for the launchers and "Fleet mode" for continuous multi-lane operation.

cmux is a desktop terminal app controlled over a Unix socket by the `cmux` CLI (on
PATH). The CLI works without a password in this setup (`access_mode: cmuxOnly`).

## Routing

Every lane is **Codex, interactive in a cmux pane** (never a headless `codex exec`).
Two launchers, both `--yolo`:

- **`cy`** = Codex on **gpt-5.6-sol, low** reasoning. The default for all
  implementation: fixes, red contracts, multi-file builds, contracts, adjudications.
- **`cm`** = Codex on **MiniMax-M3** (512k context, near-unlimited prepaid). Cheap
  high-volume work: docs distillations, dispositions, evidence slices, mechanical test
  extensions. The mini-model wiring audit (Hard rules) is MANDATORY on everything `cm`
  writes, and every factual claim in `cm`-written prose is verified against the code
  before merge (it fabricates world-state).

Specialized siblings, used only when a task specifically calls for them: `cyd`/`cydf`
(Codex harness on DeepSeek V4 Pro/Flash via Moon Bridge), `cyk` (Codex knowledge
launcher). Codex runs the CE ceremony via the `$compound-engineering:ce-*` entrypoints.

**Model by task type (the split that holds):**
- IMPLEMENTATION runs on **gpt-5.6-sol low** (ws66 + ws69 lanes).
- REVIEWS run on **gpt-5.6-luna max** (ws67 / TCT Review lanes).

Sol is for hard long-horizon multi-file work; Luna is for reviews and high-volume
subtasks. Switch a lane's model only when its next task type differs from its current
one, via codex `/model` digit-select: `/model` -> enter -> `1` (gpt-5.6-sol) -> `1`/`2`/`3`
for the reasoning tier. cmux send-key has no arrow keys, so the picker takes digits;
`/model gpt-5.6-sol` as an inline arg does NOT work (codex sends it as a chat message).

**Dispatch prompts are LEAN:** one-sentence Goal, the completion bar, the minimal
constraints, then stop. GPT-5.6 performs WORSE when over-instructed: walls of repeated
RULE-0/RULE-1 boilerplate and over-specified file:line prescriptions push it to satisfy
the named test literally instead of reasoning about the real hole. Define the outcome
and the bar, then leave the path to the model.

`claudep` and the `pi` wrappers (`pim3`/`piglm`/`pidf`/`pidp`) are NOT used for lanes:
claudep launches an over-expensive Fable instance, and the pi wrappers are retired.

## Hard rules

- **Never run `codex exec`, `claude -p`, or any other headless agent invocation.** Every
  lane is interactive Codex inside a cmux pane: `cy` (gpt-5.6-sol low) for implementation,
  `cm` (MiniMax-M3) for cheap docs/dispositions. See "Routing".
- **Type agent commands and prompts interactively** via `cmux send` + `cmux send-key
  enter`. Do not shell out to a billed headless agent invocation.
- **Codex `--yolo` lanes run without an approval gate** (autonomous, bypass permissions).
  If a kickoff would do destructive or irreversible work unprompted, confirm with the
  user first.
- **Do not poll the implementation session.** `read-screen` once to verify the kickoff
  landed, then leave the terminal alone. It runs on its own.
- **Actively watch the run ledger after handoff.** After implementation kickoff, install a
  lightweight monitor in the orchestrator session that polls only the run-state file's
  `Status:` line. This is allowed because it watches the ledger, not the implementation
  terminal. The monitor exits when status flips to `ready-for-review`,
  `human-review-needed`, `blocked`, or `done`, then the orchestrator reads the ledger and
  resumes the workflow or reports the blocker.
- **Create or update the run-state file before launching implementation.** The state file
  is the source of truth for which orchestrator tab owns which implementation tab.
- **Run ledgers must be committed before handoff gates.** `docs/agent-runs/<RUN_ID>.md`
  is a durable PR artifact, not scratch state. Before reporting implementation as
  `ready-for-review`, before launching review/compound, and before PR/merge handoff, prove
  the final ledger is tracked by Git and has no uncommitted changes. If it is untracked or
  dirty, stop the gate and commit it with a file-scoped
  `git add docs/agent-runs/<RUN_ID>.md`.
- **Every Mac Mini Job Service run must be recorded in the ledger.** Before starting any
  Mac Mini Job Service run, first check `Remote/Mac Mini jobs` in
  `docs/agent-runs/<RUN_ID>.md` for an equivalent completed job. If one exists, reuse its
  result instead of rerunning. If a new Mini job is started, immediately record its job/run
  id, purpose, command/test target, submitter stage, status URL if available, and final
  result/artifact paths. This applies to implementation, review, orchestrator verification,
  compound, and final acceptance.
- **Escalation gates are triaged by the orchestrator.** If implementation gets stuck, it
  must stop, explain the blocker, and draft the exact handoff/question in the run ledger.
  When the ledger monitor fires, the orchestrator may answer blockers that are already
  resolved by the brainstorm/plan/session context, run ledger, repo evidence, or normal
  engineering judgment. Wait for human approval only when the blocker needs TCT trading
  domain knowledge, product/risk appetite, capital/live-trading judgment, scope change,
  or a decision not already answered in the orchestration context.
- **Implementation owns the whole approved plan.** Do not hand off a plan as a single-unit
  task unless the human explicitly asks for a slice. If the plan contains units such as
  `U1`, `U2`, `U3`, the implementation agent must continue through every unblocked unit in
  dependency order. Completing `U1` is not a valid stopping point when later units remain
  actionable.
- **The orchestrator may unblock implementation from its own context.** It must write its
  reasoning into `Decisions` before prompting implementation to continue. It must not invent
  new trading methodology, accept new risk, or change scope without the human.
- **Track every agent session.** For each plan, record the orchestrator, implementation,
  review, and compound session IDs in the run-state file. If a tool prints a resume
  command or branch/fork session id, copy it into the ledger immediately. If unknown,
  write `unknown` only as a temporary placeholder and replace it with the actual id as
  soon as the session can discover it. Do not mark a stage done while its own
  `session_id` is still `unknown` unless the id is genuinely unavailable after checking
  `/status`, resume output, and local session listings.
- **Review and compound sessions are report-first unless the human promotes them.** Fork
  when the provider supports it; otherwise launch a fresh session grounded in the run
  ledger, plan, git diff, and verification artifacts. A review session must not apply fixes
  unless the human explicitly approves. If any review/compound session changes files,
  update `Canonical session` in the ledger so future prompts target the session that owns
  the current code state.
- **Mini-model wiring audit: every ce-review prompt MUST include the dataflow checks
  below, and the orchestrator spot-checks them itself before opening the PR.** Cheap
  implementation models (cm on MiniMax-M3, and other cheap Codex models) produce code that looks
  complete but is silently inert; plausible structure, no dataflow. Observed 2026-06-11
  (selection-layer U5): a diagnostics accumulator written in the pipeline but read by
  NOBODY, output dicts initialized empty and serialized empty; a metric computed via
  `getattr(obj, "field", 0.0)` where the dataclass has no such field (always 0, looks
  like a real number); an `hasattr` guard on a field that does not exist (silently 0
  forever); duplicated constants/helpers that already exist in the codebase. The review
  prompt must require, with file:line evidence in the report:
  1. **Producer-consumer pairing.** For every NEW accumulator, registry, field, or event
     emitted by the diff: grep BOTH ends. A writer with no reader (or reader with no
     writer) outside tests is a P1.
  2. **Fabricated-default sweep.** Every `getattr(x, "name", default)` / `hasattr(x,
     "name")` / `dict.get("key", default)` in the diff against a domain object must be
     verified against the actual dataclass/class definition. A fallback that always
     triggers is a P1 (it fabricates data, it does not degrade gracefully).
  3. **Output-content proof, not output-shape proof.** Any new driver/report/JSON
     producer must be shown to emit NON-EMPTY values for its headline fields on a real
     or synthetic input. "The JSON file was written" is not verification. If results
     come from a remote job, the first completed job's output must be inspected for
     non-empty content before the run can report ready-for-review.
     **Smallest-input rule (user, 2026-06-12):** this proof uses the SMALLEST input
     that produces non-empty output: ONE fixture (or a stratified 3-fixture slice)
     with the feature's flags ACTIVATED in a measurement-only strategy YAML (create
     `strategies/<run>_measurement.yml` with the needed flags on; never hunt for a
     prod strategy that happens to have them, never wait for a full-corpus run).
     Full-corpus runs are baseline measurement, run async on the Mini, and never
     block an implementation or review loop.
  4. **Reuse-before-invent grep.** For every new constant, threshold, TF/unit mapping,
     path resolver, or small helper in the diff: grep the repo for an existing
     equivalent. Duplicates are findings (the existing symbol is the fix).
  5. **Run the new tests.** Tests written by a barred or mini-model subagent carry
     latent setup bugs and echo risks; the reviewer (or orchestrator) executes every new
     test file (single-file pytest, RULE 0 limits) and checks the assertions pin the
     CHANGED behavior, not just adjacent pure functions. A behavior change whose only
     tests exercise an unchanged code path is a P2.
- **Review tabs live in `TCT Review`, never `TCT Implementation`.** Before creating a
  review pane, resolve the dedicated `TCT Review` workspace ref from `cmux
  list-workspaces` or create it. Never reuse the currently selected workspace or the
  implementation workspace ref for review. If a review pane is accidentally created in
  `TCT Implementation` or any other workspace, stop immediately, do not rename or launch
  an agent there, record the mistake in the ledger, and create the real review pane in
  `TCT Review`.
- **Codex forks must prove the intended model + reasoning before running CE skills.** `cy`
  configures the initial launch, but `/fork` may not reliably preserve model/reasoning. For
  review or compound forks, run `/status` after the fork and do not invoke
  `$compound-engineering:ce-code-review` or `$compound-engineering:ce-compound` until it
  shows the intended tier (impl = gpt-5.6-sol low; review = gpt-5.6-luna max). If not, use
  `/model` digit-select or relaunch via `codex fork ... -m gpt-5.6-sol -c 'model_reasoning_effort="low"'`.
- **Follow the routing defaults unless the user overrides them.** The CE workflow stages
  (author does ce-work/fix on a sol lane, reviewer runs ce-code-review on a luna lane) stay
  stable regardless of which specific lanes are free.

## Fleet mode: continuous multi-lane orchestration (distilled 2026-07-06)

The recipe above hands off ONE plan. When the user says "scale the compute, fan out
agents, keep working", switch to fleet mode: 5-8 persistent lanes advance independent
work streams and the orchestrator never idles. One evening in this mode produced 12+
verified merges, 4 Mini sweep gates, and caught 3 silent-inert P1s. The lane count is
set by the user's directive, not by this skill: a 2026-07-08 session ran 14 concurrent
lanes (9 cy + 5 cm) after the user raised the ceiling twice, producing ~10 verified
merges in 90 minutes with 4 blocking review verdicts caught pre-damage (see "Scaling
waves" below). All hard rules above still bind. Everything below is what a fresh
orchestrator needs to replicate it.

### Cadence: the loop that keeps you alive

- Arm ONE recurring driver: `/loop 30m please continue, we need to keep working,
  /cmux-orchestrate scale the compute, fan out agents`. The cron re-wakes the
  orchestrator after every turn ends; without it the fleet stalls the moment you stop.
- Every wake is the same cycle: drain landed events -> verify + merge finished lane
  work -> bounce or adjudicate -> re-dispatch EVERY idle lane from the queue -> update
  the task board -> end turn. Never end a wake with an idle lane and a non-empty queue.
- Between wakes, events arrive from persistent Monitors (below); a wake may also be
  triggered by one. Handle the event, then continue the cycle, do not just ack it.

### Pacing: the 245 standard (hardcore continuous whole-plan ce-work) -- MANDATORY DEFAULT

**User, 2026-07-13, emphatic ("schau wie hardcore 245 paced, LERNE DAVON ICH WILL DAS
IMMER SO"): lane 245 ce-working the shared-restore-fail-closed plan is the pacing gold
standard. Every implementation lane runs this way, always.** This is the default shape of
`ce-work`; the sections below (Dispatch message contract, Implementation prompt) are
subordinate to it.

The pattern, distilled from 245's actual commit cadence:
- **One agent takes a WHOLE multi-unit plan and drives ALL units end-to-end in ONE
  continuous run.** Dispatch `$compound-engineering:ce-work <full-plan-path>` (the entire
  plan, NEVER a single unit). It does not stop per unit, does not ask "should I continue?",
  does not wait for approval between units.
- **Red-first per unit:** commit the failing/exposing test FIRST, then the fix that greens
  it. (245: `test(pipeline): expose restore identity fail-open seams` at 20:53:11, then
  `fix(plan005): preserve mentor intents across lean restore` at 20:53:35 -- 24 seconds
  apart.)
- **Tight commit-per-unit / per-logical-step**, not one giant commit
  (`feat: add root-authorized restore validation`, `fix: validate participant seeds
  against committed root`).
- **Self-verify inline:** run the single-file tests as you go ("1 passed in 0.31s") and
  keep moving; RULE 0 respected (no Mini, single-file pytest only).
- **Hardcore continuous pace:** ~5 commits across U1->U2->U3 in ~30 min, 26+ min
  continuous, no idle, no dawdling.
- **RULE-1 aligned throughout:** every fix IS the fail-closed contract.

The dispatch prompt therefore ALWAYS carries: "run continuously to <MARKER>-DONE, NO
phase-approval pauses; red-first per unit (commit the failing test, then the fix); commit
per unit; self-verify single-file; RULE 0 / RULE 1." When a sol lane parks at a CLAUDE.md
phased-execution gate, UNBLOCK it immediately (dispatched plans run continuously to DONE).

**The orchestrator carries the same energy:** drive decisively at pace, minimal
deliberation and narration, keep the acceptance queue and impl lanes moving. When the DAG
genuinely bottlenecks on a coupled single-author plan, that ONE author running flat-out IS
the throughput -- do not fragment it into conflicting parallel lanes just to fill panes.

**The CE pipeline every plan runs inside:** ONE author session does
`ce-plan -> ce-work -> fix-rounds` (owns the branch, cache-warm, a sol impl lane); a
SEPARATE reviewer session runs the full `ce-code-review` ceremony (a luna ws67 lane,
fresh `--new`, report-first); findings go BACK to the author session, which applies the
fixes. `ce-code-review` runs ONLY in the dedicated reviewer session, never inside an
author/impl lane. A unifying `ce-plan` up front (e.g. a shared fail-closed contract)
stops per-unit reworks from rediscovering the same defect class.

### Lanes and event-driven watching

- A lane = (cmux surface, dedicated `.worktrees/<name>` checkout, current branch,
  state). Map surfaces with `cmux tree --workspace workspace:N`; screens need BOTH
  `--workspace` and `--surface` refs. One agent per lane, `/new`
  (codex) to reset context between assignments instead of spawning panes.
- Watch branch tips, not screens. One persistent Monitor loops
  `git rev-parse --short <branch>` over every registered lane branch (sleep 90) and
  emits `LANE COMMIT <branch> -> <sha>: <subject>` on change. A second Monitor per
  Mini job polls the Job Service until `state` is terminal. Landed commits and
  terminal jobs are your scheduler, not screen polling.
- Arm ONE persistent all-lane idle Monitor, the standing safety net against
  losing track of lanes. A point-in-time start/end-of-wake sweep is NOT enough:
  red contracts and reviews finish in ~6-10min, faster than a wake cycle
  completes, so lanes that were Working at the sweep go idle again mid-turn and
  sit uncaught (the user's recurring "you keep missing lanes" complaint). The
  Monitor is a 20s-poll loop over EVERY surface in BOTH workspaces that tracks
  per-surface prev-state and emits `LANE IDLE surface:N [marker]` on each
  working->idle transition, so the instant any lane finishes you get an event
  and re-task it. Two hardening rules matter (both cost real turns when missed,
  observed 2026-07-12): (a) the busy-check regex must be GLITCH-PROOF, and (b) a
  state change must be DEBOUNCED across two consecutive reads. The old check
  `grep -qE 'Working \('` false-fires constantly: the spinner animates a frame
  char into the gap so the line renders `Workingl(6m 07s`, `Workingt(6m 54s`,
  etc., and the literal-space pattern reads those frames as idle. Key the busy
  test on the always-present elapsed counter and the `esc to interrupt` hint
  instead, and require two agreeing reads before emitting so one glitchy/scrolled
  poll cannot fire. Shape (portable sh, runs in the Monitor shell):
  ```
  # baseline: all Working when armed. s = confirmed state, p = previous raw read.
  for sf in 241 242 243 245 ... ; do eval "s$sf=working"; eval "p$sf=working"; done
  while true; do
    for pair in "66 241" "67 242" "66 243" ... "67 258"; do
      ws=$(echo $pair|cut -d' ' -f1); sf=$(echo $pair|cut -d' ' -f2)
      scr=$(cmux read-screen --workspace workspace:$ws --surface surface:$sf 2>/dev/null)
      # glitch-proof: 'esc to interrupt' OR 'Working'<up to 4 chars>'('<digit> (elapsed counter)
      if echo "$scr" | grep -qE 'esc to interrupt|[Ww]orking.{0,4}\([0-9]'; then raw=working; else raw=idle; fi
      eval "last=\$p$sf"; eval "p$sf=$raw"
      [ "$raw" != "$last" ] && continue          # debounce: transient read, wait for confirmation
      eval "prev=\$s$sf"
      if [ "$prev" = working ] && [ "$raw" = idle ]; then
        mark=$(echo "$scr" | grep -oE '[A-Z0-9-]+-(DONE|GATED)|CLEAN|BLOCKING|ADVISORY' | tail -1)
        echo "LANE IDLE surface:$sf [$mark]"
      fi
      eval "s$sf=$raw"
    done
    sleep 15
  done
  ```
  Run it `persistent: true`. Arm it only when all lanes are confirmed Working
  (so the all-working baseline is correct), re-arm after a session compaction,
  and cover ALL lanes (a review-only or per-touched-lane monitor silently omits
  impl lanes and defunct surfaces). The two-read debounce adds ~one poll of
  latency (~30s to fire) in exchange for killing the spinner-glitch false-idles;
  that trade is worth it. Even with the robust check, still read-verify a lane
  before re-tasking (use the SAME `esc to interrupt|[Ww]orking.{0,4}\([0-9]`
  pattern in wake sweeps, never the bare `Working \(`). Treat its events as the
  primary re-task trigger; the whole-fleet sweep stays the belt-and-braces check.
- `read-screen` only to (a) verify a kickoff landed, (b) check if a lane is idle
  before dispatch, (c) diagnose a stall. An idle-looking prompt can be a render
  artifact: read the full screen before concluding a lane died.
- Your own merges echo through the branch watchers as noise events; recognize and
  ignore them. Time out stale monitors rather than chasing their echoes.
- NEVER merge a moving branch: if the worktree HEAD is newer than the announced
  commit, the lane is still working; wait for its next landing or its done-summary.

### Dispatch message contract

Every kickoff/bounce is ONE `cmux send` + `send-key enter` (no backticks, no `$` --
zsh evaluates them). The message must be self-contained enough that a fresh-context
worker cannot go wrong:

1. Worktree + `git fetch origin` + new branch from `origin/<integration-branch>`
   (worktrees drift; never assume their checkout is current, and warn about known
   merge conflicts since their cut).
2. The task, grounded in file:line and the governing doc/ledger to READ FIRST.
3. The gates the lane must run locally before reporting (exact test paths).
4. Explicit DO-NOTs: do not merge, do not flip canonical flags, do not touch the
   shared main tree or the shared run ledger; NEVER vendor another in-flight unit's
   files into your branch (copy-checking a sibling lane's not-yet-merged code causes
   add/add merge conflicts against silently stale copies; observed 2026-07-08, cost a
   manual conflict resolution); name what the orchestrator owns (the flip, the sweep,
   the merge, the POST).
5. Required report format: "report branch sha + verdict/cited rule".

**Verify the dispatch actually landed; do not assume `send` + `enter` submitted it.**
After every kickoff/bounce, read the lane and confirm it shows `Working (Ns)`. A `/new`
(Codex) reset frequently eats the trailing `enter`, so the prompt
sits COMPOSED-BUT-UNSENT in the input: the lane reads as idle, the input line shows your
prompt text or `[Pasted Content N chars]`, and there is no `Working` spinner. Fix: send
one more `send-key enter`; if still unsent, re-send the whole prompt. Wait ~3-4s after
the reset before sending the prompt (the reset animation is still consuming keystrokes
before then). A lane the user reports as "idle" seconds after you dispatched to it is
almost always this trap, not a dead worker. Observed repeatedly 2026-07-12: three
separate dispatches in one wake sat unsent until re-entered, and the user had to flag two
idle lanes the orchestrator believed were working. Make the post-dispatch Working-check a
reflex, not an afterthought.

**The exact send mechanics that actually work (hardened 2026-07-12, after ~10 misfires
in one wake).** Four rules, each earned by a failure:
1. **`cmux send`/`send-key` REQUIRE `--workspace <ref>`.** Without it they default to
   `$CMUX_WORKSPACE_ID` (the orchestrator's own workspace), where the target surface is
   not a terminal, and the call fails with `invalid_params: Surface is not a terminal`.
   `read-screen` needs it too. Always pass BOTH `--workspace workspace:<N> --surface
   surface:<S>`.
2. **Never inline `\n` in the prompt text.** `cmux send "text\n"` pastes a literal
   newline INTO the Codex composer (it is multi-line) instead of submitting; the composer
   ends up holding your prompt plus a stray newline and nothing runs. Send the prompt as
   plain text with NO trailing `\n`, then a SEPARATE `cmux send-key ... enter`. This is
   the single most common cause of a "sent but idle" lane.
3. **Read the composer to confirm the TEXT landed BEFORE you press enter.** On narrow /
   squished panes the paste itself is dropped (not just the enter). After `send`, `tail`
   the screen: you should see your prompt's last words or a `tab to queue message` hint.
   If you instead see the greyed placeholder (`Explain this codebase`, `Implement
   {feature}`), the TEXT never landed -> re-send the text (a fresh `/new` is NOT needed if
   context is already clear; re-`/new` can even race and drop the next paste). Only once
   the text is visibly in the composer do you `send-key enter`, then verify `Working`.
4. **Busy-detection must be truncation-proof.** A squished pane truncates
   `esc to interrupt` to `esc to inte...`, `esc to i...`, even `esc to...`, so
   `grep 'esc to interrupt'` (or `esc to i`) FALSE-reads a working lane as idle and you
   waste a wake re-dispatching a lane that was fine. Key on the present-tense spinner head
   with its open paren instead: `grep -qE 'Working.{0,2}\('` matches `Working (`,
   `Workingl(` (spinner frame char in the gap) and excludes the past-tense `Worked for`
   of a finished lane. Pair it with the elapsed timer `[0-9]+m [0-9]+s` for a second
   signal. When a sweep says a lane you just dispatched is idle, RE-READ with this pattern
   before believing it.

**Use the `cmux-fleet` CLI instead of hand-rolling the above.** All five rules are baked
into `~/.claude/skills/cmux-orchestrate/cmux-fleet.py` (subprocess argv, never a shell, so
prompts may contain apostrophes / `$` / backticks / `=` with no escaping). It dispatches a
whole SET phase-by-phase (reset all -> paste all -> verify-landed -> Enter all ->
verify-Working, retrying only stragglers), so N lanes cost ~constant wall-time, and it
auto-focuses narrow ws69 panes from the registry. One-time: `cmux-fleet discover
workspace:66 workspace:67 workspace:69` builds a lane registry (refer to lanes by surface
number, by group `workspace66`/`all`, or ad-hoc `66:241`). Then:
- `cmux-fleet sweep` -> truncation-proof WORKING/IDLE with timers; exits non-zero if any
  lane is idle, so it doubles as a saturation gate.
- `cmux-fleet send --lanes 241,245,256 --new --prompt "..."` (or `--prompt-file f` / `-`
  for stdin) -> one prompt to many, verified.
- `cmux-fleet send-each jobs.json --new` where `jobs.json` is `{"241":"...","245":"..."}`
  (or `{"do_new":true,"lanes":{...}}`) -> DIFFERENT prompt per lane in one shot; this is
  the real speedup for re-saturating the fleet (13 distinct dispatches in ~15s).
- `cmux-fleet read <lane> -n 30` tails a lane; `cmux-fleet enter <lanes...>` nudges stuck
  composers. Live-validated 2026-07-12: 4 lanes across two workspaces to WORKING in 15s,
  first pass, no manual retries.

For domain judgment calls, send a decidable fork, not an open question: "print the
three discriminating numbers; Case A (numbers show X) -> do this; Case B -> cite the
source rule that justifies it; report which case held plus the numbers."

### Verify yourself, then merge (the gate that catches silent-inert work)

- Never merge on a lane's claim. `cd` into the LANE worktree, symlink missing data
  (`ln -sfn <main>/market_data market_data`), run its new tests plus the standing
  recall/regression gate with the main venv's absolute python and `PYTHONPATH=.`.
- Run the wiring audit from Hard rules on every cheap-model build. The dominant P1
  (caught 3x in one session): a producer with ZERO runtime callers -- a detector no
  pipeline path invokes, a flag added to the config dataclass but not to the runtime
  view namespace, an evidence field declared but never populated by the builder that
  constructs the object. Grep BOTH ends of every new flag/field/registry.
- "Tests encode the bug" check: if the build's tests construct their own config
  namespace/mock at the seam, they pass while production fabricates a default. Demand
  one test through the REAL seam (real config object -> real view/builder -> assert
  the behavior fired).
- Bounce protocol: ALL findings in one message, numbered mechanical fixes with
  file:line, the exact seam, the verification commands, "report new sha". Small
  follow-ups (e.g. sweep enrollment) go on the SAME branch pre-merge so one merge
  covers both.
- Pre-existing failure proof: before blaming a branch for a failing test, run the
  same test on the merged integration tree; if it fails there too it pre-exists --
  record the proof, have the file-owning lane repair it opportunistically, do not
  block the branch.

### Behavior-hot changes: pre-merge corpus sweep from the lane tree

A branch that changes behavior under an already-promoted flag must be sweep-gated
BEFORE merging, from an isolated copy of ITS tree: rsync the lane worktree to
`mini:~/Projects/<repo>-<slug>/` (exclude data/out), symlink the shared data dir, run
the corpus sweep with a known-flat evidence flag as sanity twin, arm a Monitor on the
job. Gate: the baseline row holds the canonical numbers exactly or improves with every
changed window adjudicated; compare emission-hit LISTS (kills/gains), never counts.
Flag-off structurally-inert slices (guard at the top of the new path) may merge
without a pre-merge sweep; their promotion sweep runs post-merge from the main tree.

### Merge mechanics and traps

- Shell cwd PERSISTS between tool calls: `cd` explicitly in EVERY invocation. (Three
  incidents across sessions: pushed from the wrong worktree; inspected a conflicted
  merge in the wrong tree; ran `git merge` while still cd'd inside a lane worktree
  that had the branch checked out, producing a deceptive self-merge "Already up to
  date". Always `cd <main tree> && git branch --show-current` in the SAME invocation
  as the merge.)
- From the main tree: `git merge --no-ff <branch>` -> import-sanity check
  (`python -c "import <pkg>"`) -> append the adjudication (sweep table, verdict, test
  counts) to the run ledger -> commit docs -> push. Ledgers are PR artifacts;
  commit them before the next gate.
- Transient `.git/index.lock` failures happen when the branch watcher's git polls
  race your commit: check the lock is gone, retry once.
- Additive dataclass/config conflicts (two lanes appending fields at the same spot)
  resolve by keeping BOTH blocks; re-verify the seam end-to-end after resolving.

### Keep the flywheel loaded

- Follow the evidence: a diagnostic's by-product (a death-surface histogram, a top
  reject reason) becomes the next dispatch in the SAME wake, to the lane that already
  holds the context. A "0/N, lever is not here" verdict is a success -- convert it.
- Task board: one task per in-flight lane item carrying branch, sha, gate, and
  monitor id, updated at every state change, so the fleet state survives compaction
  and interruptions.
- Self-compaction: in long runs, compact your OWN context at a lull (see the
  `self-compact` skill): schedule `sleep 20 && cmux send "/compact Keep verbatim:
  ..." && cmux send-key enter` into your own pane as a background task. The
  keep-verbatim payload that works has five blocks: (1) BASELINE metric numbers,
  (2) LANES map (surface -> worktree -> branch -> state), (3) SETTLED this cycle,
  (4) QUEUE, (5) TRAPS/gotchas. Append any post-payload landings in your final
  pre-compact message so nothing falls between the cracks.
- Park decisions, do not block: domain calls the orchestrator cannot make go into a
  docs/ decision log and the queue continues; user gates (worksheets, confirmations)
  are recorded once and never re-asked.

### Scaling waves: 10+ mixed cy+cm lanes (distilled 2026-07-08)

A 14-lane session (9 cy + 5 cm, plan001) proved fleet mode scales past 8 lanes when
dispatch happens in WAVES and every merged diff gets a fresh-context review. The
additions to the base recipe:

**Wave scale-out mechanics.** When the user raises the lane ceiling, create
everything in batches, one tool call per kind: all worktrees
(`git worktree add .worktrees/<name> -b build/<n>-<slug> HEAD` per lane, from the
main tree), all panes (`cmux new-pane --workspace workspace:2` repeated; note the
returned surface ids), all tab renames, then one combined
`cd /path/to/.worktrees/<name> && <cy|cm>` send per pane (new panes inherit the
workspace cwd, so the cd must be part of the launch line or a verified prior step).
Verify agent+model with one read-screen per pane batch (cy shows `gpt-5.6-sol`,
cm shows `MiniMax-M3`) before dispatching. If the review workspace is missing,
create it with `cmux new-workspace --cwd <repo>` then `rename-workspace` (there is
NO create-workspace command).

**Pane layout: keep <=8 panes per workspace, or the render squishes and the idle
monitor false-fires (2026-07-12).** cmux tiles every pane in a workspace into one
grid; past ~8-10 panes each column narrows to ~2 chars and codex renders one
character per line. A squished lane still RUNS, but `read-screen` cannot parse its
spinner, so the idle monitor reports it IDLE while it is genuinely Working (this
nearly got a live lane re-tasked mid-work). Cap each workspace at <=8 lanes and
spread the fleet across multiple workspaces, i.e. a 2x4 grid per workspace; the user
prefers explicit 2x4 / 2x5 / 2x6 grids. If a lane reads IDLE, re-verify with the
robust busy regex BEFORE re-tasking; if its workspace is over-full the idle is
probably a squish artifact, not a finished lane.

**Freshly-created panes DROP `cmux send` unless focused first (2026-07-12).** A new
pane accepts keystrokes only after `cmux focus-pane --pane pane:<n>`; an unfocused
send is silently lost (cost many wasted launches in one session). The reliable
launch, done ONE PANE AT A TIME (a rapid focus+send loop across panes races the
async focus and drops sends): `focus-pane --pane pane:<n>`, a throwaway
`read-screen` as a settle, `send ... "cd <worktree> && <cy|cm>"`, `send-key ...
enter`, then read-verify the agent booted before sending the task prompt. The shell
itself also spawns slowly (the `Last login` line appears seconds late); a cd+launch
sent before the prompt renders is dropped too, so confirm the shell prompt exists
first.

**Lane-grade routing (cy vs cm).** cy gets contracts, orchestration logic,
serialization schemas, adjudication tooling, anything where a subtle wrong decision
is expensive. cm gets docs distillations, hand-computed-oracle tests, mechanical
test extensions, README/banner chores. cm is FAST (2-9 min turnarounds) but
fabricates world-state: in one wave, 2 of 5 cm outputs asserted that already-merged
code did not exist (a contract "not yet added" that had shipped two merges earlier)
or conflated module roles. So the cm merge audit extends beyond dataflow: every
factual claim in cm-written PROSE (docs, docstrings, comments) is verified against
the current code before merge. Correction bounces are minutes-cheap: send ONE
message with numbered, file-anchored corrections and the exact wrong sentences;
do not fix cm prose yourself.

**Merge-then-review-fix-forward.** At >8 lanes, do not hold merges for deep review:
run the verify-yourself gate, merge --no-ff, THEN dispatch a standalone fresh-context
deep review of the MERGED diff (`git diff <base>..<sha>`) to a TCT Review pane with
a mandatory checklist (wiring audit items plus diff-specific correctness worries you
name explicitly). Fix rounds land as new branches on top. This kept 14 lanes hot
while reviews caught, pre-damage: a non-total dedup sort key, dead diagnostics never
serialized, an import contract bypassed at runtime via import_module, and job specs
whose timeout arithmetic could not close. Reviews report a machine-checkable line:
`REVIEW-<id>-DONE verdict=<blocking|clean|advisory> summary=<sentence>`.

**Reviews: author/impl lanes never run a review ceremony; the reviewer lane does.**
Do NOT let an AUTHOR/IMPL lane run `ce-code-review`, `$compound-engineering:ce-code-review`,
or the codex `/review` picker: that is the reviewer lane's job, and self-launching it in
an author lane fans out persona sub-agents and burns quota. The dedicated reviewer lane
(a luna ws67 session, fresh `--new`, report-first) runs the full `ce-code-review` ceremony
on the author's diff and hands findings back; the author lane applies them. An author lane
that starts a review ceremony on its own is a defect -- redirect it to keep building.

**Adjudicate before bouncing.** Never forward reviewer findings verbatim. For each:
confirm it against the code, then decide the CHEAPEST CORRECT layer for the fix (a
harness-level sort-key fix instead of touching engine dedup, which would have been
behavior-hot and forced a sweep), or REJECT it with a recorded reason (a reviewer's
"bound frames at warmup_start" would have broken the hybrid seed's full-prefix
requirement; it became a code comment instead). Rejections and scope decisions go
in the ledger so the next reviewer does not re-raise them, and the next review
dispatch lists known-and-assigned findings as "do not report".

**Cross-assign fix rounds.** Lanes are (surface, worktree, branch) but a worktree
hosts successive branches: when the owning lane is busy (e.g. polling a remote job),
route its fix round to ANY idle pane via `git checkout -b build/<n+1>-<slug>
<integration-tip>` in that pane's worktree. The unit owner keeps its identity in the
ledger; the pane is just capacity.

**Marker self-match trap.** One-shot done-watchers
(`until cmux read-screen ... | grep -qE '<pattern>'; do sleep 120; done`) MUST anchor
on content the dispatch text cannot contain: `verdict=(blocking|clean|advisory)` or
`branch=build/<n>`, never the bare marker name. The dispatch prompt itself sits on
the worker's screen and contains the literal marker string; a bare-marker grep fires
instantly on your own instructions (observed; wasted a watcher).

**One branch monitor per wave.** Keep a SINGLE persistent branch-tip Monitor and
restart it at each wave boundary with the current branch list (stop the old one
first). Per-lane screen watchers only for markers that gate orchestrator action
(review verdicts, remote-proof completions); everything else lands via branch
commits plus wake-cycle screen sweeps.

**Pre-submission review gate for generated compute.** Any generated artifact that
controls hours of remote compute (job-spec sets, sweep manifests) gets its own
fresh-context review BEFORE submission, with the sizing arithmetic as a named check
("state your arithmetic; if X windows risk exceeding the timeout, that is a P1").
This caught 11 specs whose 240-min/8-window budget could not close against measured
per-window evidence. Pair with parameterize-now-size-later: start the regeneration
immediately with the unknown as a parameter (default conservative), and plug in the
measured number from a smallest-input proof before submitting. Never let a blocked
measurement idle a lane that could build the parameterized version now.

**Remote-queue discipline at fleet scale.** Filter job listings by
`state == "running"` exactly (dead stalled/crashed rows from past weeks pollute
naive not-terminal filters). Embed the SYNCED TREE sha in every job name: it is how
you catch a lane that bound its job to its own worktree tip instead of the main
tree. When a merge changes code an in-flight job exercises, harvest-cancel-resubmit
immediately (`POST /api/jobs/<id>/cancel` with `{"confirm": true}`), record the
cancellation and reason in the ledger, and resequence submissions to respect the
concurrency ceiling (jobs from OTHER arcs count toward load but are never touched).

**Keep a graded work queue loaded.** At 10+ lanes the bottleneck is generating
legal next tasks, not capacity. Maintain a queue pre-classified by lane grade;
evergreen fillers that are always safe: content-pin tests (serialized fields carry
exact expected values, not just shape), fail-closed call-site tests, E2E golden
tests for CLIs, real-seam smoke tests (no monkeypatching, bounded runtime stated in
the dispatch), doc banners/READMEs, and solutions-doc distillations of the session's
own incidents. A freed pane gets re-dispatched in the same wake, always.

**Substantial work per lane, never sub-1-min fillers (user, 2026-07-12).** The evergreen
fillers above are a floor for when nothing better exists, not a default. Prefer, in order:
forward-unit builds > acceptance cross-reviews of finished units (each lane reviews a
DIFFERENT lane's unit, full wiring audit + run tests) > critical-path chain builds (the
unit gating the most successors) > substantial characterization/hardening. A full 5-file
golden-pin batch is borderline-acceptable filler; a single quick readiness-prep or a
trivial pin is NOT. The user pushed back directly ("give them proper tasks and not stuff
that can be finished in 1min?") when idle lanes got lightweight prep. When the DAG
bottlenecks and few forward units are ungated, the highest-value substantial work is
usually the ACCEPTANCE queue itself: cross-review the finished-but-unmerged units so they
can merge, and build the critical-path chain (e.g. an unmerged root/contract unit) that
unblocks the most successors. Both are substantial AND unblock the next tier, unlike
busywork. A lane's `stop-if-gated` report is a success (it maps the real DAG), but the
freed lane must be re-tasked to something genuinely buildable, not another likely-gated
unit. If you have more lanes than parallel-buildable units, load the surplus onto
acceptance reviews and the critical-path chain, not onto a pile of quick fillers.

**Invisible context: worktree lanes cannot see untracked main-tree files.** Scratch
scripts, generated manifests, and local-only docs in the main tree do not exist in
any lane worktree. A lane whose task depends on such a convention will invent a
plausible-looking substitute (observed: a fee grid invented because the authoritative
fee-model script was untracked); that is a dispatch failure, not a lane failure.
Either paste the convention VERBATIM into the dispatch (values and formula, not a
pointer) or `cp` the files into the lane worktree first and state which copies are
user-owned scratch that must never be committed.

**Vendoring ban and merged-tree verification.** A lane must never copy another
in-flight unit's files into its own branch "to integrate against them": the copies
go stale silently and merge as add/add conflicts (observed once). Dispatches say
"cut from the integration tip"; when a contract a lane depends on merges mid-flight,
send that lane a heads-up naming the merged sha and the exact symbols to build
against. If vendoring happens anyway: resolve add/add conflicts by taking the
INTEGRATION side of the vendored files verbatim, keep the lane's own new files, and
run the combined test set on the MERGED WORKING TREE before committing the merge --
branch-side green proves nothing when the branch carried stale copies. Related
tripwire for the cd-persistence trap: chain `git branch --show-current` into the
same Bash invocation as every merge; a merge that prints the wrong branch name is a
no-op you catch instantly instead of a corruption you hunt later.

**TESTS-ONLY rounds prevent review/fix collisions.** When a fresh-context review of
a merged diff is still in flight and you dispatch parallel hardening work touching
the same area, mark the dispatch TESTS ONLY (no production-code edits) and route any
production fixes the review produces as a separate later round. A lane correctly
refusing to act (declining to submit into a saturated remote queue and closing
LANE-BLOCKED with the load numbers) is a success: acknowledge it, resolve the
contention yourself, re-dispatch.

**Ledger cadence at fleet scale.** Commit the run ledger after EVERY merge wave and
every scheduling intervention (cancellations, holds, adjudications), as one-line
docs commits. With monitors firing every few minutes and self-compaction or forks
possible at any lull, an uncommitted ledger is the first thing lost, and it is the
only place lane state, review verdicts, and rejected-finding reasons survive.

## Provider routing defaults

Use this YAML-shaped table as the default routing policy. Copy it into each run-state
file and edit the run-local copy if the user's subscriptions, aliases, or preferences
change.

Important: stages owned by `orchestrator_current_session` are run by the human in the
already-open orchestration tab. This skill does not launch cmux panes for brainstorm,
plan, doc review, or final acceptance. The launch/handoff machinery begins at
`implementation`.

```yaml
routing:
  version: 2
  ce_entrypoints:            # Codex runs the CE ceremony via $compound-engineering:ce-*
    work: $compound-engineering:ce-work <PLAN_PATH>
    review: $compound-engineering:ce-code-review
    compound: $compound-engineering:ce-compound <context>
  launchers:
    cy:                      # DEFAULT implementation
      launch: cy             # codex --yolo, gpt-5.6-sol, low reasoning
      model: gpt-5.6-sol
      reasoning: low
      role: fixes, red contracts, multi-file builds, contracts, adjudications
    cm:                      # cheap high-volume
      launch: cm             # codex --yolo --model MiniMax-M3 (512k context, prepaid)
      model: minimax-m3
      role: docs, dispositions, evidence slices, mechanical tests
      note: mini-model wiring audit MANDATORY; verify every factual claim in cm prose against the code before merge
    luna:                    # REVIEWS
      launch: a ws67 lane on gpt-5.6-luna max (cy then /model, or a standing review lane)
      model: gpt-5.6-luna
      reasoning: max
      role: the ce-code-review ceremony in the dedicated reviewer session
    orchestrator:
      launch: current_session   # the open Claude session; never a launched pane
      role: brainstorm, plan, doc review, orchestration, adjudication, merges, final acceptance
  stages:
    brainstorm:       {owner: orchestrator, launch_new_session: false}
    plan:             {owner: orchestrator, launch_new_session: false}
    doc_review:       {owner: orchestrator, launch_new_session: false}
    implementation:   {owner: author_lane, agent: cy, entrypoint: $compound-engineering:ce-work <PLAN_PATH>, launch_new_session: true}
    code_review:      {owner: reviewer_lane, agent: luna_ws67, entrypoint: $compound-engineering:ce-code-review, mode: report-first}
    compound:         {owner: compound_lane, agent: cm_or_cy, entrypoint: $compound-engineering:ce-compound}
    final_acceptance: {owner: orchestrator, launch_new_session: false}
    run_closeout:     {owner: orchestrator, action: close author/reviewer/compound surfaces, keep orchestrator open}
```

Every stage runs on Codex or in the orchestrator's own Claude session; there is no second
provider to fall back to. Implementation defaults to `cy` (gpt-5.6-sol low), reviews to a
luna ws67 lane, compound to `cm` or `cy`. The orchestrator drives brainstorm, plan, doc
review, adjudication, merges, and final acceptance from the current session and never
launches a pane for itself. A review/compound session is launched fresh and grounded in
the run ledger, plan, git diff, and verification artifacts (Codex `/fork` does not reliably
carry model/effort, so prefer a fresh `--new` lane).

## Default handoff recipe

Inputs: an absolute `CWD` (repo or worktree the work lives in), a `PLAN_PATH`
(repo-relative to CWD is fine), a short `RUN_ID`, a human `TASK_TITLE`, and an
interactive `AGENT_CMD` (`cy` = gpt-5.6-sol low for implementation, `cm` = MiniMax-M3 for
cheap docs/dispositions; see "Routing").

```bash
# 1. Identify the current caller and mark it as the orchestrator.
cmux identify
cmux rename-workspace "TCT Orchestration"
cmux rename-tab "orch <RUN_ID>"

# 2. Create the repo-local durable run ledger with your normal file-edit tool.
#    Keep this file small and appendable; do not open an interactive editor.
#    One RUN_ID gets one file. If it exists, update it; do not overwrite/regenerate it.
mkdir -p "<CWD>/docs/agent-runs"
# write or update "<CWD>/docs/agent-runs/<RUN_ID>.md" from the template below

# 3. Find the stable implementation workspace.
cmux list-workspaces                         # find title: TCT Implementation

# 4. Create one new terminal pane/tab for this run inside TCT Implementation.
cmux new-pane --type terminal --workspace workspace:<IMPL_WS>
cmux tree --workspace workspace:<IMPL_WS>    # capture the new surface:<S>

# 5. Put the implementation terminal in the target repo/worktree.
#    CRITICAL: a fresh pane INHERITS the workspace cwd, which is usually ANOTHER
#    worktree (a running agent's). cd explicitly, then VERIFY before ANY git op.
#    Running `git checkout -b` (or any branch switch) before the cd lands creates
#    the branch in the wrong worktree and races the agent already working there
#    (a shared-tree branch race). cd first, verify pwd+branch, THEN branch/launch.
cmux send     --workspace workspace:<IMPL_WS> --surface surface:<S> "cd '<CWD>' && echo PWD=\$(pwd) BRANCH=\$(git branch --show-current 2>/dev/null)"
cmux send-key --workspace workspace:<IMPL_WS> --surface surface:<S> enter
cmux read-screen --workspace workspace:<IMPL_WS> --surface surface:<S> --lines 10
# GATE: confirm PWD == <CWD> and BRANCH is the expected one before step 6.
# On mismatch, do NOT proceed and do NOT run git checkout -b: re-cd and re-verify.

# 6. Launch the interactive implementation agent.
cmux send     --workspace workspace:<IMPL_WS> --surface surface:<S> "<AGENT_CMD>"
cmux send-key --workspace workspace:<IMPL_WS> --surface surface:<S> enter

# 7. Rename the implementation tab after the agent starts.
cmux rename-tab --workspace workspace:<IMPL_WS> --surface surface:<S> "impl <RUN_ID>"

# 8. Ask the agent to report its session/resume ID, then record it in the run-state file.
#    If the ID is not visible yet, write "unknown" only temporarily and backfill it before
#    marking implementation done.

# 9. Kick off the implementation with the state file as the routing contract.
cmux send     --workspace workspace:<IMPL_WS> --surface surface:<S> "<IMPLEMENTATION_PROMPT>"
cmux send-key --workspace workspace:<IMPL_WS> --surface surface:<S> enter

# 10. Verify the kickoff registered, then stop touching the implementation terminal.
cmux read-screen --workspace workspace:<IMPL_WS> --surface surface:<S> --lines 30

# 11. Install a lightweight ledger monitor in the orchestrator session.
#     This polls only the run-state file, never the implementation screen.
#     Keep it running until Status flips to a terminal handoff state.
LEDGER="<CWD>/docs/agent-runs/<RUN_ID>.md"
(
  while true; do
    status="$(grep -m1 -E '^Status:' "$LEDGER" 2>/dev/null | sed 's/^Status:[[:space:]]*//')"
    case "$(printf '%s' "$status" | tr '[:upper:]' '[:lower:]')" in
      ready-for-review|human-review-needed|blocked|done)
        printf '\ncmux-orchestrate monitor: %s -> %s\n' "<RUN_ID>" "$status"
        sed -n '/^Open questions:/,/^Proposed orchestrator handoff:/p' "$LEDGER" 2>/dev/null || true
        sed -n '/^Proposed orchestrator handoff:/,/^Decisions:/p' "$LEDGER" 2>/dev/null || true
        break
        ;;
    esac
    sleep 60
  done
) &
```

If **TCT Implementation** does not exist, create it once with
`cmux new-workspace --cwd "<CWD>"`, rename it to `TCT Implementation`, then follow the
new-pane flow above. Do not create a new per-plan workspace when the stable workspace
already exists.

## Run-state file

Create `<CWD>/docs/agent-runs/<RUN_ID>.md` during handoff. Use this template. The file
is one ledger per run ID: create it once, then append or edit sections as the run moves
through implementation, review, fixes, acceptance, and compound. Do not overwrite an
existing ledger unless the human explicitly asks to reset that run.

Store run ledgers under `docs/agent-runs/` rather than `.scratch/` because they are
durable traceability artifacts, like `docs/brainstorms/` and `docs/plans/`. `.scratch/`
is for temporary local work that can be discarded.

Ledger commit gate:

```bash
LEDGER_REL="docs/agent-runs/<RUN_ID>.md"
git ls-files --error-unmatch "$LEDGER_REL" >/dev/null
test -z "$(git status --porcelain -- "$LEDGER_REL")"
```

Both commands must pass before:
- implementation reports/hands back with `Status: ready-for-review` or `Status: done`;
- review or compound is launched;
- a PR is opened, updated as ready, merged, or handed to the human as merge-ready;
- a worktree is deleted or cleaned up.

If either command fails, fix only the ledger state first:

```bash
git add "$LEDGER_REL"
git commit -m "Record <RUN_ID> run ledger"
```

If the code changes are intentionally part of the same final implementation commit, the
ledger may be committed in that same commit. The invariant is that no terminal handoff
state may rely on an untracked or dirty `docs/agent-runs/<RUN_ID>.md`.

```markdown
# <RUN_ID>

Status: implementation-started
Task: <TASK_TITLE>
Canonical session: implementation
CWD: <CWD>
Plan path: <PLAN_PATH>

Provider routing:
  routing:
    version: 2
    active_policy: default
    lanes: codex_only    # cy=gpt-5.6-sol low (impl), luna=gpt-5.6-luna max (review), cm=MiniMax-M3 (cheap)
    stage_overrides: {}

Orchestrator:
- workspace: TCT Orchestration
- tab: orch <RUN_ID>
- cmux_workspace_ref: <workspace ref or unknown>
- cmux_surface_ref: <surface ref or unknown>
- agent: claude-orchestrator (this session)
- session_id: <resume/session id or unknown>
- role: owns scope, product decisions, and plan changes

Implementation:
- workspace: TCT Implementation
- tab: impl <RUN_ID>
- cmux_workspace_ref: workspace:<IMPL_WS>
- cmux_surface_ref: surface:<S>
- agent: codex
- model: gpt-5.6-sol low
- session_id: <resume/session id or unknown>
- cwd: <CWD>
- plan: <PLAN_PATH>
- role: edits code, runs verification, reports blockers

Review:
- status: not-started
- workspace: TCT Review
- tab: review <RUN_ID>
- based_on: implementation-ledger-plan-diff
- session_origin: fork-if-supported-else-fresh
- cmux_workspace_ref: unknown
- cmux_surface_ref: unknown
- agent: codex
- model: gpt-5.6-luna max
- session_id: unknown
- mode: report-first
- role: runs provider review command/skill without applying fixes unless human approves

Compound:
- status: not-started
- workspace: TCT Implementation
- tab: compound <RUN_ID>
- based_on: implementation-or-canonical-ledger-plan-diff
- session_origin: fork-if-supported-else-fresh
- session_id: unknown
- role: runs provider compound command/skill after human approval

Question routing:
- Implementation questions are not sent automatically.
- If blocked, Implementation sets Status to human-review-needed, writes the blocker under Open questions, drafts the exact message it proposes sending to the orchestrator, and stops.
- The orchestrator reads blocker questions from this ledger when the monitor fires.
- Orchestrator may answer directly when the answer is already grounded in the brainstorm/plan/session context, repo evidence, or normal engineering judgment.
- Orchestrator waits for the human only when the question requires TCT trading domain knowledge, product/risk appetite, live-trading/capital judgment, scope change, or a decision not already answered in orchestration context.
- Orchestrator answers by updating Decisions and clearing/resolving Open questions, then prompting implementation to continue.
- Every cross-tab prompt must include this run id.

Plan:
- <brief plan summary or path to plan>

Open questions:
- none

Proposed orchestrator handoff:
- none

Decisions:
- none yet

Verification:
- not run yet

Review findings:
- not run yet

Compound outputs:
- not run yet

Remote/Mac Mini jobs:
- none yet
- schema: stage=<implementation|review|orchestrator|compound|final_acceptance>; job_id=<id>; purpose=<why>; command=<command or target>; status=<running|passed|failed|cancelled>; submitted_by=<session/ref>; result=<summary>; artifacts=<paths/urls>; reusable_for=<what later agents may rely on>

Closeout:
- status: not-started
- human_final_acceptance: pending
- compound_required: true
- ledger_commit_gate: not-run
- closed_surfaces: []
- role: after human acceptance, run compound, commit ledger, then close impl/review/compound terminals
```

The state file is intentionally plain Markdown. It survives title drift, copied prompts,
and session compaction, and it gives all agents the same routing facts. It is also the
traceability ledger for the plan: when a plan has been implemented, reviewed, and
compounded, this file should show exactly which sessions performed each step.

## Implementation prompt

The implementation kickoff's first line is the Codex CE entrypoint
`$compound-engineering:ce-work`; do not replace it with a generic "implement this plan".
The cmux ledger owns routing and traceability. Fleet-mode lane dispatches use the LEAN
form from "Routing" (Goal + completion bar + minimal constraints); the fuller shape below
is the formal single-plan kickoff.

Send this shape:

```text
$compound-engineering:ce-work

You are the implementation agent for run <RUN_ID>.

Read <CWD>/docs/agent-runs/<RUN_ID>.md first. Your orchestrator is the cmux tab
"orch <RUN_ID>" in workspace "TCT Orchestration"; do not ask a random terminal.

Implement the complete approved plan at <PLAN_PATH> in cwd <CWD>. Treat the full plan as
your assignment, not only the first unit. If the plan has units/tasks such as U1, U2, U3,
work through every unblocked unit in dependency order. Do not stop after U1 or after the
first green check if later plan units remain actionable.

Track progress in the run-state file as you go:
- mark each completed unit;
- mark blocked units with the blocker and dependency;
- keep Status as implementation-running until all unblocked units are complete.

Only stop before completing the full plan if you need a scope/product/risk decision, hit a
real blocker, or the human explicitly narrowed the task to a slice. If blocked, do not
guess and do not message the orchestrator directly. Set Status to human-review-needed in
the run-state file, explain the blocker under Open questions, draft the exact Proposed
orchestrator handoff, and stop. The orchestrator ledger monitor will triage whether it can
answer from existing plan/session context or must ask the human.

Only continue after the human tells you to continue and the run-state file contains the
needed Decisions.

Keep implementation focused. Run the relevant checks for touched code. Before handing
back, confirm that every plan unit is either completed, explicitly blocked, or explicitly
out of scope by human instruction. Then update Status and Verification in the run-state
file, including `Status: ready-for-review` or `Status: done` when appropriate. After the
final ledger update, run the ledger commit gate: `git ls-files --error-unmatch
docs/agent-runs/<RUN_ID>.md` plus `git status --porcelain --
docs/agent-runs/<RUN_ID>.md` must prove the ledger is tracked and clean. If not, commit
the ledger before handing back. Backfill
`Implementation.session_id` with the actual session or resume id if it is available. Do
not leave `Implementation.session_id: unknown` merely because the initial handoff wrote a
placeholder.

For any Mac Mini Job Service run: before submitting, check `Remote/Mac Mini jobs` in the
run ledger for an equivalent completed job and reuse it if present. If you submit a new
job, immediately add a row with stage, job_id, purpose, command/target, status URL if
available, and update it with final status/result/artifacts before handing back.
```

If the Codex lane does not load or acknowledge the `$compound-engineering:ce-work`
entrypoint, stop and tell the human the Compound Engineering work skill did not activate.
Do not continue as a plain manual implementation unless the human explicitly approves the
fallback.

## Codex command mapping

Use the same run-state file and cmux naming convention for every lane. The commands:

| Purpose | Codex lane (`cy` / `cm`) |
|---|---|
| Interactive launch | `cy` (gpt-5.6-sol low) for impl, `cm` (MiniMax-M3) for cheap docs |
| Forbidden headless launch | `codex exec` (use an interactive pane) |
| CE work entrypoint | `$compound-engineering:ce-work <PLAN_PATH>` |
| CE review entrypoint | `$compound-engineering:ce-code-review` (reviewer lane only) |
| CE compound | `$compound-engineering:ce-compound <context>` |
| Resume / compact / status | `/resume`, `/compact`, `/status`; `codex resume`; `codex fork <SESSION_ID> -m gpt-5.6-sol -c 'model_reasoning_effort="low"'` |

For Codex forks, `/fork` may not expose a stable thread id in the same way Claude prints
branch session ids. Record `session_id: unknown` if needed, and rely on cmux workspace,
surface, tab title, and later `/status` or `codex resume` output to backfill it.
For any Codex fork, also record the verified model and reasoning effort in the run-state
file once `/status` confirms them.

`cy` is a local alias for interactive Codex YOLO mode: equivalent in intent to Codex with
`--yolo` / `--dangerously-bypass-approvals-and-sandbox`, `gpt-5.6-sol` low, and
`model_reasoning_effort="low"`. This is intentionally powerful; keep the human gates in
this skill intact.

## Review / validation session flow

Use this only after implementation reports `ready-for-review`, the ledger commit gate
passes, and the human approves a review. **Routing 2026-07-06: in fleet mode the
orchestrator reviews lane output ITSELF (the verify-yourself gate in Fleet mode above:
re-run tests from the lane worktree, wiring audit, bounce with numbered fixes). Launch a
separate review session only for standalone deep reviews, on `cy` in `TCT Review`; the
mini-model wiring audit is mandatory whenever `cm` wrote the code.** The dedicated reviewer lane runs on **gpt-5.6-luna max**
in the `TCT Review` workspace (ws67), fresh `--new`, report-first, via
`$compound-engineering:ce-code-review`. Launch it fresh (the author is a different lane;
do not assume a fork) and ground it in the run ledger, plan, git diff, and verification
artifacts.

Architecture review is not a separate default Compound Engineering phase and does not
get its own pane by default. Treat it as either:
- a focus inside the provider review command/skill in `review <RUN_ID>`, when reviewing
  implemented code;
- an orchestrator judgment in the current tab, when deciding whether the plan/spec shape
  is acceptable before implementation.

First resolve the dedicated review workspace. Do not rely on the current cmux workspace,
even if the active window visually shows the right project. Review must use the workspace
whose title is exactly `TCT Review`.

```bash
cmux list-workspaces                         # find workspace:<REVIEW_WS> with title: TCT Review

# If no workspace titled TCT Review exists, create it once:
cmux new-workspace --cwd "<CWD>"             # -> OK workspace:<REVIEW_WS>
cmux rename-workspace --workspace workspace:<REVIEW_WS> "TCT Review"
cmux list-workspaces                         # confirm workspace:<REVIEW_WS> is titled TCT Review

# Always create the review pane in TCT Review, not TCT Implementation and not "current".
cmux new-pane --type terminal --workspace workspace:<REVIEW_WS>
cmux tree --workspace workspace:<REVIEW_WS>  # capture the new surface:<S>
cmux rename-tab --workspace workspace:<REVIEW_WS> --surface surface:<S> "review <RUN_ID>"
cmux tree --workspace workspace:<REVIEW_WS>  # verify surface:<S> is under TCT Review
```

Abort conditions before launching the review agent:

- `workspace:<REVIEW_WS>` was copied from the implementation ledger instead of resolved
  from a workspace titled `TCT Review`.
- `cmux tree --workspace workspace:<REVIEW_WS>` does not show the new `review <RUN_ID>`
  surface under `TCT Review`.
- A review surface was created under `TCT Implementation`.

If any abort condition happens, do not rename through it and do not launch the review
agent there. Add a short mistake note to the run ledger, leave the wrong pane idle unless
the human asks you to clean it up, resolve/create `TCT Review`, and start over there.

Launch the review session:

```text
Reviewer lane (gpt-5.6-luna max, ws67, fresh --new, report-first):
  cy               # then /model -> gpt-5.6-luna max
  # then $compound-engineering:ce-code-review, grounded in the ledger + diff
```

In the review session:

1. Record `Review.workspace: TCT Review`, `Review.cmux_workspace_ref`, and
   `Review.cmux_surface_ref` in the run ledger.
2. Copy the new branch/fork session id or resume command into the `Review.session_id`
   field. If it starts as `unknown`, backfill it before marking review done.
3. Set `Review.status: running` and keep `Review.mode: report-first`.
4. Verify `/status` shows the reviewer model `gpt-5.6-luna max`; if not, fix it with
   `/model` digit-select before running the review.
5. Invoke `$compound-engineering:ce-code-review` as the first non-setup prompt; do not
   replace it with a generic "code-review stance". When the author was a `cm` (MiniMax) lane,
   also require in the prompt the mini-model wiring audit (producer-consumer pairing,
   fabricated-default sweep, run the new tests) with findings-first, file:line evidence.
6. Write findings into `Review findings` in the run-state file.
7. Before marking review done or handing back findings as final, run the ledger commit
   gate and commit `docs/agent-runs/<RUN_ID>.md` if it is untracked or dirty.
8. Confirm `Review.session_id` is no longer `unknown` unless genuinely unavailable after
   checking `/status`, resume output, and local session listings.
9. Stop and ask the human where the findings should go:
   - back to implementation as an implementation task, or
   - into the review session for approved autofix work.

For Codex, use this kickoff shape. The first line must be the `$...` skill invocation;
do not send a slash CE command to Codex:

```text
$compound-engineering:ce-code-review

Report-first only: do not apply fixes or edit files unless the human explicitly approves
after findings.

Review run: <RUN_ID>
Read the run ledger first: docs/agent-runs/<RUN_ID>.md
Review the implemented diff for plan: <PLAN_PATH>

Use code-review stance: findings first with file/line references, prioritize
bugs/regressions/missing tests. Respect repo rules and the run ledger. In TCT, heavy
compute (pytest directories, snapshot gate, any backtest) must run on the Mac Mini Job
Service API, never locally; single-file pytest selectors are okay locally.

Before starting any Mac Mini Job Service run, inspect `Remote/Mac Mini jobs` in the ledger.
If an equivalent completed job already exists, cite/reuse that job_id and do not rerun it.
If you submit a new Mini job, immediately add its job_id, purpose, command/target,
submitted_by, and status URL if available; update the same row with final status/result and
artifact paths before finishing review.

When done, update `Review findings` in docs/agent-runs/<RUN_ID>.md with report
summary/status. If blocked or needing scope/product/risk decision, set
`Status: human-review-needed`, write `Open questions` and `Proposed orchestrator
handoff`, then stop.
```

If the reviewer lane does not load or acknowledge `$compound-engineering:ce-code-review`,
stop and tell the human the Compound Engineering review skill did not activate; do not
continue as a plain manual review unless the human approves.

If the human asks to inform the orchestrator, send a short status message only to the
ledger's `orch <RUN_ID>` cmux workspace/surface. Do not broadcast or guess. The message
should say where the review is running (`TCT Review`, surface ref), what status changed,
and that the review remains report-first unless the human promotes fixes. If the review
pane has not yet been verified under `TCT Review`, inform the orchestrator that review
launch is pending/correcting, not that review is running.

If the review session applies fixes, update:

```markdown
Canonical session: review
Review:
- status: promoted-to-canonical
```

Do not leave two sessions claiming ownership of the same code state.

## Compound session flow

Use this only after implementation/review is accepted, the ledger commit gate passes, and
the human approves compounding. Compound runs on a Codex lane (`cy` or `cm`) via
`$compound-engineering:ce-compound`. Launch a fresh session (the canonical implementer is a
different lane) and ground the compound task in the run ledger, plan, review findings, git
diff, and verification artifacts.

```text
Compound lane: launch cy (or cm), then $compound-engineering:ce-compound
Codex fork from a new cmux tab, only when the canonical session is already Codex:
  codex fork <CANONICAL_SESSION_ID> -m gpt-5.6-sol -c 'model_reasoning_effort="low"' --dangerously-bypass-approvals-and-sandbox
```

In the new compound session/tab:

1. Rename the tab to `compound <RUN_ID>`.
2. Copy the new branch/fork session id or resume command into `Compound.session_id`. If
   it starts as `unknown`, backfill it before marking compound done.
3. Set `Compound.status: running`.
4. Verify `/status` shows the intended model before running compound; if not, fix it with
   `/model` digit-select.
5. Run `$compound-engineering:ce-compound <short context>` interactively (never headless
   unless the human explicitly asks).
6. Before starting any Mac Mini Job Service run during compound, inspect
   `Remote/Mac Mini jobs` in the ledger and reuse equivalent completed jobs. If compound
   starts a new Mini job, record and update its job_id row before finishing.
7. Record created or updated docs under `Compound outputs`.
8. Before marking compound done, run the ledger commit gate and commit
   `docs/agent-runs/<RUN_ID>.md` if it is untracked or dirty.
9. Confirm `Compound.session_id` is no longer `unknown` unless genuinely unavailable
   after checking `/status`, resume output, and local session listings.
10. Set `Compound.status: done`, update `Compound outputs`, and commit the final ledger if
   that update made it dirty.
11. Stop after the compound report. Do not prompt the implementation session.

## Final acceptance and closeout

Use this after implementation has finished, review findings are resolved or accepted, and
the human says the run is accepted. The orchestrator owns this closeout. Do not let
implementation or review close each other.

Closeout order:

1. Record final human acceptance in the run ledger:
   - `Closeout.human_final_acceptance: accepted`
   - any final notes or accepted residual risks
2. Run Compound if it has not already run. Use the Compound session flow above: a Codex
   lane (`cy` or `cm`) with `$compound-engineering:ce-compound`.
3. Before starting any final acceptance or compound Mac Mini Job Service run, inspect
   `Remote/Mac Mini jobs` and reuse equivalent completed jobs. Record any newly submitted
   job_id immediately and update final status/result before closeout.
4. After compound finishes, update `Compound outputs` and `Closeout.status:
   compound-done`.
5. Run the ledger commit gate. Commit `docs/agent-runs/<RUN_ID>.md` if it is untracked or
   dirty.
6. Re-read the run ledger and collect the exact cmux refs for `Implementation`,
   `Review`, and `Compound`.
7. Close only the worker surfaces, not the orchestrator:

```bash
# Close implementation terminal, if it exists.
cmux close-surface --workspace workspace:<IMPL_WS> --surface surface:<IMPL_SURFACE>

# Close review terminal, if it exists.
cmux close-surface --workspace workspace:<REVIEW_WS> --surface surface:<REVIEW_SURFACE>

# Close compound terminal, if it exists.
cmux close-surface --workspace workspace:<COMPOUND_WS> --surface surface:<COMPOUND_SURFACE>
```

8. Update `Closeout.closed_surfaces` with the closed refs and set `Closeout.status:
   closed`.
9. Run the ledger commit gate one last time. If the closeout update made the ledger dirty,
   commit `docs/agent-runs/<RUN_ID>.md`.

Closeout guardrails:

- Never close `orch <RUN_ID>` automatically; it is the control point and final audit
  surface.
- Never close a surface whose ref is `unknown`. First resolve it with `cmux tree` against
  the recorded workspace, or leave it open and write why under `Closeout`.
- Do not close review before review findings have been copied into the ledger.
- Do not close compound before `Compound outputs` is populated or explicitly marked
  `none-needed`.
- Do not delete a worktree or workspace as part of this skill unless the human explicitly
  asks for cleanup beyond terminal closeout.

## Notes on each step

- **Current orchestration tab.** `cmux rename-tab "orch <RUN_ID>"` with no flags targets
  the current caller via `$CMUX_SURFACE_ID` / focused tab. If that is ambiguous, run
  `cmux identify` and pass explicit `--workspace` / `--surface`.
- **Capture the refs.** `new-pane` creates a surface in the implementation workspace.
  `tree` prints the `surface:<S>` line for the terminal. Use those refs in every later
  command. Refs are the default output; pass `--id-format both` if you also want UUIDs.
- **Implementation workspace convention.** In TCT, use the existing **TCT Implementation**
  workspace and create a new terminal pane per plan. The git worktree is independent of
  the cmux workspace; set it with `cd '<CWD>'`. A fresh pane inherits the workspace cwd,
  which is almost always a DIFFERENT worktree (some other agent's). Treat the step-5 `cd`
  as load-bearing: verify pwd + branch via `read-screen` before creating a branch or
  launching the agent. A `git checkout -b` run before the cd lands switches the branch of
  the inherited worktree, racing the agent live in it (the shared-tree branch race that
  bit the curation-cache impl on 2026-06-13: the new pane was in `.worktrees/meas-fastpath`,
  and `git checkout -b` flipped the running debug-loop's branch out from under it).
- **Submit pattern.** `cmux send` types text; it does not press Enter. Always follow with
  `cmux send-key ... enter` to submit agent launches and prompts.
- **Rename after launch.** Renaming the tab after the agent is up pins the manual title
  over the agent's auto-generated session title. In cmux the running agent session IS
  that terminal tab; there is no separate cmux agent-session object.
- **Plan path.** Repo-relative works because the session `cwd` is the target repo. Use an
  absolute path if there is any doubt.

## Orchestration vs implementation convention

- The current tab becomes the **orchestrator** at handoff time. It may have started as a
  normal planning conversation; once the user says to hand off, rename it to
  `orch <RUN_ID>` and write the run-state file.
- The **TCT Orchestration** workspace plans, brainstorms, reviews, and delegates. It does
  not run the implementation work itself. After delegation, it actively watches the run
  ledger status so the human does not need to manually notice when implementation flips to
  `ready-for-review` or `human-review-needed`.
- When the ledger monitor fires, the orchestrator reads the current run ledger before
  acting. For `ready-for-review`, first run the ledger commit gate. If
  `docs/agent-runs/<RUN_ID>.md` is untracked or dirty, do not launch review; prompt the
  implementation session to commit the ledger or commit the ledger file-scoped from the
  orchestrator if that is the correct owner. Only after the ledger is tracked and clean,
  inspect `Remote/Mac Mini jobs` so existing completed remote runs are known before
  launching review, then summarize implementation status and ask/continue into the approved
  review handoff flow.
  For `human-review-needed` or `blocked`, first triage the Open questions against the
  brainstorm/plan/session context, repo evidence, and normal engineering judgment. If the
  answer is already grounded, update `Decisions`, clear or resolve the Open questions, and
  prompt implementation to continue. Present the question to the human only when it
  requires TCT trading domain knowledge, product/risk appetite, live-trading/capital
  judgment, scope change, or a decision not already answered in the orchestration context.
- The **TCT Implementation** workspace is stable and reused. Each plan gets one
  implementation tab named `impl <RUN_ID>`.
- Implementation runs interactive Codex: `cy` (gpt-5.6-sol low) for builds and fixes, `cm`
  (MiniMax-M3) for cheap docs/dispositions.
  The implementation session reads the run-state file before editing.
- Review and compound are separate sessions named `review <RUN_ID>` and
  `compound <RUN_ID>`. They may be forks when the provider supports it, or fresh sessions
  grounded in the ledger/diff when switching providers. They are linked in the same
  run-state file, not tracked by memory or terminal names alone.
- `Canonical session` tells future agents where the latest authoritative code/context
  lives. Implementation starts canonical; a review session becomes canonical only if the
  human approves fixes there.

## Reuse an existing implementation session

To send a follow-up or a new kickoff to a session that already exists:

```bash
cmux list-workspaces                         # find the workspace ref by title
cmux tree --workspace workspace:<N>          # find the terminal surface ref
cmux read-screen --workspace workspace:<N> --surface surface:<S> --lines 30   # see its state
cmux send     --workspace workspace:<N> --surface surface:<S> "<text>"
cmux send-key --workspace workspace:<N> --surface surface:<S> enter
```

For a follow-up question, prefer updating `<CWD>/docs/agent-runs/<RUN_ID>.md` and
then asking the human whether to send it to the orchestrator. Do not send it directly
unless the human approves. After the orchestrator/human has updated Decisions, send:
`Read the updated run-state file for <RUN_ID> and continue.`

## Troubleshooting

- **`cy: command not found`** in the new terminal: the shell did not source the user's
  alias/function definitions. Fall back to an explicit interactive Codex command with
  `gpt-5.6-sol`, `model_reasoning_effort="low"`, and YOLO/bypass permissions if the user
  confirms. Do not use `codex exec` for implementation handoff.
- **`cy`/`cm: command not found`** in the implementation terminal: the shell did not source
  `~/.config/shell/agent-aliases.zsh`. `source` it, or expand the alias inline (`cy` =
  `codex --yolo -m gpt-5.6-sol -c 'model_reasoning_effort="low"'`, `cm` = `codex --yolo
  --model MiniMax-M3` with the minimax provider overrides).
- **`cy: command not found`** in validation/review: the shell did not source the user's
  alias/function definitions. Fall back to an explicit interactive Codex command with
  `gpt-5.6-luna`, `max`, and YOLO/bypass; never `codex exec`.
- **The slash command did not run** (it sat in the input or autocomplete intercepted):
  re-send the full command string in one `send`, then a single `send-key enter`. Pasting
  the whole line at once avoids per-character autocomplete.
- **`cmux` not on PATH**: the binary is at
  `/Applications/cmux.app/Contents/Resources/bin/cmux`.
- **Socket auth error**: pass `--password`, or set `CMUX_SOCKET_PASSWORD`, or set the
  password in cmux Settings. Default here needs none.
- **Tab title reverts to Claude's title**: rename again after Claude has fully started;
  the manual title pins once set.
- **`Surface is not a terminal` from `read-screen`/`send`**: a bare `--surface
  surface:<S>` resolves in the CALLER's workspace context and can hit the wrong
  surface. Always pass `--workspace workspace:<N>` together with `--surface`.
- **`cmux list-pane-surfaces` shows only one surface**: it lists the focused pane's
  surfaces. Use `cmux tree --workspace workspace:<N>` to map every pane -> surface ->
  title in one shot.
- **zsh mangles separators in compound Bash calls**: a token like `echo ===58` hits
  zsh's `=word` expansion and kills the whole compound command. Use plain labels
  (`echo LANE58`) in loops that read multiple screens.
- **A lane shows an idle `❯` right after dispatch**: often a render artifact of
  `/clear`, not a dead kickoff. Read the full screen (not the last 5 lines) before
  re-sending; double-dispatch duplicates work.
- **A branch watcher announces a commit but the lane keeps committing**: the announced
  sha is not the tip. Compare the worktree HEAD with the announced sha before review;
  review only when the lane's screen shows its done-summary.

## Command reference (the ones this skill uses)

| Command | Purpose |
|---|---|
| `cmux list-workspaces` | List workspaces with refs and titles |
| `cmux new-workspace --cwd <path>` | Create a workspace (with one terminal) in a dir |
| `cmux rename-workspace --workspace <ref> <title>` | Name the workspace |
| `cmux identify` | Identify the current caller workspace/surface |
| `cmux select-workspace --workspace <ref>` | Bring a workspace to focus |
| `cmux tree --workspace <ref>` | Show panes/surfaces and their refs |
| `cmux new-pane --type terminal --workspace <ref>` | Add another terminal |
| `cmux rename-tab --workspace <ref> --surface <ref> <title>` | Name the terminal tab |
| `cmux send --workspace <ref> --surface <ref> <text>` | Type text into a surface |
| `cmux send-key --workspace <ref> --surface <ref> enter` | Submit (press a key) |
| `cmux read-screen --workspace <ref> --surface <ref> --lines <n>` | Read the terminal |
| `cmux close-surface --workspace <ref> --surface <ref>` | Close one terminal surface |
| `cmux close-workspace --workspace <ref>` | Tear a workspace down; do not use for normal run closeout |

Run `cmux --help` for the complete command list.

## orch: event-sourced program store (SHADOW MODE)

`orch` is the scheduler-oracle CLI beside this skill (`./orch-cli`, uv project
in this dir; store data at `~/.claude/orchestrate/<project>/`). It holds the
program as a DAG of work-unit nodes with lifecycle states, typed edges,
evidence-gated stages, and a ranked frontier. Design and requirements:
`docs/plans/2026-07-16-001-feat-orch-scheduler-oracle-plan.md` in the tct repo.

**Node naming (user directive 2026-07-16): `datum-plan###-phase##`, nothing
else.** One unambiguous mapping to the plan files: node id =
`<plan-date>-plan<NNN>-u<PP>` exactly as the phase is numbered in the plan doc
(e.g. `2026-07-10-plan008-u16` from `docs/plans/2026-07-10-008-*.md`), plan
umbrella = `<plan-date>-plan<NNN>`, program authority = `<plan-date>-plan000`.
NO stage nodes, NO gate alias nodes, NO ledger codenames (CU1..CU8, COW4, K7,
task numbers) anywhere in ids or titles. Cross-cutting program work that has
no phase number lives on the plan umbrella or `plan000` node as events.
Quoted ledger prose inside event data keeps its original wording.

**Authority (P21): SHADOW.** The prose ledger in `docs/agent-runs/` remains the
authority; the store is a structural mirror. Divergences between prose and
store are captured as findings, never silently reconciled. Rollback = stop
using the verbs; the ledger never stopped being authoritative. The frontier
becomes binding only after the U10 reconstruction proof (`orch authority bind`).

### Orchestrator wake cycle (shadow)

1. `./orch-cli brief --project tct` -- five blocks (baseline, lanes, settled,
   queue, traps) replace hand-written compaction payloads and prose re-derivation.
2. `./orch-cli frontier --project tct` -- ranked startable nodes with reasons
   and a snapshot id; quote the snapshot id in dispatches.
3. Dispatch with capture: `cmux-fleet send --lanes 241 --node 241=<node_id>
   --orch-store ~/.claude/orchestrate/tct ...` (or `nodes` map in send-each
   JSON, or `ORCH_STORE` env). Capture-before-dispatch is fail-closed: if the
   store append fails the send is ABORTED before any cmux call. A send without
   `--orch-store` behaves exactly as before (capture off).
4. Record outcomes through the verbs, not prose-only:
   - `orch state <node> --to <state> --reason ...` (lifecycle transitions)
   - `orch verdict / adjudicate / merge-record / gate` (the ONLY verified-event
     emitters; merge-record checks SHA width 40 + non-empty `base..tip`)
   - `orch job submit/poll` (two-step Mini read: terminality from `/state`,
     pass only from the gate's own sentinel with exact counts)
   - `orch override --stage <stage> --class rule-defect|evidence-waiver
     --reason ...` (`--stage` is required; a waiver marks a gate
     unmet-but-waived, NEVER satisfied)
   - `orch stage complete <node> <stage>` (idempotent, evidence-gated)
   - lanes self-report with `orch claim <node> --type work_done --author lane-N`
5. `orch monitor register/list/remove` -- re-arm monitors post-compaction from
   state instead of memory.
6. `orch findings --project tct` -- torn writes, orphans, dangling edges,
   reactivated blockers; findings are surfaced, never absorbed.
7. `orch export --project tct --out docs/agent-runs/<program>-orch-export.md`
   -- deterministic rendered mirror to commit in the repo (projection only).

New work units: `orch spawn <id> --parent <id> --title ... --state backlog`
for discovered subleafs; `orch block <blocked> --on <blocker>` when a blocker
surfaces; `orch ingest <doc.json> --diff|--apply` for plan-level graph updates
(grow-only, cycle-refusing).

### Session attribution (find the transcript later)

Every node should be traceable back to the agent sessions that worked it, so
a later "what exactly happened here" lookup lands in the right transcript
(Claude: `~/.claude/projects/<project-dir>/<uuid>.jsonl`; Codex:
`~/.codex/sessions/YYYY/MM/DD/rollout-<ts>-<uuid>.jsonl`). Three carriers:

1. **At dispatch:** `orch capture dispatch ... --session-id <uuid>` puts the
   lane's agent session id into `dispatch_attempted.data.session_id`. Only
   pass it when actually known; cmux-fleet cannot know it at send time (the
   rollout uuid is minted inside the lane's codex process), so it stays
   unset there rather than fabricated (RULE 1).
2. **Lane self-report:** lanes include their own session id in claim data:
   `orch claim <node> --type work_done --author lane-N
   --data '{"session_id": "<uuid>", ...}'`.
3. **Reconstructed backfill:** `session_ref` events (one per node) map nodes
   to ranked candidate sessions via anchor scan (Mini job-ids and merge SHAs
   grepped across the session corpora; ranking: dispatch-prompt match >
   job-id match > SHA match, capped at 8 sessions/node, orchestrator vs lane
   role tagged). There is no dedicated verb: these are written through
   `orch reconstruct ingest` with `type: session_ref` (a reconstructed,
   claim-authority event), not emitted by the live path. Data shape:
   `{sessions: [{platform, session_id, path, role, started,
   dispatched_for_node, matched_job_ids, matched_shas, score}],
   candidates_total, truncated, method}`.

### Binding mode (after the U10 proof only)

`orch authority bind --proof-report <ref>` flips the frontier from shadow to
binding; it is REFUSED without the proof-report ref. In binding mode:
dispatches must carry the frontier snapshot id (`cmux-fleet send --snapshot`);
a dispatch not in its snapshot's candidates, without a node mapping, or
without a snapshot ref is a deviation-by-default and needs an
`orch override --stage dispatch` with a reason. `orch conformance
--working-lanes <sweep result>` also surfaces unattributed activity (WORKING
lanes with no captured dispatch). Rollback at any time:
`orch authority unbind --reason ...` (reason mandatory, recorded).

### Self-steering mode (corch) -- plugin, hooks, templates, routing

Shipped 2026-07-16 (plan `tct:docs/plans/2026-07-16-002-feat-self-steering-dag-execution-plan.md`).
The skill directory is a default-off Claude Code plugin (`cmux-orchestrate@skills-dir`,
`.claude-plugin/plugin.json` carries `defaultEnabled: false`; user settings pin it
false as pre-2.1.154 fallback). Ordinary sessions load none of it.

**Launch:** `corch` (zshrc function) regenerates the launcher profile via
`orch profile write --ensure-default-off` (complete authoritative
`enabledPlugins` map: cmux-orchestrate + compound-engineering true, every other
installed plugin explicitly false; refuses shrunken enumerations without
`--allow-shrink`) and starts `claude --settings ~/.claude/profiles/orchestration.json`.
Hooks read `ORCH_STORE` (default `~/.claude/orchestrate/tct`); unset means inert.

**Two stage vocabularies, never conflated:** evidence stages live in the class
templates (`orch/templates/*.json`: impl/review/gate/merge/measure/docs) and gate
store progression; dispatch stages (`plan`/`impl`/`review`/`compound`) name what a
lane is SENT to do -- prompt files (`prompts/<stage>.md`), routing keys, and every
`--stage` flag use dispatch stages only.

**Orchestrator hooks (enforcement, fail-closed):**
- SessionStart injects `orch brief` + frontier wip as context.
- Stop blocks idle while startable non-in-flight nodes exist (in-flight = open
  `dispatch_attempted`, outcome None/SENT/WORKING -- dispatching quiets the hook).
  Paused store allows; unreadable store BLOCKS with a diagnostic. Pre-bind the
  reason offers free choice; post-bind it demands the top pick or `orch override`.
- PreToolUse denies raw `cmux send`/`send-key` dispatches (tokenized matching:
  paths, env prefixes, compound commands); `cmux-fleet.py`, read-only cmux verbs,
  and the bare `send-key <target> enter` nudge pass. Cooperative drift-prevention;
  `orch conformance` backstops. Suspension only via `orch pause --reason ...` /
  `orch resume` (logged in the store, never by editing hooks).

**Slice dispatch (plan-clocked push):** `cmux-fleet.py send --lanes <lane>
--node <lane>=<nodeA>,<nodeB> --stage impl --prompt "<task prose>" --orch-store ...`
renders the stage prompt (your prose fills the single `{{context}}` slot), resolves
routing (`routing.json`: `<class-template>.<dispatch-stage>` -> lane_group/model/
effort; an unmapped key REFUSES the dispatch, fail-closed), and captures per node:
slice membership + `template_version` (sha256 of the prompt file) land on every
`dispatch_attempted`. The routed profile is advisory: cmux-fleet cannot know which
launcher a pane runs, so you (the orchestrator) pick the lane to match the routed
model/group; conformance audits the routed profile after the fact rather than the
send gating the lane.

**Per-project config resolution:** routing, lanes, prompts, and the job-api
endpoint each resolve LAYERED and directory-scoped, so one plugin can serve
several programs (tct routes to `cm`; mirror-os to `claudep`+`opus-4.8`). For each,
precedence highest-first is: an env override where one exists (`CMUX_LANES`,
`ORCH_JOB_API`), then the nearest `<repo>/.orchestration/<thing>` found by walking
the session cwd upward (`routing.json`, `lanes.json`, `prompts/<stage>.md` per
stage, or the `job_api` field of the project-root `.orchestration/config.json` that
also carries `store`), then the shipped plugin default. A missing override falls to
the plugin default (safe); a present-but-malformed one FAILS CLOSED with a typed,
path-naming error, never silently masked. `orch use` with no argument prints the
resolved config surface (which layer each of store/routing/lanes/prompts/job-api
draws from) so an operator can self-diagnose a program's effective config. Note
that this project-root `.orchestration/config.json` (fields `store`, `job_api`) is
distinct from the per-STORE `<store>/.orchestration/config.json` capacity knobs
below, and the store value is resolved (not a hardcoded default) since the
store-binding work.

**Same-slice pull (Claude lanes):** launch lanes with both env vars set:
`ORCH_LANE=<lane-token> ORCH_STORE=<store-path> claude --plugin-dir ~/.claude/skills/cmux-orchestrate/lane-hooks ...`.
The lane token MUST byte-equal the `--node <lane>=` token of the dispatch, and
`ORCH_STORE` MUST match the dispatching store (the lane-hooks Stop hook also
defaults it to `~/.claude/orchestrate/tct`). Without `ORCH_STORE` the pull is
inert; without a matching `ORCH_LANE` the hook is loud-inert. The
lane's Stop hook then pulls the next startable node of its own slice (`orch next
--lane`); exhausted slice allows the stop; a token with no dispatch capture is
loud-inert. Codex lanes (cm/cy) get no hooks: their contract is the claim text in
the prompt template plus orchestrator-side verification.

**Capacity and config:** operator knobs live in `<store>/.orchestration/config.json`
(`orch config show` / `orch config set max_lanes 5`). The Stop hook is
capacity-aware: it blocks only when there is FREE lane capacity
(`free = max_lanes - occupied`, occupied = distinct lanes with an occupying
dispatch). At capacity with all lanes fresh it lets the orchestrator idle
(legitimate waiting; a lane claim or the wake loop re-engages it). Staleness (`lane_stale_seconds`) is a
surfacing signal only: a lane gone quiet is flagged, never auto-freed by the
clock (so the guess can never double-dispatch a live lane). Recovery is
observation-driven: `cmux-fleet.py sweep --reconcile --orch-store $ORCH_STORE`
RELEASEs the open dispatch of any lane observed IDLE **and stale** (a pane idle
only briefly between units of its own slice is fresh, so it is left for the
lane's own pull, never freed out from under it). At capacity with stale lanes the
Stop hook points the orchestrator straight at that reconciling sweep instead of
idling on a possibly-dead lane.

**The reconciling sweep does not run itself: the orchestrator must loop it.**
Nothing recovers a finished-or-dead lane's slot on its own; the orchestrator runs
`cmux-fleet.py sweep --reconcile --orch-store $ORCH_STORE` on a cadence (its own
`/loop` wake, or a cron) so freed and dead lanes are recovered and their capacity
reopened without waiting for a Stop-hook nag. The staleness gate makes frequent
runs safe: a lane mid-slice is never disturbed, only genuinely-stuck ones are
freed. `orch reconcile-observed --idle <lanes>` is the store-side verb the sweep
calls; add `--include-fresh` only when you have confirmed a lane is dead and want
it freed immediately. A future `monitors/monitors.json` entry could run this
sweep automatically for the session lifetime (deferred follow-up); until then it
is a loop the orchestrator owns.

**Auto-ledger:** every store-mutating verb regenerates `<store>/ledger.md`
(capture verbs excluded from the trigger; committed exports stay
`orch export --out`). Nobody writes ledger prose by hand anymore.

**Authority is still two-stage:** everything above is bookkeeping and liveness.
Which node runs next stays the orchestrator's free choice until the U10 proof
passes and `orch authority bind` flips the frontier to binding.

### Watching the graph live (orch watch)

`orch watch` is a **read-only, self-refreshing TUI** of one program's DAG. Run it
in a dedicated cmux pane and it becomes a ledger you can watch: the graph fills,
blocks, and dispatches in front of you, and selecting a node shows everything
known about it. It is a projection, never authority: watching **never mutates the
store** (the read-model calls `compute_frontier(persist=False)` and appends no
events, so a viewer polling every second writes nothing, creates no frontier
snapshot, touches no ledger).

Launch it in its own pane (the TUI needs a real TTY, which a cmux pane provides):

```
orch watch --store $ORCH_STORE            # or --project <name>
orch watch --store $ORCH_STORE --interval 2   # slower poll (default 1.0s)
```

What it shows:

- **Header** -- program, `BINDING` vs `shadow`, wip, lanes `occupied/max` + free +
  stale, a loud `PAUSED` banner (with reason) when paused, and a warning line when
  the store carries read/integrity findings.
- **Dependency tree (left)** -- the DAG as node-link edges rendered parent ->
  children (`n1 -> n2, n3`), one status badge per node, blocked nodes annotated
  with their blockers. A node with more than one blocker (a DAG cross-edge) is
  rooted under its first blocker and shown as an annotated stub under the others,
  so no edge is hidden. Non-retired nodes open by default; merged/retired subtrees
  stay folded.
- **Node detail (right)** -- for the selected node: title, state + epoch, full
  `blocks` / `blocked-by` / `spawned-from` adjacency (the authoritative full-DAG
  view), template + stage, dispatch lane + outcome, recent events, and findings.

Keys: arrow keys navigate the tree (the detail panel follows the cursor), `r`
force-reload, `q` quit.

Polling is cheap: the worker reads the store off the UI thread and rebuilds only
when the store fingerprint (max mtime + file count) has moved, so a quiet store
costs nothing. A torn/unreadable store surfaces an error line in the pane instead
of crashing it.

**Non-TTY / machine use.** `orch watch --once` prints a single static text frame
and exits (CI-safe, no TTY, works even without `textual` installed).
`orch snapshot --json` emits the whole read-model as a stable JSON document
(`--node <id>` focuses one node) -- the same seam the TUI consumes, reusable by
codex/pi or any other viewer. Both are read-only.

The interactive TUI needs the `textual` package (a declared dependency); if it is
missing, `orch watch` fails with a friendly message while `orch snapshot --json`
and `orch watch --once` keep working.

### Completion model: `solved` vs `on_main` (self-steering close)

The terminal completion state is **`solved`**: the master's evidence-backed
judgment that a unit is complete. It is decoupled from git wording (it used to be
called `merged`, which read as a git fact it never was). Git integration is a
**separate observed fact**, `on_main`.

- **`solved`** is recorded only past a fail-closed evidence gate: a passing review
  verdict AND a green gate result must already be on the node's log. `orch solve
  <node>` enforces this; a missing or failing verdict, or a non-green gate, is
  refused. The master's confirmation is the act of invoking solve. Nothing
  auto-solves without recorded evidence.
- **`on_main`** is observed from git ancestry (are the unit's commits on main),
  regardless of who merged. The master MAY integrate to main itself
  (evidence-gated, only solved work), but an external merge (GitHub auto-merge, a
  human) is detected equally. Unknown or failed detection is `on_main = false`
  (fail-closed).
- **A successor unblocks only when its blocker is `solved` AND `on_main`.** Both
  are auto-tracked; the viewer shows `solved, awaiting merge` for the in-between.
- **Dead blockers surface, never stall silently.** A blocker that ends
  `cancelled`/`abandoned`/`superseded`/`transferred` can never satisfy the gate;
  the frontier and viewer flag the successor as `blocked by a DEAD node` for a
  master decision, and it is neither auto-unblocked nor cascade-cancelled.

**Self-steering close (no manual step).** The reconciling sweep does the
completion bookkeeping on its wake cadence: `cmux-fleet.py sweep --reconcile
--orch-store <store>` runs `orch auto-solve` (solves every in-acceptance node
whose evidence gate is green) then `orch reconcile-integration` (observes
`on_main` for solved nodes with a known tip). So a reviewed-and-passing unit
records its own completion, and an external merge flips its integration status,
without the operator recording anything.

**Migration (non-destructive).** The live store's historical nodes recorded the
terminal state as the legacy `merged` string. It is read-aliased to `solved` (no
store rewrite), and a legacy-`merged` node with no integration event is treated as
`on_main` for the gate, so the new two-part gate never re-blocks already-running
successors. A fresh `solve` with no integration stays not-`on_main` until real
detection (fail-closed).
