"""Durable, non-shadowing defect-class guards for variant analysis."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path
from typing import Any, Callable, Literal

from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict, Field, model_validator

from orch.analysis_toolchain import AnalysisToolchainError, toolchain_status
from orch.schema import OrchError


RULE_MANIFEST_VERSION = 1
_SOURCE_RULES = Path(__file__).resolve().parents[1] / "variant-rules"
_WHEEL_RULES = Path(__file__).resolve().parent / "_runtime" / "variant-rules"
BASELINE_RULES = _SOURCE_RULES if _SOURCE_RULES.is_dir() else _WHEEL_RULES
OVERLAY_DIRECTORY = Path(".orchestration/variant-analysis")
OVERLAY_MANIFEST = OVERLAY_DIRECTORY / "manifest.json"
_RULE_ID = re.compile(r"^[a-z][a-z0-9]*(?:[.-][a-z0-9]+)+$")


class VariantRuleError(OrchError):
    """A rule corpus is invalid, incomplete, or fails its fixtures."""


class QueryPacket(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    serena: tuple[str, ...] = Field(min_length=1)
    ripgrep: tuple[str, ...] = Field(min_length=1)
    ast_grep: tuple[str, ...] = Field(min_length=1)
    opengrep: tuple[str, ...] = Field(min_length=1)


class Guard(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    engine: Literal["opengrep", "ast-grep", "ripgrep", "repo-test"]
    languages: tuple[str, ...] = Field(min_length=1)
    mechanism: str = Field(min_length=8)
    status: Literal["active", "retired"] = "active"
    opengrep_expressible: bool
    inexpressible_rationale: str | None = None
    rule_paths: tuple[str, ...] = Field(default=())
    positive_fixtures: tuple[str, ...] = Field(min_length=1)
    near_negative_fixtures: tuple[str, ...] = Field(min_length=1)
    repo_test: tuple[str, ...] | None = None
    promotion_origin: str = Field(min_length=1)
    queries: QueryPacket

    @model_validator(mode="after")
    def validate_engine_contract(self) -> "Guard":
        if not _RULE_ID.fullmatch(self.id):
            raise ValueError(f"invalid namespaced rule id: {self.id!r}")
        if self.opengrep_expressible:
            if self.engine != "opengrep":
                raise ValueError("OpenGrep-expressible guards must select opengrep")
            if self.inexpressible_rationale is not None:
                raise ValueError("expressible guard cannot have an inexpressible rationale")
        elif not self.inexpressible_rationale or not self.inexpressible_rationale.strip():
            raise ValueError("inexpressible guard requires a non-empty rationale")
        if self.engine == "repo-test":
            if not self.repo_test:
                raise ValueError("repo-test guard requires a non-empty argv array")
        elif self.repo_test is not None:
            raise ValueError("repo_test is only valid for the repo-test engine")
        if self.engine in {"opengrep", "ast-grep"} and not self.rule_paths:
            raise ValueError(f"{self.engine} guard requires rule_paths")
        return self


class RuleManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1]
    pack: Literal["baseline", "project"]
    rules: tuple[Guard, ...] = ()

    @model_validator(mode="after")
    def unique_ids(self) -> "RuleManifest":
        if self.pack == "baseline" and not self.rules:
            raise ValueError("baseline manifest must contain at least one rule")
        ids = [rule.id for rule in self.rules]
        if len(ids) != len(set(ids)):
            raise ValueError("rule ids must be unique within a manifest")
        return self


def initialize_overlay(project_root: Path) -> Path:
    """Create an empty project-owned pack without overwriting existing content."""
    from orch.private_files import atomic_write_text

    root = project_root.resolve()
    orchestration = root / ".orchestration"
    directory = root / OVERLAY_DIRECTORY
    target = root / OVERLAY_MANIFEST
    if orchestration.is_symlink() or directory.is_symlink() or target.is_symlink():
        raise VariantRuleError("project overlay path must not traverse a symlink")
    if target.exists():
        _load_manifest(target)
        return target
    directory.mkdir(parents=True, exist_ok=True)
    payload = {"schema_version": 1, "pack": "project", "rules": []}
    atomic_write_text(target, json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return target


def variant_rule_manifest_schema() -> dict[str, Any]:
    schema = RuleManifest.model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["$id"] = "https://cmux-orchestrate.dev/schemas/variant-rule-manifest.schema.json"
    return schema


def _load_manifest(path: Path) -> RuleManifest:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise VariantRuleError(f"cannot read variant rule manifest {path}: {exc}") from exc
    try:
        Draft202012Validator(variant_rule_manifest_schema()).validate(raw)
        return RuleManifest.model_validate(raw)
    except Exception as exc:
        raise VariantRuleError(f"invalid variant rule manifest {path}: {exc}") from exc


def _safe_file(root: Path, relative: str, *, label: str) -> Path:
    candidate = Path(relative)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise VariantRuleError(f"{label} must be a relative confined path: {relative}")
    current = root
    for part in candidate.parts:
        current /= part
        if current.is_symlink():
            raise VariantRuleError(f"{label} must not traverse a symlink: {relative}")
    if not current.is_file():
        raise VariantRuleError(f"{label} does not exist: {relative}")
    return current


def _validate_manifest_files(root: Path, manifest: RuleManifest) -> None:
    for guard in manifest.rules:
        paths = (*guard.rule_paths, *guard.positive_fixtures, *guard.near_negative_fixtures)
        for relative in paths:
            _safe_file(root, relative, label=f"guard {guard.id} file")
        # A mandatory OpenGrep search must be a real checked-in rule, not prose.
        for relative in guard.queries.opengrep:
            path = _safe_file(root, relative, label=f"guard {guard.id} OpenGrep query")
            text = path.read_text(encoding="utf-8")
            if "rules:" not in text or "pattern" not in text:
                raise VariantRuleError(
                    f"guard {guard.id} OpenGrep query is not a substantive rule: {relative}"
                )


def resolve_rule_corpus(project_root: Path) -> tuple[tuple[Guard, Path], ...]:
    """Resolve shipped rules plus a project overlay, refusing all shadowing."""
    baseline = _load_manifest(BASELINE_RULES / "manifest.json")
    if baseline.pack != "baseline":
        raise VariantRuleError("shipped manifest must declare pack=baseline")
    _validate_manifest_files(BASELINE_RULES, baseline)
    resolved: list[tuple[Guard, Path]] = [(rule, BASELINE_RULES) for rule in baseline.rules]

    overlay_path = project_root.resolve() / OVERLAY_MANIFEST
    if overlay_path.exists():
        overlay = _load_manifest(overlay_path)
        if overlay.pack != "project":
            raise VariantRuleError("project overlay must declare pack=project")
        _validate_manifest_files(overlay_path.parent, overlay)
        baseline_ids = {rule.id for rule in baseline.rules}
        for rule in overlay.rules:
            if not rule.id.startswith("project."):
                raise VariantRuleError(f"project rule id must start with 'project.': {rule.id}")
            if rule.id in baseline_ids:
                raise VariantRuleError(f"project rule shadows shipped rule: {rule.id}")
            resolved.append((rule, overlay_path.parent))
    ids = [rule.id for rule, _ in resolved]
    if len(ids) != len(set(ids)):
        raise VariantRuleError("duplicate rule id across baseline and project overlay")
    return tuple(resolved)


def corpus_digest(project_root: Path) -> str:
    digest = hashlib.sha256()
    for guard, root in sorted(resolve_rule_corpus(project_root), key=lambda item: item[0].id):
        digest.update(guard.model_dump_json(exclude_none=True).encode())
        for relative in sorted({*guard.rule_paths, *guard.positive_fixtures, *guard.near_negative_fixtures}):
            digest.update(relative.encode())
            digest.update(_safe_file(root, relative, label=guard.id).read_bytes())
    return digest.hexdigest()


def guard_packet(project_root: Path, guard_ids: tuple[str, ...]) -> dict[str, Any]:
    """Return class-level evidence suitable for binding at implementation completion."""
    corpus = resolve_rule_corpus(project_root)
    by_id = {rule.id: (rule, root) for rule, root in corpus}
    if not guard_ids:
        raise VariantRuleError("implementation completion requires at least one guard id")
    missing = sorted(set(guard_ids) - set(by_id))
    if missing:
        raise VariantRuleError(f"unknown guard ids: {', '.join(missing)}")
    return {
        "schema_version": 1,
        "corpus_sha256": corpus_digest(project_root),
        "guards": [
            {
                "id": guard_id,
                "engine": by_id[guard_id][0].engine,
                "mechanism": by_id[guard_id][0].mechanism,
                "opengrep_expressible": by_id[guard_id][0].opengrep_expressible,
            }
            for guard_id in sorted(set(guard_ids))
        ],
    }


def committed_guard_packet(
    project_root: Path, guard_ids: tuple[str, ...], *, revision: str = "HEAD"
) -> dict[str, Any]:
    """Bind a packet only when every project-owned guard byte is in the revision."""
    root = project_root.resolve()
    resolved = resolve_rule_corpus(root)
    selected = {rule.id: (rule, owner) for rule, owner in resolved if rule.id in guard_ids}
    packet = guard_packet(root, guard_ids)
    try:
        subject = subprocess.run(
            ["git", "rev-parse", f"{revision}^{{commit}}"], cwd=root,
            text=True, capture_output=True, check=True,
        ).stdout.strip().lower()
    except subprocess.CalledProcessError as exc:
        raise VariantRuleError(f"cannot resolve guard revision {revision!r}") from exc
    overlay_root = root / OVERLAY_DIRECTORY
    for guard_id, (guard, owner) in selected.items():
        if owner.resolve() != overlay_root.resolve():
            continue
        relative_paths = {
            OVERLAY_MANIFEST.as_posix(),
            *[(OVERLAY_DIRECTORY / path).as_posix() for path in (
                *guard.rule_paths,
                *guard.positive_fixtures,
                *guard.near_negative_fixtures,
                *guard.queries.ast_grep,
                *guard.queries.opengrep,
            )],
        }
        for relative in sorted(relative_paths):
            current = root / relative
            shown = subprocess.run(
                ["git", "show", f"{subject}:{relative}"], cwd=root,
                capture_output=True, check=False,
            )
            if shown.returncode or shown.stdout != current.read_bytes():
                raise VariantRuleError(
                    f"guard {guard_id} is not committed byte-for-byte at {subject}: {relative}"
                )
    return {**packet, "subject_revision": subject}


def _run(argv: list[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, cwd=cwd, text=True, capture_output=True, timeout=120, check=False)


def _resolve_executable(name: str) -> Path:
    status = toolchain_status()
    if status.get("state") != "ready":
        raise AnalysisToolchainError(
            status.get("code", "analysis-tools-not-ready"),
            status.get("remediation", "run: orch analysis-tools setup"),
        )
    key = {"ast-grep": "ast-grep", "ripgrep": "ripgrep", "opengrep": "opengrep"}[name]
    return Path(status["tools"][key]["path"])


def test_rule_corpus(
    project_root: Path,
    *,
    executable_resolver: Callable[[str], Path] = _resolve_executable,
    runner: Callable[..., subprocess.CompletedProcess[str]] = _run,
) -> dict[str, Any]:
    """Run each active guard against positive and falsification fixtures."""
    results: list[dict[str, Any]] = []
    corpus = resolve_rule_corpus(project_root)
    try:
        opengrep = executable_resolver("opengrep")
        ast_grep = executable_resolver("ast-grep")
        ripgrep = executable_resolver("ripgrep")
    except AnalysisToolchainError as exc:
        raise VariantRuleError(str(exc)) from exc
    for guard, root in corpus:
        if guard.status == "retired":
            continue
        argv: list[str]
        if guard.engine == "opengrep":
            fixture_parents = sorted({str((root / path).parent) for path in (*guard.positive_fixtures, *guard.near_negative_fixtures)})
            config_root = root / Path(guard.rule_paths[0]).parent
            argv = [str(opengrep), "test", "--config", str(config_root), *fixture_parents]
        elif guard.engine == "ast-grep":
            argv = [str(ast_grep), "scan", "--json=compact", "--rule", str(root / guard.rule_paths[0]), *map(lambda p: str(root / p), (*guard.positive_fixtures, *guard.near_negative_fixtures))]
        elif guard.engine == "ripgrep":
            argv = [str(ripgrep), "--files-with-matches", guard.queries.ripgrep[0], *map(lambda p: str(root / p), guard.positive_fixtures)]
        else:
            assert guard.repo_test is not None
            argv = list(guard.repo_test)
        completed = runner(argv, cwd=project_root)
        if completed.returncode:
            detail = (completed.stderr or completed.stdout).strip()
            raise VariantRuleError(f"guard {guard.id} fixture test failed: {detail}")
        if guard.engine == "opengrep":
            config = str(root / guard.rule_paths[0])
            scans: list[tuple[str, tuple[str, ...], bool]] = [
                ("positive", guard.positive_fixtures, True),
                ("near-negative", guard.near_negative_fixtures, False),
            ]
            for label, fixtures, should_match in scans:
                scan_argv = [
                    str(opengrep), "scan", "--json", "--config", config,
                    *[str(root / path) for path in fixtures],
                ]
                scan = runner(scan_argv, cwd=project_root)
                if scan.returncode:
                    detail = (scan.stderr or scan.stdout).strip()
                    raise VariantRuleError(f"guard {guard.id} {label} scan failed: {detail}")
                try:
                    payload = json.loads(scan.stdout)
                    findings = payload["results"]
                except (json.JSONDecodeError, KeyError, TypeError) as exc:
                    raise VariantRuleError(f"guard {guard.id} emitted invalid OpenGrep JSON") from exc
                matching = [
                    item for item in findings
                    if item.get("check_id") == guard.id
                    or str(item.get("check_id", "")).endswith(f".{guard.id}")
                ]
                if should_match and not matching:
                    raise VariantRuleError(f"guard {guard.id} is vacuous on its positive fixtures")
                if not should_match and matching:
                    raise VariantRuleError(f"guard {guard.id} is noisy on its near-negative fixtures")
        if guard.engine == "ast-grep":
            try:
                findings = json.loads(completed.stdout or "[]")
            except json.JSONDecodeError as exc:
                raise VariantRuleError(f"guard {guard.id} emitted invalid ast-grep JSON") from exc
            matched = {Path(item["file"]).resolve() for item in findings}
            positives = {(root / path).resolve() for path in guard.positive_fixtures}
            negatives = {(root / path).resolve() for path in guard.near_negative_fixtures}
            if not positives <= matched or matched & negatives:
                raise VariantRuleError(f"guard {guard.id} failed positive/near-negative fixture identity")
        results.append({"id": guard.id, "engine": guard.engine, "status": "passed"})
    return {
        "schema_version": 1,
        "corpus_sha256": corpus_digest(project_root),
        "serena_query_count": sum(
            len(guard.queries.serena)
            for guard, _owner in corpus
            if guard.status == "active"
        ),
        "results": results,
    }
