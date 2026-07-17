"""Layered store resolution (orch/store_resolve.py).

The crux assertions are the fail-closed negatives: no env + no project
config + no machine default -> None (inert), and a torn config never
resolves to a wrong or fallback store.
"""

import json
from pathlib import Path

import pytest

from orch.store_resolve import (
    CONFIG_DIRNAME,
    CONFIG_FILENAME,
    StoreResolveError,
    project_store_config,
    resolve_project_dir,
    resolve_project_file,
    resolve_store,
)
from orch.schema import StoreNotInitializedError
from orch.store import Store


def _make_store(base: Path, name: str = "prog") -> Store:
    return Store.init(name, root_base=base / "stores")


def _write_config(directory: Path, store_path) -> Path:
    d = directory / CONFIG_DIRNAME
    d.mkdir(parents=True, exist_ok=True)
    payload = {} if store_path is None else {"store": str(store_path)}
    path = d / CONFIG_FILENAME
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _write_machine(home: Path, store_path) -> Path:
    md = home / ".claude" / "orchestrate"
    md.mkdir(parents=True, exist_ok=True)
    path = md / CONFIG_FILENAME
    path.write_text(json.dumps({"store": str(store_path)}), encoding="utf-8")
    return path


def _env(home: Path, **extra) -> dict:
    e = {"HOME": str(home)}
    e.update(extra)
    return e


# ---- isolation (the fail-closed negatives) ---------------------------------


def test_nothing_resolvable_is_inert(tmp_path):
    """No env, no project config up-tree, no machine default -> None."""
    cwd = tmp_path / "work"
    cwd.mkdir()
    assert resolve_store(cwd, _env(tmp_path / "home")) is None


def test_project_config_present_but_no_store_is_inert(tmp_path):
    """A project with an .orchestration but no 'store' is deliberately parked:
    inert, and does NOT fall through to a machine default."""
    machine_store = _make_store(tmp_path, "machine_prog")
    home = tmp_path / "home"
    _write_machine(home, machine_store.root)
    cwd = tmp_path / "proj"
    cwd.mkdir()
    _write_config(cwd, store_path=None)  # bound-but-parked
    assert resolve_store(cwd, _env(home)) is None


# ---- resolution + precedence -----------------------------------------------


def test_project_config_resolves_its_store(tmp_path):
    store = _make_store(tmp_path)
    cwd = tmp_path / "proj"
    cwd.mkdir()
    _write_config(cwd, store_path=store.root)
    resolved = resolve_store(cwd, _env(tmp_path / "home"))
    assert resolved is not None
    assert resolved.root == store.root


def test_project_config_found_in_ancestor(tmp_path):
    store = _make_store(tmp_path)
    proj = tmp_path / "proj"
    deep = proj / "src" / "pkg"
    deep.mkdir(parents=True)
    _write_config(proj, store_path=store.root)
    resolved = resolve_store(deep, _env(tmp_path / "home"))
    assert resolved is not None and resolved.root == store.root


def test_env_overrides_project(tmp_path):
    env_store = _make_store(tmp_path, "env_prog")
    proj_store = _make_store(tmp_path, "proj_prog")
    cwd = tmp_path / "proj"
    cwd.mkdir()
    _write_config(cwd, store_path=proj_store.root)
    env = _env(tmp_path / "home", ORCH_STORE=str(env_store.root))
    resolved = resolve_store(cwd, env)
    assert resolved is not None and resolved.root == env_store.root


def test_project_overrides_machine_default(tmp_path):
    proj_store = _make_store(tmp_path, "proj_prog")
    machine_store = _make_store(tmp_path, "machine_prog")
    home = tmp_path / "home"
    _write_machine(home, machine_store.root)
    cwd = tmp_path / "proj"
    cwd.mkdir()
    _write_config(cwd, store_path=proj_store.root)
    resolved = resolve_store(cwd, _env(home))
    assert resolved is not None and resolved.root == proj_store.root


def test_machine_default_resolves_when_no_project(tmp_path):
    machine_store = _make_store(tmp_path, "machine_prog")
    home = tmp_path / "home"
    _write_machine(home, machine_store.root)
    cwd = tmp_path / "work"
    cwd.mkdir()
    resolved = resolve_store(cwd, _env(home))
    assert resolved is not None and resolved.root == machine_store.root


# ---- fail-closed on torn configs (R7) --------------------------------------


def test_malformed_json_project_config_raises(tmp_path):
    cwd = tmp_path / "proj"
    d = cwd / CONFIG_DIRNAME
    d.mkdir(parents=True)
    (d / CONFIG_FILENAME).write_text("{not json", encoding="utf-8")
    with pytest.raises(StoreResolveError):
        resolve_store(cwd, _env(tmp_path / "home"))


def test_non_object_project_config_raises(tmp_path):
    cwd = tmp_path / "proj"
    d = cwd / CONFIG_DIRNAME
    d.mkdir(parents=True)
    (d / CONFIG_FILENAME).write_text(json.dumps(["a", "b"]), encoding="utf-8")
    with pytest.raises(StoreResolveError):
        resolve_store(cwd, _env(tmp_path / "home"))


def test_store_field_wrong_type_raises(tmp_path):
    cwd = tmp_path / "proj"
    d = cwd / CONFIG_DIRNAME
    d.mkdir(parents=True)
    (d / CONFIG_FILENAME).write_text(json.dumps({"store": 42}), encoding="utf-8")
    with pytest.raises(StoreResolveError):
        resolve_store(cwd, _env(tmp_path / "home"))


def test_resolved_store_that_is_not_a_store_surfaces(tmp_path):
    """A config pointing at a non-store path is a real misconfiguration:
    Store.open raises, we do NOT silently fall to inert."""
    cwd = tmp_path / "proj"
    cwd.mkdir()
    _write_config(cwd, store_path=tmp_path / "not_a_store")
    with pytest.raises(StoreNotInitializedError):
        resolve_store(cwd, _env(tmp_path / "home"))


def test_project_helper_returns_none_when_absent(tmp_path):
    cwd = tmp_path / "work"
    cwd.mkdir()
    assert project_store_config(cwd) is None


# ---- generalized project-config resolvers (U1) -----------------------------


def _write_project_file(directory: Path, relname: str, content: str = "x") -> Path:
    d = directory / CONFIG_DIRNAME
    d.mkdir(parents=True, exist_ok=True)
    path = d / relname
    path.write_text(content, encoding="utf-8")
    return path


def test_resolve_project_file_present_in_cwd(tmp_path):
    cwd = tmp_path / "proj"
    cwd.mkdir()
    target = _write_project_file(cwd, "routing.json")
    assert resolve_project_file(cwd, "routing.json") == target


def test_resolve_project_file_absent_is_none(tmp_path):
    cwd = tmp_path / "proj"
    cwd.mkdir()
    assert resolve_project_file(cwd, "routing.json") is None


def test_resolve_project_file_found_in_ancestor(tmp_path):
    proj = tmp_path / "proj"
    deep = proj / "src" / "pkg"
    deep.mkdir(parents=True)
    target = _write_project_file(proj, "lanes.json")
    assert resolve_project_file(deep, "lanes.json") == target


def test_resolve_project_file_ignores_directory_of_same_name(tmp_path):
    """A `.orchestration/routing.json` that is a DIR is the wrong kind: the file
    resolver must not return it (does not invent a file where a dir sits)."""
    cwd = tmp_path / "proj"
    (cwd / CONFIG_DIRNAME / "routing.json").mkdir(parents=True)
    assert resolve_project_file(cwd, "routing.json") is None


def test_resolve_project_file_sibling_absent_is_none(tmp_path):
    """An `.orchestration` that overrides some OTHER thing but not this one ->
    None, so the consumer falls to its plugin default (per-thing granularity)."""
    cwd = tmp_path / "proj"
    _write_project_file(cwd, "routing.json")  # present
    assert resolve_project_file(cwd, "lanes.json") is None  # not invented


def test_resolve_project_dir_present_in_cwd(tmp_path):
    cwd = tmp_path / "proj"
    target = cwd / CONFIG_DIRNAME / "prompts"
    target.mkdir(parents=True)
    assert resolve_project_dir(cwd, "prompts") == target


def test_resolve_project_dir_absent_is_none(tmp_path):
    cwd = tmp_path / "proj"
    cwd.mkdir()
    assert resolve_project_dir(cwd, "prompts") is None


def test_resolve_project_dir_found_in_ancestor(tmp_path):
    proj = tmp_path / "proj"
    deep = proj / "src"
    deep.mkdir(parents=True)
    target = proj / CONFIG_DIRNAME / "prompts"
    target.mkdir(parents=True)
    assert resolve_project_dir(deep, "prompts") == target


def test_resolve_project_dir_ignores_file_of_same_name(tmp_path):
    """A `.orchestration/prompts` that is a FILE is the wrong kind: the dir
    resolver must not return it."""
    cwd = tmp_path / "proj"
    _write_project_file(cwd, "prompts")  # a file named prompts
    assert resolve_project_dir(cwd, "prompts") is None
