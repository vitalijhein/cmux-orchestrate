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
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from orch.config import CONFIG_DIRNAME, CONFIG_FILENAME
from orch.config_contract import (
    ConfigContractError,
    config_path_is_present,
    edit_config_document,
    load_config_document,
)
from orch.schema import OrchError
from orch.store import DEFAULT_ROOT_BASE, Store


class StoreResolveError(OrchError):
    """A store-config exists but is unreadable / malformed. Fail-closed: the
    resolver records broken binding intent rather than selecting a wrong or
    fallback store. A torn config must never silently become valid-looking."""


class BindingState(str, Enum):
    """The four externally visible outcomes of layered store resolution."""

    ABSENT = "absent"
    PARKED = "parked"
    RESOLVED = "resolved"
    BROKEN = "broken"


@dataclass(frozen=True)
class StoreResolution:
    """One authoritative resolution result shared by CLI verbs and hooks.

    ``cause`` is retained for in-process callers so the ordinary CLI can raise
    the original typed error.  ``as_dict`` deliberately exposes only stable,
    stdlib-serializable diagnostic fields to ``orch resolve-store --json``.
    """

    state: BindingState
    source: str
    store: Store | None = None
    path: Path | None = None
    config_path: Path | None = None
    error: str | None = None
    cause: Exception | None = None

    def as_dict(self) -> dict[str, str]:
        payload = {"state": self.state.value, "source": self.source}
        if self.store is not None:
            payload["store"] = str(self.store.root)
        if self.path is not None:
            payload["path"] = str(self.path)
        if self.config_path is not None:
            payload["config_path"] = str(self.config_path)
        if self.error is not None:
            payload["error"] = self.error
        return payload


def _machine_config(env: Mapping[str, str]) -> Path:
    home = env.get("HOME") or str(Path.home())
    return Path(home) / ".claude" / "orchestrate" / CONFIG_FILENAME


def _read_store_field(path: Path) -> str | None:
    """The ``store`` string from a config, or None when the file names no
    store. Raises StoreResolveError on unreadable / non-object / wrong-typed
    content -- never silently returns a fallback (RULE 1, fail-closed)."""
    try:
        store = load_config_document(path).model.store
    except ConfigContractError as exc:
        raise StoreResolveError(str(exc)) from exc
    return store


def _path_is_present(path: Path) -> bool:
    """Existence check that also sees directories and dangling symlinks."""

    return config_path_is_present(path)


def _nearest_project_config(cwd: Path) -> Path | None:
    for directory in [cwd, *cwd.parents]:
        candidate = directory / CONFIG_DIRNAME / CONFIG_FILENAME
        if _path_is_present(candidate):
            return candidate
    return None


def nearest_project_config_path(cwd: Path) -> Path | None:
    """Nearest present composite config, without reading or kind filtering.

    Config intent is authoritative even when the path is a directory or a
    dangling symlink; callers must then report the artifact as broken rather
    than silently falling through to a parent or machine default.
    """

    return _nearest_project_config(cwd)


def project_store_config(cwd: Path) -> tuple[Path, str | None] | None:
    """Walk ``cwd`` upward; return ``(config_path, store-or-None)`` for the
    FIRST ``.orchestration/config.json`` found. A present config is
    authoritative for its subtree: if it names no store the result is
    ``(path, None)`` and the caller does NOT fall through to the machine
    default (a project with an ``.orchestration`` but no store is deliberately
    parked, not "keep searching"). Returns None only when NO config is found
    up to the filesystem root.
    """
    candidate = _nearest_project_config(cwd)
    if candidate is None:
        return None
    return candidate, _read_store_field(candidate)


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


def _open_resolution(
    root: Path,
    *,
    source: str,
    config_path: Path | None = None,
) -> StoreResolution:
    try:
        store = Store.open(root)
    except ValueError as exc:
        typed = StoreResolveError(f"store path {root!s} is invalid: {exc}")
        return StoreResolution(
            BindingState.BROKEN,
            source,
            path=root,
            config_path=config_path,
            error=str(typed),
            cause=typed,
        )
    except (OrchError, OSError, json.JSONDecodeError) as exc:
        return StoreResolution(
            BindingState.BROKEN,
            source,
            path=root,
            config_path=config_path,
            error=str(exc),
            cause=exc,
        )
    return StoreResolution(
        BindingState.RESOLVED,
        source,
        store=store,
        path=store.root,
        config_path=config_path,
    )


def resolve_store_outcome(
    cwd: Path,
    env: Mapping[str, str],
    *,
    explicit_store: Path | None = None,
    explicit_project: str | None = None,
    root_base: Path = DEFAULT_ROOT_BASE,
) -> StoreResolution:
    """Resolve one store without collapsing absence, parking, and breakage.

    Precedence is the public CLI contract: explicit ``--store``, explicit
    ``--project``, ``ORCH_STORE``, nearest project config, machine config, then
    absent.  Once a layer expresses intent, its failure never falls through to
    a lower-precedence layer.
    """
    if explicit_store is not None:
        return _open_resolution(Path(explicit_store), source="explicit")
    if explicit_project is not None:
        return _open_resolution(
            Path(root_base) / explicit_project,
            source="explicit-project",
        )

    env_root = env.get("ORCH_STORE")
    if env_root:
        return _open_resolution(Path(env_root), source="env")

    project_path = _nearest_project_config(cwd)
    if project_path is not None:
        try:
            project_root = _read_store_field(project_path)
        except (OrchError, OSError, ValueError, json.JSONDecodeError) as exc:
            return StoreResolution(
                BindingState.BROKEN,
                "project",
                config_path=project_path,
                error=str(exc),
                cause=exc,
            )
        if not project_root:
            return StoreResolution(
                BindingState.PARKED,
                "project",
                config_path=project_path,
            )
        return _open_resolution(
            Path(project_root), source="project", config_path=project_path
        )

    machine_path = _machine_config(env)
    if _path_is_present(machine_path):
        try:
            machine_root = _read_store_field(machine_path)
        except (OrchError, OSError, ValueError, json.JSONDecodeError) as exc:
            return StoreResolution(
                BindingState.BROKEN,
                "machine",
                config_path=machine_path,
                error=str(exc),
                cause=exc,
            )
        if not machine_root:
            return StoreResolution(
                BindingState.PARKED,
                "machine",
                config_path=machine_path,
            )
        return _open_resolution(
            Path(machine_root), source="machine", config_path=machine_path
        )

    return StoreResolution(BindingState.ABSENT, "none")


def resolve_store(cwd: Path, env: Mapping[str, str]) -> Store | None:
    """The orch store for a session at ``cwd`` with environment ``env``, or
    None when the session is not an orchestrator (isolation).

    Raises StoreResolveError when a config file exists but is malformed (fail-
    closed). ``Store.open`` errors (StoreNotInitializedError, ...) propagate
    when a *resolved* store path fails to open: that is a real
    misconfiguration to surface, not the isolation path.
    """
    result = resolve_store_outcome(cwd, env)
    if result.state is BindingState.RESOLVED:
        return result.store
    if result.state is BindingState.BROKEN:
        if result.cause is not None:
            raise result.cause
        raise StoreResolveError(result.error or "store resolution failed")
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
    config file, preserving every valid peer field. Existing and candidate
    documents are validated before the atomic write; malformed or unknown state
    is never repaired by erasure."""
    try:
        with edit_config_document(config_path) as current:
            if store is None:
                current.pop("store", None)
            else:
                current["store"] = store
    except ConfigContractError as exc:
        raise StoreResolveError(str(exc)) from exc
