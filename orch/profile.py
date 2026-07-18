"""corch launcher profile generator (self-steering U1).

``claude --settings <profile>`` overrides ``enabledPlugins`` wholesale,
and any installed plugin missing from the map falls back to its own
``defaultEnabled`` (usually true). The profile must therefore be the
complete authoritative map: the wanted plugins true, every other
installed plugin explicitly false. The generator enumerates from the
user settings plus the plugin registry and refuses on partial
enumeration -- a valid-looking profile that silently enables extras is
the fail-open hole this module exists to close.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from orch.__about__ import __version__

COMPOUND_ENGINEERING_ID = "compound-engineering@compound-engineering-plugin"
LEGACY_PLUGIN_IDS = frozenset({"cmux-orchestrate@skills-dir"})
DEFAULT_PLUGIN_LIST_TIMEOUT_SECONDS = 30
MAX_PLUGIN_LIST_TIMEOUT_SECONDS = 300

DEFAULT_SETTINGS = Path.home() / ".claude" / "settings.json"
DEFAULT_REGISTRY = Path.home() / ".claude" / "plugins" / "installed_plugins.json"
DEFAULT_PROFILE = Path.home() / ".claude" / "profiles" / "orchestration.json"
PLUGIN_ROOT = Path(__file__).resolve().parent.parent
RUNTIME_INVENTORY = PurePosixPath(".claude-plugin/runtime.json")
RUNTIME_INVENTORY_VERSION = 1
RUNTIME_SENTINELS = frozenset(
    {
        ".claude-plugin/marketplace.json",
        ".claude-plugin/plugin.json",
        "bin/cmux-fleet",
        "bin/corch-internal",
        "bin/orch",
        "hooks/hooks.json",
        "orch/__about__.py",
        "orch/__init__.py",
        "orch/cli.py",
        "orch/profile.py",
        "schemas/lanes.schema.json",
        "scripts/bootstrap-venv.sh",
        "scripts/requirements.lock",
        "scripts/session-start.sh",
        "skills/cmux-orchestrate/SKILL.md",
        "skills/orch-master/SKILL.md",
    }
)


class ProfileError(RuntimeError):
    pass


@dataclass(frozen=True)
class ManifestIdentity:
    plugin_name: str
    marketplace_name: str
    version: str

    @property
    def installed_id(self) -> str:
        return f"{self.plugin_name}@{self.marketplace_name}"


@dataclass(frozen=True)
class InstalledPlugin:
    installed_id: str
    version: str
    install_path: Path


def _atomic_write_text(path: Path, content: str, *, mode: int = 0o600) -> None:
    """Stdlib-only durable replacement for the pre-activation launcher path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
        dir_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except BaseException:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
        raise


def _read_json(path: Path, what: str) -> dict:
    if not path.is_file():
        raise ProfileError(f"{what} {path} is missing; refusing to generate"
                           " from a partial enumeration")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProfileError(f"{what} {path} is unreadable: {exc}") from exc
    if not isinstance(data, dict):
        raise ProfileError(f"{what} {path} must be a JSON object")
    return data


def _safe_runtime_file(root: Path, relative: str, *, executable: bool) -> Path:
    """Validate one inventory entry without following a path outside ``root``."""
    pure = PurePosixPath(relative)
    if (
        not relative
        or pure.is_absolute()
        or "\\" in relative
        or any(part in {"", ".", ".."} for part in pure.parts)
    ):
        raise ProfileError(f"runtime inventory has unsafe path {relative!r}")
    candidate = root.joinpath(*pure.parts)
    try:
        resolved = candidate.resolve(strict=True)
    except OSError as exc:
        raise ProfileError(
            f"plugin cache is incomplete; required path is missing: {relative}"
        ) from exc
    if resolved != candidate or not candidate.is_file():
        raise ProfileError(
            f"plugin cache has unsafe non-regular or symlinked path: {relative}"
        )
    if executable and not os.access(candidate, os.X_OK):
        raise ProfileError(
            f"plugin cache required executable is not executable: {relative}"
        )
    return candidate


def _validate_runtime_inventory(root: Path) -> None:
    """Validate the release runtime inventory before using cache-owned code."""
    inventory_path = root.joinpath(*RUNTIME_INVENTORY.parts)
    try:
        resolved_inventory = inventory_path.resolve(strict=True)
    except OSError as exc:
        raise ProfileError(
            f"plugin cache runtime inventory is missing: {RUNTIME_INVENTORY}"
        ) from exc
    if resolved_inventory != inventory_path or not inventory_path.is_file():
        raise ProfileError(
            "plugin cache runtime inventory must be a real, non-symlink file:"
            f" {RUNTIME_INVENTORY}"
        )
    inventory = _read_json(inventory_path, "plugin runtime inventory")
    schema_version = inventory.get("schema_version")
    if isinstance(schema_version, bool) or schema_version != RUNTIME_INVENTORY_VERSION:
        raise ProfileError(
            "plugin runtime inventory schema_version must be"
            f" {RUNTIME_INVENTORY_VERSION}"
        )
    required = inventory.get("required_files")
    executables = inventory.get("executable_files")
    if (
        not isinstance(required, list)
        or not required
        or not all(isinstance(item, str) and item for item in required)
        or len(set(required)) != len(required)
    ):
        raise ProfileError(
            "plugin runtime inventory required_files must be a non-empty"
            " unique string array"
        )
    if (
        not isinstance(executables, list)
        or not all(isinstance(item, str) and item for item in executables)
        or len(set(executables)) != len(executables)
    ):
        raise ProfileError(
            "plugin runtime inventory executable_files must be a unique"
            " string array"
        )
    required_set = set(required)
    executable_set = set(executables)
    missing_sentinels = RUNTIME_SENTINELS - required_set
    if missing_sentinels:
        raise ProfileError(
            "plugin runtime inventory omits required release paths:"
            f" {', '.join(sorted(missing_sentinels))}"
        )
    if not executable_set <= required_set:
        raise ProfileError(
            "plugin runtime inventory executable_files must be included in"
            " required_files"
        )
    for relative in required:
        _safe_runtime_file(
            root, relative, executable=relative in executable_set
        )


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
            f"marketplace {marketplace_name!r} must list plugin"
            f" {plugin_name!r} exactly once"
        )
    marketplace_version = matching_entries[0].get("version")
    if marketplace_version != plugin_version:
        raise ProfileError(
            "marketplace and plugin manifest versions differ:"
            f" {marketplace_version!r} != {plugin_version!r}"
        )
    if plugin_root == PLUGIN_ROOT and plugin_version != __version__:
        raise ProfileError(
            "plugin manifest version does not match canonical Python version:"
            f" {plugin_version!r} != {__version__!r}"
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
    raw_path: str, *, expected: ManifestIdentity, listed_version: str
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

    _validate_runtime_inventory(resolved)
    cached = manifest_identity(resolved)
    if cached != expected or cached.version != listed_version:
        raise ProfileError(
            "plugin cache manifest identity/version does not match the installed"
            f" record: {resolved}"
        )
    return resolved


def select_installed_plugin(
    listing: object,
    *,
    plugin_root: Path = PLUGIN_ROOT,
    validate_cache: bool = True,
) -> InstalledPlugin:
    """Select one exact manifest-matching Claude registry record, fail closed."""
    expected = manifest_identity(plugin_root)
    records = _listing_records(listing)
    installed_legacy = {
        record["id"] for record in records if record["id"] in LEGACY_PLUGIN_IDS
    }
    if installed_legacy:
        raise ProfileError(
            "uninstall the retired plugin before installing or launching corch:"
            f" {', '.join(sorted(installed_legacy))}"
        )
    matches = [
        record for record in records if record["id"] == expected.installed_id
    ]
    if len(matches) != 1:
        raise ProfileError(
            f"expected exactly one installed {expected.installed_id!r} record;"
            f" found {len(matches)}"
        )
    record = matches[0]
    listed_version = record.get("version")
    if not isinstance(listed_version, str) or not listed_version.strip():
        raise ProfileError("installed plugin record has no valid version")
    if listed_version != expected.version:
        raise ProfileError(
            f"installed plugin version {listed_version!r} does not match"
            f" manifest version {expected.version!r}"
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
            "installed orchestration plugin must remain disabled for ordinary"
            " Claude sessions; run `claude plugin disable"
            f" {expected.installed_id}{scope_arg}` and retry after"
            " `claude plugin list --json` reports enabled:false"
        )
    raw_path = record.get("installPath")
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ProfileError("installed plugin record has no valid installPath")
    install_path = Path(raw_path)
    if validate_cache:
        install_path = _validate_cache_root(
            raw_path, expected=expected, listed_version=listed_version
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
            "CORCH_PLUGIN_LIST_TIMEOUT_SECONDS must be an integer between 1"
            f" and {MAX_PLUGIN_LIST_TIMEOUT_SECONDS}, got {raw!r}"
        ) from exc
    if not 1 <= timeout <= MAX_PLUGIN_LIST_TIMEOUT_SECONDS:
        raise ProfileError(
            "CORCH_PLUGIN_LIST_TIMEOUT_SECONDS must be between 1 and"
            f" {MAX_PLUGIN_LIST_TIMEOUT_SECONDS}, got {raw!r}"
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
            "claude plugin list --json timed out after"
            f" {timeout} seconds"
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


def _installed_ids(registry_or_listing: object) -> set[str]:
    """Read IDs from installed_plugins.json or ``claude plugin list --json``."""
    if isinstance(registry_or_listing, dict):
        plugins = registry_or_listing.get("plugins")
        if not isinstance(plugins, dict):
            raise ProfileError("plugin registry 'plugins' must be an object")
        ids = set(plugins)
    elif isinstance(registry_or_listing, list):
        ids = {
            entry.get("id")
            for entry in registry_or_listing
            if isinstance(entry, dict) and isinstance(entry.get("id"), str)
        }
    else:
        raise ProfileError("installed plugin listing must be an object or array")
    if not ids or not all(isinstance(item, str) and item for item in ids):
        raise ProfileError("installed plugin listing carries no valid plugin IDs")
    return ids


def _require_companion(installed_ids: list[str] | set[str]) -> None:
    count = sum(item == COMPOUND_ENGINEERING_ID for item in installed_ids)
    if count != 1:
        raise ProfileError(
            "expected exactly one installed Compound Engineering companion"
            f" {COMPOUND_ENGINEERING_ID!r} record; found {count}"
        )


def installed_plugin_identity(
    registry_or_listing: object,
    *,
    plugin_root: Path = PLUGIN_ROOT,
) -> str:
    """Discover the installed ID and verify both manifest-owned base names."""
    plugin_name, marketplace_name = manifest_plugin_names(plugin_root)
    ids = _installed_ids(registry_or_listing)
    installed_legacy = ids & LEGACY_PLUGIN_IDS
    if installed_legacy:
        raise ProfileError(
            "uninstall the retired plugin before generating the orchestration"
            f" profile: {', '.join(sorted(installed_legacy))}"
        )
    candidates = {
        item
        for item in ids
        if item.partition("@")[0] == plugin_name and item not in LEGACY_PLUGIN_IDS
    }
    if len(candidates) != 1:
        raise ProfileError(
            f"expected exactly one installed {plugin_name!r} plugin;"
            f" found {sorted(candidates)}"
        )
    identity = next(iter(candidates))
    installed_plugin, separator, installed_marketplace = identity.partition("@")
    if (
        not separator
        or installed_plugin != plugin_name
        or installed_marketplace != marketplace_name
    ):
        raise ProfileError(
            f"installed identity {identity!r} does not match manifests"
            f" ({plugin_name!r}@{marketplace_name!r})"
        )
    return identity


def enumerate_installed(settings_path: Path, registry_path: Path) -> set[str]:
    settings = _read_json(settings_path, "user settings")
    registry = _read_json(registry_path, "plugin registry")
    enabled = settings.get("enabledPlugins") or {}
    if not isinstance(enabled, dict):
        raise ProfileError("user settings enabledPlugins must be an object")
    names = (set(enabled) | _installed_ids(registry)) - LEGACY_PLUGIN_IDS
    return names


def write_profile(
    *,
    settings_path: Path = DEFAULT_SETTINGS,
    registry_path: Path = DEFAULT_REGISTRY,
    out_path: Path = DEFAULT_PROFILE,
    allow_shrink: bool = False,
) -> dict:
    settings = _read_json(settings_path, "user settings")
    registry = _read_json(registry_path, "plugin registry")
    enabled = settings.get("enabledPlugins") or {}
    if not isinstance(enabled, dict):
        raise ProfileError("user settings enabledPlugins must be an object")
    registry_ids = _installed_ids(registry)
    self_identity = installed_plugin_identity(registry)
    _require_companion(registry_ids)
    wanted = {self_identity, COMPOUND_ENGINEERING_ID}
    names = (set(enabled) | registry_ids) - LEGACY_PLUGIN_IDS
    if out_path.is_file():
        previous = set(_read_json(out_path, "existing profile").get(
            "enabledPlugins") or {}) - LEGACY_PLUGIN_IDS
        lost = previous - names
        if lost and not allow_shrink:
            raise ProfileError(
                f"enumeration lost {sorted(lost)} versus the existing profile;"
                " if these plugins were uninstalled re-run with --allow-shrink"
                " (fail-closed: a shrunken map may mean a partial registry read)"
            )
    payload = {
        "enabledPlugins": {
            name: (name in wanted) for name in sorted(names)
        }
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(
        out_path, json.dumps(payload, indent=2, sort_keys=True) + "\n"
    )
    return payload


def write_profile_from_listing(
    listing: object,
    *,
    self_identity: str,
    out_path: Path = DEFAULT_PROFILE,
    allow_shrink: bool = False,
) -> dict:
    """Write the authoritative per-session map from one complete Claude listing."""
    records = _listing_records(listing)
    _require_companion([record["id"] for record in records])
    names = {record["id"] for record in records} - LEGACY_PLUGIN_IDS
    if self_identity not in names:
        raise ProfileError(
            f"selected plugin {self_identity!r} disappeared from the listing"
        )
    wanted = {self_identity, COMPOUND_ENGINEERING_ID}
    if out_path.is_file():
        previous_payload = _read_json(out_path, "existing profile")
        previous_plugins = previous_payload.get("enabledPlugins") or {}
        if not isinstance(previous_plugins, dict):
            raise ProfileError("existing profile enabledPlugins must be an object")
        previous = set(previous_plugins) - LEGACY_PLUGIN_IDS
        lost = previous - names
        if lost and not allow_shrink:
            raise ProfileError(
                f"enumeration lost {sorted(lost)} versus the existing profile;"
                " set CORCH_ALLOW_PROFILE_SHRINK=1 only after confirming those"
                " plugins were uninstalled"
            )
    payload = {
        "enabledPlugins": {
            name: name in wanted for name in sorted(names)
        }
    }
    _atomic_write_text(
        out_path, json.dumps(payload, indent=2, sort_keys=True) + "\n"
    )
    return payload


def ensure_default_off(
    *,
    settings_path: Path = DEFAULT_SETTINGS,
    registry_path: Path = DEFAULT_REGISTRY,
) -> bool:
    """Pin the plugin off in user scope (pre-2.1.154 defaultEnabled fallback).

    One-key read-modify-write preserving every other setting; this file
    is global state for every Claude session on the machine, so the
    write goes through the same tmp-fsync-replace path as the store.
    Returns True when a write happened.
    """
    settings = _read_json(settings_path, "user settings")
    registry = _read_json(registry_path, "plugin registry")
    self_identity = installed_plugin_identity(registry)
    enabled = settings.setdefault("enabledPlugins", {})
    if not isinstance(enabled, dict):
        raise ProfileError("user settings enabledPlugins must be an object")
    changed = False
    for legacy in LEGACY_PLUGIN_IDS:
        if legacy in enabled:
            del enabled[legacy]
            changed = True
    if enabled.get(self_identity) is not False:
        enabled[self_identity] = False
        changed = True
    if not changed:
        return False
    _atomic_write_text(settings_path, json.dumps(settings, indent=2) + "\n")
    return True
