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

from orch.schema import OrchError
from orch.store import _atomic_write_text

WANTED_PLUGINS = (
    "cmux-orchestrate@skills-dir",
    "compound-engineering@compound-engineering-plugin",
)

DEFAULT_SETTINGS = Path.home() / ".claude" / "settings.json"
DEFAULT_REGISTRY = Path.home() / ".claude" / "plugins" / "installed_plugins.json"
DEFAULT_PROFILE = Path.home() / ".claude" / "profiles" / "orchestration.json"

_SELF = "cmux-orchestrate@skills-dir"


class ProfileError(OrchError):
    pass


def _read_json(path: Path, what: str) -> dict:
    if not path.is_file():
        raise ProfileError(f"{what} {path} is missing; refusing to generate"
                           " from a partial enumeration")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ProfileError(f"{what} {path} is unreadable: {exc}") from exc
    if not isinstance(data, dict):
        raise ProfileError(f"{what} {path} must be a JSON object")
    return data


def enumerate_installed(settings_path: Path, registry_path: Path) -> set[str]:
    settings = _read_json(settings_path, "user settings")
    registry = _read_json(registry_path, "plugin registry")
    names = set(settings.get("enabledPlugins") or {})
    names |= set(registry.get("plugins") or {})
    names |= set(WANTED_PLUGINS)
    return names


def write_profile(
    *,
    settings_path: Path = DEFAULT_SETTINGS,
    registry_path: Path = DEFAULT_REGISTRY,
    out_path: Path = DEFAULT_PROFILE,
    allow_shrink: bool = False,
) -> dict:
    names = enumerate_installed(settings_path, registry_path)
    if out_path.is_file():
        previous = set(_read_json(out_path, "existing profile").get(
            "enabledPlugins") or {})
        lost = previous - names
        if lost and not allow_shrink:
            raise ProfileError(
                f"enumeration lost {sorted(lost)} versus the existing profile;"
                " if these plugins were uninstalled re-run with --allow-shrink"
                " (fail-closed: a shrunken map may mean a partial registry read)"
            )
    payload = {
        "enabledPlugins": {
            name: (name in WANTED_PLUGINS) for name in sorted(names)
        }
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(
        out_path, json.dumps(payload, indent=2, sort_keys=True) + "\n"
    )
    return payload


def ensure_default_off(*, settings_path: Path = DEFAULT_SETTINGS) -> bool:
    """Pin the plugin off in user scope (pre-2.1.154 defaultEnabled fallback).

    One-key read-modify-write preserving every other setting; this file
    is global state for every Claude session on the machine, so the
    write goes through the same tmp-fsync-replace path as the store.
    Returns True when a write happened.
    """
    settings = _read_json(settings_path, "user settings")
    enabled = settings.setdefault("enabledPlugins", {})
    if enabled.get(_SELF) is False:
        return False
    enabled[_SELF] = False
    _atomic_write_text(settings_path, json.dumps(settings, indent=2) + "\n")
    return True
