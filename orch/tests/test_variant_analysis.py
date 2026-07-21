from __future__ import annotations

import json
from pathlib import Path
import subprocess
import stat
from types import SimpleNamespace

import pytest

import orch.variant_analysis as va
from orch.graph import add_edge, spawn
from orch.lifecycle import NodeState
from orch.serena_mcp_proxy import lease_nonce, lease_receipt_path, record_tool_receipt
from orch.store import Store


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True
    ).stdout.strip()


def _repo(tmp_path: Path) -> tuple[Path, str]:
    root = tmp_path / "repo"
    root.mkdir(parents=True)
    _git(root, "init")
    _git(root, "config", "user.email", "variant@example.invalid")
    _git(root, "config", "user.name", "Variant")
    (root / "a.py").write_text("print('a')\n")
    _git(root, "add", "a.py")
    _git(root, "commit", "-m", "base")
    return root, _git(root, "rev-parse", "HEAD")


def _store(tmp_path: Path) -> Store:
    return Store.init("project", root_base=tmp_path / "stores")


def test_prepare_binds_exact_clean_git_inventory_and_live_receipt(
    tmp_path, monkeypatch
):
    root, revision = _repo(tmp_path)
    store = _store(tmp_path)
    receipt = lease_receipt_path(store.root, "review-1")
    record_tool_receipt(
        "find_symbol",
        {
            "ORCH_LEASE_ID": "review-1",
            "ORCH_SERENA_NONCE": lease_nonce("review-1", "launch-1"),
            "ORCH_SUBJECT_REVISION": revision,
            "ORCH_ANALYSIS_ROOT": str(root),
            "ORCH_SERENA_REGISTRATION_GENERATION": "2",
            "ORCH_SERENA_RECEIPT": str(receipt),
        },
        arguments={"name_path_pattern": "Target"},
    )
    monkeypatch.setattr(
        va,
        "test_rule_corpus",
        lambda root: {
            "schema_version": 1,
            "corpus_sha256": "c",
            "serena_query_count": 1,
            "results": [{"status": "passed"}],
        },
    )
    monkeypatch.setattr(
        va,
        "toolchain_status",
        lambda: {
            "state": "ready",
            "fingerprint": "tools",
            "tools": {name: {"path": f"/tools/{name}"} for name in va._TOOLS},
        },
    )
    result = va.prepare(
        store,
        node="n1",
        lease_id="review-1",
        root=root,
        revision=revision,
        launch_id="launch-1",
        registration_generation=2,
        epoch=3,
        implementation_lease_id="impl-1",
    )
    assert result["inventory"] == ["a.py"]
    assert result["revision"] == revision
    assert result["state"] == "prepared"


def test_prepare_refuses_dirty_or_wrong_revision(tmp_path, monkeypatch):
    root, revision = _repo(tmp_path)
    (root / "dirty.txt").write_text("x")
    with pytest.raises(va.VariantAnalysisError, match="review-checkout-dirty"):
        va.prepare(
            _store(tmp_path),
            node="n",
            lease_id="r",
            root=root,
            revision=revision,
            launch_id="l",
            registration_generation=1,
            epoch=1,
            implementation_lease_id="i",
        )


def _ran_draft(store: Store, tmp_path: Path, *, disposed: bool = True) -> dict:
    source_root, revision = _repo(tmp_path / "source")
    inventory, inventory_sha = va._inventory(source_root)
    raw_root = tmp_path / "raw"
    raw_root.mkdir()
    runs = {}
    for tool in va._TOOLS:
        raw = raw_root / tool
        raw.write_text(tool)
        runs[tool] = {
            "status": "complete",
            "raw_path": str(raw),
            "raw_sha256": va._sha_bytes(tool.encode()),
        }
    finding = {
        "f1": {
            "id": "f1",
            "tool": "ripgrep",
            "path": "a.py",
            "line": 1,
            "rule": "r",
            "message": "m",
        }
    }
    draft = {
        "schema_version": 1,
        "state": "ran",
        "status": "draft",
        "node": "n1",
        "lease_id": "review-1",
        "reviewer_lease_id": "review-1",
        "implementation_lease_id": "impl-1",
        "launch_id": "launch-1",
        "epoch": 4,
        "revision": revision,
        "root": str(source_root),
        "inventory": inventory,
        "inventory_sha256": inventory_sha,
        "corpus_sha256": "c",
        "rule_tests": {},
        "toolchain_fingerprint": "t",
        "tool_paths": {name: f"/{name}" for name in va._TOOLS},
        "registration_generation": 2,
        "serena_query": {"calls": [], "required_query_count": 1, "receipt_sha256": "r"},
        "coverage": {
            "inventory_selection": "git-ls-tree-r-HEAD",
            "tracked_inventory_total": 1,
            "scanned_inventory_total": 1,
            "output_truncated": False,
            "complete": True,
        },
        "errors": [],
        "skips": [],
        "runs": runs,
        "findings": finding,
        "dispositions": {"f1": {"value": "false-positive", "rationale": "guarded"}}
        if disposed
        else {},
    }
    va._write(va._draft_path(store, "review-1"), draft)
    return draft


def _attest_draft_toolchain(monkeypatch, draft):
    monkeypatch.setattr(
        va,
        "toolchain_status",
        lambda: {
            "state": "ready",
            "fingerprint": draft["toolchain_fingerprint"],
            "tools": {name: {"path": draft["tool_paths"][name]} for name in va._TOOLS},
        },
    )


def test_seal_is_immutable_and_public_validator_replays_raw_hashes(
    tmp_path, monkeypatch
):
    store = _store(tmp_path)
    draft = _ran_draft(store, tmp_path)
    _attest_draft_toolchain(monkeypatch, draft)
    report = va.seal(store, lease_id="review-1")
    replay = va.validate_sealed_report(
        store.root,
        report["evidence_path"],
        report["report_sha256"],
        "n1",
        4,
        "impl-1",
        "review-1",
        report["revision"],
        {"approve"},
    )
    assert replay["status"] == "approve"
    evidence = Path(report["evidence_path"])
    assert stat.S_IMODE(evidence.stat().st_mode) == 0o700
    assert stat.S_IMODE((evidence / "report.json").stat().st_mode) == 0o600
    assert "/4/n1/review-1/" in str(evidence)
    Path(report["evidence_path"], "ripgrep.raw").write_text("tampered")
    with pytest.raises(va.VariantAnalysisError, match="raw-corrupt"):
        va.validate_sealed_report(
            store.root,
            report["evidence_path"],
            report["report_sha256"],
            "n1",
            4,
            "impl-1",
            "review-1",
            report["revision"],
            {"approve"},
        )


def test_seal_refuses_missing_disposition_and_seals_unfixed_as_findings(
    tmp_path, monkeypatch
):
    store = _store(tmp_path)
    draft = _ran_draft(store, tmp_path, disposed=False)
    _attest_draft_toolchain(monkeypatch, draft)
    with pytest.raises(va.VariantAnalysisError, match="dispositions-incomplete"):
        va.seal(store, lease_id="review-1")
    draft = va._read(va._draft_path(store, "review-1"))
    draft["dispositions"] = {
        "f1": {"value": "affected-unfixed", "rationale": "still present"}
    }
    va._write(va._draft_path(store, "review-1"), draft)
    report = va.seal(store, lease_id="review-1")
    assert report["status"] == "findings"
    assert (
        va.validate_sealed_report(
            store.root,
            report["evidence_path"],
            report["report_sha256"],
            "n1",
            4,
            "impl-1",
            "review-1",
            report["revision"],
            {"findings"},
        )["status"]
        == "findings"
    )


def test_run_executes_all_scanners_and_normalizes_stable_findings(
    tmp_path, monkeypatch
):
    root, revision = _repo(tmp_path)
    store = _store(tmp_path)
    receipt = lease_receipt_path(store.root, "review-run")
    receipt.parent.mkdir(parents=True, exist_ok=True)
    receipt.write_text("receipt")
    guard = SimpleNamespace(
        id="project.test.guard",
        status="active",
        queries=SimpleNamespace(
            ripgrep=("danger",), ast_grep=("ast.yml",), opengrep=("open.yml",)
        ),
    )
    monkeypatch.setattr(va, "resolve_rule_corpus", lambda root: ((guard, root),))
    draft = {
        "schema_version": 1,
        "state": "prepared",
        "node": "n",
        "lease_id": "review-run",
        "launch_id": "launch",
        "revision": revision,
        "root": str(root),
        "inventory": ["a.py"],
        "inventory_sha256": "i",
        "corpus_sha256": "c",
        "rule_tests": {},
        "toolchain_fingerprint": "t",
        "registration_generation": 1,
        "serena_query": {
            "calls": [
                {
                    "tool": "find_symbol",
                    "arguments_sha256": "q",
                    "result_sha256": "r",
                    "result": {},
                }
            ],
            "required_query_count": 1,
            "receipt_sha256": va.sha256_file(receipt),
        },
        "coverage": {
            "tracked_inventory_total": 1,
            "scanned_inventory_total": 0,
            "complete": False,
        },
        "errors": [],
        "skips": [],
        "tool_paths": {
            "serena": "/s",
            "ripgrep": "/rg",
            "ast-grep": "/ast",
            "opengrep": "/open",
        },
        "runs": {},
        "findings": {},
        "dispositions": {},
    }
    va._write(va._draft_path(store, "review-run"), draft)

    monkeypatch.setattr(
        va,
        "toolchain_status",
        lambda: {
            "state": "ready",
            "fingerprint": "t",
            "tools": {name: {"path": draft["tool_paths"][name]} for name in va._TOOLS},
        },
    )

    calls = []

    def runner(argv, **kwargs):
        calls.append(argv)
        if argv[0] == "/rg":
            out = (
                json.dumps(
                    {
                        "type": "match",
                        "data": {
                            "path": {"text": "a.py"},
                            "line_number": 1,
                            "lines": {"text": "danger\n"},
                        },
                    }
                )
                + "\n"
            )
        elif argv[0] == "/ast":
            out = "[]"
        else:
            out = '{"results":[]}'
        return subprocess.CompletedProcess(argv, 0, out, "")

    result = va.run(store, lease_id="review-run", runner=runner)
    assert set(result["runs"]) == set(va._TOOLS)
    assert [call[0] for call in calls] == ["/open", "/rg", "/ast", "/open"]
    assert result["coverage"]["opengrep_preflight"] == {
        "status": "complete",
        "inventory_total": 1,
        "rule_count": 1,
        "batch_count": 1,
        "command_count": 1,
        "raw_sha256": va._sha_bytes(b'{"results":[]}'),
    }
    assert len(result["findings"]) == 2
    finding = next(
        item
        for item in result["findings"].values()
        if item["rule"] != "serena.semantic-query"
    )
    assert finding["path"] == "a.py"
    assert finding["provenance"] == [{"tool": "ripgrep", "message": "danger"}]


def test_run_preflights_full_opengrep_inventory_and_names_incompatible_path(
    tmp_path, monkeypatch
):
    root, revision = _repo(tmp_path)
    failing_path = "tct/engine/pipeline/orchestrator.py"
    healthy_path = "tct/engine/pipeline/batch.py"
    for relative in (failing_path, healthy_path):
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("print('x')\n")
    _git(root, "add", ".")
    _git(root, "commit", "-m", "inventory")
    revision = _git(root, "rev-parse", "HEAD")

    store = _store(tmp_path)
    receipt = lease_receipt_path(store.root, "review-preflight")
    receipt.parent.mkdir(parents=True, exist_ok=True)
    receipt.write_text("receipt")
    guard = SimpleNamespace(
        id="project.legacy-retirement-surface",
        status="active",
        queries=SimpleNamespace(
            ripgrep=("danger",), ast_grep=("ast.yml",), opengrep=("open.yml",)
        ),
    )
    monkeypatch.setattr(va, "resolve_rule_corpus", lambda root: ((guard, root),))
    inventory = ["a.py", healthy_path, failing_path]
    draft = {
        "schema_version": 1,
        "state": "prepared",
        "node": "n",
        "lease_id": "review-preflight",
        "launch_id": "launch",
        "revision": revision,
        "root": str(root),
        "inventory": inventory,
        "inventory_sha256": "i",
        "corpus_sha256": "c",
        "rule_tests": {},
        "toolchain_fingerprint": "t",
        "registration_generation": 1,
        "serena_query": {
            "calls": [
                {
                    "tool": "find_symbol",
                    "arguments_sha256": "q",
                    "result_sha256": "r",
                    "result": {},
                }
            ],
            "required_query_count": 1,
            "receipt_sha256": va.sha256_file(receipt),
        },
        "coverage": {
            "tracked_inventory_total": len(inventory),
            "scanned_inventory_total": 0,
            "complete": False,
        },
        "errors": [],
        "skips": [],
        "tool_paths": {
            "serena": "/s",
            "ripgrep": "/rg",
            "ast-grep": "/ast",
            "opengrep": "/open",
        },
        "runs": {},
        "findings": {},
        "dispositions": {},
    }
    va._write(va._draft_path(store, "review-preflight"), draft)
    _attest_draft_toolchain(monkeypatch, draft)

    calls = []

    def runner(argv, **kwargs):
        calls.append(argv)
        assert argv[0] == "/open", "other scanners must not run before preflight"
        targets = argv[argv.index("--config") + 2 :]
        errors = []
        if failing_path in targets:
            errors.append(
                {
                    "type": "PartialParsing",
                    "message": "8342 lines skipped / partially scanned",
                }
            )
        return subprocess.CompletedProcess(
            argv, 0, json.dumps({"results": [], "errors": errors}), ""
        )

    with pytest.raises(
        va.VariantAnalysisError,
        match=r"opengrep-inventory-incompatible: .*orchestrator\.py",
    ):
        va.run(store, lease_id="review-preflight", runner=runner)

    blocked = va._read(va._draft_path(store, "review-preflight"))
    assert blocked["state"] == "analysis-blocked"
    assert blocked["runs"] == {}
    assert blocked["coverage"]["complete"] is False
    assert blocked["errors"] == [
        {
            "tool": "opengrep",
            "rule": "project.legacy-retirement-surface",
            "path": failing_path,
            "reason": "partial-or-internal-parse-error",
            "details": [
                {
                    "type": "PartialParsing",
                    "message": "8342 lines skipped / partially scanned",
                }
            ],
        }
    ]
    assert any(len(call[call.index("--config") + 2 :]) > 1 for call in calls)
    assert any(
        call[-1] == failing_path and len(call[call.index("--config") + 2 :]) == 1
        for call in calls
    )
    with pytest.raises(va.VariantAnalysisError, match="runs-incomplete"):
        va.seal(store, lease_id="review-preflight")


def test_run_refuses_toolchain_or_serena_evidence_changed_after_prepare(
    tmp_path, monkeypatch
):
    root, revision = _repo(tmp_path)
    store = _store(tmp_path)
    receipt = lease_receipt_path(store.root, "review-stale")
    receipt.parent.mkdir(parents=True, exist_ok=True)
    receipt.write_text("original")
    draft = {
        "schema_version": 1,
        "state": "prepared",
        "node": "n",
        "lease_id": "review-stale",
        "launch_id": "launch",
        "revision": revision,
        "root": str(root),
        "inventory": ["a.py"],
        "inventory_sha256": "i",
        "corpus_sha256": "c",
        "rule_tests": {},
        "toolchain_fingerprint": "expected",
        "registration_generation": 1,
        "serena_query": {
            "calls": [
                {
                    "tool": "find_symbol",
                    "arguments_sha256": "q",
                    "result_sha256": "r",
                    "result": {},
                }
            ],
            "required_query_count": 1,
            "receipt_sha256": va.sha256_file(receipt),
        },
        "coverage": {
            "tracked_inventory_total": 1,
            "scanned_inventory_total": 0,
            "complete": False,
        },
        "errors": [],
        "skips": [],
        "tool_paths": {name: f"/{name}" for name in va._TOOLS},
        "runs": {},
        "findings": {},
        "dispositions": {},
    }
    va._write(va._draft_path(store, "review-stale"), draft)
    monkeypatch.setattr(
        va,
        "toolchain_status",
        lambda: {
            "state": "ready",
            "fingerprint": "changed",
            "tools": {name: {"path": f"/{name}"} for name in va._TOOLS},
        },
    )
    with pytest.raises(va.VariantAnalysisError, match="analysis-toolchain-changed"):
        va.run(store, lease_id="review-stale")

    _attest_draft_toolchain(monkeypatch, draft)
    receipt.write_text("changed")
    with pytest.raises(va.VariantAnalysisError, match="serena-evidence-changed"):
        va.run(store, lease_id="review-stale")


def test_exact_inventory_is_batched_below_process_argument_limits():
    paths = [f"src/module_{index:04d}.py" for index in range(700)]
    batches = va._path_batches(paths, max_entries=128, max_bytes=4096)
    assert [path for batch in batches for path in batch] == paths
    assert all(len(batch) <= 128 for batch in batches)
    assert all(
        sum(len(path.encode()) + 1 for path in batch) <= 4096 for batch in batches
    )


def test_opengrep_preflight_accounts_for_236_file_inventory(tmp_path):
    inventory = [f"src/module_{index:03d}.py" for index in range(236)]
    seen = []

    def runner(argv, **kwargs):
        seen.extend(argv[argv.index("--config") + 2 :])
        return subprocess.CompletedProcess(argv, 0, '{"results":[],"errors":[]}', "")

    preflight, errors = va._preflight_opengrep(
        {"tool_paths": {"opengrep": "/open"}},
        queries=[("project.guard", "rule.yml", tmp_path)],
        inventory=inventory,
        root=tmp_path,
        runner=runner,
    )
    assert errors == []
    assert seen == inventory
    assert preflight["status"] == "complete"
    assert preflight["inventory_total"] == 236
    assert preflight["batch_count"] == 1


def test_scanner_path_escape_refuses(tmp_path):
    root, _ = _repo(tmp_path)
    with pytest.raises(va.VariantAnalysisError, match="scanner-path-escape"):
        va._repo_relative(root, "../outside.py")


def test_unavailable_pinned_submodule_object_blocks_inventory(tmp_path):
    root, _ = _repo(tmp_path / "main")
    child, child_revision = _repo(tmp_path / "child")
    subprocess.run(
        [
            "git",
            "update-index",
            "--add",
            "--cacheinfo",
            "160000",
            child_revision,
            "dep",
        ],
        cwd=root,
        check=True,
    )
    _git(root, "commit", "-m", "gitlink")
    assert not (root / "dep").exists()
    with pytest.raises(va.VariantAnalysisError, match="submodule-object-unavailable"):
        va._inventory(root)


def test_retained_live_disposition_requires_open_graph_owner_and_edge(tmp_path):
    store = _store(tmp_path)
    spawn(store, "u11", initial_state=NodeState.DISPATCHABLE)
    spawn(store, "u15", initial_state=NodeState.DISPATCHABLE)
    path = va._draft_path(store, "review-owned")
    va._write(
        path,
        {
            "node": "u11",
            "findings": {"legacy": {"path": "orchestrator.py"}},
            "dispositions": {},
        },
    )

    with pytest.raises(va.VariantAnalysisError, match="owner-edge-missing"):
        va.disposition(
            store,
            lease_id="review-owned",
            finding_id="legacy",
            value="retained-owned",
            rationale="live checkpoint caller",
            owner_node="u15",
        )

    add_edge(store, kind="soft-ordering", src="u11", dst="u15")
    result = va.disposition(
        store,
        lease_id="review-owned",
        finding_id="legacy",
        value="retained-owned",
        rationale="U15 removes the live checkpoint surface",
        owner_node="u15",
    )
    assert result["dispositions"]["legacy"] == {
        "value": "retained-owned",
        "rationale": "U15 removes the live checkpoint surface",
        "owner_node": "u15",
    }
