"""Exact-tree, four-mode variant analysis draft and immutable sealing."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
from typing import Any, Callable
from typing import Literal

from pydantic import BaseModel, ConfigDict

from orch.analysis_toolchain import toolchain_status
from orch.lifecycle import DEAD_STATES, UNKNOWN_INCOMPLETE, project_lifecycle
from orch.private_files import atomic_write_text
from orch.runtime_attestation import sha256_bytes, sha256_file
from orch.serena_mcp_proxy import lease_nonce, lease_receipt_path, validate_live_receipt
from orch.store import Store
from orch.variant_rules import resolve_rule_corpus, test_rule_corpus


class VariantAnalysisError(RuntimeError):
    pass


Runner = Callable[..., subprocess.CompletedProcess[str]]
_DISPOSITIONS = frozenset(
    {"affected-fixed", "affected-unfixed", "false-positive", "retained-owned"}
)
_TOOLS = ("serena", "ripgrep", "ast-grep", "opengrep")


class SealedReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1]
    state: Literal["sealed"]
    status: Literal["approve", "findings", "analysis-blocked"]
    node: str
    lease_id: str
    reviewer_lease_id: str
    implementation_lease_id: str
    launch_id: str
    epoch: int
    revision: str
    root: str
    inventory: list[str]
    inventory_sha256: str
    corpus_sha256: str
    rule_tests: dict[str, Any]
    toolchain_fingerprint: str
    tool_paths: dict[str, str]
    registration_generation: int
    serena_query: dict[str, Any]
    coverage: dict[str, Any]
    errors: list[dict[str, Any]]
    skips: list[dict[str, Any]]
    runs: dict[str, Any]
    findings: dict[str, Any]
    dispositions: dict[str, Any]
    report_sha256: str | None = None
    evidence_path: str | None = None


# Kept as a private compatibility seam for focused report-fixture tests.
_sha_bytes = sha256_bytes


def _git(root: Path, *args: str, binary: bool = False) -> bytes | str:
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, check=False)
    if result.returncode:
        raise VariantAnalysisError(
            (result.stderr or result.stdout).decode(errors="replace")
        )
    return result.stdout if binary else result.stdout.decode().strip()


def _draft_path(store: Store, lease_id: str) -> Path:
    return store.root / "variant-analysis-drafts" / f"{lease_id}.json"


def _read(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise VariantAnalysisError(f"draft-invalid: {exc}") from exc


def _write(path: Path, payload: dict[str, Any]) -> None:
    atomic_write_text(
        path, json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n"
    )


def _private_directories(path: Path, *, base: Path) -> None:
    current = base
    for part in path.relative_to(base).parts:
        current /= part
        current.mkdir(mode=0o700, exist_ok=True)
        os.chmod(current, 0o700)


def _tree_inventory(root: Path, *, prefix: str = "") -> list[str]:
    raw = _git(root, "ls-tree", "-r", "-z", "HEAD", binary=True)
    assert isinstance(raw, bytes)
    paths: list[str] = []
    for item in raw.split(b"\0"):
        if not item:
            continue
        metadata, raw_path = item.split(b"\t", 1)
        mode, kind, oid = metadata.decode().split()
        relative = raw_path.decode()
        if kind == "commit" or mode == "160000":
            submodule = root / relative
            if (
                not submodule.is_dir()
                or str(_git(submodule, "rev-parse", "HEAD")).lower() != oid.lower()
            ):
                raise VariantAnalysisError(
                    f"submodule-object-unavailable: {relative}@{oid}"
                )
            members = _tree_inventory(submodule, prefix=f"{prefix}{relative}/")
            if not members:
                raise VariantAnalysisError(f"submodule-inventory-empty: {relative}")
            paths.extend(members)
        else:
            paths.append(f"{prefix}{relative}")
    return paths


def _inventory(root: Path) -> tuple[list[str], str]:
    paths = _tree_inventory(root)
    paths.sort()
    if not paths:
        raise VariantAnalysisError("inventory-empty")
    return paths, _sha_bytes(b"\0".join(path.encode() for path in paths))


def _scope_skips(root: Path, inventory: list[str]) -> list[dict[str, Any]]:
    skips = []
    for relative in inventory:
        path = root / relative
        if path.is_symlink():
            skips.append(
                {
                    "path": relative,
                    "reason": "tracked-symlink-not-followed",
                    "explained": True,
                }
            )
            continue
        try:
            with path.open("rb") as stream:
                if b"\0" in stream.read(8192):
                    skips.append(
                        {
                            "path": relative,
                            "reason": "tracked-binary-non-source",
                            "explained": True,
                        }
                    )
        except OSError as exc:
            raise VariantAnalysisError(
                f"inventory-path-unreadable: {relative}: {exc}"
            ) from exc
    return skips


def prepare(
    store: Store,
    *,
    node: str,
    lease_id: str,
    root: Path,
    revision: str,
    launch_id: str,
    registration_generation: int,
    epoch: int,
    implementation_lease_id: str,
) -> dict[str, Any]:
    root = root.resolve(strict=True)
    actual = str(_git(root, "rev-parse", "HEAD")).lower()
    if actual != revision.lower():
        raise VariantAnalysisError("subject-revision-mismatch")
    if _git(root, "status", "--porcelain", "--untracked-files=all"):
        raise VariantAnalysisError("review-checkout-dirty")
    paths, inventory_sha = _inventory(root)
    skips = _scope_skips(root, paths)
    rules = test_rule_corpus(root)
    receipt = lease_receipt_path(store.root, lease_id)
    validate_live_receipt(
        receipt,
        {
            "ORCH_LEASE_ID": lease_id,
            "ORCH_SERENA_NONCE": lease_nonce(lease_id, launch_id),
            "ORCH_SUBJECT_REVISION": revision.lower(),
            "ORCH_ANALYSIS_ROOT": str(root),
            "ORCH_SERENA_REGISTRATION_GENERATION": str(registration_generation),
            "ORCH_SERENA_RECEIPT": str(receipt),
        },
    )
    receipt_payload = json.loads(receipt.read_text(encoding="utf-8"))
    calls = receipt_payload.get("calls", [receipt_payload])
    meaningful_tools = {
        "find_symbol",
        "find_referencing_symbols",
        "search_for_pattern",
        "get_symbols_overview",
    }
    if len(calls) < rules.get("serena_query_count", 1):
        raise VariantAnalysisError("serena-query-coverage-incomplete")
    if any(call.get("tool") not in meaningful_tools for call in calls):
        raise VariantAnalysisError("serena-query-not-meaningful")
    empty_arguments = {_sha_bytes(b"null"), _sha_bytes(b"{}")}
    if any(call.get("arguments_sha256") in {None, *empty_arguments} for call in calls):
        raise VariantAnalysisError("serena-query-arguments-missing")
    status = toolchain_status()
    if status.get("state") != "ready" or set(status.get("tools", {})) != set(_TOOLS):
        raise VariantAnalysisError("analysis-toolchain-not-ready")
    payload = {
        "schema_version": 1,
        "state": "prepared",
        "node": node,
        "lease_id": lease_id,
        "launch_id": launch_id,
        "revision": revision.lower(),
        "reviewer_lease_id": lease_id,
        "implementation_lease_id": implementation_lease_id,
        "epoch": epoch,
        "root": str(root),
        "inventory": paths,
        "inventory_sha256": inventory_sha,
        "corpus_sha256": rules["corpus_sha256"],
        "rule_tests": rules,
        "toolchain_fingerprint": status["fingerprint"],
        "tool_paths": {name: status["tools"][name]["path"] for name in _TOOLS},
        "registration_generation": registration_generation,
        "serena_query": {
            "calls": calls,
            "required_query_count": rules.get("serena_query_count", 1),
            "receipt_sha256": _sha_bytes(receipt.read_bytes()),
        },
        "coverage": {
            "inventory_selection": "git-ls-tree-r-HEAD",
            "tracked_inventory_total": len(paths),
            "scanned_inventory_total": 0,
            "output_truncated": False,
            "complete": False,
        },
        "errors": [],
        "skips": skips,
        "runs": {},
        "findings": {},
        "dispositions": {},
    }
    _write(_draft_path(store, lease_id), payload)
    return payload


def _finding(
    tool: str, path: str, line: int, rule: str, message: str
) -> tuple[str, dict]:
    stable = _sha_bytes(f"{path}\0{line}\0{rule}".encode())[:24]
    return stable, {
        "id": stable,
        "path": path,
        "line": line,
        "rule": rule,
        "provenance": [{"tool": tool, "message": message}],
    }


def _repo_relative(root: Path, candidate: str) -> str:
    path = Path(candidate)
    resolved = path.resolve() if path.is_absolute() else (root / path).resolve()
    if not resolved.is_relative_to(root):
        raise VariantAnalysisError(f"scanner-path-escape: {candidate}")
    relative = resolved.relative_to(root).as_posix()
    if relative == ".git" or relative.startswith(".git/"):
        raise VariantAnalysisError("scanner-returned-git-metadata")
    return relative


def _merge_finding(findings: dict[str, dict], finding_id: str, value: dict) -> None:
    current = findings.get(finding_id)
    if current is None:
        findings[finding_id] = value
        return
    provenance = current["provenance"]
    for item in value["provenance"]:
        if item not in provenance:
            provenance.append(item)


def _run(
    runner: Runner, argv: list[str], root: Path
) -> subprocess.CompletedProcess[str]:
    return runner(
        argv, cwd=root, capture_output=True, text=True, timeout=300, check=False
    )


def _validate_prepared_toolchain(draft: dict[str, Any]) -> None:
    status = toolchain_status()
    current_paths = {
        name: status.get("tools", {}).get(name, {}).get("path") for name in _TOOLS
    }
    if (
        status.get("state") != "ready"
        or status.get("fingerprint") != draft["toolchain_fingerprint"]
        or current_paths != draft["tool_paths"]
    ):
        raise VariantAnalysisError("analysis-toolchain-changed")


def _path_batches(
    paths: list[str], *, max_entries: int = 256, max_bytes: int = 48 * 1024
) -> tuple[tuple[str, ...], ...]:
    """Bound exact target argv below conservative cross-platform ARG_MAX limits."""
    batches: list[tuple[str, ...]] = []
    current: list[str] = []
    current_bytes = 0
    for path in paths:
        encoded_size = len(os.fsencode(path)) + 1
        if encoded_size > max_bytes:
            raise VariantAnalysisError(f"inventory-path-too-long: {path}")
        if current and (
            len(current) >= max_entries or current_bytes + encoded_size > max_bytes
        ):
            batches.append(tuple(current))
            current = []
            current_bytes = 0
        current.append(path)
        current_bytes += encoded_size
    if current:
        batches.append(tuple(current))
    return tuple(batches)


def _opengrep_argv(executable: str, query: str, paths: tuple[str, ...]) -> list[str]:
    return [
        executable,
        "scan",
        "--strict",
        "--disable-version-check",
        "--json",
        "--config",
        query,
        *paths,
    ]


def _opengrep_probe_batch(
    runner: Runner,
    *,
    executable: str,
    query: str,
    rule_id: str,
    paths: tuple[str, ...],
    root: Path,
    commands: list[list[str]],
    raw_chunks: list[str],
) -> list[dict[str, Any]]:
    """Return exact incompatible paths, recursively isolating a failed batch."""
    argv = _opengrep_argv(executable, query, paths)
    completed = _run(runner, argv, root)
    commands.append(argv)
    raw_chunks.append(completed.stdout)
    try:
        payload = json.loads(completed.stdout or "{}")
    except json.JSONDecodeError:
        payload = {}
    reported = payload.get("errors") if isinstance(payload, dict) else None
    failed = (
        completed.returncode != 0 or not isinstance(payload, dict) or bool(reported)
    )
    if not failed:
        return []
    if len(paths) > 1:
        midpoint = len(paths) // 2
        return _opengrep_probe_batch(
            runner,
            executable=executable,
            query=query,
            rule_id=rule_id,
            paths=paths[:midpoint],
            root=root,
            commands=commands,
            raw_chunks=raw_chunks,
        ) + _opengrep_probe_batch(
            runner,
            executable=executable,
            query=query,
            rule_id=rule_id,
            paths=paths[midpoint:],
            root=root,
            commands=commands,
            raw_chunks=raw_chunks,
        )
    details = (
        reported
        if isinstance(reported, list) and reported
        else [
            {
                "returncode": completed.returncode,
                "stderr": completed.stderr.strip(),
                "stdout_valid_json": isinstance(payload, dict),
            }
        ]
    )
    return [
        {
            "tool": "opengrep",
            "rule": rule_id,
            "path": paths[0],
            "reason": "partial-or-internal-parse-error",
            "details": details,
        }
    ]


def _preflight_opengrep(
    draft: dict[str, Any],
    *,
    queries: list[tuple[str, str, Path]],
    inventory: list[str],
    root: Path,
    runner: Runner,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Prove every pinned OpenGrep rule can parse the exact scan inventory."""
    commands: list[list[str]] = []
    raw_chunks: list[str] = []
    errors: list[dict[str, Any]] = []
    executable = draft["tool_paths"]["opengrep"]
    batches = _path_batches(inventory)
    for rule_id, query, _owner in queries:
        for batch in batches:
            errors.extend(
                _opengrep_probe_batch(
                    runner,
                    executable=executable,
                    query=query,
                    rule_id=rule_id,
                    paths=batch,
                    root=root,
                    commands=commands,
                    raw_chunks=raw_chunks,
                )
            )
    return (
        {
            "status": "blocked" if errors else "complete",
            "inventory_total": len(inventory),
            "rule_count": len(queries),
            "batch_count": len(batches),
            "command_count": len(commands),
            "raw_sha256": _sha_bytes("".join(raw_chunks).encode()),
        },
        errors,
    )


def run(
    store: Store, *, lease_id: str, runner: Runner = subprocess.run
) -> dict[str, Any]:
    path = _draft_path(store, lease_id)
    draft = _read(path)
    if draft["state"] not in {"prepared", "ran"}:
        raise VariantAnalysisError("draft-state-invalid")
    root = Path(draft["root"])
    if str(_git(root, "rev-parse", "HEAD")).lower() != draft["revision"] or _git(
        root, "status", "--porcelain", "--untracked-files=all"
    ):
        raise VariantAnalysisError("review-tree-changed")
    _validate_prepared_toolchain(draft)
    receipt = lease_receipt_path(store.root, lease_id)
    if sha256_file(receipt) != draft["serena_query"]["receipt_sha256"]:
        raise VariantAnalysisError("serena-evidence-changed")
    raw_root = store.root / "evidence" / "variant-analysis-raw" / lease_id
    _private_directories(raw_root, base=store.root)
    findings: dict[str, dict] = dict(draft["findings"])
    runs: dict[str, dict] = {}
    corpus = resolve_rule_corpus(root)
    skipped_paths = {item["path"] for item in draft.get("skips", [])}
    scan_inventory = [item for item in draft["inventory"] if item not in skipped_paths]
    if not scan_inventory:
        raise VariantAnalysisError("scan-inventory-empty")
    queries = {
        "ripgrep": [
            (guard.id, query, owner)
            for guard, owner in corpus
            if guard.status == "active"
            for query in guard.queries.ripgrep
        ],
        "ast-grep": [
            (guard.id, str(owner / query), owner)
            for guard, owner in corpus
            if guard.status == "active"
            for query in guard.queries.ast_grep
        ],
        "opengrep": [
            (guard.id, str(owner / query), owner)
            for guard, owner in corpus
            if guard.status == "active"
            for query in guard.queries.opengrep
        ],
    }
    if not queries["opengrep"]:
        raise VariantAnalysisError("opengrep-query-empty")
    preflight, preflight_errors = _preflight_opengrep(
        draft,
        queries=queries["opengrep"],
        inventory=scan_inventory,
        root=root,
        runner=runner,
    )
    draft["coverage"]["opengrep_preflight"] = preflight
    if preflight_errors:
        draft.update({"state": "analysis-blocked", "errors": preflight_errors})
        _write(path, draft)
        failed_paths = ", ".join(sorted({item["path"] for item in preflight_errors}))
        raise VariantAnalysisError(f"opengrep-inventory-incompatible: {failed_paths}")
    for tool in ("ripgrep", "ast-grep", "opengrep"):
        chunks = []
        commands = []
        for rule_id, query, _owner in queries[tool]:
            for target_batch in _path_batches(scan_inventory):
                if tool == "ripgrep":
                    argv = [
                        draft["tool_paths"][tool],
                        "--json",
                        query,
                        "--",
                        *target_batch,
                    ]
                elif tool == "ast-grep":
                    argv = [
                        draft["tool_paths"][tool],
                        "scan",
                        "--json=compact",
                        "--rule",
                        query,
                        *target_batch,
                    ]
                else:
                    argv = _opengrep_argv(
                        draft["tool_paths"][tool], query, target_batch
                    )
                completed = _run(runner, argv, root)
                if completed.returncode not in ({0, 1} if tool == "ripgrep" else {0}):
                    raise VariantAnalysisError(
                        f"{tool}-run-failed: {completed.stderr.strip()}"
                    )
                chunks.append(completed.stdout)
                commands.append(argv)
                try:
                    if tool == "ripgrep":
                        records = [
                            json.loads(line)
                            for line in completed.stdout.splitlines()
                            if line
                        ]
                        matches = [
                            item["data"]
                            for item in records
                            if item.get("type") == "match"
                        ]
                        for item in matches:
                            normalized = _repo_relative(root, item["path"]["text"])
                            fid, value = _finding(
                                tool,
                                normalized,
                                item["line_number"],
                                rule_id,
                                item["lines"]["text"].strip(),
                            )
                            _merge_finding(findings, fid, value)
                    else:
                        payload = json.loads(
                            completed.stdout or ("[]" if tool == "ast-grep" else "{}")
                        )
                        matches = (
                            payload
                            if tool == "ast-grep"
                            else payload.get("results", [])
                        )
                        if tool == "opengrep" and payload.get("errors"):
                            raise VariantAnalysisError("opengrep-reported-errors")
                        for item in matches:
                            result_path = item.get("file") or item.get("path")
                            line = (
                                (
                                    item.get("range", {})
                                    .get("start", {})
                                    .get("line", 0)
                                    + 1
                                )
                                if tool == "ast-grep"
                                else item.get("start", {}).get("line", 1)
                            )
                            message = item.get("text") or item.get("extra", {}).get(
                                "message", rule_id
                            )
                            normalized = _repo_relative(root, str(result_path))
                            fid, value = _finding(
                                tool, normalized, int(line), rule_id, str(message)
                            )
                            _merge_finding(findings, fid, value)
                except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                    raise VariantAnalysisError(f"{tool}-output-invalid") from exc
        if not commands:
            raise VariantAnalysisError(f"{tool}-query-empty")
        raw = "".join(chunks).encode()
        raw_path = raw_root / f"{tool}.json"
        atomic_write_text(raw_path, raw.decode("utf-8"), mode=0o600)
        runs[tool] = {
            "status": "complete",
            "commands": commands,
            "raw_path": str(raw_path),
            "raw_sha256": _sha_bytes(raw),
        }
    for index, call in enumerate(draft["serena_query"]["calls"], start=1):
        finding_id = _sha_bytes(
            f"serena\0{index}\0{call['tool']}\0{call['arguments_sha256']}".encode()
        )[:24]
        _merge_finding(
            findings,
            finding_id,
            {
                "id": finding_id,
                "path": "<serena-semantic-query>",
                "line": index,
                "rule": "serena.semantic-query",
                "provenance": [
                    {
                        "tool": "serena",
                        "message": (
                            f"{call['tool']} result {call['result_sha256']} requires "
                            "reviewer disposition from the retained raw receipt"
                        ),
                    }
                ],
            },
        )
    runs["serena"] = {
        "status": "complete",
        "raw_path": str(receipt),
        "raw_sha256": sha256_file(receipt),
    }
    draft.update({"state": "ran", "runs": runs, "findings": findings})
    draft["coverage"] = {
        "inventory_selection": "git-ls-tree-r-HEAD",
        "tracked_inventory_total": len(draft["inventory"]),
        "scanned_inventory_total": len(scan_inventory),
        "output_truncated": False,
        "complete": True,
        "opengrep_preflight": preflight,
    }
    _write(path, draft)
    return draft


def disposition(
    store: Store,
    *,
    lease_id: str,
    finding_id: str,
    value: str,
    rationale: str,
    owner_node: str | None = None,
) -> dict[str, Any]:
    if value not in _DISPOSITIONS or not rationale.strip():
        raise VariantAnalysisError("disposition-invalid")
    path = _draft_path(store, lease_id)
    draft = _read(path)
    if finding_id not in draft["findings"]:
        raise VariantAnalysisError("finding-unknown")
    record: dict[str, Any] = {"value": value, "rationale": rationale}
    if value == "retained-owned":
        if not owner_node:
            raise VariantAnalysisError("retained-live-owner-required")
        graph = store._read_graph()
        if owner_node not in graph["nodes"]:
            raise VariantAnalysisError("retained-live-owner-unknown")
        if not any(
            edge["src"] == draft["node"] and edge["dst"] == owner_node
            for edge in graph["edges"]
        ):
            raise VariantAnalysisError("retained-live-owner-edge-missing")
        owner_state = project_lifecycle(store.project_node(owner_node).events).state
        if owner_state is UNKNOWN_INCOMPLETE or owner_state in DEAD_STATES:
            raise VariantAnalysisError("retained-live-owner-not-active")
        record["owner_node"] = owner_node
    elif owner_node is not None:
        raise VariantAnalysisError("owner-node-only-valid-for-retained-owned")
    draft["dispositions"][finding_id] = record
    _write(path, draft)
    return draft


def seal(store: Store, *, lease_id: str) -> dict[str, Any]:
    draft_path = _draft_path(store, lease_id)
    draft = _read(draft_path)
    if draft["state"] != "ran" or set(draft["runs"]) != set(_TOOLS):
        raise VariantAnalysisError("runs-incomplete")
    source_root = Path(draft["root"])
    if str(_git(source_root, "rev-parse", "HEAD")).lower() != draft["revision"] or _git(
        source_root, "status", "--porcelain", "--untracked-files=all"
    ):
        raise VariantAnalysisError("review-tree-changed-before-seal")
    inventory, inventory_sha = _inventory(source_root)
    if inventory != draft["inventory"] or inventory_sha != draft["inventory_sha256"]:
        raise VariantAnalysisError("inventory-changed-before-seal")
    if set(draft["findings"]) != set(draft["dispositions"]):
        raise VariantAnalysisError("dispositions-incomplete")
    coverage = draft.get("coverage", {})
    if not coverage.get("complete") or coverage.get(
        "tracked_inventory_total"
    ) != coverage.get("scanned_inventory_total", 0) + len(draft.get("skips", [])):
        raise VariantAnalysisError("coverage-unreconciled")
    if coverage.get("output_truncated", False) is not False:
        raise VariantAnalysisError("coverage-truncation-unknown")
    if draft.get("errors"):
        raise VariantAnalysisError("analysis-errors-present")
    if any(not item.get("explained") for item in draft.get("skips", [])):
        raise VariantAnalysisError("analysis-skips-unreconciled")
    for run_data in draft["runs"].values():
        raw = Path(run_data["raw_path"])
        if not raw.is_file() or sha256_file(raw) != run_data["raw_sha256"]:
            raise VariantAnalysisError("raw-evidence-corrupt")
    source_raw = {tool: Path(data["raw_path"]) for tool, data in draft["runs"].items()}
    status = (
        "findings"
        if any(
            item["value"] == "affected-unfixed"
            for item in draft["dispositions"].values()
        )
        else "approve"
    )
    report = {**draft, "state": "sealed", "status": status}
    for tool, run_data in report["runs"].items():
        run_data["raw_path"] = f"{tool}.raw"
    digest = _sealed_digest(report)
    parent = (
        store.root
        / "evidence"
        / "variant-analysis"
        / str(report["epoch"])
        / report["node"]
        / lease_id
    )
    _private_directories(parent, base=store.root)
    target = parent / digest
    stage = parent / f".{digest}.{os.getpid()}.tmp"
    stage.mkdir(mode=0o700)
    for tool, run_data in report["runs"].items():
        raw = source_raw[tool]
        destination = stage / f"{tool}.raw"
        atomic_write_text(destination, raw.read_text(encoding="utf-8"), mode=0o600)
    report["report_sha256"] = digest
    report["evidence_path"] = str(target)
    try:
        SealedReport.model_validate(report)
    except Exception as exc:
        raise VariantAnalysisError(f"sealed-report-schema-invalid: {exc}") from exc
    _write(stage / "report.json", report)
    os.rename(stage, target)
    directory_fd = os.open(parent, os.O_RDONLY)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)
    return report


def _sealed_digest(report: dict[str, Any]) -> str:
    unsigned = {
        key: value
        for key, value in report.items()
        if key not in {"report_sha256", "evidence_path"}
    }
    return _sha_bytes(
        json.dumps(unsigned, sort_keys=True, separators=(",", ":")).encode()
    )


def validate_sealed_report(
    store_root: Path,
    locator: str,
    expected_sha256: str,
    expected_node: str,
    expected_epoch: int,
    expected_implementation_lease: str,
    expected_reviewer_lease: str,
    expected_subject_revision: str,
    allowed_statuses: set[str],
) -> dict:
    """Replay one closed sealed report and every referenced raw evidence byte."""
    root = store_root.resolve(strict=True)
    candidate = Path(locator)
    candidate = candidate if candidate.is_absolute() else root / candidate
    try:
        resolved = candidate.resolve(strict=True)
    except OSError as exc:
        raise VariantAnalysisError(f"sealed-report-missing: {exc}") from exc
    if not resolved.is_relative_to(root / "evidence" / "variant-analysis"):
        raise VariantAnalysisError("sealed-report-locator-escape")
    report_path = resolved / "report.json" if resolved.is_dir() else resolved
    report = _read(report_path)
    try:
        report = SealedReport.model_validate(report).model_dump(mode="json")
    except Exception as exc:
        raise VariantAnalysisError(f"sealed-report-schema-invalid: {exc}") from exc
    required = {
        "state": "sealed",
        "node": expected_node,
        "epoch": expected_epoch,
        "implementation_lease_id": expected_implementation_lease,
        "reviewer_lease_id": expected_reviewer_lease,
        "revision": expected_subject_revision.lower(),
    }
    for key, expected in required.items():
        if report.get(key) != expected:
            raise VariantAnalysisError(f"sealed-report-binding-mismatch: {key}")
    if report.get("status") not in allowed_statuses:
        raise VariantAnalysisError("sealed-report-status-refused")
    if (
        report.get("report_sha256") != expected_sha256
        or _sealed_digest(report) != expected_sha256
    ):
        raise VariantAnalysisError("sealed-report-digest-mismatch")
    if set(report.get("runs", {})) != set(_TOOLS):
        raise VariantAnalysisError("sealed-report-runs-incomplete")
    if set(report.get("findings", {})) != set(report.get("dispositions", {})):
        raise VariantAnalysisError("sealed-report-dispositions-incomplete")
    evidence_root = report_path.parent
    for tool, run_data in report["runs"].items():
        raw = Path(run_data.get("raw_path", ""))
        raw = evidence_root / raw if not raw.is_absolute() else raw
        try:
            raw = raw.resolve(strict=True)
        except OSError as exc:
            raise VariantAnalysisError(f"sealed-report-raw-missing: {tool}") from exc
        if not raw.is_relative_to(evidence_root) or sha256_file(raw) != run_data.get(
            "raw_sha256"
        ):
            raise VariantAnalysisError(f"sealed-report-raw-corrupt: {tool}")
    return report
