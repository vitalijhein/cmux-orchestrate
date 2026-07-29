# cmux-orchestrate

Lease-bound, evidence-gated orchestration for running coding agents in
[cmux](https://github.com/manaflow-ai/cmux).

> [!WARNING]
> **This project is still in active development and does not work 100% yet.**
> Expect incomplete workflows, breaking changes, rough installation, and
> operational edge cases. Do not rely on it for unattended or production work
> without reviewing the code, testing it in your environment, and supervising
> every run.

`cmux-orchestrate` combines an event-sourced DAG, isolated worker checkouts,
cmux terminal dispatch, lifecycle hooks, review and variant-analysis gates, and
durable monitoring. Its goal is to let one orchestrator coordinate multiple
Claude Code or Codex workers without treating terminal text or agent claims as
proof that work is complete.

## Status

The project is pre-1.0 and experimental.

What is implemented:

- event-sourced orchestration stores and lifecycle transitions;
- dependency-aware frontier ranking;
- cmux worker discovery and prompt transport;
- isolated, lease-bound worker checkouts;
- routed Claude Code and Codex invocations;
- evidence-gated review, testing, and completion;
- exact-tree variant analysis with Serena, ripgrep, ast-grep, and OpenGrep;
- durable watchers and a read-only Textual graph viewer;
- opt-in Claude Code and Codex plugin packages.

What is not guaranteed:

- every command or workflow works end to end;
- compatibility across all cmux, Claude Code, or Codex versions;
- stable configuration and event schemas;
- safe unattended recovery from every terminal or process failure;
- backwards compatibility between releases;
- hostile-user isolation—the lease policy is not an OS sandbox.

Bug reports and focused fixes are welcome. Please include the command, expected
result, actual result, relevant store events, and version information.

## How it works

```text
plan / task graph
        |
        v
  orch event store ----> frontier + lifecycle state
        |                          |
        |                          v
        +------------------> cmux worker lanes
                                   |
                        isolated checkout + lease
                                   |
                      implementation / review / gate
                                   |
                         verified evidence events
```

The main components are:

- **`orch`** — scheduler-oracle CLI and event-sourced project store.
- **`cmux-fleet`** — discovers cmux panes, transports prompts atomically, and
  monitors worker state.
- **`corch`** — starts an isolated Claude Code orchestration session with only
  the required plugins enabled.
- **Hooks and leases** — bind worker actions and completion claims to the
  dispatched node, checkout, session, launch, and revision.
- **Variant analysis** — searches beyond a diff for every instance of the same
  defect mechanism before acceptance.

## Requirements

- macOS with cmux installed;
- Python 3.12 or newer;
- Git;
- Claude Code and/or Codex, depending on the routes you configure;
- `uv` for development from source;
- the Compound Engineering Claude Code plugin when using the documented
  `corch` profile.

The project has primarily been developed and tested in the author's local
environment. Other setups may require fixes.

## Install the Claude Code plugin

Add the marketplace and install the plugin at user scope:

```sh
claude plugin install compound-engineering@compound-engineering-plugin --scope user
claude plugin marketplace add https://github.com/vitalijhein/cmux-orchestrate
claude plugin install cmux-orchestrate@cmux-orchestrate --scope user
```

The orchestration plugin is default-off. Normal Claude Code sessions should not
load its hooks.

Install the external `corch` launcher from a checkout at the same released
version:

```sh
scripts/install-corch-launcher.sh
```

The default destination is `~/.local/bin/corch`. Then start an isolated
orchestrator session:

```sh
corch --model opusplan
```

The installer and launcher intentionally fail closed on unsupported clients,
plugin version drift, unsafe paths, modified runtime files, or incomplete
profiles.

## Install for development

```sh
git clone https://github.com/vitalijhein/cmux-orchestrate.git
cd cmux-orchestrate
uv sync --frozen --group dev
uv run orch --help
bin/cmux-fleet --help
```

Run the tests:

```sh
uv run pytest orch/tests/
```

## Quick start

### 1. Onboard a project

Run these commands from the repository you want to orchestrate:

```sh
orch project inspect --root . --json
orch project onboard --root .
orch project check --root .
```

This creates `.orchestration/project-context.json` and maintains a bounded
project-context block in `AGENTS.md`.

### 2. Create and bind a store

```sh
orch init my-project
orch use "$HOME/.claude/orchestrate/my-project"
orch resolve-store --json
orch config check --json
```

`orch resolve-store` reports whether the binding is `resolved`, `absent`,
`parked`, or `broken`. It does not silently fall through an invalid project
binding.

### 3. Prepare analysis tools

```sh
orch analysis-tools status --json
orch analysis-tools setup --json
orch analysis-tools reconcile-hosts --json
orch variant-rules init --root .
orch variant-rules check --root . --json
orch variant-rules test --root . --json
```

The analysis environment is content-addressed and pins Serena, ripgrep,
ast-grep, and OpenGrep.

### 4. Discover cmux workers

```sh
cmux-fleet discover workspace:66
cmux-fleet sweep
```

Discovery writes the project-owned `.orchestration/lanes.json`. Inspect it
before dispatching work.

### 5. Inspect the DAG

```sh
orch brief
orch frontier --json
orch snapshot
orch watch
```

### 6. Resolve and dispatch a worker

```sh
orch route <node> --stage implementation
```

Use the complete `codex ...` or `claude ...` invocation returned by routing.
Shell aliases are intentionally not accepted as durable routing records.

For normal operation, use the installed orchestration skills rather than
hand-driving low-level events:

- `cmux-orchestrate`
- `orch-master`
- `orch-project-onboard`
- `setup-cmux-orchestrator`

## Core safety model

Completion is based on verified evidence, not terminal appearance.

- A worker lease binds the node, lane, session, launch, workspace, checkout,
  lifecycle attempt, base revision, and dispatch policy.
- Worker claims are accepted only from the matching runtime.
- Review and variant-analysis stages are independent from implementation.
- `orch stage complete` rechecks the final diff against the lease.
- `orch solve` requires the configured review and gate evidence.
- Missing spinner text is not proof that a worker is idle or finished.
- Operator overrides use a separate two-step approval flow.

This protects against common orchestration mistakes. It is **not** a security
sandbox against malicious same-user processes, unrestricted network access, or
host compromise.

## Useful commands

Always check live help; the command surface is still changing:

```sh
orch --help
orch <command> --help
cmux-fleet --help
corch --help
```

Common read-only commands:

```sh
orch brief
orch frontier --json
orch snapshot
orch findings
orch show <node>
cmux-fleet sweep
cmux-fleet read --lanes <lane>
```

Common lifecycle commands:

```sh
orch accept-and-solve <node>
orch gate <node>
orch verdict --stage review
orch lane-outcome <node> --outcome blocked --reason "<reason>"
```

Use command-specific help before running a mutating operation.

## Development

Run the deterministic local gates:

```sh
uv lock --check
python3 scripts/check-analysis-locks.py
uv sync --frozen --group dev
uv run orch variant-rules test --root . --json
uv run python scripts/generate-runtime-inventory.py --check
uv run pytest orch/tests/
uv run python scripts/validate-plugin-package.py --source .
git diff --check
```

Runtime package files are listed and hashed in
`.claude-plugin/runtime.json`. If a shipped file changes, regenerate the
inventory and review the complete diff:

```sh
uv run python scripts/generate-runtime-inventory.py
```

The release version is defined in `orch/__about__.py` and mirrored by the
plugin manifests. Release validation intentionally rejects version drift and
mutable tags.

## Contributing

The project is young, so please open an issue before a large refactor. Small,
well-scoped fixes with tests are especially useful.

When reporting a bug, include:

- `orch` and plugin version;
- cmux, Claude Code, or Codex version;
- operating system and Python version;
- exact command and relevant configuration;
- redacted event-store or hook diagnostics;
- whether the behavior reproduces from a clean checkout.

Do not include credentials, access tokens, private prompts, customer data, or
unredacted agent transcripts.

## Security

This software executes and coordinates coding agents that may run shell
commands and modify repositories. Review the configuration and code before use,
run it only on systems and repositories you are authorized to control, and keep
human supervision enabled.

Please report suspected vulnerabilities privately through GitHub rather than in
a public issue.

## License

Licensed under the [Apache License 2.0](LICENSE).
