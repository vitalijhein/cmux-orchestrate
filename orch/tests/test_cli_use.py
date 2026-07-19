"""`orch use`: the layered store-binding writer (project + machine scope)."""

import json
from pathlib import Path

import pytest

from orch import cli
from orch.store import Store
from orch.store_resolve import CONFIG_DIRNAME, CONFIG_FILENAME, resolve_store

HOOKS_JSON = Path(__file__).resolve().parents[2] / "hooks" / "hooks.json"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("ORCH_STORE", raising=False)
    monkeypatch.delenv("ORCH_LANE", raising=False)


def _make_store(base: Path, name: str = "prog") -> Store:
    return Store.init(name, root_base=base / "stores")


def _same(a: Path, b: Path) -> bool:
    return Path(a).resolve() == Path(b).resolve()


def test_use_binds_project_and_resolves(tmp_path, monkeypatch):
    store = _make_store(tmp_path)
    home = tmp_path / "home"
    proj = tmp_path / "repo"
    proj.mkdir()
    monkeypatch.chdir(proj)
    monkeypatch.setenv("HOME", str(home))
    rc = cli.main(["use", str(store.root)])
    assert rc == 0
    cfg = proj / CONFIG_DIRNAME / CONFIG_FILENAME
    assert cfg.is_file()
    assert _same(Path(json.loads(cfg.read_text())["store"]), store.root)
    resolved = resolve_store(proj, {"HOME": str(home)})
    assert resolved is not None and _same(resolved.root, store.root)


def test_use_refuses_non_store(tmp_path, monkeypatch):
    home = tmp_path / "home"
    proj = tmp_path / "repo"
    proj.mkdir()
    monkeypatch.chdir(proj)
    monkeypatch.setenv("HOME", str(home))
    rc = cli.main(["use", str(tmp_path / "not_a_store")])
    assert rc == 2  # fail-closed: refuse to bind a non-store
    assert not (proj / CONFIG_DIRNAME / CONFIG_FILENAME).exists()  # nothing written


def test_use_global_writes_machine_default(tmp_path, monkeypatch):
    store = _make_store(tmp_path)
    home = tmp_path / "home"
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.setenv("HOME", str(home))
    rc = cli.main(["use", "--global", str(store.root)])
    assert rc == 0
    machine_cfg = home / ".claude" / "orchestrate" / CONFIG_FILENAME
    assert machine_cfg.is_file()
    assert _same(Path(json.loads(machine_cfg.read_text())["store"]), store.root)
    # a cwd with no project binding resolves via the machine default
    resolved = resolve_store(work, {"HOME": str(home)})
    assert resolved is not None and _same(resolved.root, store.root)


def test_use_clear_removes_project_binding(tmp_path, monkeypatch):
    store = _make_store(tmp_path)
    home = tmp_path / "home"
    proj = tmp_path / "repo"
    proj.mkdir()
    monkeypatch.chdir(proj)
    monkeypatch.setenv("HOME", str(home))
    cli.main(["use", str(store.root)])
    assert resolve_store(proj, {"HOME": str(home)}) is not None
    rc = cli.main(["use", "--clear"])
    assert rc == 0
    # store key gone -> bound-but-parked -> inert (no machine default set)
    assert resolve_store(proj, {"HOME": str(home)}) is None


def test_use_no_arg_shows_effective_resolution(tmp_path, monkeypatch, capsys):
    store = _make_store(tmp_path)
    home = tmp_path / "home"
    proj = tmp_path / "repo"
    proj.mkdir()
    monkeypatch.chdir(proj)
    monkeypatch.setenv("HOME", str(home))
    cli.main(["use", str(store.root)])
    capsys.readouterr()  # drain the bind message
    rc = cli.main(["use"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "effective store" in out and str(store.root.resolve()) in out


def test_use_no_arg_shows_config_surface(tmp_path, monkeypatch, capsys):
    store = _make_store(tmp_path)
    home = tmp_path / "home"
    proj = tmp_path / "repo"
    proj.mkdir()
    monkeypatch.chdir(proj)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("CMUX_LANES", raising=False)
    monkeypatch.delenv("ORCH_JOB_API", raising=False)
    cli.main(["use", str(store.root)])
    capsys.readouterr()  # drain the bind message
    rc = cli.main(["use"])
    assert rc == 0
    out = capsys.readouterr().out
    # the surface lists every per-project-overridable layer
    for name in ("store", "routing", "lanes", "prompts", "job-api"):
        assert name in out, name
    # store resolves to the bound project store; the others show plugin/default
    assert str(store.root.resolve()) in out
    assert "config surface" in out


def test_use_no_arg_project_override_shows_in_surface(tmp_path, monkeypatch, capsys):
    store = _make_store(tmp_path)
    home = tmp_path / "home"
    proj = tmp_path / "repo"
    orch_dir = proj / CONFIG_DIRNAME
    orch_dir.mkdir(parents=True)
    (orch_dir / "routing.json").write_text(
        json.dumps(
            {
                "docs.impl": {
                    "agent_invocation": (
                        "codex --model m -c 'model_reasoning_effort=\"low\"'"
                    ),
                    "model": "m",
                    "effort": "low",
                }
            }
        ),
        encoding="utf-8",
    )
    (orch_dir / "prompts").mkdir()
    (orch_dir / "prompts" / "impl.md").write_text("x {{context}}\n", encoding="utf-8")
    monkeypatch.chdir(proj)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("CMUX_LANES", raising=False)
    monkeypatch.delenv("ORCH_JOB_API", raising=False)
    cli.main(["use", str(store.root)])
    capsys.readouterr()
    rc = cli.main(["use"])
    assert rc == 0
    out = capsys.readouterr().out
    # routing resolves from the project override; prompts row names the one stage
    assert "/.orchestration/routing.json" in out
    assert "project (impl)" in out


def test_use_no_arg_torn_store_config_still_prints_surface(tmp_path, monkeypatch, capsys):
    home = tmp_path / "home"
    proj = tmp_path / "repo"
    orch_dir = proj / CONFIG_DIRNAME
    orch_dir.mkdir(parents=True)
    (orch_dir / CONFIG_FILENAME).write_text("{not json", encoding="utf-8")  # torn
    monkeypatch.chdir(proj)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("CMUX_LANES", raising=False)
    monkeypatch.delenv("ORCH_JOB_API", raising=False)
    rc = cli.main(["use"])
    assert rc == 0  # the diagnostic still succeeds, does not abort on the torn store
    out = capsys.readouterr().out
    assert "config surface" in out
    assert "store" in out and "error" in out  # store row surfaces the parse error
    assert "routing" in out and "job-api" in out  # other layers still print


def test_use_no_arg_reports_inert_when_unbound(tmp_path, monkeypatch, capsys):
    home = tmp_path / "home"
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.setenv("HOME", str(home))
    rc = cli.main(["use"])
    assert rc == 0
    assert "inert" in capsys.readouterr().out


def test_hooks_json_carries_no_hardcoded_store():
    """The P1 fix at the artifact level: no store value baked into hooks.json."""
    text = HOOKS_JSON.read_text()
    assert "orchestrate/tct" not in text
    assert "ORCH_STORE=" not in text


def test_ordinary_write_verb_resolves_env_store(tmp_path, monkeypatch, capsys):
    store = _make_store(tmp_path)
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ORCH_STORE", str(store.root))
    rc = cli.main(["node", "register", "n1"])
    assert rc == 0
    assert "n1" in Store.open(store.root).registered_nodes()
    capsys.readouterr()


def test_ordinary_read_verb_resolves_project_binding(tmp_path, monkeypatch, capsys):
    store = _make_store(tmp_path)
    store.register_node("n1")
    proj = tmp_path / "repo"
    proj.mkdir()
    monkeypatch.chdir(proj)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    cli.main(["use", str(store.root)])
    capsys.readouterr()
    rc = cli.main(["show", "n1", "--json"])
    assert rc == 0
    assert "events" in json.loads(capsys.readouterr().out)


@pytest.mark.parametrize(
    ("setup", "expected_state"),
    [
        ("absent", "absent"),
        ("parked", "parked"),
        ("resolved", "resolved"),
        ("broken", "broken"),
    ],
)
def test_resolve_store_json_reports_binding_outcome(
    setup, expected_state, tmp_path, monkeypatch, capsys
):
    home = tmp_path / "home"
    proj = tmp_path / "repo"
    proj.mkdir()
    monkeypatch.chdir(proj)
    monkeypatch.setenv("HOME", str(home))
    config = proj / CONFIG_DIRNAME / CONFIG_FILENAME
    if setup == "parked":
        config.parent.mkdir()
        config.write_text("{}", encoding="utf-8")
    elif setup == "resolved":
        store = _make_store(tmp_path)
        config.parent.mkdir()
        config.write_text(json.dumps({"store": str(store.root)}), encoding="utf-8")
    elif setup == "broken":
        config.parent.mkdir()
        config.write_text("{not json", encoding="utf-8")

    rc = cli.main(["resolve-store", "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["state"] == expected_state
