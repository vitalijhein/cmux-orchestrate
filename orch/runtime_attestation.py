"""Canonical schema-v2 runtime inventory and post-trust verifier."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
from typing import Any, Iterable

from orch.launcher_contract import (
    ProfileError,
    RUNTIME_INVENTORY,
    RUNTIME_INVENTORY_VERSION,
)


_SHA256 = re.compile(r"[0-9a-f]{64}")
MAX_INVENTORY_BYTES = 8 * 1024 * 1024
RUNTIME_FIXED = frozenset(
    {
        ".codex-plugin/plugin.json",
        ".claude-plugin/marketplace.json",
        ".claude-plugin/plugin.json",
        ".claude-plugin/runtime.json",
        "README.md",
        "cmux-fleet.py",
        "lanes.default.json",
        "pyproject.toml",
        "routing.json",
        "scripts/requirements.lock",
        "scripts/analysis-requirements.in",
        "scripts/analysis-requirements.lock",
        "scripts/analysis-signatures.lock.json",
        "scripts/analysis-tools.lock.json",
        "scripts/bootstrap-fingerprint.py",
        "scripts/check-analysis-locks.py",
        "scripts/verify-analysis-signatures.py",
        "vendor/analysis-wheels/proxy_tools-0.1.0-py3-none-any.whl",
        "uv.lock",
    }
)
RUNTIME_EXECUTABLES = frozenset(
    {
        "bin/cmux-fleet",
        "bin/corch-internal",
        "bin/orch",
        "bin/serena-mcp-proxy",
        "scripts/bootstrap-venv.sh",
        "scripts/bootstrap-analysis-tools.sh",
        "scripts/check-analysis-locks.py",
        "scripts/verify-analysis-signatures.py",
        "scripts/install-corch-launcher.sh",
        "scripts/session-start.sh",
    }
)


@dataclass(frozen=True)
class VerifiedRuntime:
    inventory: dict[str, Any]
    inventory_sha256: str


def is_runtime_path(relative: str) -> bool:
    """Return whether a source/archive path belongs to the plugin runtime."""
    pure = PurePosixPath(relative)
    if relative in RUNTIME_FIXED:
        return True
    if pure.parts[:1] == ("bin",):
        return len(pure.parts) == 2 and "__pycache__" not in pure.parts
    if pure.parts[:1] == ("hooks",):
        return pure.suffix == ".json"
    if pure.parts[:1] == ("orch",):
        return "tests" not in pure.parts and pure.suffix in {".py", ".json"}
    if pure.parts[:1] == ("prompts",):
        return pure.suffix == ".md"
    if pure.parts[:1] == ("skills",):
        return pure.suffix in {".md", ".yaml", ".yml"}
    if pure.parts[:1] == ("schemas",):
        return pure.suffix == ".json"
    if pure.parts[:1] == ("scripts",):
        return pure.name != "validate-plugin-package.py" and pure.suffix in {
            ".sh",
            ".in",
            ".json",
            ".lock",
            ".tmpl",
        }
    if pure.parts[:2] == ("vendor", "analysis-wheels"):
        return pure.suffix == ".whl"
    if pure.parts[:1] == ("variant-rules",):
        return pure.suffix in {".json", ".yml", ".yaml", ".py"}
    return False


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _safe_relative(relative: str) -> PurePosixPath:
    pure = PurePosixPath(relative)
    if (
        not relative
        or pure.is_absolute()
        or "\\" in relative
        or any(part in {"", ".", ".."} for part in pure.parts)
    ):
        raise ProfileError(f"runtime inventory has unsafe path {relative!r}")
    return pure


def _string_array(value: Any, name: str, *, nonempty: bool) -> list[str]:
    if (
        not isinstance(value, list)
        or (nonempty and not value)
        or not all(isinstance(item, str) and item for item in value)
        or value != sorted(set(value))
    ):
        qualifier = "non-empty " if nonempty else ""
        raise ProfileError(
            f"runtime inventory {name} must be a {qualifier}sorted unique string array"
        )
    return value


def parse_inventory_bytes(raw: bytes) -> dict[str, Any]:
    try:
        inventory = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProfileError(f"plugin runtime inventory is unreadable: {exc}") from exc
    if not isinstance(inventory, dict):
        raise ProfileError("plugin runtime inventory must be a JSON object")
    expected_keys = {
        "schema_version",
        "required_files",
        "executable_files",
        "files",
    }
    if set(inventory) != expected_keys:
        raise ProfileError(
            "runtime inventory keys must exactly equal "
            f"{sorted(expected_keys)}"
        )
    if type(inventory.get("schema_version")) is not int or (
        inventory["schema_version"] != RUNTIME_INVENTORY_VERSION
    ):
        raise ProfileError(
            "plugin runtime inventory schema_version must be "
            f"{RUNTIME_INVENTORY_VERSION}"
        )
    required = _string_array(
        inventory.get("required_files"), "required_files", nonempty=True
    )
    executables = _string_array(
        inventory.get("executable_files"), "executable_files", nonempty=False
    )
    if not set(executables) <= set(required):
        raise ProfileError(
            "runtime inventory executable_files must be included in required_files"
        )
    inventory_name = RUNTIME_INVENTORY.as_posix()
    if inventory_name not in required:
        raise ProfileError(f"runtime inventory must require {inventory_name}")
    files = inventory.get("files")
    if not isinstance(files, dict) or list(files) != sorted(files):
        raise ProfileError("runtime inventory files must be a sorted object")
    expected_evidence = set(required) - {inventory_name}
    if set(files) != expected_evidence:
        raise ProfileError(
            "runtime inventory file evidence mismatch: missing="
            f"{sorted(expected_evidence - set(files))}; unexpected="
            f"{sorted(set(files) - expected_evidence)}"
        )
    for relative in required:
        _safe_relative(relative)
    for relative, evidence in files.items():
        if not isinstance(evidence, dict) or set(evidence) != {"sha256", "size"}:
            raise ProfileError(
                f"runtime inventory evidence for {relative} must contain sha256 and size"
            )
        digest = evidence.get("sha256")
        size = evidence.get("size")
        if not isinstance(digest, str) or _SHA256.fullmatch(digest) is None:
            raise ProfileError(
                f"runtime inventory evidence for {relative} has invalid sha256"
            )
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            raise ProfileError(
                f"runtime inventory evidence for {relative} has invalid size"
            )
    return inventory


def inventory_bytes(root: Path) -> bytes:
    path = root.joinpath(*RUNTIME_INVENTORY.parts)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(
        os, "O_NONBLOCK", 0
    )
    fd: int | None = None
    try:
        if path.resolve(strict=True) != path:
            raise OSError("inventory is a symlink")
        fd = os.open(path, flags)
        metadata = os.fstat(fd)
        if not stat.S_ISREG(metadata.st_mode):
            raise OSError("inventory is not a regular file")
        if metadata.st_size > MAX_INVENTORY_BYTES:
            raise OSError("inventory exceeds the bounded size limit")
        with os.fdopen(fd, "rb") as stream:
            fd = None
            raw = stream.read(MAX_INVENTORY_BYTES + 1)
        if len(raw) > MAX_INVENTORY_BYTES:
            raise OSError("inventory exceeds the bounded size limit")
        return raw
    except OSError as exc:
        raise ProfileError(
            f"plugin cache runtime inventory is missing or unsafe: {path}"
        ) from exc
    finally:
        if fd is not None:
            os.close(fd)


def verify_runtime_root(
    root: Path,
    *,
    expected_inventory_sha256: str | None = None,
) -> VerifiedRuntime:
    if not root.is_absolute():
        raise ProfileError(f"plugin cache root must be absolute: {root}")
    try:
        resolved = root.resolve(strict=True)
    except OSError as exc:
        raise ProfileError(f"plugin cache root is missing: {root}") from exc
    if resolved != root or not root.is_dir():
        raise ProfileError(
            f"plugin cache root must be a real, non-symlink directory: {root}"
        )
    raw = inventory_bytes(root)
    actual_inventory_digest = sha256_bytes(raw)
    if (
        expected_inventory_sha256 is not None
        and actual_inventory_digest != expected_inventory_sha256
    ):
        raise ProfileError(
            "plugin cache inventory digest does not match the installed launcher; "
            "rerun scripts/install-corch-launcher.sh from the trusted release"
        )
    inventory = parse_inventory_bytes(raw)
    executables = set(inventory["executable_files"])
    for relative in inventory["required_files"]:
        pure = _safe_relative(relative)
        candidate = root.joinpath(*pure.parts)
        try:
            metadata = candidate.lstat()
            candidate_resolved = candidate.resolve(strict=True)
        except OSError as exc:
            raise ProfileError(
                f"plugin cache is incomplete; required path is missing: {relative}"
            ) from exc
        if (
            candidate_resolved != candidate
            or not stat.S_ISREG(metadata.st_mode)
            or stat.S_ISLNK(metadata.st_mode)
        ):
            raise ProfileError(
                f"plugin cache has unsafe non-regular or symlinked path: {relative}"
            )
        if relative in executables and metadata.st_mode & 0o111 == 0:
            raise ProfileError(
                f"plugin cache required executable is not executable: {relative}"
            )
        if relative == RUNTIME_INVENTORY.as_posix():
            continue
        evidence = inventory["files"][relative]
        if metadata.st_size != evidence["size"]:
            raise ProfileError(
                f"plugin cache attestation size mismatch: {relative}"
            )
        if sha256_file(candidate) != evidence["sha256"]:
            raise ProfileError(
                f"plugin cache attestation digest mismatch: {relative}"
            )
    return VerifiedRuntime(inventory, actual_inventory_digest)


def build_inventory(
    root: Path,
    required_files: Iterable[str],
    executable_files: Iterable[str],
) -> dict[str, Any]:
    required = sorted(set(required_files))
    executables = sorted(set(executable_files))
    files: dict[str, dict[str, int | str]] = {}
    for relative in required:
        _safe_relative(relative)
        if relative == RUNTIME_INVENTORY.as_posix():
            continue
        path = root / relative
        metadata = path.lstat()
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
            raise ProfileError(f"runtime path is not a real regular file: {relative}")
        files[relative] = {
            "sha256": sha256_file(path),
            "size": metadata.st_size,
        }
    return {
        "schema_version": RUNTIME_INVENTORY_VERSION,
        "required_files": required,
        "executable_files": executables,
        "files": files,
    }


def canonical_inventory_text(inventory: dict[str, Any]) -> str:
    return json.dumps(inventory, indent=2, ensure_ascii=False) + "\n"
