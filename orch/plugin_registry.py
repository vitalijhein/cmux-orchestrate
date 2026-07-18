"""Plugin identity, Claude listing, and attested cache selection boundary."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
from typing import Any

from orch.__about__ import __version__
from orch.launcher_contract import (
    DEFAULT_PLUGIN_LIST_TIMEOUT_SECONDS,
    InstalledPlugin,
    LEGACY_PLUGIN_IDS,
    ManifestIdentity,
    MAX_PLUGIN_LIST_TIMEOUT_SECONDS,
    PLUGIN_ROOT,
    ProfileError,
)
from orch.runtime_attestation import verify_runtime_root


def _read_json(path: Path, what: str) -> dict[str, Any]:
    if not path.is_file():
        raise ProfileError(f"{what} {path} is missing")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProfileError(f"{what} {path} is unreadable: {exc}") from exc
    if not isinstance(data, dict):
        raise ProfileError(f"{what} {path} must be a JSON object")
    return data


def manifest_identity(plugin_root: Path = PLUGIN_ROOT) -> ManifestIdentity:
    """Read and mechanically verify all manifest-owned release identity."""
    manifest_dir = plugin_root / ".claude-plugin"
    plugin = _read_json(manifest_dir / "plugin.json", "plugin manifest")
    marketplace = _read_json(
        manifest_dir / "marketplace.json", "marketplace manifest"
    )
    plugin_name = plugin.get("name")
    marketplace_name = marketplace.get("name")
    if not isinstance(plugin_name, str) or not plugin_name:
        raise ProfileError("plugin manifest name must be a non-empty string")
    if not isinstance(marketplace_name, str) or not marketplace_name:
        raise ProfileError("marketplace manifest name must be a non-empty string")

    plugin_version = plugin.get("version")
    if not isinstance(plugin_version, str) or not plugin_version.strip():
        raise ProfileError("plugin manifest version must be a non-empty string")

    entries = marketplace.get("plugins")
    if not isinstance(entries, list):
        raise ProfileError("marketplace manifest plugins must be an array")
    matching_entries = [
        entry
        for entry in entries
        if isinstance(entry, dict) and entry.get("name") == plugin_name
    ]
    if len(matching_entries) != 1:
        raise ProfileError(
            f"marketplace {marketplace_name!r} must list plugin "
            f"{plugin_name!r} exactly once"
        )
    marketplace_version = matching_entries[0].get("version")
    if marketplace_version != plugin_version:
        raise ProfileError(
            "marketplace and plugin manifest versions differ: "
            f"{marketplace_version!r} != {plugin_version!r}"
        )
    if plugin_root == PLUGIN_ROOT and plugin_version != __version__:
        raise ProfileError(
            "plugin manifest version does not match canonical Python version: "
            f"{plugin_version!r} != {__version__!r}"
        )
    return ManifestIdentity(plugin_name, marketplace_name, plugin_version)


def manifest_plugin_names(plugin_root: Path = PLUGIN_ROOT) -> tuple[str, str]:
    """Return ``(plugin name, marketplace name)`` for compatibility callers."""
    identity = manifest_identity(plugin_root)
    return identity.plugin_name, identity.marketplace_name


def _listing_records(registry_or_listing: object) -> list[dict[str, Any]]:
    if not isinstance(registry_or_listing, list):
        raise ProfileError("claude plugin list --json must return a JSON array")
    records: list[dict[str, Any]] = []
    for index, entry in enumerate(registry_or_listing):
        if not isinstance(entry, dict):
            raise ProfileError(f"installed plugin record {index} must be an object")
        installed_id = entry.get("id")
        if not isinstance(installed_id, str) or not installed_id.strip():
            raise ProfileError(
                f"installed plugin record {index} has no valid id"
            )
        records.append(entry)
    return records


def _validate_cache_root(
    raw_path: str,
    *,
    expected: ManifestIdentity,
    expected_inventory_sha256: str | None,
) -> Path:
    path = Path(raw_path)
    if not path.is_absolute():
        raise ProfileError(f"plugin cache root must be absolute: {path}")
    try:
        resolved = path.resolve(strict=True)
    except OSError as exc:
        raise ProfileError(
            f"plugin cache root is missing or unreadable: {path}"
        ) from exc
    if resolved != path or not resolved.is_dir():
        raise ProfileError(
            f"plugin cache root must be a real, non-symlink directory: {path}"
        )

    verify_runtime_root(
        resolved,
        expected_inventory_sha256=expected_inventory_sha256,
    )
    cached = manifest_identity(resolved)
    if cached != expected:
        raise ProfileError(
            "plugin cache manifest identity/version does not match the installed "
            f"record: {resolved}"
        )
    return resolved


def select_installed_plugin(
    listing: object,
    *,
    plugin_root: Path = PLUGIN_ROOT,
    validate_cache: bool = True,
    expected_inventory_sha256: str | None = None,
) -> InstalledPlugin:
    """Select one exact manifest-matching Claude registry record, fail closed."""
    expected = manifest_identity(plugin_root)
    records = _listing_records(listing)
    installed_legacy = {
        record["id"] for record in records if record["id"] in LEGACY_PLUGIN_IDS
    }
    if installed_legacy:
        raise ProfileError(
            "uninstall the retired plugin before installing or launching corch: "
            f"{', '.join(sorted(installed_legacy))}"
        )
    matches = [
        record for record in records if record["id"] == expected.installed_id
    ]
    if len(matches) != 1:
        raise ProfileError(
            f"expected exactly one installed {expected.installed_id!r} record; "
            f"found {len(matches)}"
        )
    record = matches[0]
    listed_version = record.get("version")
    if not isinstance(listed_version, str) or not listed_version.strip():
        raise ProfileError("installed plugin record has no valid version")
    if listed_version != expected.version:
        raise ProfileError(
            f"installed plugin version {listed_version!r} does not match "
            f"manifest version {expected.version!r}"
        )
    enabled = record.get("enabled")
    if not isinstance(enabled, bool):
        raise ProfileError("installed plugin record has no valid enabled state")
    if enabled:
        scope = record.get("scope")
        scope_arg = (
            f" --scope {scope}"
            if scope in {"user", "project", "local"}
            else ""
        )
        raise ProfileError(
            "installed orchestration plugin must remain disabled for ordinary "
            "Claude sessions; run `claude plugin disable "
            f"{expected.installed_id}{scope_arg}` and retry after "
            "`claude plugin list --json` reports enabled:false"
        )
    raw_path = record.get("installPath")
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ProfileError("installed plugin record has no valid installPath")
    install_path = Path(raw_path)
    if validate_cache:
        install_path = _validate_cache_root(
            raw_path,
            expected=expected,
            expected_inventory_sha256=expected_inventory_sha256,
        )
    return InstalledPlugin(expected.installed_id, listed_version, install_path)


def _plugin_list_timeout() -> int:
    raw = os.environ.get(
        "CORCH_PLUGIN_LIST_TIMEOUT_SECONDS",
        str(DEFAULT_PLUGIN_LIST_TIMEOUT_SECONDS),
    )
    try:
        timeout = int(raw)
    except ValueError as exc:
        raise ProfileError(
            "CORCH_PLUGIN_LIST_TIMEOUT_SECONDS must be an integer between 1 "
            f"and {MAX_PLUGIN_LIST_TIMEOUT_SECONDS}, got {raw!r}"
        ) from exc
    if not 1 <= timeout <= MAX_PLUGIN_LIST_TIMEOUT_SECONDS:
        raise ProfileError(
            "CORCH_PLUGIN_LIST_TIMEOUT_SECONDS must be between 1 and "
            f"{MAX_PLUGIN_LIST_TIMEOUT_SECONDS}, got {raw!r}"
        )
    return timeout


def load_claude_listing(claude_bin: str = "claude") -> list[dict[str, Any]]:
    """Query the documented installed-plugin capability without dependencies."""
    timeout = _plugin_list_timeout()
    try:
        result = subprocess.run(
            [claude_bin, "plugin", "list", "--json"],
            check=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise ProfileError(
            f"claude plugin list --json timed out after {timeout} seconds"
        ) from exc
    except UnicodeDecodeError as exc:
        raise ProfileError(
            "claude plugin list --json returned non-UTF-8 output"
        ) from exc
    except OSError as exc:
        raise ProfileError(
            f"cannot run {claude_bin!r} plugin list --json: {exc}"
        ) from exc
    if result.returncode != 0:
        detail = result.stderr.strip() or f"exit {result.returncode}"
        raise ProfileError(f"claude plugin list --json failed: {detail}")
    try:
        listing = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise ProfileError(
            "claude plugin list --json returned invalid JSON; update Claude Code"
        ) from exc
    return _listing_records(listing)


__all__ = [
    "load_claude_listing",
    "manifest_identity",
    "manifest_plugin_names",
    "select_installed_plugin",
]
