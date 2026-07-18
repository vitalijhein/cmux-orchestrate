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
cache roots, and a globally enabled orchestration plugin. If the record reports
`enabled: true`, run the exact `claude plugin disable ...` command in the error
before retrying. Failed preflight writes no launcher or profile. On success,
the external shim is promoted atomically. It discovers the current versioned
cache root again on every invocation, so it never pins an obsolete plugin
cache.

Start an isolated orchestrator session with normal Claude arguments:

```sh
corch --model opusplan
```

`corch` validates the selected cache and its manifests, atomically regenerates
`~/.claude/profiles/orchestration.json`, then runs:

```text
claude --settings ~/.claude/profiles/orchestration.json ...
```

Arguments that can replace or supplement this activation (`--settings`,
`--safe-mode`, `--bare`, `--plugin-dir`, and `--plugin-url`) are rejected
before the profile is written.

If an intentionally uninstalled plugin makes the authoritative map smaller,
inspect `claude plugin list --json` first, then set
`CORCH_ALLOW_PROFILE_SHRINK=1` for one confirmed launch.

## Bind a project and inspect configuration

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

Refresh the marketplace, install the new version, rerun the launcher installer
at the same destination used originally, verify the reported `id`, `version`,
and `installPath`, and start a new session:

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

The launcher checks that the selected cache's manifest versions equal
`orch/__about__.py`, and checks the shipped runtime inventory for every required
regular, non-symlink file and executable. This is a completeness and version
check, not a cryptographic attestation of every tracked byte. Existing sessions
retain their old loaded root: close or reload them after checking the release
artifact, then launch a fresh `corch` session. Do not edit cache files.

## Disable or remove

To stop launching orchestration sessions while retaining the installation,
remove the exact external shim installed above and the generated profile. The
plugin remains default-off. For the default destination:

```sh
rm -f "$HOME/.local/bin/corch"
rm -f "$HOME/.claude/profiles/orchestration.json"
claude plugin disable cmux-orchestrate@cmux-orchestrate
```

For a custom destination, replace the first command with the exact chosen path,
for example `rm -f "$HOME/bin/corch"`. If `CORCH_PROFILE_PATH` was customized,
remove that exact profile instead of the default path. Confirm no other custom
launcher path remains before calling the installation completely removed.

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
