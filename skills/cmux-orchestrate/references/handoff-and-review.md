# Handoff and review

Load this reference for a single implementation handoff, its durable run
ledger, the review transition, and closeout. The orchestration session retains
product context; a separate interactive lane owns the bounded build or review.

## Register the handoff

Before creating a worker lane:

1. Confirm the repository, worktree, branch, exact tip, plan path, and user
   authority for edits, commits, pushes, or merges.
2. Identify and label the current cmux tab as the orchestrator. Do not move the
   orchestration conversation into the worker tab.
3. Create `docs/agent-runs/<run-id>.md` or the repository's equivalent durable
   ledger before launch. Keep it in version control when the repository's
   workflow requires ledgers to cross handoff gates.
4. Record the orchestrator cmux reference, worker lane reference, agent session
   id when known, source plan, leased files, base and work branches, status, and
   evidence commands.

A minimal ledger is:

```markdown
# <run-id>

- Status: preparing
- Orchestrator: <cmux ref and session id>
- Worker: <lane and agent session id>
- Repository: <absolute path>
- Branch/base: <work branch> / <base>
- Tip at dispatch: <full sha>
- Source: <plan or prompt path>
- Lease: <owned files or subsystem>
- Completion bar: <observable outcome>
- Gates: <exact commands>
- Evidence: <artifacts, commits, review notes>
- Blockers: none
- Next action: dispatch implementation
```

Use explicit states such as `preparing`, `implementing`, `ready-for-review`,
`reviewing`, `human-review-needed`, `blocked`, and `done`. Update `Next action`
whenever status changes.

## Create the worker lane

Create or select a dedicated terminal in the intended workspace, then register
it through `cmux-fleet discover <workspace-ref>` if it is not already present.
The lane must start in the target repository or worktree. Use the configured
interactive launcher; never a headless agent process.

Dispatch through the fleet surface:

```sh
cmux-fleet send \
  --lanes <lane> \
  --prompt-file <prompt-file>
```

For DAG-bound implementation work run `orch frontier --json`, then use its
persisted `snapshot_id` in a fully bound dispatch:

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

An empty `permitted_checkout_paths` array makes lease preparation attach the
exact isolated checkout. The default source-file ceiling is zero, so omitting
an explicit positive ceiling rejects every source change. Generated-artifact
treatment and allowed paths, browser authority, and named renderer authority
are deliberately closed fields. Capture the agent session id in the ledger
when it becomes available. Verify once with `cmux-fleet read <lane>` that the
prompt landed and the working directory is correct. For a Claude worker, the
first lease-bound PreToolUse call records the idempotent `worker_started`
acknowledgement; SessionStart may precede fleet binding and is not proof that
the leased worker started.

The prompt should contain only:

- the goal and completion bar;
- the source plan or requirement;
- the file or subsystem lease and explicit do-not-touch scope;
- required predecessor state;
- exact focused gates and closeout marker;
- authority boundaries for commit, push, merge, deletion, and external writes.

Do not prescribe implementation details that are not requirements. Do not
duplicate the whole orchestration history.

## Follow progress without screen polling

The ledger is the primary handoff channel. Monitor its `Status` and `Next
action` fields or use a registered monitor where the orch store owns the run.
Read the worker pane only after an ambiguous idle state, an explicit request,
or a stale interval. Do not equate a quiet or idle pane with completion.

When the worker reports completion, verify:

1. it is on the expected repository and branch;
2. the exact tip and diff match the leased scope;
3. focused tests fail before the fix when red-first proof was required;
4. the named post-change gates pass at the reported tip;
5. unrelated worktree changes were preserved;
6. the ledger contains the evidence and unresolved risks.

If implementation cannot finish, require an explicit `blocked`, `transferred`,
or `cancelled` disposition with a reason. For DAG-bound work, record the
corresponding `orch lane-outcome` fact.

## Hand off to review

Review must use the actual diff, not the implementation summary alone. Prefer a
fresh-context review lane and include:

- base and exact candidate tip;
- changed files and intended behavior;
- source requirements and completion bar;
- exact tests already run, including red-first proof;
- known limitations and excluded scope;
- a request for severity-ordered, line-anchored findings.

Before ordinary diff review, dispatch an independent variant-analysis stage.
It derives a mechanism-level search signature, runs pinned Serena, `rg`,
`ast-grep`, and OpenGrep over one exact tree, dispositions every match, and
verifies a class-level guard committed before review:

```sh
cmux-fleet send \
  --lanes <review-lane> \
  --node <review-lane>=<node-id> \
  --stage variant-analysis \
  --reviewed-lease <implementation-lease-id> \
  --base-revision <reviewed-tip> \
  --policy '{"schema_version":1,"source_file_ceiling":0,"generated_artifact_treatment":"count","allowed_generated_paths":[],"permitted_checkout_paths":[],"browser_authority":"deny","local_renderer_authority":[]}' \
  --orch-store <store> \
  --snapshot <frontier-snapshot-id>
```

Any affected-unfixed match is a findings verdict and returns to a fix-forward
implementation round. After the exact-tip variant sweep passes, dispatch the
ordinary review as its own stage:

```sh
cmux-fleet send \
  --lanes <review-lane> \
  --node <review-lane>=<node-id> \
  --stage review \
  --reviewed-lease <implementation-lease-id> \
  --base-revision <reviewed-tip> \
  --policy '{"schema_version":1,"source_file_ceiling":0,"generated_artifact_treatment":"count","allowed_generated_paths":[],"permitted_checkout_paths":[],"browser_authority":"deny","local_renderer_authority":[]}' \
  --orch-store <store> \
  --snapshot <frontier-snapshot-id>
```

`<review-lane>` must be independent of the implementation lane. The reviewer
should inspect the production seam, not only fabricated fixtures.
Passing focused tests do not clear a mismatch in wiring, fail-open behavior,
identity binding, rollback, or ownership boundaries.

Resolve findings by one of three explicit dispositions: fix, accept with user
authority and rationale, or reject with evidence. Cross-assign substantive
fixes when capacity allows, then re-run the focused gate and re-review the
resulting diff. Never make the original reviewer infer that a later unverified
commit addressed its finding.

## Close the run

Set the ledger to `done` only when the requested outcome is verified and no
required handoff remains. Record:

- final branch and full SHA;
- integrated SHA if integration was authorized;
- gates run and their outcomes;
- review disposition;
- files or artifacts produced;
- residual risks and follow-up owners;
- final cmux lanes that can be reused or retired.

If the run is blocked, keep the blocker concrete: missing authority, absent
dependency, external coordination, or failing evidence. Preserve the lane and
artifacts unless cleanup was authorized. The final user report must stand on
its own without requiring the earlier terminal transcript.
