from __future__ import annotations

import json
from pathlib import Path
import subprocess

import pytest
from jsonschema import Draft202012Validator

from orch import cli
from orch.variant_rules import (
    BASELINE_RULES,
    VariantRuleError,
    corpus_digest,
    committed_guard_packet,
    guard_packet,
    initialize_overlay,
    resolve_rule_corpus,
    test_rule_corpus as run_rule_corpus,
    variant_rule_manifest_schema,
)


ROOT = Path(__file__).resolve().parents[2]


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "demo"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


def _overlay(root: Path, *, rule_id: str = "project.demo.dynamic-contract") -> Path:
    directory = root / ".orchestration" / "variant-analysis"
    directory.mkdir(parents=True)
    (directory / "guard_test.py").write_text("assert True\n", encoding="utf-8")
    (directory / "positive.py").write_text("affected = True\n", encoding="utf-8")
    (directory / "near_negative.py").write_text("affected = False\n", encoding="utf-8")
    (directory / "mandatory-opengrep.yml").write_text(
        "rules:\n  - id: project.demo.related-search\n    languages: [python]\n    severity: INFO\n    message: related marker\n    pattern: affected = $VALUE\n",
        encoding="utf-8",
    )
    manifest = {
        "schema_version": 1,
        "pack": "project",
        "rules": [{
            "id": rule_id,
            "engine": "repo-test",
            "languages": ["python"],
            "mechanism": "A runtime transition violates a stateful cross-call invariant.",
            "status": "active",
            "opengrep_expressible": False,
            "inexpressible_rationale": "The invariant depends on values observed across two runtime calls.",
            "rule_paths": [],
            "positive_fixtures": ["positive.py"],
            "near_negative_fixtures": ["near_negative.py"],
            "repo_test": ["python", "guard_test.py"],
            "promotion_origin": "bug-42",
            "queries": {
                "serena": ["trace callers that mutate the runtime state"],
                "ripgrep": ["affected"],
                "ast_grep": ["positive.py"],
                "opengrep": ["mandatory-opengrep.yml"],
            },
        }],
    }
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return directory


def test_active_corpus_schema_files_queries_and_digest_are_closed() -> None:
    schema = variant_rule_manifest_schema()
    Draft202012Validator.check_schema(schema)
    assert json.loads((ROOT / "schemas/variant-rule-manifest.schema.json").read_text()) == schema
    rules = resolve_rule_corpus(ROOT)
    assert [rule.id for rule, _ in rules] == [
        "cmux.python.swallowed-exception",
        "project.orch.control-approval-session-contract",
        "project.orch.operator-request-lifecycle-projection",
        "project.orch.historical-completion-authority",
    ]
    assert len(corpus_digest(ROOT)) == 64
    assert (BASELINE_RULES / rules[0][0].queries.opengrep[0]).is_file()


def test_project_overlay_is_additive_and_supports_dynamic_repo_test(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    _overlay(root)
    rules = resolve_rule_corpus(root)
    dynamic = next(rule for rule, _ in rules if rule.id.startswith("project."))
    assert dynamic.engine == "repo-test"
    assert dynamic.opengrep_expressible is False
    assert dynamic.inexpressible_rationale
    assert dynamic.queries.opengrep
    packet = guard_packet(root, (dynamic.id,))
    assert packet["guards"][0]["id"] == dynamic.id


def test_initialize_overlay_is_non_overwriting_and_resolves(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    path = initialize_overlay(root)
    first = path.read_bytes()
    assert initialize_overlay(root) == path
    assert path.read_bytes() == first
    assert [rule.id for rule, _ in resolve_rule_corpus(root)] == ["cmux.python.swallowed-exception"]


def test_project_guard_packet_requires_exact_committed_bytes(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    directory = _overlay(root)
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-qm", "guard"],
        cwd=root, check=True,
    )
    packet = committed_guard_packet(root, ("project.demo.dynamic-contract",))
    assert len(packet["subject_revision"]) == 40
    (directory / "positive.py").write_text("affected = False\n", encoding="utf-8")
    with pytest.raises(VariantRuleError, match="not committed byte-for-byte"):
        committed_guard_packet(root, ("project.demo.dynamic-contract",))


def test_overlay_rejects_bad_namespace_shadow_and_dummy_opengrep(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    directory = _overlay(root, rule_id="cmux.python.swallowed-exception")
    with pytest.raises(VariantRuleError, match="start with 'project.'"):
        resolve_rule_corpus(root)
    manifest = json.loads((directory / "manifest.json").read_text())
    manifest["rules"][0]["id"] = "project.demo.dynamic-contract"
    (directory / "mandatory-opengrep.yml").write_text("# prose only\n", encoding="utf-8")
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(VariantRuleError, match="not a substantive rule"):
        resolve_rule_corpus(root)


def test_inexpressible_guard_requires_real_rationale_and_repo_test(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    directory = _overlay(root)
    manifest = json.loads((directory / "manifest.json").read_text())
    manifest["rules"][0]["inexpressible_rationale"] = ""
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(VariantRuleError, match="rationale"):
        resolve_rule_corpus(root)


def test_corpus_test_uses_managed_absolute_tools_and_opengrep_test(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    calls: list[list[str]] = []

    def resolver(name: str) -> Path:
        return Path("/managed") / name

    def runner(argv: list[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
        calls.append(argv)
        if "scan" in argv:
            matched = "positive" in " ".join(argv)
            payload = {"results": [{"check_id": "cmux.python.swallowed-exception"}] if matched else []}
            return subprocess.CompletedProcess(argv, 0, json.dumps(payload), "")
        return subprocess.CompletedProcess(argv, 0, "", "")

    result = run_rule_corpus(root, executable_resolver=resolver, runner=runner)
    assert result["results"] == [{"id": "cmux.python.swallowed-exception", "engine": "opengrep", "status": "passed"}]
    assert calls[0][0] == "/managed/opengrep"
    assert calls[0][1] == "test"
    assert "--config" in calls[0]
    assert [call[1] for call in calls] == ["test", "scan", "scan"]


def test_corpus_test_rejects_vacuous_and_noisy_opengrep_rules(tmp_path: Path) -> None:
    root = _repo(tmp_path)

    def resolver(name: str) -> Path:
        return Path("/managed") / name

    def vacuous(argv: list[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
        output = json.dumps({"results": []}) if "scan" in argv else ""
        return subprocess.CompletedProcess(argv, 0, output, "")

    with pytest.raises(VariantRuleError, match="vacuous"):
        run_rule_corpus(root, executable_resolver=resolver, runner=vacuous)

    def noisy(argv: list[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
        output = json.dumps({"results": [{"check_id": "cmux.python.swallowed-exception"}]}) if "scan" in argv else ""
        return subprocess.CompletedProcess(argv, 0, output, "")

    with pytest.raises(VariantRuleError, match="noisy"):
        run_rule_corpus(root, executable_resolver=resolver, runner=noisy)


def test_cli_check_and_guard_packet(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _repo(tmp_path)
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "--allow-empty", "-qm", "initial"],
        cwd=root, check=True,
    )
    assert cli.main(["variant-rules", "check", "--root", str(root), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["rule_ids"] == ["cmux.python.swallowed-exception"]
    assert cli.main(["variant-rules", "packet", "--root", str(root), "--guard", "cmux.python.swallowed-exception"]) == 0
    assert json.loads(capsys.readouterr().out)["guards"][0]["engine"] == "opengrep"
