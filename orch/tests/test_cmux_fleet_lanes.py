"""Lane-registry resolution in cmux-fleet.py (U4).

Precedence: CMUX_LANES env > project .orchestration/lanes.json (cwd walk) >
the plugin default next to the script. cmux-fleet is a standalone stdlib-only
script; its resolver is the self-contained twin of
orch.store_resolve.resolve_project_file (no orch import), so this test loads the
script by path and exercises the resolver with injected cwd/env.
"""

import importlib.util
from pathlib import Path

import pytest

FLEET_PATH = Path(__file__).resolve().parents[2] / "cmux-fleet.py"


@pytest.fixture(scope="module")
def fleet():
    spec = importlib.util.spec_from_file_location("cmux_fleet", FLEET_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write_lanes(cwd: Path) -> Path:
    d = cwd / ".orchestration"
    d.mkdir(parents=True, exist_ok=True)
    target = d / "lanes.json"
    target.write_text("{}", encoding="utf-8")
    return target


def test_env_override_wins(fleet, tmp_path):
    proj = tmp_path / "repo"
    _write_lanes(proj)
    result = fleet._resolve_lanes_config(
        cwd=str(proj), env={"CMUX_LANES": "/env/lanes.json"}
    )
    assert result == "/env/lanes.json"


def test_project_lanes_in_cwd(fleet, tmp_path):
    proj = tmp_path / "repo"
    target = _write_lanes(proj)
    result = fleet._resolve_lanes_config(cwd=str(proj), env={})
    assert result == str(target)


def test_project_lanes_in_ancestor(fleet, tmp_path):
    proj = tmp_path / "repo"
    deep = proj / "src" / "pkg"
    deep.mkdir(parents=True)
    target = _write_lanes(proj)
    result = fleet._resolve_lanes_config(cwd=str(deep), env={})
    assert result == str(target)


def test_falls_to_plugin_default(fleet, tmp_path):
    work = tmp_path / "nowhere"
    work.mkdir()
    result = fleet._resolve_lanes_config(cwd=str(work), env={})
    assert result == str(FLEET_PATH.parent / "lanes.json")


def test_env_wins_over_project(fleet, tmp_path):
    proj = tmp_path / "repo"
    _write_lanes(proj)
    result = fleet._resolve_lanes_config(
        cwd=str(proj), env={"CMUX_LANES": "/env/lanes.json"}
    )
    assert result == "/env/lanes.json"
