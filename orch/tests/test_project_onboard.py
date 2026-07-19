from __future__ import annotations

import json
from pathlib import Path
import subprocess

import pytest
from jsonschema import Draft202012Validator

from orch import cli
from orch.project_onboard import (
    AGENTS_BEGIN,
    ProjectOnboardError,
    build_project_context,
    onboard_project,
    project_context_schema,
)


ROOT = Path(__file__).resolve().parents[2]


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "demo-project"
    repo.mkdir()
    subprocess.run(
        ["git", "init", "-q", "-b", "main"],
        cwd=repo,
        check=True,
    )
    (repo / "pyproject.toml").write_text(
        """[project]
name = "demo"
version = "0.1.0"

[project.scripts]
demo = "demo.cli:main"

[tool.pytest.ini_options]
testpaths = ["tests"]
""",
        encoding="utf-8",
    )
    (repo / "package.json").write_text(
        json.dumps({"scripts": {"build": "vite build", "check": "eslint ."}}),
        encoding="utf-8",
    )
    (repo / "Makefile").write_text(
        ".PHONY: verify\nverify:\n\t@true\n",
        encoding="utf-8",
    )
    (repo / "CLAUDE.md").write_text("# Local guidance\n", encoding="utf-8")
    workflow = repo / ".github" / "workflows"
    workflow.mkdir(parents=True)
    (workflow / "ci.yml").write_text("name: CI\n", encoding="utf-8")
    return repo


def test_inspect_discovers_live_and_project_command_sources_without_writing(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)

    payload = build_project_context(repo)

    assert payload["schema_version"] == 1
    assert payload["project"] == {"name": "demo-project", "root": "."}
    assert payload["agent_instructions"] == {
        "additional_sources": ["CLAUDE.md"],
        "managed_entrypoint": "AGENTS.md",
    }
    assert payload["command_discovery"]["live_help"] == [
        "orch --help",
        "orch COMMAND --help",
        "cmux-fleet --help",
        "cmux-fleet COMMAND --help",
        "corch --help",
    ]
    assert payload["command_discovery"]["project_sources"] == [
        ".github/workflows/ci.yml",
        "Makefile",
        "package.json",
        "pyproject.toml",
    ]
    assert payload["project_commands"] == [
        {"command": "demo", "source": "pyproject.toml:[project.scripts]"},
        {"command": "make verify", "source": "Makefile"},
        {"command": "npm run build", "source": "package.json:scripts.build"},
        {"command": "npm run check", "source": "package.json:scripts.check"},
        {"command": "python -m pytest", "source": "pyproject.toml:[tool.pytest]"},
    ]
    assert payload["orchestration"]["variant_analysis"]["tool_readiness_command"] == "orch analysis-tools status --json"
    assert payload["orchestration"]["variant_analysis"]["project_overlay"] == ".orchestration/variant-analysis/manifest.json"
    assert not (repo / ".orchestration").exists()
    assert not (repo / "AGENTS.md").exists()


def test_onboard_preserves_existing_agents_content_and_is_idempotent(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    agents = repo / "AGENTS.md"
    agents.write_text("# Existing rules\n\nKeep this.\n", encoding="utf-8")

    first = onboard_project(repo)
    first_agents = agents.read_text(encoding="utf-8")
    first_context = (repo / ".orchestration" / "project-context.json").read_text(
        encoding="utf-8"
    )
    second = onboard_project(repo)

    assert first == second
    assert agents.read_text(encoding="utf-8") == first_agents
    assert (
        repo / ".orchestration" / "project-context.json"
    ).read_text(encoding="utf-8") == first_context
    assert first_agents.startswith("# Existing rules\n\nKeep this.\n")
    assert first_agents.count(AGENTS_BEGIN) == 1
    assert "$orch-project-onboard" in first_agents
    assert "orch --help" in first_agents
    assert "orch variant-rules test" in first_agents
    assert "fresh exact-tree session" in first_agents
    assert str(repo) not in first_context

    schema = project_context_schema()
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(json.loads(first_context))
    assert json.loads(
        (ROOT / "schemas" / "project-context.schema.json").read_text()
    ) == schema


def test_project_cli_inspects_onboards_checks_and_refreshes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path)

    assert cli.main(["project", "inspect", "--root", str(repo), "--json"]) == 0
    inspected = json.loads(capsys.readouterr().out)
    assert inspected["project"]["name"] == "demo-project"
    assert not (repo / ".orchestration").exists()

    assert cli.main(["project", "onboard", "--root", str(repo)]) == 0
    assert "wrote" in capsys.readouterr().out
    assert cli.main(["project", "check", "--root", str(repo)]) == 0
    assert "current" in capsys.readouterr().out

    package = repo / "package.json"
    package.write_text(
        json.dumps({"scripts": {"build": "vite build", "new": "vite dev"}}),
        encoding="utf-8",
    )
    assert cli.main(["project", "check", "--root", str(repo)]) == 1
    assert "stale" in capsys.readouterr().out
    assert cli.main(["project", "onboard", "--root", str(repo)]) == 0
    capsys.readouterr()
    assert cli.main(["project", "check", "--root", str(repo)]) == 0


def test_malformed_managed_block_refuses_without_writing_context(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    agents = repo / "AGENTS.md"
    original = f"# Existing\n\n{AGENTS_BEGIN}\nbroken\n"
    agents.write_text(original, encoding="utf-8")

    with pytest.raises(ProjectOnboardError, match="managed AGENTS.md markers"):
        onboard_project(repo)

    assert agents.read_text(encoding="utf-8") == original
    assert not (repo / ".orchestration" / "project-context.json").exists()


def test_reversed_managed_markers_refuse_without_writing_context(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    agents = repo / "AGENTS.md"
    original = (
        "<!-- END CMUX-ORCHESTRATE PROJECT CONTEXT -->\n"
        "broken\n"
        f"{AGENTS_BEGIN}\n"
    )
    agents.write_text(original, encoding="utf-8")

    with pytest.raises(ProjectOnboardError, match="out of order"):
        onboard_project(repo)

    assert agents.read_text(encoding="utf-8") == original
    assert not (repo / ".orchestration" / "project-context.json").exists()


def test_symlinked_agents_entrypoint_refuses_without_writing_context(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    outside = tmp_path / "outside-agents.md"
    outside.write_text("unchanged\n", encoding="utf-8")
    (repo / "AGENTS.md").symlink_to(outside)

    with pytest.raises(ProjectOnboardError, match="must not be a symlink"):
        onboard_project(repo)

    assert outside.read_text(encoding="utf-8") == "unchanged\n"
    assert not (repo / ".orchestration" / "project-context.json").exists()


def test_symlinked_project_source_refuses_without_writing_context(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    outside = tmp_path / "outside-package.json"
    outside.write_text(json.dumps({"scripts": {"leak": "echo secret"}}), encoding="utf-8")
    (repo / "package.json").unlink()
    (repo / "package.json").symlink_to(outside)

    with pytest.raises(ProjectOnboardError, match="must not traverse a symlink"):
        onboard_project(repo)

    assert not (repo / ".orchestration" / "project-context.json").exists()
    assert not (repo / "AGENTS.md").exists()


def test_symlinked_project_source_ancestor_refuses(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    outside = tmp_path / "outside-github"
    (outside / "workflows").mkdir(parents=True)
    (outside / "workflows" / "external.yml").write_text(
        "name: External\n", encoding="utf-8"
    )
    workflow_root = repo / ".github"
    for path in (workflow_root / "workflows").iterdir():
        path.unlink()
    (workflow_root / "workflows").rmdir()
    workflow_root.rmdir()
    workflow_root.symlink_to(outside)

    with pytest.raises(ProjectOnboardError, match="must not traverse a symlink"):
        build_project_context(repo)
