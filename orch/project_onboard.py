"""Deterministic repository onboarding for future coding-agent sessions."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shlex
import subprocess
import tomllib
from typing import Any

from orch.private_files import atomic_write_text
from orch.schema import OrchError


PROJECT_CONTEXT_SCHEMA_VERSION = 1
PROJECT_CONTEXT_PATH = Path(".orchestration/project-context.json")
AGENTS_PATH = Path("AGENTS.md")
AGENTS_BEGIN = "<!-- BEGIN CMUX-ORCHESTRATE PROJECT CONTEXT -->"
AGENTS_END = "<!-- END CMUX-ORCHESTRATE PROJECT CONTEXT -->"

_ADDITIONAL_GUIDANCE = (
    ".github/copilot-instructions.md",
    "CLAUDE.md",
    "CONTRIBUTING.md",
)
_COMMAND_SOURCES = (
    "Cargo.toml",
    "Justfile",
    "Makefile",
    "README.md",
    "Taskfile.yml",
    "go.mod",
    "justfile",
    "package.json",
    "pyproject.toml",
    "tox.ini",
)
_ORCHESTRATION_FILES = (
    ".orchestration/config.json",
    ".orchestration/lanes.json",
    ".orchestration/routing.json",
    ".orchestration/variant-analysis/manifest.json",
)

_VARIANT_ANALYSIS_COMMANDS = (
    "orch analysis-tools status --json",
    "orch analysis-tools setup",
    "orch variant-rules check",
    "orch variant-rules test",
    "orch variant-analysis prepare",
    "orch variant-analysis run",
    "orch variant-analysis disposition",
    "orch variant-analysis seal",
    "orch verdict --stage variant-analysis",
    "orch lane-outcome NODE --outcome blocked --reason REASON",
)
_MAKE_TARGET = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.-]*):(?:\s|$)")
_JUST_TARGET = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*)(?:\s[^:=]*)?:\s*$")


class ProjectOnboardError(OrchError):
    """Repository context cannot be inspected or published safely."""


def repository_root(start: Path) -> Path:
    candidate = start.expanduser()
    if not candidate.exists() or not candidate.is_dir():
        raise ProjectOnboardError(f"project root is not a directory: {start}")
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=candidate,
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode:
        detail = result.stderr.strip() or "not inside a Git repository"
        raise ProjectOnboardError(f"cannot resolve project root from {start}: {detail}")
    return Path(result.stdout.strip()).resolve(strict=True)


def _load_json(path: Path, *, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProjectOnboardError(f"cannot read {label} {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ProjectOnboardError(f"{label} must contain a JSON object: {path}")
    return value


def _safe_is_file(root: Path, path: Path) -> bool:
    """Refuse recognized sources that traverse repository-local symlinks."""
    relative = path.relative_to(root)
    current = root
    for part in relative.parts:
        current /= part
        if current.is_symlink():
            raise ProjectOnboardError(
                f"project source must not traverse a symlink: {relative.as_posix()}"
            )
    return current.is_file()


def _python_commands(root: Path) -> list[dict[str, str]]:
    path = root / "pyproject.toml"
    if not _safe_is_file(root, path):
        return []
    try:
        document = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ProjectOnboardError(f"cannot read pyproject.toml: {exc}") from exc

    commands: list[dict[str, str]] = []
    scripts = document.get("project", {}).get("scripts", {})
    if isinstance(scripts, dict):
        commands.extend(
            {
                "command": shlex.quote(name),
                "source": "pyproject.toml:[project.scripts]",
            }
            for name, target in scripts.items()
            if isinstance(name, str) and name and isinstance(target, str) and target
        )

    tool = document.get("tool", {})
    if isinstance(tool, dict) and isinstance(tool.get("pytest"), dict):
        runner = (
            "uv run pytest"
            if _safe_is_file(root, root / "uv.lock")
            else "python -m pytest"
        )
        commands.append(
            {"command": runner, "source": "pyproject.toml:[tool.pytest]"}
        )
    return commands


def _package_commands(root: Path) -> list[dict[str, str]]:
    path = root / "package.json"
    if not _safe_is_file(root, path):
        return []
    document = _load_json(path, label="package manifest")
    scripts = document.get("scripts", {})
    if not isinstance(scripts, dict):
        raise ProjectOnboardError("package.json scripts must be an object")
    if _safe_is_file(root, root / "pnpm-lock.yaml"):
        prefix = "pnpm run"
    elif _safe_is_file(root, root / "yarn.lock"):
        prefix = "yarn run"
    elif _safe_is_file(root, root / "bun.lock") or _safe_is_file(
        root, root / "bun.lockb"
    ):
        prefix = "bun run"
    else:
        prefix = "npm run"
    return [
        {
            "command": f"{prefix} {shlex.quote(name)}",
            "source": f"package.json:scripts.{name}",
        }
        for name, body in scripts.items()
        if isinstance(name, str) and name and isinstance(body, str) and body
    ]


def _target_commands(
    root: Path, path: Path, *, pattern: re.Pattern[str], prefix: str
) -> list[dict[str, str]]:
    if not _safe_is_file(root, path):
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise ProjectOnboardError(f"cannot read command source {path}: {exc}") from exc
    targets = {
        match.group(1)
        for line in lines
        if (match := pattern.match(line)) is not None
    }
    return [
        {"command": f"{prefix} {target}", "source": path.name}
        for target in sorted(targets)
    ]


def _project_commands(root: Path) -> list[dict[str, str]]:
    commands = [*_python_commands(root), *_package_commands(root)]
    commands.extend(
        _target_commands(
            root, root / "Makefile", pattern=_MAKE_TARGET, prefix="make"
        )
    )
    justfile = root / (
        "Justfile" if _safe_is_file(root, root / "Justfile") else "justfile"
    )
    commands.extend(
        _target_commands(root, justfile, pattern=_JUST_TARGET, prefix="just")
    )
    if _safe_is_file(root, root / "Cargo.toml"):
        commands.extend(
            {"command": command, "source": "Cargo.toml"}
            for command in ("cargo build", "cargo test")
        )
    if _safe_is_file(root, root / "go.mod"):
        commands.extend(
            {"command": command, "source": "go.mod"}
            for command in ("go build ./...", "go test ./...")
        )
    unique = {(item["command"], item["source"]): item for item in commands}
    return [unique[key] for key in sorted(unique)]


def _present_files(root: Path, candidates: tuple[str, ...]) -> list[str]:
    return sorted(
        relative
        for relative in candidates
        if _safe_is_file(root, root / relative)
    )


def _command_sources(root: Path) -> list[str]:
    sources = _present_files(root, _COMMAND_SOURCES)
    workflows = root / ".github" / "workflows"
    _safe_is_file(root, workflows)
    if workflows.is_dir():
        sources.extend(
            path.relative_to(root).as_posix()
            for path in workflows.iterdir()
            if _safe_is_file(root, path) and path.suffix in {".yml", ".yaml"}
        )
    return sorted(set(sources))


def build_project_context(start: Path) -> dict[str, Any]:
    """Inspect one repository without changing it."""
    root = repository_root(start)
    return {
        "schema_version": PROJECT_CONTEXT_SCHEMA_VERSION,
        "project": {"name": root.name, "root": "."},
        "agent_instructions": {
            "managed_entrypoint": AGENTS_PATH.as_posix(),
            "additional_sources": _present_files(root, _ADDITIONAL_GUIDANCE),
        },
        "command_discovery": {
            "live_help": [
                "orch --help",
                "orch COMMAND --help",
                "cmux-fleet --help",
                "cmux-fleet COMMAND --help",
                "corch --help",
            ],
            "project_sources": _command_sources(root),
        },
        "project_commands": _project_commands(root),
        "orchestration": {
            "skills": [
                "$orch-project-onboard",
                "$cmux-orchestrate",
                "$orch-master",
            ],
            "project_files": _present_files(root, _ORCHESTRATION_FILES),
            "orientation_commands": [
                "orch config check --json",
                "orch resolve-store --json",
                "orch brief",
                "orch frontier --json",
            ],
            "routing_command": "orch route NODE --stage STAGE",
            "dispatch_command": "cmux-fleet send OPTIONS --stage STAGE",
            "variant_analysis": {
                "tool_readiness_command": "orch analysis-tools status --json",
                "tool_setup_command": "orch analysis-tools setup",
                "rule_corpus": "variant-rules/manifest.json",
                "project_overlay": ".orchestration/variant-analysis/manifest.json",
                "serena_project_requirement": "fresh exact-tree lease session through the managed Serena MCP proxy",
                "commands": list(_VARIANT_ANALYSIS_COMMANDS),
            },
        },
    }


def project_context_schema() -> dict[str, Any]:
    """Return the checked-in schema for the generated context artifact."""
    string_array = {
        "type": "array",
        "items": {"type": "string", "minLength": 1},
        "uniqueItems": True,
    }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://cmux-orchestrate.dev/schemas/project-context.schema.json",
        "type": "object",
        "additionalProperties": False,
        "required": [
            "schema_version",
            "project",
            "agent_instructions",
            "command_discovery",
            "project_commands",
            "orchestration",
        ],
        "properties": {
            "schema_version": {"const": PROJECT_CONTEXT_SCHEMA_VERSION},
            "project": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "root"],
                "properties": {
                    "name": {"type": "string", "minLength": 1},
                    "root": {"const": "."},
                },
            },
            "agent_instructions": {
                "type": "object",
                "additionalProperties": False,
                "required": ["managed_entrypoint", "additional_sources"],
                "properties": {
                    "managed_entrypoint": {"const": "AGENTS.md"},
                    "additional_sources": string_array,
                },
            },
            "command_discovery": {
                "type": "object",
                "additionalProperties": False,
                "required": ["live_help", "project_sources"],
                "properties": {
                    "live_help": string_array,
                    "project_sources": string_array,
                },
            },
            "project_commands": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["command", "source"],
                    "properties": {
                        "command": {"type": "string", "minLength": 1},
                        "source": {"type": "string", "minLength": 1},
                    },
                },
            },
            "orchestration": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "skills",
                    "project_files",
                    "orientation_commands",
                    "routing_command",
                    "dispatch_command",
                    "variant_analysis",
                ],
                "properties": {
                    "skills": string_array,
                    "project_files": string_array,
                    "orientation_commands": string_array,
                    "routing_command": {"type": "string", "minLength": 1},
                    "dispatch_command": {"type": "string", "minLength": 1},
                    "variant_analysis": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": [
                            "tool_readiness_command",
                            "tool_setup_command",
                            "rule_corpus",
                            "project_overlay",
                            "serena_project_requirement",
                            "commands",
                        ],
                        "properties": {
                            "tool_readiness_command": {"const": "orch analysis-tools status --json"},
                            "tool_setup_command": {"const": "orch analysis-tools setup"},
                            "rule_corpus": {"const": "variant-rules/manifest.json"},
                            "project_overlay": {"const": ".orchestration/variant-analysis/manifest.json"},
                            "serena_project_requirement": {"type": "string", "minLength": 1},
                            "commands": string_array,
                        },
                    },
                },
            },
        },
    }


def canonical_project_context(start: Path) -> str:
    return json.dumps(build_project_context(start), indent=2, sort_keys=True) + "\n"


def managed_agents_block() -> str:
    return "\n".join(
        (
            AGENTS_BEGIN,
            "## cmux-orchestrate project context",
            "",
            "- Read `.orchestration/project-context.json` before orchestrated work.",
            "- Discover current commands from live help: `orch --help`,",
            "  `orch COMMAND --help`, `cmux-fleet --help`, and `corch --help`.",
            "  Do not rely on copied command lists or shell-local aliases.",
            "- Run `orch config check --json` and `orch resolve-store --json` before",
            "  using a store. If resolved, orient with `orch brief` and",
            "  `orch frontier --json`.",
            "- Use `$orch-project-onboard` to refresh repository context,",
            "  `$cmux-orchestrate` for lane dispatch, and `$orch-master` for DAG",
            "  lifecycle operations.",
            "- Resolve coding agents with `orch route NODE --stage STAGE` and",
            "  use the returned full `codex ...` or `claude ...` invocation.",
            "- Before variant analysis, run `orch analysis-tools status --json`,",
            "  then explicit `orch analysis-tools setup` when remediation requires it.",
            "  Validate guards with `orch variant-rules check` and",
            "  `orch variant-rules test`; project guards live under",
            "  `.orchestration/variant-analysis/` and must be committed before review.",
            "- Run the lease-bound `orch variant-analysis prepare|run|disposition|seal`",
            "  flow in a fresh exact-tree session with the managed Serena MCP server.",
            "  Complete it with a report-backed `orch verdict --stage variant-analysis`",
            "  or record operational failure using `orch lane-outcome ... --outcome blocked`.",
            AGENTS_END,
        )
    )


def merge_managed_agents(existing: str) -> str:
    begin_count = existing.count(AGENTS_BEGIN)
    end_count = existing.count(AGENTS_END)
    if (begin_count, end_count) not in {(0, 0), (1, 1)}:
        raise ProjectOnboardError(
            "managed AGENTS.md markers must be absent or appear exactly once"
        )
    block = managed_agents_block()
    if begin_count == 0:
        prefix = existing.rstrip()
        return f"{prefix}\n\n{block}\n" if prefix else f"{block}\n"
    begin = existing.index(AGENTS_BEGIN)
    end_start = existing.index(AGENTS_END)
    if end_start <= begin:
        raise ProjectOnboardError("managed AGENTS.md markers are out of order")
    end = end_start + len(AGENTS_END)
    return f"{existing[:begin]}{block}{existing[end:]}"


def _read_agents(path: Path) -> str:
    if path.is_symlink():
        raise ProjectOnboardError("AGENTS.md must not be a symlink")
    if path.exists() and not path.is_file():
        raise ProjectOnboardError("AGENTS.md must be a regular file")
    try:
        return path.read_text(encoding="utf-8") if path.is_file() else ""
    except (OSError, UnicodeDecodeError) as exc:
        raise ProjectOnboardError(f"cannot read AGENTS.md: {exc}") from exc


def _preflight_context_path(root: Path) -> Path:
    directory = root / PROJECT_CONTEXT_PATH.parent
    target = root / PROJECT_CONTEXT_PATH
    if directory.is_symlink():
        raise ProjectOnboardError(".orchestration must not be a symlink")
    if target.is_symlink():
        raise ProjectOnboardError("project-context.json must not be a symlink")
    if target.exists() and not target.is_file():
        raise ProjectOnboardError("project-context.json must be a regular file")
    return target


def onboard_project(start: Path) -> dict[str, Any]:
    """Publish deterministic context and one managed AGENTS.md block."""
    root = repository_root(start)
    agents_path = root / AGENTS_PATH
    context_path = _preflight_context_path(root)
    merged_agents = merge_managed_agents(_read_agents(agents_path))
    payload = build_project_context(root)
    context = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    atomic_write_text(context_path, context, mode=0o644)
    atomic_write_text(agents_path, merged_agents, mode=0o644)
    return payload


def check_project_onboarding(start: Path) -> list[str]:
    """Return deterministic drift messages without changing the repository."""
    root = repository_root(start)
    errors: list[str] = []
    try:
        context_path = _preflight_context_path(root)
    except ProjectOnboardError as exc:
        errors.append(str(exc))
        actual_context = ""
    else:
        try:
            actual_context = context_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            actual_context = ""
    expected_context = canonical_project_context(root)
    if actual_context != expected_context:
        errors.append(f"{PROJECT_CONTEXT_PATH.as_posix()} is missing or stale")

    agents_path = root / AGENTS_PATH
    try:
        actual_agents = _read_agents(agents_path)
        expected_agents = merge_managed_agents(actual_agents)
    except ProjectOnboardError as exc:
        errors.append(str(exc))
    else:
        if actual_agents != expected_agents:
            errors.append("AGENTS.md managed orchestration block is missing or stale")
    return errors
