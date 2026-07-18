#!/usr/bin/env python3
"""Deterministic source/archive release validation for cmux-orchestrate."""

from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import tomllib
from typing import Any, Iterable

try:
    import yaml
except ModuleNotFoundError as exc:  # pragma: no cover - dependency error path
    raise SystemExit(
        "validate-plugin-package: PyYAML is required; run `uv sync --frozen --group dev`"
    ) from exc

try:
    from jsonschema import Draft202012Validator
except ModuleNotFoundError as exc:  # pragma: no cover - dependency error path
    raise SystemExit(
        "validate-plugin-package: jsonschema is required; run `uv sync --frozen --group dev`"
    ) from exc


PLUGIN_NAME = "cmux-orchestrate"
RUNTIME_INVENTORY = PurePosixPath(".claude-plugin/runtime.json")
EXPECTED_EXECUTABLES = {
    "bin/cmux-fleet",
    "bin/corch-internal",
    "bin/orch",
    "scripts/bootstrap-venv.sh",
    "scripts/install-corch-launcher.sh",
    "scripts/session-start.sh",
}
RUNTIME_FIXED = {
    ".claude-plugin/marketplace.json",
    ".claude-plugin/plugin.json",
    ".claude-plugin/runtime.json",
    "README.md",
    "cmux-fleet.py",
    "lanes.default.json",
    "pyproject.toml",
    "routing.json",
    "scripts/requirements.lock",
    "uv.lock",
}
FORBIDDEN_PARTS = {
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "__pycache__",
    "dist",
}
FORBIDDEN_NAMES = {".DS_Store", "lanes.json"}
FORBIDDEN_SUFFIXES = {".pyc", ".pyo"}
FORBIDDEN_ACTIVE_TEXT = (
    "orch-cli",
    "@skills-dir",
    "lane-hooks",
    "~/.claude/skills/cmux-orchestrate",
    "cmux-fleet.py",
    "RELEASED",
    "~/.claude/orchestrate/tct",
)
ACTIVE_TEXT_PATHS = {
    ".claude-plugin/marketplace.json",
    ".claude-plugin/plugin.json",
    "hooks/hooks.json",
    "orch/hooks.py",
    "README.md",
}
README_RELEASE_MIRROR = re.compile(
    r"(?i)\brelease\s+[`*_\"'(]*v?[0-9]+\.[0-9]+\.[0-9]+(?:[A-Za-z0-9.+-]*)?"
)
CANONICAL_ORCH_COMMANDS = (
    ("resolve-store", "--json"),
    ("config", "check", "--json"),
    ("brief",),
    ("frontier", "--json"),
    ("snapshot", "--node", "unit-1", "--json"),
    ("ingest", "graph.json", "--diff"),
    (
        "capture",
        "dispatch",
        "--node",
        "unit-1",
        "--lane",
        "lane-1",
        "--stage",
        "impl",
    ),
    (
        "capture",
        "result",
        "--node",
        "unit-1",
        "--lane",
        "lane-1",
        "--attempt",
        "1",
        "--outcome",
        "NOT-WORKING",
    ),
    (
        "lane-outcome",
        "unit-1",
        "--outcome",
        "blocked",
        "--reason",
        "dependency unavailable",
    ),
    ("monitor", "register", "--id", "fleet", "--note", "watch lanes"),
    ("monitor", "list"),
    ("monitor", "remove", "--id", "fleet"),
)


class Validation:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.errors: list[str] = []

    def check(self, condition: bool, message: str) -> None:
        if not condition:
            self.errors.append(message)

    def error(self, message: str) -> None:
        self.errors.append(message)


def _run(
    argv: list[str], *, cwd: Path, timeout: float = 20
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv,
        cwd=cwd,
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def _git_root(root: Path) -> Path | None:
    result = _run(["git", "rev-parse", "--show-toplevel"], cwd=root)
    if result.returncode:
        return None
    try:
        discovered = Path(result.stdout.strip()).resolve(strict=True)
    except OSError:
        return None
    return discovered if discovered == root else None


def _source_paths(root: Path, validation: Validation) -> tuple[set[str], bool]:
    """Return release candidates, including non-ignored untracked source files."""

    git_root = _git_root(root)
    if git_root is not None:
        result = subprocess.run(
            [
                "git",
                "ls-files",
                "--cached",
                "--others",
                "--exclude-standard",
                "-z",
            ],
            cwd=root,
            check=False,
            capture_output=True,
        )
        if result.returncode:
            validation.error(
                "git source inventory failed: "
                + result.stderr.decode("utf-8", errors="replace").strip()
            )
            return set(), True
        paths = {
            raw.decode("utf-8")
            for raw in result.stdout.split(b"\0")
            if raw
        }
        return paths, True

    paths: set[str] = set()
    for candidate in root.rglob("*"):
        relative = candidate.relative_to(root).as_posix()
        if candidate.is_file() or candidate.is_symlink():
            paths.add(relative)
    return paths, False


def _is_runtime_path(relative: str) -> bool:
    pure = PurePosixPath(relative)
    if relative in RUNTIME_FIXED:
        return True
    if pure.parts[:1] == ("bin",):
        return len(pure.parts) == 2 and "__pycache__" not in pure.parts
    if pure.parts[:1] == ("hooks",):
        return pure.suffix == ".json"
    if pure.parts[:1] == ("orch",):
        return "tests" not in pure.parts and pure.suffix in {".py", ".json"}
    if pure.parts[:1] in {("prompts",), ("skills",)}:
        return pure.suffix == ".md"
    if pure.parts[:1] == ("schemas",):
        return pure.suffix == ".json"
    if pure.parts[:1] == ("scripts",):
        return pure.name != "validate-plugin-package.py" and pure.suffix in {
            ".sh",
            ".lock",
        }
    return False


def _read_json(path: Path, validation: Validation) -> Any | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        validation.error(f"invalid JSON {path.relative_to(validation.root)}: {exc}")
        return None


def _canonical_version(root: Path, validation: Validation) -> str | None:
    path = root / "orch" / "__about__.py"
    try:
        module = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, UnicodeDecodeError, SyntaxError) as exc:
        validation.error(f"cannot read canonical version from orch/__about__.py: {exc}")
        return None
    values: list[str] = []
    for node in module.body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        value = node.value
        if any(isinstance(target, ast.Name) and target.id == "__version__" for target in targets):
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                values.append(value.value)
    if len(values) != 1:
        validation.error("orch/__about__.py must assign one literal __version__")
        return None
    version = values[0]
    validation.check(
        re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[A-Za-z0-9.+-]*)?", version)
        is not None,
        f"canonical version is not release-shaped: {version!r}",
    )
    return version


def _validate_inventory(
    validation: Validation, candidates: set[str]
) -> dict[str, Any] | None:
    root = validation.root
    inventory = _read_json(root / RUNTIME_INVENTORY, validation)
    if not isinstance(inventory, dict):
        validation.error(".claude-plugin/runtime.json must be a JSON object")
        return None
    validation.check(
        type(inventory.get("schema_version")) is int
        and inventory["schema_version"] == 1,
        "runtime inventory schema_version must be integer 1",
    )
    required = inventory.get("required_files")
    executables = inventory.get("executable_files")
    if not isinstance(required, list) or not all(
        isinstance(item, str) and item for item in required
    ):
        validation.error("runtime required_files must be a non-empty string array")
        return inventory
    if not isinstance(executables, list) or not all(
        isinstance(item, str) and item for item in executables
    ):
        validation.error("runtime executable_files must be a string array")
        return inventory

    expected = sorted(path for path in candidates if _is_runtime_path(path))
    validation.check(required == sorted(set(required)), "runtime required_files must be sorted and unique")
    validation.check(
        required == expected,
        "runtime required_files mismatch: missing from inventory="
        f"{sorted(set(expected) - set(required))}; unexpected="
        f"{sorted(set(required) - set(expected))}",
    )
    validation.check(
        executables == sorted(EXPECTED_EXECUTABLES),
        "runtime executable_files must exactly equal "
        f"{sorted(EXPECTED_EXECUTABLES)}",
    )

    for relative in required:
        pure = PurePosixPath(relative)
        validation.check(
            not pure.is_absolute()
            and "\\" not in relative
            and all(part not in {"", ".", ".."} for part in pure.parts),
            f"runtime inventory has unsafe path: {relative!r}",
        )
        path = root.joinpath(*pure.parts)
        try:
            mode = path.lstat().st_mode
        except OSError:
            validation.error(f"required runtime file is missing: {relative}")
            continue
        validation.check(not stat.S_ISLNK(mode), f"runtime file is a symlink: {relative}")
        validation.check(stat.S_ISREG(mode), f"runtime path is not a regular file: {relative}")
        if relative in EXPECTED_EXECUTABLES:
            validation.check(mode & 0o111 != 0, f"runtime executable lacks execute mode: {relative}")
    return inventory


def _validate_no_developer_state(validation: Validation, candidates: set[str]) -> None:
    for relative in sorted(candidates):
        pure = PurePosixPath(relative)
        if (
            any(part in FORBIDDEN_PARTS for part in pure.parts)
            or pure.name in FORBIDDEN_NAMES
            or pure.suffix in FORBIDDEN_SUFFIXES
        ):
            validation.error(f"developer/private state is present in package: {relative}")
        path = validation.root.joinpath(*pure.parts)
        try:
            if stat.S_ISLNK(path.lstat().st_mode):
                validation.error(f"package contains a symlink: {relative}")
        except OSError:
            validation.error(f"source inventory path is missing: {relative}")


def _validate_json_yaml_and_schemas(validation: Validation, candidates: set[str]) -> None:
    root = validation.root
    for relative in sorted(candidates):
        path = root / relative
        if relative.endswith(".json"):
            _read_json(path, validation)
        elif relative.endswith((".yaml", ".yml")):
            try:
                payload = yaml.safe_load(path.read_text(encoding="utf-8"))
                validation.check(payload is not None, f"YAML document is empty: {relative}")
            except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
                validation.error(f"invalid YAML {relative}: {exc}")

    for schema_path in sorted((root / "schemas").glob("*.schema.json")):
        schema = _read_json(schema_path, validation)
        if isinstance(schema, dict):
            try:
                Draft202012Validator.check_schema(schema)
            except Exception as exc:
                validation.error(f"invalid Draft 2020-12 schema {schema_path.name}: {exc}")
            validation.check(
                schema.get("$schema") == "https://json-schema.org/draft/2020-12/schema",
                f"schema does not declare Draft 2020-12: {schema_path.name}",
            )

    pairs = (
        ("schemas/lanes.schema.json", "lanes.default.json"),
        ("schemas/routing.schema.json", "routing.json"),
    )
    for schema_name, document_name in pairs:
        schema = _read_json(root / schema_name, validation)
        document = _read_json(root / document_name, validation)
        if isinstance(schema, dict) and document is not None:
            errors = sorted(
                Draft202012Validator(schema).iter_errors(document),
                key=lambda error: list(error.absolute_path),
            )
            for error in errors:
                location = ".".join(map(str, error.absolute_path)) or "<root>"
                validation.error(
                    f"{document_name} violates {schema_name} at {location}: {error.message}"
                )


def _frontmatter(path: Path, validation: Validation) -> tuple[dict[str, Any] | None, str]:
    relative = path.relative_to(validation.root).as_posix()
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        validation.error(f"cannot read skill {relative}: {exc}")
        return None, ""
    lines = text.splitlines()
    if not lines or lines[0] != "---":
        validation.error(f"skill lacks opening YAML frontmatter: {relative}")
        return None, text
    try:
        closing = lines.index("---", 1)
    except ValueError:
        validation.error(f"skill lacks closing YAML frontmatter: {relative}")
        return None, text
    try:
        payload = yaml.safe_load("\n".join(lines[1:closing]))
    except yaml.YAMLError as exc:
        validation.error(f"invalid skill YAML {relative}: {exc}")
        return None, text
    if not isinstance(payload, dict):
        validation.error(f"skill frontmatter must be a mapping: {relative}")
        return None, text
    return payload, text


def _validate_skills_and_references(validation: Validation) -> None:
    root = validation.root
    skill_paths = sorted(root.glob("skills/*/SKILL.md"))
    validation.check(len(skill_paths) == 2, "package must contain exactly two entry SKILL.md files")
    for path in skill_paths:
        payload, text = _frontmatter(path, validation)
        relative = path.relative_to(root).as_posix()
        if payload is not None:
            validation.check(
                set(payload) == {"name", "description"},
                f"skill frontmatter must contain only name and description: {relative}",
            )
            validation.check(
                payload.get("name") == path.parent.name,
                f"skill name does not match directory: {relative}",
            )
            description = payload.get("description")
            validation.check(
                isinstance(description, str) and 1 <= len(description) <= 240,
                f"skill description must be 1..240 characters: {relative}",
            )

        for match in re.finditer(r"\[[^]]*\]\(([^)]+)\)", text):
            target_text = match.group(1).split("#", 1)[0]
            if not target_text or "://" in target_text or target_text.startswith("mailto:"):
                continue
            target = (path.parent / target_text).resolve(strict=False)
            try:
                target.relative_to(root)
            except ValueError:
                validation.error(f"skill reference escapes package: {relative} -> {target_text}")
                continue
            validation.check(target.is_file(), f"missing skill reference: {relative} -> {target_text}")

    entry = root / "skills" / "cmux-orchestrate" / "SKILL.md"
    if entry.is_file():
        text = entry.read_text(encoding="utf-8")
        validation.check(len(text.splitlines()) <= 220, "cmux-orchestrate entry exceeds 220 lines")
        validation.check(len(text.split()) <= 1500, "cmux-orchestrate entry exceeds 1500 words")
        expected_refs = {
            "fleet-operations.md",
            "handoff-and-review.md",
            "self-steering.md",
        }
        actual_refs = {
            path.name
            for path in (entry.parent / "references").glob("*.md")
            if path.is_file()
        }
        validation.check(actual_refs == expected_refs, f"skill reference inventory mismatch: {sorted(actual_refs)}")


def _validate_active_text(validation: Validation, candidates: set[str]) -> None:
    paths = set(ACTIVE_TEXT_PATHS)
    paths.update(
        path
        for path in candidates
        if (
            (path.startswith(("prompts/", "skills/")) and path.endswith(".md"))
            or path.startswith("bin/")
            or path == "cmux-fleet.py"
            or (path.startswith("scripts/") and path.endswith(".sh"))
        )
    )
    for relative in sorted(paths):
        path = validation.root / relative
        if not path.is_file():
            continue
        for line_number, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            for forbidden in FORBIDDEN_ACTIVE_TEXT:
                # This shim's private dispatch target is implementation metadata,
                # not a user-facing command.  Every other occurrence remains a
                # release blocker, including emitted help/remediation text.
                internal_fleet_exec = (
                    relative == "bin/cmux-fleet"
                    and forbidden == "cmux-fleet.py"
                    and line.strip().startswith("exec ")
                    and '"$ROOT/cmux-fleet.py"' in line
                )
                if forbidden in line and not internal_fleet_exec:
                    validation.error(
                        f"active package text {relative}:{line_number} contains "
                        f"retired surface {forbidden!r}"
                    )

    readme = validation.root / "README.md"
    if readme.is_file() and README_RELEASE_MIRROR.search(
        readme.read_text(encoding="utf-8")
    ):
        validation.error(
            "README must not hardcode a release version; reference "
            "orch/__about__.py as the canonical version"
        )


def _validate_identity_and_hooks(validation: Validation) -> str | None:
    root = validation.root
    version = _canonical_version(root, validation)
    plugin = _read_json(root / ".claude-plugin" / "plugin.json", validation)
    marketplace = _read_json(root / ".claude-plugin" / "marketplace.json", validation)
    if isinstance(plugin, dict) and isinstance(marketplace, dict):
        validation.check(plugin.get("name") == PLUGIN_NAME, "plugin manifest name mismatch")
        validation.check(plugin.get("defaultEnabled") is False, "plugin must remain defaultEnabled false")
        entries = marketplace.get("plugins")
        matches = (
            [entry for entry in entries if isinstance(entry, dict) and entry.get("name") == PLUGIN_NAME]
            if isinstance(entries, list)
            else []
        )
        validation.check(marketplace.get("name") == PLUGIN_NAME, "marketplace name mismatch")
        validation.check(len(matches) == 1, "marketplace must contain the plugin exactly once")
        if len(matches) == 1:
            validation.check(matches[0].get("source") == ".", "marketplace plugin source must be '.'")
            validation.check(matches[0].get("version") == version, "marketplace version differs from canonical version")
        validation.check(plugin.get("version") == version, "plugin version differs from canonical version")

    try:
        pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        validation.error(f"invalid pyproject.toml: {exc}")
    else:
        project = pyproject.get("project", {})
        hatch = pyproject.get("tool", {}).get("hatch", {}).get("version", {})
        validation.check(project.get("dynamic") == ["version"], "pyproject project.dynamic must be ['version']")
        validation.check("version" not in project, "pyproject must not duplicate the canonical version")
        validation.check(hatch.get("path") == "orch/__about__.py", "Hatch version path must be orch/__about__.py")

    hooks = _read_json(root / "hooks" / "hooks.json", validation)
    if isinstance(hooks, dict):
        hook_map = hooks.get("hooks")
        sessions = hook_map.get("SessionStart") if isinstance(hook_map, dict) else None
        commands: list[str] = []
        if isinstance(sessions, list):
            for group in sessions:
                if isinstance(group, dict) and isinstance(group.get("hooks"), list):
                    commands.extend(
                        hook.get("command")
                        for hook in group["hooks"]
                        if isinstance(hook, dict) and isinstance(hook.get("command"), str)
                    )
        validation.check(len(sessions or []) == 1, "hooks must serialize SessionStart as exactly one group")
        validation.check(
            commands == ['"${CLAUDE_PLUGIN_ROOT}"/scripts/session-start.sh'],
            "SessionStart must contain exactly the serialized session-start wrapper",
        )
    return version


def _validate_commands_and_launchers(validation: Validation) -> None:
    root = validation.root
    sys.path.insert(0, str(root))
    try:
        from orch.cli import build_parser

        parser = build_parser()
        for argv in CANONICAL_ORCH_COMMANDS:
            try:
                args = parser.parse_args(list(argv))
            except SystemExit as exc:
                validation.error(f"canonical orch command no longer parses ({' '.join(argv)}): exit {exc.code}")
            else:
                validation.check(callable(args.func), f"canonical orch command has no handler: {' '.join(argv)}")
    except Exception as exc:
        validation.error(f"cannot build installed orch parser: {exc}")
    finally:
        try:
            sys.path.remove(str(root))
        except ValueError:
            pass

    for subcommand in ("discover", "sweep", "read", "send", "send-each", "enter"):
        result = _run([sys.executable, str(root / "cmux-fleet.py"), subcommand, "--help"], cwd=root)
        validation.check(result.returncode == 0, f"cmux-fleet {subcommand} --help failed: {result.stderr.strip()}")

    for script in (
        "scripts/bootstrap-venv.sh",
        "scripts/install-corch-launcher.sh",
        "scripts/session-start.sh",
        "bin/cmux-fleet",
        "bin/orch",
    ):
        result = _run(["/bin/sh", "-n", str(root / script)], cwd=root)
        validation.check(result.returncode == 0, f"shell syntax failed for {script}: {result.stderr.strip()}")
    for script in ("bin/corch-internal", "cmux-fleet.py"):
        try:
            compile((root / script).read_text(encoding="utf-8"), script, "exec")
        except (OSError, UnicodeDecodeError, SyntaxError) as exc:
            validation.error(f"Python syntax failed for {script}: {exc}")

    bootstrap = (root / "scripts" / "bootstrap-venv.sh").read_text(encoding="utf-8")
    session_start = (root / "scripts" / "session-start.sh").read_text(encoding="utf-8")
    requirements = (root / "scripts" / "requirements.lock").read_text(encoding="utf-8")
    validation.check("--require-hashes" in bootstrap, "bootstrap must install the hashed production lock")
    validation.check("--hash=sha256:" in requirements, "production dependency lock must contain hashes")
    validation.check('exec "$ORCH" hook session-start' in session_start, "SessionStart wrapper must exec the installed orch hook")


def _git_show(root: Path, revision: str, relative: str) -> str | None:
    result = _run(["git", "show", f"{revision}:{relative}"], cwd=root)
    return result.stdout if result.returncode == 0 else None


def _version_from_historical_text(text: str | None, *, json_path: tuple[str, ...] = ()) -> str | None:
    if text is None:
        return None
    if json_path:
        try:
            value: Any = json.loads(text)
            for key in json_path:
                value = value[key] if isinstance(value, dict) else None
        except (json.JSONDecodeError, KeyError, TypeError):
            return None
        return value if isinstance(value, str) and value else None
    match = re.search(r"^__version__\s*=\s*['\"]([^'\"]+)['\"]", text, re.MULTILINE)
    return match.group(1) if match else None


def _historical_version(root: Path, revision: str) -> str | None:
    candidates = (
        ("orch/__about__.py", ()),
        (".claude-plugin/plugin.json", ("version",)),
    )
    for relative, json_path in candidates:
        value = _version_from_historical_text(
            _git_show(root, revision, relative), json_path=json_path
        )
        if value:
            return value
    pyproject_text = _git_show(root, revision, "pyproject.toml")
    if pyproject_text is not None:
        try:
            pyproject = tomllib.loads(pyproject_text)
        except tomllib.TOMLDecodeError:
            pass
        else:
            value = pyproject.get("project", {}).get("version")
            if isinstance(value, str) and value:
                return value
    return None


def _package_path(relative: str) -> bool:
    if _is_runtime_path(relative):
        return True
    return relative in {
        ".github/workflows/validate.yml",
        "scripts/validate-plugin-package.py",
    }


def _release_tag_tree(
    validation: Validation, tag: str
) -> dict[str, tuple[str, str]] | None:
    """Return packaged tag paths as path -> (git mode, blob object id)."""

    result = subprocess.run(
        ["git", "ls-tree", "-rz", f"{tag}^{{commit}}"],
        cwd=validation.root,
        check=False,
        capture_output=True,
    )
    if result.returncode:
        validation.error(
            f"cannot inspect immutable release tag {tag!r}: "
            + result.stderr.decode("utf-8", errors="replace").strip()
        )
        return None

    tree: dict[str, tuple[str, str]] = {}
    for record in result.stdout.split(b"\0"):
        if not record:
            continue
        try:
            metadata, raw_path = record.split(b"\t", 1)
            mode, object_type, object_id = metadata.decode("ascii").split(" ", 2)
            relative = raw_path.decode("utf-8")
        except (UnicodeDecodeError, ValueError):
            validation.error(f"cannot decode immutable release tag {tag!r} tree")
            return None
        if _package_path(relative):
            if object_type != "blob":
                validation.error(
                    f"immutable release tag {tag!r} package path is not a blob: "
                    f"{relative} ({object_type})"
                )
                continue
            tree[relative] = (mode, object_id)
    return tree


def _validate_release_tags(
    validation: Validation,
    *,
    candidates: set[str],
    current_version: str | None,
    is_git: bool,
) -> None:
    """Reject reuse of an existing release version for divergent package bytes."""

    if not is_git or current_version is None:
        return
    live_paths = sorted(path for path in candidates if _package_path(path))
    for tag in (current_version, f"v{current_version}"):
        exists = _run(
            ["git", "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}"],
            cwd=validation.root,
        )
        if exists.returncode:
            continue
        tagged = _release_tag_tree(validation, tag)
        if tagged is None:
            continue

        details: list[str] = []
        tagged_paths = set(tagged)
        current_paths = set(live_paths)
        for relative in sorted(current_paths - tagged_paths):
            details.append(f"{relative}: added")
        for relative in sorted(tagged_paths - current_paths):
            details.append(f"{relative}: removed")
        for relative in sorted(current_paths & tagged_paths):
            mode, object_id = tagged[relative]
            path = validation.root / relative
            try:
                live_mode = "100755" if path.stat().st_mode & 0o111 else "100644"
                live_bytes = path.read_bytes()
            except OSError as exc:
                details.append(f"{relative}: unreadable live candidate ({exc})")
                continue
            tagged_blob = subprocess.run(
                ["git", "cat-file", "blob", object_id],
                cwd=validation.root,
                check=False,
                capture_output=True,
            )
            differences: list[str] = []
            if tagged_blob.returncode or tagged_blob.stdout != live_bytes:
                differences.append("bytes")
            if mode != live_mode:
                differences.append(f"mode live={live_mode} tag={mode}")
            if differences:
                details.append(f"{relative}: {', '.join(differences)}")

        if details:
            validation.error(
                f"immutable release tag {tag!r} diverges from the live candidate: "
                + "; ".join(details)
            )


def _validate_version_gate(
    validation: Validation, *, base_ref: str, current_version: str | None, is_git: bool
) -> None:
    root = validation.root
    if not is_git:
        validation.error("--base-ref requires a live git source; archive validation is parity/inventory only")
        return
    merge = _run(["git", "merge-base", "HEAD", base_ref], cwd=root)
    if merge.returncode:
        validation.error(f"cannot find merge-base with {base_ref!r}: {merge.stderr.strip()}")
        return
    merge_base = merge.stdout.strip()
    changed = _run(["git", "diff", "--name-only", merge_base], cwd=root)
    if changed.returncode:
        validation.error(f"cannot inspect package changes from {merge_base}: {changed.stderr.strip()}")
        return
    package_changes = sorted(
        path for path in changed.stdout.splitlines() if _package_path(path)
    )
    if not package_changes:
        return
    previous = _historical_version(root, merge_base)
    if previous is None:
        validation.error(
            f"package paths changed but no old canonical/manifest version exists at {merge_base}"
        )
        return
    validation.check(
        current_version is not None and current_version != previous,
        "package paths changed without a canonical version change: "
        f"base={previous}, current={current_version}, paths={package_changes}",
    )


def _validate_release_tag_push(
    validation: Validation,
    *,
    current_version: str | None,
    release_tag: str,
    previous_tag_oid: str,
) -> None:
    expected = (
        {current_version, f"v{current_version}"}
        if current_version is not None
        else set()
    )
    validation.check(
        release_tag in expected,
        f"release tag {release_tag!r} does not match canonical version"
        f" {current_version!r}",
    )
    validation.check(
        bool(re.fullmatch(r"[0-9a-fA-F]{40,64}", previous_tag_oid)),
        f"release tag before object is invalid: {previous_tag_oid!r}",
    )
    validation.check(
        bool(previous_tag_oid) and set(previous_tag_oid) == {"0"},
        f"immutable release tag {release_tag!r} cannot move from"
        f" {previous_tag_oid}",
    )


def validate(
    root: Path,
    *,
    base_ref: str | None,
    release_tag: str | None = None,
    previous_tag_oid: str | None = None,
) -> Validation:
    validation = Validation(root)
    candidates, is_git = _source_paths(root, validation)
    _validate_no_developer_state(validation, candidates)
    _validate_inventory(validation, candidates)
    _validate_json_yaml_and_schemas(validation, candidates)
    _validate_skills_and_references(validation)
    _validate_active_text(validation, candidates)
    version = _validate_identity_and_hooks(validation)
    _validate_release_tags(
        validation,
        candidates=candidates,
        current_version=version,
        is_git=is_git,
    )
    _validate_commands_and_launchers(validation)
    if release_tag is not None and previous_tag_oid is not None:
        _validate_release_tag_push(
            validation,
            current_version=version,
            release_tag=release_tag,
            previous_tag_oid=previous_tag_oid,
        )
    if base_ref:
        _validate_version_gate(
            validation,
            base_ref=base_ref,
            current_version=version,
            is_git=is_git,
        )
    return validation


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument(
        "--base-ref",
        help="live-git merge-base for the package-path version-change gate",
    )
    parser.add_argument(
        "--release-tag",
        help="tag name from a release-tag push",
    )
    parser.add_argument(
        "--previous-tag-oid",
        help="Git push before object for immutable tag creation",
    )
    args = parser.parse_args(argv)
    if (args.release_tag is None) != (args.previous_tag_oid is None):
        parser.error("--release-tag and --previous-tag-oid must be provided together")
    try:
        root = args.source.expanduser().resolve(strict=True)
    except OSError as exc:
        parser.error(f"--source is not readable: {exc}")
    if not root.is_dir():
        parser.error("--source must be a directory")

    result = validate(
        root,
        base_ref=args.base_ref,
        release_tag=args.release_tag,
        previous_tag_oid=args.previous_tag_oid,
    )
    if result.errors:
        for error in result.errors:
            print(f"ERROR: {error}", file=sys.stderr)
        print(
            f"plugin package invalid: {len(result.errors)} error(s)",
            file=sys.stderr,
        )
        return 1
    mode = "git source" if _git_root(root) is not None else "archive"
    print(f"plugin package valid: {mode} ({root})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
