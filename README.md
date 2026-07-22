# cmux-orchestrate

`cmux-orchestrate` is a default-off Claude Code plugin for driving an `orch`
DAG from dedicated orchestrator sessions. Ordinary `claude` sessions do not
load its hooks. The external `corch` command enables only this plugin and the
Compound Engineering companion plugin for one session; every other installed
plugin is explicitly disabled in that session's generated settings profile.

The canonical release version is `orch/__about__.py`. Hatch reads that module,
and both Claude manifests mirror it. This release requires Python 3.12 or newer
but does not require a global `uv` or an already-prepared plugin venv to reach
the first SessionStart hook.

## Install

Install the Compound Engineering companion plugin, then add this marketplace
and install the orchestration plugin at user scope. If its marketplace is not
already configured, follow Compound Engineering's installation instructions
before the first command:

```sh
claude plugin install compound-engineering@compound-engineering-plugin --scope user
claude plugin marketplace add https://github.com/vitalijhein/cmux-orchestrate
claude plugin install cmux-orchestrate@cmux-orchestrate --scope user
```

From a checkout at the same released version, install the stable external
launcher. Keep track of the chosen destination; the installer does not create a
second registry for custom launcher paths. The default is
`~/.local/bin/corch`:

```sh
scripts/install-corch-launcher.sh
# or choose an explicit destination
scripts/install-corch-launcher.sh "$HOME/bin/corch"
```

The installer first calls `claude plugin list --json`. It refuses unsupported
clients, missing or duplicate records, version drift, symlinked or incomplete
cache roots, unsafe interpreter or destination paths, and a globally enabled
orchestration plugin. If the record reports `enabled: true`, run the exact
`claude plugin disable ...` command in the error before retrying. Failed
preflight writes no launcher or profile. On success, the external shim is
promoted atomically and pins the reviewed release version, runtime-inventory
digest, and an absolute Python 3.12+ interpreter. It still resolves the active
Claude cache record on every launch, but refuses a different release until the
installer has attested and pinned it. Custom paths are walked component by
component without following symlinks; later writes stay relative to the pinned
parent descriptor. Homebrew or virtual-environment interpreter symlinks are
read through directory descriptors, then their canonical target chain is
validated the same way. A failed install says whether the launcher was
unchanged or replacement committed but directory durability is unconfirmed.

Start an isolated orchestrator session with normal Claude arguments:

```sh
corch --model opusplan
```

`corch` validates every shipped runtime byte against the pinned SHA-256
inventory before executing cache Python. It then serializes baseline updates
with an owner-only lock, atomically records
`~/.claude/profiles/orchestration.json` as the latest profile, publishes a
distinct owner-only profile for this launch, and runs a command shaped like:

```text
claude --settings ~/.claude/profiles/orchestration.launch-<pid>-<token>.json ...
```

Arguments that can replace or supplement this activation (`--settings`,
`--safe-mode`, `--bare`, `--plugin-dir`, and `--plugin-url`) are rejected
before the profile is written.

`CORCH_PROFILE_PATH` names the baseline profile. Its parent is created private
when missing; an existing parent must be owner-controlled, non-symlink, and not
group- or world-writable. Concurrent `corch` starts never share the settings
file passed to Claude. The launched process inherits a lock on its exact
profile. Preview stale inactive profiles with
`corch --corch-profile-cleanup-dry-run`; apply the same classifier with
`corch --corch-profile-cleanup`. Liveness or age may change between those two
invocations. Each explicit invocation considers profiles older than 24 hours
and removes at most 256, so a larger backlog needs repeated runs. Cleanup never
runs implicitly.
Active or recent profiles are retained; malformed, symlinked, or non-private
files stop cleanup with a diagnostic and are never removed. If a batch fails
after deleting entries, the error lists those paths and says whether directory
durability was confirmed. The baseline remains a stable operator-readable
history of the latest committed launch.

If an intentionally uninstalled plugin makes the authoritative map smaller,
inspect `claude plugin list --json` first, then set
`CORCH_ALLOW_PROFILE_SHRINK=1` for one confirmed launch.

## Bind a project and inspect configuration

Onboard repository-local agent context before binding runtime state:

```sh
orch project inspect --root . --json
orch project onboard --root .
orch project check --root .
```

Onboarding discovers project command sources, writes the deterministic
`.orchestration/project-context.json`, and maintains one owned block in
`AGENTS.md`. Existing instructions outside that block are preserved. Installed
commands remain discoverable from `orch --help`, `orch COMMAND --help`,
`cmux-fleet --help`, and `corch --help`; the generated context does not freeze a
copy that can drift.

Prepare the mandatory variant-analysis capabilities explicitly:

```sh
orch analysis-tools status --json
orch analysis-tools setup --json
orch analysis-tools reconcile-hosts --json
orch variant-rules init --root .
orch variant-rules check --root . --json
orch variant-rules test --root . --json
```

The separate content-addressed environment pins Serena, ripgrep, ast-grep, and
OpenGrep. Reconciliation installs the read-only proxy at the stable
`~/.serena/bin/serena-mcp-proxy` path and registers it for every detected Codex
and Claude Code host. Its minimal proxy runtime is installed under
`~/.serena/lib/cmux-orchestrate-proxy` and invokes the separately installed,
content-addressed Serena toolchain directly, so neither MCP host depends on a
disposable versioned plugin-cache path. Reconciliation reports
`restart-required` after a change.
SessionStart never installs or rewrites host configuration. A fresh
variant reviewer uses the complete routed `codex ...` or `claude ...`
invocation; shell aliases are rejected.

Maintainers changing an OpenGrep pin must run the online Sigstore check with a
trusted `cosign` installation before committing the new lock:

```sh
scripts/verify-analysis-signatures.py
scripts/check-analysis-locks.py
```

Normal installation is deterministic and uses only the committed artifact,
certificate, signature, and wheel digests; it never selects a remote rule
registry or a `latest` tool.

The plugin has no implicit project store. Create or select a store, bind it from
the repository that owns the work, and inspect the complete layered surface:

```sh
orch init my-project
orch use "$HOME/.claude/orchestrate/my-project"
orch resolve-store --json
orch config check --json
```

`orch resolve-store` reports one of four outcomes. `resolved` is usable;
`absent` means no binding exists; `parked` means a project config deliberately
disables orchestration; and `broken` names an invalid binding or config artifact
that must be repaired. The resolver does not silently fall through a parked or
broken project binding to a machine default.

Project configuration lives under `.orchestration/`. Store, routing, lane,
prompt, and job-service settings retain their documented precedence. Use
`cmux-fleet discover <workspace-ref> [...]` to create the first project-owned
`.orchestration/lanes.json`; inspect that generated registry before dispatch.

Routing records the complete `codex ...` or `claude ...` agent invocation for
each class/stage pair. It never records a shell-local alias such as `cm`, `cy`,
or `cyk`. `orch route <node> --stage <stage>` prints the exact command and
refuses when its embedded model or effort disagrees with the declared routing
metadata.

## Parallel execution contract

Lane registries use schema version 2 and distinguish `control` surfaces from
`worker` lanes. A worker entry must carry its exact session/launch identity and
a writable or read-only execution record; control messages never become work
nodes or consume worker capacity. Legacy version-1 discoveries migrate to
control-only entries and therefore cannot receive work until an operator adds
the missing worker execution contract.

Before each store-bound send, `cmux-fleet` validates the worker entry, prepares
an isolated per-node checkout, and records an immutable execution lease. The
lease binds node, lane, session, launch, workspace, surface, project, lifecycle
epoch, attempt, base revision, checkout inode, resolved `orch` executable, and
dispatch policy. A worker claim such as `work_done` is accepted only from that
runtime and records the exact actor and current subject revision; copied
`--author` text is not identity. Variant-analysis and ordinary review leases
must be independent of the implementation lane, session, launch, and actor and
pinned to the reviewed revision. Variant analysis searches beyond the diff for
every instance of the same mechanism; see
[`variant-analysis-review-stage.md`](docs/solutions/best-practices/variant-analysis-review-stage.md).
Every sweep runs Serena, `rg`, `ast-grep`, and OpenGrep against the same exact
implementation tree. Approval requires a sealed lease-bound report, green
class-guard fixtures, reconciled coverage, and a disposition for every
canonical finding.

Before any prompt transport, fleet also publishes a private, owner-controlled
session binding keyed by cmux workspace and surface identity. Claude hooks use
that binding to recover the exact lease, store, checkout, and policy even when
the already-running worker process cannot receive new environment variables.
The first lease-bound PreToolUse call records one idempotent `worker_started`
acknowledgement. SessionStart can precede fleet publishing the binding and is
not worker-start authority.
One worker surface therefore carries one active node lease at a time; dispatch
separate nodes to separate worker surfaces. Plain sessions without a binding
remain inert.

Dispatch policy is structured rather than prompt-only. It constrains writable
paths, generated-artifact handling, browser use, and
named local renderer processes. With `exclude_declared`, every worker-reported
generated path must also match an operator-authored, checkout-relative
`allowed_generated_paths` glob; workers cannot create their own exemptions.
The policy is not an OS sandbox and does not claim hostile same-user, network,
or broad compute isolation. `orch stage complete` rechecks the final diff
against the lease before accepting completion. The legacy
`source_file_ceiling` field remains parseable for stored-policy compatibility
but is not enforced: a complete unit may change every file it requires.

A staged implementation must state generated-artifact treatment and allowed
paths, browser authority, and named local renderer authority. An empty
`permitted_checkout_paths` array is not open access: lease preparation attaches
the exact isolated checkout before dispatch.

Dispatch status is semantic: `dispatch_delivered`, `worker_started`,
`worker_idle`, `worker_terminal`, `positively_unsent`, and
`verification_unknown`. Missing or changing terminal spinner text is only a
diagnostic and never terminal proof. Idle or unknown workers retain capacity;
only a positively unsent dispatch or explicit terminal worker event releases
it. New reservations that would exceed `max_lanes` fail under the store lock;
corrupt over-capacity history remains readable so an operator can reconcile it.

Use `orch accept-and-solve <node>` for the deterministic high-level lifecycle
step. It advances only legal transitions, stops at missing
variant-analysis/review/gate evidence with the exact next command, and solves
only when all bound evidence is green.
For compaction-safe wakeups, arm a durable watcher with `orch monitor wake-arm`
and run it outside the master session with `orch monitor wake-run`; records are
owner-bound, cancellable, supersedable, and wake only on semantic store change.

Overrides and the shadow-to-binding flip are two-phase operator actions. The
initial `orch override ...` or `orch authority bind ... --reason ...` command
creates a pending request and applies no authority. A registered control
session must then run the exact request from an interactive terminal:

```sh
orch operator approve <nonce> \
  --lane <control-lane> --session <control-session-id> \
  --lanes-config .orchestration/lanes.json
```

The confirmation prompt must be answered with the exact `APPROVE <nonce>`.
Worker tools and non-interactive sessions cannot approve their own requests.
A control lane discovered from transport coordinates alone remains valid for
routing but is not approval-capable. Approval additionally requires an exact
operator-registered `session.id` and `session.launch_id` block on that lane;
these values are audit labels registered by the operator, not live cmux
attestation. Missing metadata and mismatched identities fail with distinct
diagnostics.
Pending requests can instead be terminally retired without applying them:

```sh
orch operator cancel <nonce> --reason "superseded by reconciliation"
orch operator list --json
```

Cancellation appends verified audit evidence; it does not delete the request.
Use the projected `pending`, `approved`, or `cancelled` status from `operator
list` rather than the original request event's historical `status` field.

Already-integrated work from before lease-bound orchestration uses a separate,
fail-closed reconciliation path. The request resolves both revisions and proves
that the work tip is contained in the canonical commit; only a later control-TTY
approval changes lifecycle state:

```sh
orch reconcile historical-completion <node> \
  --tip <work-sha> --base <canonical-ref> --repo <repo-root> \
  --reason "work landed before per-node leases"
orch operator approve <nonce> \
  --lane <control-lane> --session <control-session-id> \
  --lanes-config .orchestration/lanes.json
```

The resulting fact explicitly says `review_floor=not-asserted-historical`;
this path never invents implementation, variant-analysis, review, or gate
evidence.

### Repair an incompatible configuration

Run the read-only inventory first and use the reported path, field, and repair
hint rather than guessing:

```sh
orch config check --json > /tmp/orch-config-check.json
```

For each reported file:

1. preserve a byte-for-byte backup outside `.orchestration/`;
2. add `"schema_version": 1` to a legacy object when the report identifies it
   as the compatible unversioned form;
3. remove unknown fields or move them to their correct config document;
4. keep valid unrelated fields when changing a store or tuning value;
5. rerun `orch config check --json` until `ok` is true;
6. run `orch resolve-store --json` again before launching `corch`.

Malformed JSON, a non-object document, an unsupported schema version, or an
unknown field fails closed. `orch use` and `orch config set` leave incompatible
input bytes unchanged; repair the named source explicitly rather than deleting
it and relying on fallback behavior.

## Update

Refresh the marketplace, install the new version, verify the reported `id`,
`version`, and `installPath`, then rerun the launcher installer from a trusted
checkout of that exact release at the same destination used originally. An old
shim deliberately refuses the newly selected cache with reinstall guidance;
it never follows an unattested update automatically.

```sh
claude plugin marketplace update cmux-orchestrate
claude plugin update cmux-orchestrate@cmux-orchestrate --scope user
claude plugin list --json
scripts/install-corch-launcher.sh
corch
```

For a custom destination, repeat that exact path during update and launch it
explicitly, for example:

```sh
CORCH_PATH="$HOME/bin/corch"
scripts/install-corch-launcher.sh "$CORCH_PATH"
"$CORCH_PATH"
```

The launcher checks that the selected cache's manifest versions equal the
installer-pinned release and verifies the size and SHA-256 digest of every
required runtime file before any cache Python runs. The inventory file itself
is authenticated by the digest embedded in the operator-controlled external
shim. Existing sessions retain their old loaded root: close or reload them
after checking the release artifact, then launch a fresh `corch` session. Do
not edit cache files.

## Disable or remove

To stop launching orchestration sessions while retaining the installation,
first close every orchestrator session, then remove the exact external shim,
baseline, lock, and retained per-launch profiles. The plugin remains
default-off. For the default destination:

```sh
rm -f "$HOME/.local/bin/corch"
rm -f "$HOME/.claude/profiles/orchestration.json"
rm -f "$HOME/.claude/profiles/orchestration.json.lock"
find "$HOME/.claude/profiles" -type f \
  -name 'orchestration.launch-*.json' -delete
claude plugin disable cmux-orchestrate@cmux-orchestrate
```

For a custom destination, replace the first command with the exact chosen path,
for example `rm -f "$HOME/bin/corch"`. If `CORCH_PROFILE_PATH` was customized,
remove that exact baseline, its `.lock` sibling, and the matching
`<baseline-stem>.launch-*.json` files instead of the defaults. Confirm no other
custom launcher path remains before calling the installation completely
removed.

To remove it completely, first close every orchestrator session, remove the
shim and profile as above, then uninstall the plugin and optionally its
marketplace:

```sh
claude plugin uninstall cmux-orchestrate@cmux-orchestrate
claude plugin marketplace remove cmux-orchestrate
```

Prepared dependency environments are immutable and are not deleted by the
launcher. Clean old plugin data only as an explicit maintenance operation when
no Claude sessions are using it.

## Local release gates

The deterministic contributor and release gate is:

```sh
uv lock --check
uv sync --frozen --group dev
uv run python scripts/generate-runtime-inventory.py --check
uv run pytest orch/tests/
uv run python scripts/validate-plugin-package.py --source .
claude plugin validate .claude-plugin/plugin.json --strict
git diff --check
```

The validator includes tracked files plus non-ignored untracked release work in
a live source tree, while excluding ignored developer state. Before release,
validate exactly what Git will archive:

```sh
archive_root=$(mktemp -d)
git archive --format=tar HEAD | tar -xf - -C "$archive_root"
uv run python "$archive_root/scripts/validate-plugin-package.py" \
  --source "$archive_root"
rm -rf "$archive_root"
```

To enforce the release-version policy against a target branch, run the source
gate with its merge-base reference:

```sh
uv run python scripts/validate-plugin-package.py \
  --source . \
  --base-ref origin/master
```

Any runtime, manifest, schema, skill, README, validator, or validation-workflow
change relative to that merge base requires a change to the canonical version
in `orch/__about__.py`. Both Claude manifests and Hatch metadata must mirror it.
Archive validation intentionally checks parity and inventory only because an
archive has no trustworthy Git history for a merge-base decision.

CI runs frozen dependency sync, the full deterministic suite, live-source
validation, a real clean bootstrap and inert first SessionStart, the version
and immutable-tag gates, and extracted-archive validation. It never reads
the user's plugin registry, private lane topology, real cmux panes, or a live
orchestration store. `orch/tests/test_installed_workflow.py` covers installation,
launcher/profile activation, first SessionStart, shared store binding, and one
captured dispatch with temporary state and fake Claude/cmux executables. A live
cmux dispatch remains a separate, explicitly authorized rollout check.
