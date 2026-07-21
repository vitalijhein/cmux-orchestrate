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
from pathlib import Path

from orch.__about__ import __version__ as __version__
from orch.launcher_contract import (
    COMPOUND_ENGINEERING_ID,
    DEFAULT_PROFILE,
    DEFAULT_PLUGIN_LIST_TIMEOUT_SECONDS as DEFAULT_PLUGIN_LIST_TIMEOUT_SECONDS,
    DEFAULT_REGISTRY,
    DEFAULT_SETTINGS,
    InstalledPlugin as InstalledPlugin,
    LEGACY_PLUGIN_IDS,
    ManifestIdentity as ManifestIdentity,
    MAX_PLUGIN_LIST_TIMEOUT_SECONDS as MAX_PLUGIN_LIST_TIMEOUT_SECONDS,
    PLUGIN_ROOT,
    ProfileError,
    RUNTIME_INVENTORY as RUNTIME_INVENTORY,
    RUNTIME_INVENTORY_VERSION as RUNTIME_INVENTORY_VERSION,
)
from orch.private_files import atomic_write_text as _atomic_write_text
from orch.plugin_registry import (
    _listing_records,
    load_claude_listing as load_claude_listing,
    manifest_identity as manifest_identity,
    manifest_plugin_names,
    select_installed_plugin as select_installed_plugin,
)
from orch.profile_store import profile_payload_from_listing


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
    payload = profile_payload_from_listing(
        records,
        self_identity=self_identity,
    )
    names = set(payload["enabledPlugins"])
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
