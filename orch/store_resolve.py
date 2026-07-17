"""Layered, directory-scoped resolution of WHICH store a session orchestrates.

Precedence, highest wins:
  1. ORCH_STORE env         -- explicit per-session override
  2. project level          -- the nearest ``.orchestration/config.json`` found
                               by walking the session cwd upward, its ``store``
  3. machine default level  -- ``~/.claude/orchestrate/config.json`` ``store``
  4. nothing resolvable     -- None -> the hooks are inert (isolation)

The store VALUE never lives in the plugin. A directory with no binding, no
ORCH_STORE, and no machine default is a normal Claude session: fully inert.
This is the Build-#2 isolation guarantee, moved out of a hardcoded hooks.json
default and into a config the project owns.

The project-level file reuses the ``.orchestration/config.json`` name from
``orch.config`` but at the PROJECT (code-repo) location, with a ``store`` field.
That is distinct from the per-STORE config (``<store>/.orchestration/config.json``,
capacity knobs): same name, different location and schema.

"Binding" in this repo already means the authority frontier mode (shadow vs
binding); this module deliberately avoids that word and speaks of resolving a
store.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

from orch.config import CONFIG_DIRNAME, CONFIG_FILENAME
from orch.schema import OrchError
from orch.store import Store, _atomic_write_text


class StoreResolveError(OrchError):
    """A store-config exists but is unreadable / malformed. Fail-closed: the
    hook adapter treats this as inert rather than resolving a wrong or fallback
    store. A torn config must never silently become a valid-looking store."""


def _machine_config(env: Mapping[str, str]) -> Path:
    home = env.get("HOME") or str(Path.home())
    return Path(home) / ".claude" / "orchestrate" / CONFIG_FILENAME


def _read_store_field(path: Path) -> str | None:
    """The ``store`` string from a config, or None when the file names no
    store. Raises StoreResolveError on unreadable / non-object / wrong-typed
    content -- never silently returns a fallback (RULE 1, fail-closed)."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise StoreResolveError(f"store config {path} is unreadable: {exc}") from exc
    if not isinstance(raw, dict):
        raise StoreResolveError(f"store config {path} must be a JSON object")
    store = raw.get("store")
    if store is None or store == "":
        return None
    if not isinstance(store, str):
        raise StoreResolveError(
            f"store config {path}: 'store' must be a string, got {store!r}"
        )
    return store


def project_store_config(cwd: Path) -> tuple[Path, str | None] | None:
    """Walk ``cwd`` upward; return ``(config_path, store-or-None)`` for the
    FIRST ``.orchestration/config.json`` found. A present config is
    authoritative for its subtree: if it names no store the result is
    ``(path, None)`` and the caller does NOT fall through to the machine
    default (a project with an ``.orchestration`` but no store is deliberately
    parked, not "keep searching"). Returns None only when NO config is found
    up to the filesystem root.
    """
    for directory in [cwd, *cwd.parents]:
        candidate = directory / CONFIG_DIRNAME / CONFIG_FILENAME
        if candidate.is_file():
            return candidate, _read_store_field(candidate)
    return None


def resolve_project_file(cwd: Path, relname: str) -> Path | None:
    """Nearest ``<dir>/.orchestration/<relname>`` that is a FILE, walking ``cwd``
    upward. Returns None when no such file exists anywhere up-tree.

    This is the directory-scoped override lookup for a single config artifact
    (routing.json, lanes.json, ...). Per-thing granularity: a project that
    overrides some OTHER artifact but not ``relname`` resolves None here, so the
    consumer falls back to its own plugin default rather than inheriting a
    sibling override. A path of the wrong KIND (a dir where a file is sought) is
    not a match and the walk continues.
    """
    for directory in [cwd, *cwd.parents]:
        candidate = directory / CONFIG_DIRNAME / relname
        if candidate.is_file():
            return candidate
    return None


def resolve_project_dir(cwd: Path, relname: str) -> Path | None:
    """Nearest ``<dir>/.orchestration/<relname>`` that is a DIRECTORY, walking
    ``cwd`` upward. Returns None when absent. The directory-scoped counterpart to
    ``resolve_project_file`` for artifacts that are trees (e.g. ``prompts/``).
    A file of the same name is the wrong kind and is skipped."""
    for directory in [cwd, *cwd.parents]:
        candidate = directory / CONFIG_DIRNAME / relname
        if candidate.is_dir():
            return candidate
    return None


def resolve_store(cwd: Path, env: Mapping[str, str]) -> Store | None:
    """The orch store for a session at ``cwd`` with environment ``env``, or
    None when the session is not an orchestrator (isolation).

    Raises StoreResolveError when a config file exists but is malformed (fail-
    closed). ``Store.open`` errors (StoreNotInitializedError, ...) propagate
    when a *resolved* store path fails to open: that is a real
    misconfiguration to surface, not the isolation path.
    """
    root = env.get("ORCH_STORE")
    if root:
        return Store.open(Path(root))

    project = project_store_config(cwd)
    if project is not None:
        _, store = project
        if store:
            return Store.open(Path(store))
        # bound-but-parked: authoritative "no store here", do not fall through
        return None

    machine = _machine_config(env)
    if machine.is_file():
        store = _read_store_field(machine)
        if store:
            return Store.open(Path(store))

    return None


# ---- writing the binding (`orch use`) ------------------------------------------


def project_config_path(cwd: Path) -> Path:
    """The project-level store config for a session at ``cwd`` (not walked --
    ``orch use`` binds the current directory explicitly)."""
    return cwd / CONFIG_DIRNAME / CONFIG_FILENAME


def machine_config_path(env: Mapping[str, str]) -> Path:
    """The machine-default store config path."""
    return _machine_config(env)


def write_store_binding(config_path: Path, store: str | None) -> None:
    """Set (``store`` given) or clear (``store`` is None) the ``store`` key in a
    config file, preserving other keys. Atomic. A torn existing file is
    replaced rather than trusted (fail-closed: never merge into garbage)."""
    current: dict = {}
    if config_path.is_file():
        try:
            loaded = json.loads(config_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                current = loaded
        except (OSError, json.JSONDecodeError):
            current = {}
    if store is None:
        current.pop("store", None)
    else:
        current["store"] = store
    config_path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(
        config_path, json.dumps(current, indent=2, sort_keys=True) + "\n"
    )
