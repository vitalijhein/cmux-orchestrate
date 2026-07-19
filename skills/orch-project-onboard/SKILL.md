---
name: "orch-project-onboard"
description: "Inspect, onboard, or refresh a Git repository for cmux-orchestrate by discovering project command sources, persisting project context, and maintaining AGENTS.md instructions. Use for repo setup or stale agent context."
---

# orch-project-onboard

Create a durable, repository-local entrypoint for future coding agents without
copying a CLI manual into the repository. Keep live `--help` output authoritative
for installed commands and keep project-specific discoveries in
`.orchestration/project-context.json`.

## Onboard or refresh

1. Read existing `AGENTS.md`, `CLAUDE.md`, contribution guidance, package
   manifests, task runners, and CI workflows before changing anything.
2. Inspect the deterministic proposal without writes:

   ```sh
   orch project inspect --root . --json
   ```

3. Check whether context already exists and is current:

   ```sh
   orch project check --root .
   ```

4. When the user requested onboarding or refresh, publish both artifacts:

   ```sh
   orch project onboard --root .
   ```

   This command preserves all existing `AGENTS.md` content outside its managed
   marker block and atomically writes `.orchestration/project-context.json`.
5. Review the resulting diff. Run `orch project check --root .` again and report
   the discovered project command sources, project commands, additional guidance
   files, and any missing orchestration bindings.

## Prepare variant-analysis ownership

Onboarding publishes the commands and locations; it does not install tools or
silently create a project rule pack. Check readiness without mutation:

```sh
orch analysis-tools status --json
orch variant-rules check
```

Run `orch analysis-tools setup` only as an explicit setup action. When the
project needs its first repository-owned guard, initialize the additive overlay
with `orch variant-rules init`, add a namespaced rule and positive plus
near-negative fixtures, then require both `orch variant-rules check` and
`orch variant-rules test` to pass before implementation completion. Dynamic
invariants may select a project-native test with a concrete OpenGrep
inexpressibility rationale; their query packet must still include meaningful
Serena, ripgrep, ast-grep, and OpenGrep searches.

## Discover commands live

Use the installed surfaces instead of remembering or copying a command catalog:

```sh
orch --help
orch COMMAND --help
cmux-fleet --help
cmux-fleet COMMAND --help
corch --help
```

Run `orch config check --json` and `orch resolve-store --json` before relying on
an orchestration store. Only after a resolved binding, orient with `orch brief`
and `orch frontier --json`.

## Boundaries

- Do not create a store, lane registry, routing override, or cmux workspace merely
  because the repository was onboarded. Those are separate, explicit actions.
- Do not replace user-authored `AGENTS.md` text. Refuse malformed or duplicate
  managed markers instead of guessing ownership.
- Do not persist absolute checkout paths, command output snapshots, shell-local
  aliases, secrets, environment values, or transient store/frontier state.
- Treat discovered project commands as pointers backed by their named source
  files. Re-read the source before running a command that mutates, publishes, or
  deploys.
- Refresh after package manifests, task runners, CI workflows, repository
  guidance, or orchestration config files change.

For dispatch and lane operation, use
[`$cmux-orchestrate`](../cmux-orchestrate/SKILL.md). For complete DAG lifecycle
semantics, use [`$orch-master`](../orch-master/SKILL.md).
