from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile

import pytest

from orch.cli import build_parser


ROOT = Path(__file__).resolve().parents[2]
VALIDATOR = ROOT / "scripts" / "validate-plugin-package.py"
WORKFLOW = ROOT / ".github" / "workflows" / "validate.yml"
ENTRY_SKILL = ROOT / "skills" / "cmux-orchestrate" / "SKILL.md"
MASTER_SKILL = ROOT / "skills" / "orch-master" / "SKILL.md"
ONBOARD_SKILL = ROOT / "skills" / "orch-project-onboard" / "SKILL.md"
SETUP_SKILL = ROOT / "skills" / "setup-cmux-orchestrator" / "SKILL.md"
REFERENCE_DIR = ENTRY_SKILL.parent / "references"
EXPECTED_REFERENCES = {
    "fleet-operations.md",
    "handoff-and-review.md",
    "self-steering.md",
}


def _frontmatter(path: Path) -> tuple[dict[str, str], str]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    assert lines and lines[0] == "---", f"{path} must start with YAML frontmatter"
    try:
        closing = lines.index("---", 1)
    except ValueError as exc:
        raise AssertionError(f"{path} has no closing frontmatter delimiter") from exc

    values: dict[str, str] = {}
    for line in lines[1:closing]:
        key, separator, raw_value = line.partition(":")
        assert separator and key, f"invalid frontmatter line in {path}: {line!r}"
        assert raw_value.startswith(' "') and raw_value.endswith('"'), (
            f"{path} frontmatter values must be short, quoted scalars"
        )
        values[key] = json.loads(raw_value.strip())
    return values, text


@pytest.mark.parametrize(
    ("path", "name"),
    [
        (ENTRY_SKILL, "cmux-orchestrate"),
        (MASTER_SKILL, "orch-master"),
        (ONBOARD_SKILL, "orch-project-onboard"),
        (SETUP_SKILL, "setup-cmux-orchestrator"),
    ],
)
def test_skill_frontmatter_is_small_and_strict(path: Path, name: str) -> None:
    values, _ = _frontmatter(path)
    assert values.keys() == {"name", "description"}
    assert values["name"] == name
    assert 1 <= len(values["description"]) <= 240


def test_entry_skill_is_concise_progressive_disclosure() -> None:
    _, text = _frontmatter(ENTRY_SKILL)
    assert len(text.splitlines()) <= 220
    assert len(text.split()) <= 1_500

    references = {path.name for path in REFERENCE_DIR.glob("*.md")}
    assert references == EXPECTED_REFERENCES
    for name in sorted(EXPECTED_REFERENCES):
        assert f"references/{name}" in text
        assert f"Load `{name}` when" in text


def test_setup_skill_makes_confirmed_project_routing_authoritative() -> None:
    _, text = _frontmatter(SETUP_SKILL)

    assert ".orchestration/routing.json" in text
    assert "completely overrides packaged routing defaults" in text
    assert "Tier names select workflow and evidence stages" in text
    assert "never a blocker" in text


def test_active_skill_docs_use_only_installed_current_surfaces() -> None:
    paths = [
        ENTRY_SKILL,
        MASTER_SKILL,
        ONBOARD_SKILL,
        *sorted(REFERENCE_DIR.glob("*.md")),
    ]
    corpus = "\n".join(path.read_text(encoding="utf-8") for path in paths)

    forbidden = (
        "orch-cli",
        "@skills-dir",
        "lane-hooks",
        "~/.claude/skills/cmux-orchestrate",
        "cmux-fleet.py",
        "RELEASED",
        "~/.claude/orchestrate/tct",
    )
    for stale_surface in forbidden:
        assert stale_surface not in corpus

    assert "`orch`" in corpus
    assert "`cmux-fleet`" in corpus
    assert "bin/orch" not in corpus
    assert "bin/cmux-fleet" not in corpus


def test_orch_master_is_the_only_detailed_orch_operating_reference() -> None:
    _, master = _frontmatter(MASTER_SKILL)
    _, entry = _frontmatter(ENTRY_SKILL)
    _, onboard = _frontmatter(ONBOARD_SKILL)
    references = "\n".join(
        path.read_text(encoding="utf-8") for path in sorted(REFERENCE_DIR.glob("*.md"))
    )

    assert "## 2. The operating loop" in master
    assert "Full verb reference" in master
    assert "Operating loop" not in entry
    assert "Full verb reference" not in entry
    assert "Operating loop" not in references
    assert "Full verb reference" not in references
    assert "Operating loop" not in onboard
    assert "Full verb reference" not in onboard
    assert "skills/orch-master/SKILL.md" in entry


def test_onboard_skill_metadata_and_runtime_surface_are_packaged() -> None:
    metadata = ONBOARD_SKILL.parent / "agents" / "openai.yaml"
    assert metadata.is_file()
    text = metadata.read_text(encoding="utf-8")
    assert "Onboard an Orch Project" in text
    assert "$orch-project-onboard" in text
    inventory = json.loads((ROOT / ".claude-plugin" / "runtime.json").read_text())
    assert "skills/orch-project-onboard/agents/openai.yaml" in inventory[
        "required_files"
    ]


def test_self_steering_keeps_provider_lifecycle_boundary_explicit() -> None:
    text = (REFERENCE_DIR / "self-steering.md").read_text(encoding="utf-8")
    assert "Claude lanes receive Claude lifecycle hooks" in text
    assert "Codex lanes do not receive Claude lifecycle hooks" in text
    assert "prompt and recorded evidence" in text


@pytest.mark.parametrize(
    "argv",
    [
        ["init", "demo"],
        ["node", "register", "unit-1"],
        [
            "event",
            "append",
            "--node",
            "unit-1",
            "--type",
            "note",
            "--author",
            "orchestrator",
        ],
        ["spawn", "unit-1", "--parent", "root", "--state", "backlog"],
        ["block", "unit-2", "--on", "unit-1"],
        [
            "edge",
            "add",
            "--kind",
            "file-collision",
            "--src",
            "unit-1",
            "--dst",
            "unit-2",
        ],
        ["state", "unit-1", "--to", "in-stage", "--reason", "dispatched"],
        ["brief"],
        ["frontier", "--json"],
        ["snapshot", "--node", "unit-1", "--json"],
        ["watch", "--once"],
        ["ingest", "graph.json", "--diff"],
        ["template", "assign", "unit-1", "docs"],
        ["template", "render", "unit-1", "--stage", "impl"],
        [
            "verdict",
            "unit-1",
            "--stage",
            "review",
            "--verdict",
            "pass",
            "--reason",
            "verified",
        ],
        [
            "adjudicate",
            "unit-1",
            "--subject",
            "finding-1",
            "--verdict",
            "accepted",
            "--reason",
            "evidence",
        ],
        [
            "merge-record",
            "unit-1",
            "--tip",
            "a" * 40,
            "--base",
            "main",
        ],
        [
            "override",
            "unit-1",
            "--stage",
            "review",
            "--class",
            "rule-defect",
            "--reason",
            "predicate defect",
        ],
        [
            "capture",
            "dispatch",
            "--node",
            "unit-1",
            "--lane",
            "lane-1",
            "--stage",
            "impl",
        ],
        [
            "capture",
            "result",
            "--node",
            "unit-1",
            "--lane",
            "lane-1",
            "--attempt",
            "1",
            "--outcome",
            "NOT-WORKING",
        ],
        [
            "lane-outcome",
            "unit-1",
            "--outcome",
            "blocked",
            "--reason",
            "dependency unavailable",
        ],
        ["monitor", "register", "--id", "fleet", "--note", "watch lanes"],
        ["monitor", "list"],
        ["monitor", "remove", "--id", "fleet"],
        [
            "job",
            "submit",
            "unit-1",
            "--stage",
            "test",
            "--spec",
            "job.json",
            "--tree-sha",
            "a" * 40,
            "--purpose",
            "focused tests",
        ],
        ["job", "poll", "unit-1", "--stage", "test"],
        ["stage", "complete", "unit-1", "test"],
        ["gate", "unit-1", "test"],
        [
            "claim",
            "unit-1",
            "--type",
            "progress",
            "--author",
            "lane-a",
        ],
        ["solve", "unit-1", "--reason", "evidence complete", "--tip", "a" * 40],
        ["auto-solve"],
        ["export", "--out", "program.md"],
        ["hook", "stop"],
        ["resolve-store", "--json"],
        ["config", "check", "--json"],
        ["config", "show", "--json"],
        ["config", "set", "max_lanes", "4"],
        ["use"],
        ["use", "/tmp/orch-store"],
        ["profile", "write", "--ensure-default-off"],
        ["route", "unit-1", "--stage", "impl", "--json"],
        ["next", "--lane", "lane-a", "--json"],
        ["pause", "--reason", "operator break"],
        ["resume"],
        [
            "authority",
            "bind",
            "--proof-report",
            "proof.json",
            "--reason",
            "proof accepted",
        ],
        [
            "operator",
            "approve",
            "op-123",
            "--lane",
            "master",
            "--session",
            "session-1",
            "--lanes-config",
            "lanes.json",
        ],
        ["authority", "unbind", "--reason", "rollback"],
        ["reconcile-observed", "--idle", "lane-a,lane-b"],
        ["reconcile-integration", "--repo", ".", "--base", "main"],
        ["conformance", "--working-lanes", "lane-a"],
        ["reconstruct", "ledger", "run.md", "--json"],
        ["reconstruct", "ingest", "events.json"],
        ["findings"],
        ["show", "unit-1", "--json"],
    ],
)
def test_documented_orch_commands_parse(argv: list[str]) -> None:
    args = build_parser().parse_args(argv)
    assert callable(args.func)


def test_installed_launchers_are_executable_and_help_is_safe() -> None:
    for name in ("orch", "cmux-fleet"):
        launcher = ROOT / "bin" / name
        assert launcher.is_file()
        assert os.access(launcher, os.X_OK)
        completed = subprocess.run(
            [str(launcher), "--help"],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert completed.returncode == 0, completed.stderr
        assert completed.stdout.startswith(f"usage: {name}")


def test_source_package_passes_the_release_validator() -> None:
    completed = subprocess.run(
        [sys.executable, str(VALIDATOR), "--source", "."],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert completed.returncode == 0, completed.stderr
    assert "plugin package valid" in completed.stdout


def _copy_archive_candidate(destination: Path) -> Path:
    destination.mkdir()
    listed = subprocess.run(
        [
            "git",
            "ls-files",
            "--cached",
            "--others",
            "--exclude-standard",
            "-z",
        ],
        cwd=ROOT,
        check=True,
        capture_output=True,
    ).stdout
    for raw in listed.split(b"\0"):
        if not raw:
            continue
        relative = raw.decode("utf-8")
        source = ROOT / relative
        if not source.is_file():
            continue
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    return destination


def _run_archive_validator(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(root / "scripts" / "validate-plugin-package.py"),
            "--source",
            str(root),
        ],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_archive_candidate_passes_without_git_metadata(tmp_path: Path) -> None:
    archive = _copy_archive_candidate(tmp_path / "archive")
    assert (archive / "scripts" / "corch-launcher.sh.tmpl").is_file()
    completed = _run_archive_validator(archive)
    assert completed.returncode == 0, completed.stderr
    assert "plugin package valid: archive" in completed.stdout


def test_build_artifacts_have_intended_runtime_boundaries(
    tmp_path: Path,
) -> None:
    out_dir = tmp_path / "dist"
    completed = subprocess.run(
        ["uv", "build", "--out-dir", str(out_dir)],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert completed.returncode == 0, completed.stderr
    wheels = list(out_dir.glob("*.whl"))
    assert len(wheels) == 1
    with zipfile.ZipFile(wheels[0]) as wheel:
        members = set(wheel.namelist())
    assert {
        "orch/cli.py",
        "orch/commands/store_graph.py",
        "orch/launcher.py",
        "orch/plugin_registry.py",
        "orch/profile_store.py",
        "orch/runtime_attestation.py",
        "orch/_runtime/lanes.default.json",
        "orch/_runtime/prompts/impl.md",
        "orch/_runtime/prompts/variant-analysis.md",
        "orch/_runtime/prompts/review.md",
        "orch/_runtime/routing.json",
        "orch/_runtime/scripts/analysis-requirements.lock",
        "orch/_runtime/scripts/analysis-signatures.lock.json",
        "orch/_runtime/scripts/analysis-tools.lock.json",
        "orch/_runtime/vendor/analysis-wheels/proxy_tools-0.1.0-py3-none-any.whl",
        "orch/_runtime/variant-rules/manifest.json",
        "orch/_runtime/variant-rules/opengrep/python-swallowed-exception.yml",
        "orch/_runtime/schemas/variant-rule-manifest.schema.json",
        "orch/_runtime/schemas/variant-analysis-report.schema.json",
    } <= members
    assert "scripts/corch-launcher.sh.tmpl" not in members

    extracted = tmp_path / "wheel-root"
    with zipfile.ZipFile(wheels[0]) as wheel:
        wheel.extractall(extracted)
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "from orch.render import PROMPTS_DIR; "
                "from orch.routing import ROUTING_PATH, load_routing; "
                "from orch.lanes_registry import _plugin_default_lanes; "
                "from pathlib import Path; "
                "assert PROMPTS_DIR.joinpath('impl.md').is_file(); "
                "assert ROUTING_PATH.is_file(); load_routing(); "
                "assert Path(_plugin_default_lanes()).is_file(); "
                "from orch.analysis_toolchain import DEFAULT_MANIFEST, load_manifest; "
                "from orch.variant_rules import BASELINE_RULES, resolve_rule_corpus; "
                "assert load_manifest(DEFAULT_MANIFEST).platforms; "
                "assert resolve_rule_corpus(Path('.')); "
                "assert BASELINE_RULES.joinpath('manifest.json').is_file()"
            ),
        ],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(extracted)},
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert probe.returncode == 0, probe.stderr
    sdists = list(out_dir.glob("*.tar.gz"))
    assert len(sdists) == 1
    with tarfile.open(sdists[0], "r:gz") as sdist:
        source_members = {
            name.partition("/")[2]
            for name in sdist.getnames()
            if "/" in name
        }
    assert {
        "orch/cli.py",
        "orch/launcher.py",
        "scripts/corch-launcher.sh.tmpl",
        ".claude-plugin/runtime.json",
    } <= source_members
    assert not any(
        member == ".serena" or member.startswith(".serena/")
        for member in source_members
    )


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ("missing-runtime", "orch/config_contract.py"),
        ("developer-state", "developer/private state"),
        ("invalid-skill", "invalid skill YAML"),
        ("missing-reference", "missing skill reference"),
        ("retired-surface", "retired surface"),
        ("retired-prompt", "retired surface"),
        ("readme-version", "README must not hardcode"),
    ],
)
def test_archive_validator_rejects_package_contract_breaks(
    tmp_path: Path, mutation: str, message: str
) -> None:
    archive = _copy_archive_candidate(tmp_path / mutation)
    if mutation == "missing-runtime":
        (archive / "orch" / "config_contract.py").unlink()
    elif mutation == "developer-state":
        private = archive / ".venv" / "private.txt"
        private.parent.mkdir()
        private.write_text("must not ship\n", encoding="utf-8")
    elif mutation == "invalid-skill":
        skill = archive / "skills" / "orch-master" / "SKILL.md"
        skill.write_text(
            skill.read_text(encoding="utf-8").replace(
                'description: "Operate an orch DAG:',
                "description: [unterminated",
                1,
            ),
            encoding="utf-8",
        )
    elif mutation == "missing-reference":
        (
            archive
            / "skills"
            / "cmux-orchestrate"
            / "references"
            / "self-steering.md"
        ).unlink()
    elif mutation == "retired-surface":
        readme = archive / "README.md"
        readme.write_text(
            readme.read_text(encoding="utf-8") + "\nUse the retired orch-cli.\n",
            encoding="utf-8",
        )
    elif mutation == "retired-prompt":
        prompt = archive / "prompts" / "impl.md"
        prompt.write_text(
            prompt.read_text(encoding="utf-8")
            + "\nRun the retired orch-cli before implementation.\n",
            encoding="utf-8",
        )
    else:
        readme = archive / "README.md"
        readme.write_text(
            readme.read_text(encoding="utf-8")
            + "\nRelease 9.9.9 requires Python 3.12.\n",
            encoding="utf-8",
        )

    completed = _run_archive_validator(archive)
    assert completed.returncode != 0
    assert message in completed.stderr


def test_ci_checks_lock_before_sync_and_uses_the_complete_push_range() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")
    assert "uv lock --check" in workflow
    assert workflow.index("uv lock --check") < workflow.index("uv sync --frozen")
    assert "${{ github.event.before }}" in workflow
    assert "0000000000000000000000000000000000000000" in workflow
    assert 'base="$PUSH_BASE"' in workflow
    assert 'base="origin/$PR_BASE_REF"' in workflow
    assert 'base="origin/master"' in workflow
    assert 'root=$(git rev-list --max-parents=0 HEAD)' in workflow
    assert 'base="HEAD^"' not in workflow
    assert "github.ref_type == 'tag'" in workflow
    assert '--release-tag "$TAG_NAME"' in workflow
    assert '--previous-tag-oid "$PUSH_BASE"' in workflow
    assert workflow.count('if [ "$EVENT_NAME" = "pull_request" ]') == 1
    assert "Resolve comparison base once" in workflow
    assert "steps.comparison.outputs.base" in workflow
    assert "Exercise a real clean bootstrap and first SessionStart" in workflow
    assert 'plugin_data=$(mktemp -d)' in workflow
    assert "scripts/bootstrap-venv.sh" in workflow
    assert 'env_dir=$(scripts/bootstrap-venv.sh --env-dir)' in workflow
    assert '"$env_dir/bin/python" -P' in workflow
    assert "scripts/session-start.sh" in workflow
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "uv lock --check" in readme


def test_ci_hardens_every_interpreter_ancestor() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")
    assert 'anchor="$interpreter"' in workflow
    assert 'while [ "$anchor" != "/" ]; do' in workflow
    assert 'sudo chmod go-w "$anchor"' in workflow
    assert 'anchor=$(dirname "$anchor")' in workflow


def test_release_tag_push_rejects_force_moves_and_wrong_names(tmp_path: Path) -> None:
    source = _copy_archive_candidate(tmp_path / "tag-push")
    subprocess.run(["git", "init", "-q"], cwd=source, check=True)
    subprocess.run(
        ["git", "config", "user.name", "Package Test"], cwd=source, check=True
    )
    subprocess.run(
        ["git", "config", "user.email", "package-test@example.invalid"],
        cwd=source,
        check=True,
    )
    subprocess.run(["git", "add", "-A"], cwd=source, check=True)
    subprocess.run(["git", "commit", "-qm", "candidate"], cwd=source, check=True)

    def run(tag_name: str, previous: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                str(source / "scripts" / "validate-plugin-package.py"),
                "--source",
                str(source),
                "--release-tag",
                tag_name,
                "--previous-tag-oid",
                previous,
            ],
            cwd=source,
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )

    created = run("v0.10.12", "0" * 40)
    assert created.returncode == 0, created.stderr
    moved = run("v0.10.12", "a" * 40)
    assert moved.returncode != 0
    assert "cannot move" in moved.stderr
    wrong = run("v9.9.9", "0" * 40)
    assert wrong.returncode != 0
    assert "canonical version" in wrong.stderr


@pytest.mark.parametrize("tag_name", ["0.10.12", "v0.10.12"])
def test_existing_release_tag_is_an_immutable_package_baseline(
    tmp_path: Path, tag_name: str,
) -> None:
    source = _copy_archive_candidate(tmp_path / "release-tag")
    subprocess.run(["git", "init", "-q"], cwd=source, check=True)
    subprocess.run(
        ["git", "config", "user.name", "Package Test"], cwd=source, check=True
    )
    subprocess.run(
        ["git", "config", "user.email", "package-test@example.invalid"],
        cwd=source,
        check=True,
    )
    subprocess.run(["git", "add", "-A"], cwd=source, check=True)
    subprocess.run(
        ["git", "commit", "-qm", "released package"], cwd=source, check=True
    )
    subprocess.run(["git", "tag", tag_name], cwd=source, check=True)

    pristine = subprocess.run(
        [
            sys.executable,
            str(source / "scripts" / "validate-plugin-package.py"),
            "--source",
            str(source),
        ],
        cwd=source,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert pristine.returncode == 0, pristine.stderr

    untracked = source / "prompts" / "unreleased.md"
    untracked.write_text("Non-ignored package addition.\n", encoding="utf-8")
    added = subprocess.run(
        [
            sys.executable,
            str(source / "scripts" / "validate-plugin-package.py"),
            "--source",
            str(source),
        ],
        cwd=source,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert added.returncode != 0
    assert "immutable release tag" in added.stderr
    assert "prompts/unreleased.md: added" in added.stderr
    untracked.unlink()

    readme = source / "README.md"
    readme.write_text(
        readme.read_text(encoding="utf-8") + "\nDivergent release bytes.\n",
        encoding="utf-8",
    )
    readme.chmod(0o755)
    divergent = subprocess.run(
        [
            sys.executable,
            str(source / "scripts" / "validate-plugin-package.py"),
            "--source",
            str(source),
        ],
        cwd=source,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert divergent.returncode != 0
    assert "immutable release tag" in divergent.stderr
    assert "README.md" in divergent.stderr
    assert "bytes" in divergent.stderr
    assert "mode" in divergent.stderr


def test_live_git_version_gate_requires_a_canonical_bump_for_package_changes(
    tmp_path: Path,
) -> None:
    source = _copy_archive_candidate(tmp_path / "version-gate")
    subprocess.run(["git", "init", "-q"], cwd=source, check=True)
    subprocess.run(
        ["git", "config", "user.name", "Package Test"], cwd=source, check=True
    )
    subprocess.run(
        ["git", "config", "user.email", "package-test@example.invalid"],
        cwd=source,
        check=True,
    )
    subprocess.run(["git", "add", "-A"], cwd=source, check=True)
    subprocess.run(
        ["git", "commit", "-qm", "base package"], cwd=source, check=True
    )
    base = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=source,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()

    readme = source / "README.md"
    readme.write_text(
        readme.read_text(encoding="utf-8") + "\nPackage behavior changed.\n",
        encoding="utf-8",
    )
    unchanged = subprocess.run(
        [
            sys.executable,
            str(source / "scripts" / "validate-plugin-package.py"),
            "--source",
            str(source),
            "--base-ref",
            base,
        ],
        cwd=source,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert unchanged.returncode != 0
    assert "without a canonical version change" in unchanged.stderr

    for relative in (
        "orch/__about__.py",
        ".claude-plugin/plugin.json",
        ".claude-plugin/marketplace.json",
    ):
        path = source / relative
        path.write_text(
            path.read_text(encoding="utf-8").replace("0.10.12", "0.4.2"),
            encoding="utf-8",
        )
    subprocess.run(
        [
            sys.executable,
            str(source / "scripts" / "generate-runtime-inventory.py"),
            "--root",
            str(source),
        ],
        cwd=source,
        check=True,
    )
    bumped = subprocess.run(
        [
            sys.executable,
            str(source / "scripts" / "validate-plugin-package.py"),
            "--source",
            str(source),
            "--base-ref",
            base,
        ],
        cwd=source,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert bumped.returncode == 0, bumped.stderr


def test_version_gate_discovers_legacy_pyproject_version_at_merge_base(
    tmp_path: Path,
) -> None:
    source = _copy_archive_candidate(tmp_path / "legacy-version-gate")
    current_pyproject = (source / "pyproject.toml").read_text(encoding="utf-8")
    current_about = (source / "orch" / "__about__.py").read_text(encoding="utf-8")
    current_plugin = (
        source / ".claude-plugin" / "plugin.json"
    ).read_text(encoding="utf-8")

    (source / "pyproject.toml").write_text(
        current_pyproject.replace('dynamic = ["version"]', 'version = "0.1.0"'),
        encoding="utf-8",
    )
    (source / "orch" / "__about__.py").unlink()
    (source / ".claude-plugin" / "plugin.json").unlink()
    subprocess.run(["git", "init", "-q"], cwd=source, check=True)
    subprocess.run(
        ["git", "config", "user.name", "Package Test"], cwd=source, check=True
    )
    subprocess.run(
        ["git", "config", "user.email", "package-test@example.invalid"],
        cwd=source,
        check=True,
    )
    subprocess.run(["git", "add", "-A"], cwd=source, check=True)
    subprocess.run(
        ["git", "commit", "-qm", "legacy package"], cwd=source, check=True
    )
    base = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=source,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()

    (source / "pyproject.toml").write_text(current_pyproject, encoding="utf-8")
    (source / "orch" / "__about__.py").write_text(current_about, encoding="utf-8")
    (source / ".claude-plugin" / "plugin.json").write_text(
        current_plugin, encoding="utf-8"
    )
    completed = subprocess.run(
        [
            sys.executable,
            str(source / "scripts" / "validate-plugin-package.py"),
            "--source",
            str(source),
            "--base-ref",
            base,
        ],
        cwd=source,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert completed.returncode == 0, completed.stderr


@pytest.mark.parametrize(
    ("subcommand", "options"),
    [
        ("discover", ("workspaces", "--replace")),
        ("sweep", ("--orch-store", "--reconcile")),
        ("monitor", ("--orch-store", "--interval", "--once")),
        ("read", ("lane", "-n")),
        (
            "send",
            (
                "--lanes",
                "--prompt-file",
                "--node",
                "--orch-store",
                "--stage",
                "--snapshot",
            ),
        ),
        ("send-each", ("spec", "--orch-store", "--stage", "--snapshot")),
        ("notify", ("--lanes", "--prompt-file")),
        ("interrupt", ("--lanes",)),
    ],
)
def test_documented_fleet_options_are_on_the_installed_surface(
    subcommand: str, options: tuple[str, ...]
) -> None:
    completed = subprocess.run(
        [str(ROOT / "bin" / "cmux-fleet"), subcommand, "--help"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert completed.returncode == 0, completed.stderr
    for option in options:
        assert option in completed.stdout


def test_dag_dispatch_examples_carry_the_persisted_frontier_snapshot() -> None:
    paths = [
        MASTER_SKILL,
        REFERENCE_DIR / "self-steering.md",
        REFERENCE_DIR / "fleet-operations.md",
        REFERENCE_DIR / "handoff-and-review.md",
    ]
    for path in paths:
        text = path.read_text(encoding="utf-8")
        blocks = re.findall(
            r"^```sh\n(.*?)^```$", text, flags=re.DOTALL | re.MULTILINE
        )
        dag_dispatches = [
            block
            for block in blocks
            if "cmux-fleet send" in block and "--orch-store" in block
        ]
        assert dag_dispatches, path
        assert all("--snapshot" in block for block in dag_dispatches), path
