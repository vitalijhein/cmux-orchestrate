# Variant analysis as a review stage

## Name

Use **variant analysis** for the method and **variant-analysis review** for the
orchestration stage. In German, **Variantenanalyse** or the shorter
**Varianten-Sweep** communicates the same idea. The operating maxim is:

> Fix the class, not the instance.

The related Lean term **Yokoten** describes spreading a countermeasure
horizontally to similar places. It is useful cultural language, but variant
analysis is the more precise engineering name for the search itself.

## Purpose

A normal code review asks whether the changed diff is correct. Variant analysis
starts from the mechanism exposed by that diff and searches outward through the
rest of the relevant codebase for other instances of the same defect class.

The stage exists because a locally correct fix can still leave the system in a
whack-a-mole state: the reported instance is gone, while structurally equivalent
producers, consumers, defaults, parsers, or policy boundaries remain vulnerable.

For `tier1-impl` and `tier2-impl`, orchestration orders the evidence stages as:

```text
implementation -> variant analysis -> ordinary diff review -> gate -> solve
```

Both review stages use independent, immutable, read-only checkouts pinned to the
exact implementation lease and subject revision. Variant analysis never edits
from its review checkout. Findings force a fix-forward implementation round and
a fresh sweep of the new revision.

## Review contract

### 1. Abstract the mechanism

Write one search signature that names the invariant or failure mechanism rather
than the original symptom.

Weak:

```text
The KAS path crashed.
```

Strong:

```text
A producer emits bounds without establishing lower <= upper before publication.
```

Another strong example:

```text
A consumer reads a required field through a permissive missing-value default.
```

### 2. Define scope and coverage

State which code, configuration, generated surfaces, and alternate entry points
can contain the mechanism. Name exclusions and justify them. Coverage must be a
claim that another reviewer can audit, not “looked around and found nothing.”

### 3. Enumerate mechanically

Every sweep uses all four complementary search modes from the pinned analysis
environment; none is an optional substitute for another:

- Serena symbol, implementation, and reference queries for typed code paths;
- `rg` for string keys, dynamic attribute access, configuration, prompts, and
  documentation;
- `ast-grep` for structural syntax patterns;
- OpenGrep for checked-in defect-class rules and related semantic queries.

Before review begins, implementation must add or extend a durable class guard
with a positive fixture and a near-negative falsification fixture. Stateful
mechanisms that cannot be expressed soundly in OpenGrep use a project-native
test with a recorded rationale; OpenGrep still runs a meaningful related rule.

Record the actual queries or symbolic starting points. Do not substitute memory,
ticket history, or a few representative samples for an enumerable search.

### 4. Disposition every match

Every enumerated location receives one evidence-backed disposition:

| Disposition | Meaning |
|---|---|
| affected and fixed | The mechanism existed and the reviewed revision closes it. |
| affected and unfixed | The mechanism remains; the stage verdict is findings. |
| false positive | The signature matched, but a named invariant prevents the defect. |

A follow-up identifier is useful for ownership, but it does not make an unfixed
variant pass the current review gate.

### 5. Pin the class with a guard

Prefer a regression test that exercises the invariant across the producer and
consumer seam rather than only replaying the original ticket input. When the
signature is mechanically enforceable, add or recommend a lint, AST, schema, or
CI rule so the sweep becomes durable.

### 6. Record the verdict

The report includes:

- search signature;
- search scope, tools, and queries;
- complete match list with a disposition per match;
- fix and regression-guard evidence;
- verdict and any follow-up identifiers.

Use `findings` while any true variant remains unfixed. Use a passing verdict only
when the search coverage is named, every match is dispositioned, all affected
locations are fixed in the reviewed revision, and a class-level guard exists or
its exception is explicitly justified.

## Orchestration usage

Prepare the reproducible tooling and guard corpus explicitly. SessionStart is
read-only and only reports these remediation commands:

```sh
orch analysis-tools status --json
orch analysis-tools setup --json
orch analysis-tools reconcile-hosts --json
orch variant-rules init --root .
orch variant-rules check --root . --json
orch variant-rules test --root . --json
```

Host reconciliation configures the plugin-owned Serena proxy for every detected
`codex` and `claude` host. A changed registration requires a fresh full agent
process; aliases such as `cm` or `cy` are not valid agent identities.

Dispatch the sweep after lease-bound implementation completion and before normal
diff review:

```sh
cmux-fleet send \
  --lanes REVIEW_LANE \
  --node REVIEW_LANE=NODE \
  --stage variant-analysis \
  --reviewed-lease IMPLEMENTATION_LEASE \
  --base-revision REVIEWED_TIP \
  --policy '{"schema_version":1,"source_file_ceiling":0,"generated_artifact_treatment":"count","allowed_generated_paths":[],"permitted_checkout_paths":[],"browser_authority":"deny","local_renderer_authority":[]}' \
  --orch-store ORCH_STORE \
  --snapshot FRONTIER_SNAPSHOT
```

The lane records a lease-bound verdict with the exact command supplied in its
dispatch context. `orch accept-and-solve NODE` names `variant-analysis` as the
next action before it offers the ordinary `review` dispatch. Solve refuses when
the current implementation tip lacks either passing review-class verdict.

## Anti-patterns

- fixing only the reported instance;
- describing the symptom instead of a searchable mechanism;
- searching from memory instead of recording an enumerable query;
- sampling matches without a coverage argument;
- leaving true matches undispositioned;
- approving with affected-unfixed matches;
- adding a test that pins only the original input rather than the defect class;
- hiding variant analysis inside ordinary diff review, where its scope is easy
  to omit under time pressure.
