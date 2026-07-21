from __future__ import annotations

from pathlib import Path

import pytest

from orch.serena_mcp_proxy import ProxyError, attest_successful_tool_response, filter_tools_list, fresh_process_environment, proxy_identity, record_tool_receipt, validate_live_receipt


def _env(tmp_path):
    root = tmp_path / "tree"
    root.mkdir()
    return {
        "ORCH_LEASE_ID":"lease-1", "ORCH_SERENA_NONCE":"nonce-1",
        "ORCH_SUBJECT_REVISION":"a" * 40, "ORCH_ANALYSIS_ROOT":str(root),
        "ORCH_SERENA_REGISTRATION_GENERATION":"3",
        "ORCH_SERENA_RECEIPT":str(tmp_path / "receipt.json"),
    }


def test_safe_tool_call_creates_nonce_bound_receipt(tmp_path):
    env = _env(tmp_path)
    receipt = record_tool_receipt("find_symbol", env)
    assert validate_live_receipt(Path(env["ORCH_SERENA_RECEIPT"]), env)["calls"][0]["tool"] == "find_symbol"
    assert receipt["registration_generation"] == 3


def test_receipt_retains_each_successful_semantic_query(tmp_path):
    env = _env(tmp_path)
    record_tool_receipt("find_symbol", env, {"name_path_pattern":"Target"}, {"content":[]})
    record_tool_receipt("search_for_pattern", env, {"substring_pattern":"except"}, {"content":[]})
    receipt = validate_live_receipt(Path(env["ORCH_SERENA_RECEIPT"]), env)
    assert [call["tool"] for call in receipt["calls"]] == ["find_symbol", "search_for_pattern"]
    assert all(call["result_sha256"] for call in receipt["calls"])
    assert receipt["calls"][0]["result"] == {"content":[]}


@pytest.mark.parametrize("tool", ["replace_symbol_body", "insert_after_symbol", "create_text_file", "future_unknown_read"])
def test_mutating_serena_tools_fail_closed(tool, tmp_path):
    with pytest.raises(ProxyError, match="tool-not-allowlisted"):
        record_tool_receipt(tool, _env(tmp_path))


def test_replayed_or_wrong_nonce_receipt_refuses(tmp_path):
    env = _env(tmp_path)
    record_tool_receipt("find_referencing_symbols", env)
    wrong = {**env, "ORCH_SERENA_NONCE":"other"}
    with pytest.raises(ProxyError, match="receipt-mismatch"):
        validate_live_receipt(Path(env["ORCH_SERENA_RECEIPT"]), wrong)


def test_fresh_process_contract_binds_initial_cwd_and_generation(tmp_path):
    root = tmp_path / "exact-tree"
    root.mkdir()
    env = fresh_process_environment(
        lease_id="lease-9", nonce="challenge", revision="b" * 40,
        root=root, generation=7, receipt=tmp_path / "live.json",
    )
    assert env["ORCH_ANALYSIS_ROOT"] == str(root)
    assert env["ORCH_SERENA_REGISTRATION_GENERATION"] == "7"


def test_proxy_is_full_serena_without_lease_and_bound_with_complete_lease(tmp_path):
    root = tmp_path / "normal-session"
    root.mkdir()
    identity, lease_bound = proxy_identity({}, cwd=root)
    assert identity == {"root": str(root.resolve())}
    assert lease_bound is False

    env = _env(tmp_path)
    identity, lease_bound = proxy_identity(env, cwd=root)
    assert identity["lease_id"] == "lease-1"
    assert lease_bound is True


def test_proxy_rejects_partial_lease_identity(tmp_path):
    with pytest.raises(ProxyError, match="lease-identity-missing"):
        proxy_identity({"ORCH_LEASE_ID": "partial"}, cwd=tmp_path)


def test_tools_list_filters_every_non_allowlisted_tool():
    response = {"jsonrpc":"2.0", "id":4, "result":{"tools":[
        {"name":"find_symbol"}, {"name":"replace_symbol_body"},
        {"name":"future_unknown_read"},
    ]}}
    assert filter_tools_list(response)["result"]["tools"] == [{"name":"find_symbol"}]


def test_tools_list_fails_closed_if_upstream_has_no_known_safe_tools():
    with pytest.raises(ProxyError, match="tools-list-empty-after-filter"):
        filter_tools_list({"id":1, "result":{"tools":[{"name":"new_tool"}]}})


def test_receipt_is_written_only_after_successful_upstream_tool_result(tmp_path):
    env = _env(tmp_path)
    pending = {7:("find_symbol", {"name_path_pattern":"Target"})}
    attest_successful_tool_response({"jsonrpc":"2.0","id":7,"error":{"code":-1}}, pending, env)
    assert not Path(env["ORCH_SERENA_RECEIPT"]).exists()
    pending[8] = ("find_symbol", {"name_path_pattern":"Target"})
    attest_successful_tool_response({"jsonrpc":"2.0","id":8,"result":{"content":[]}}, pending, env)
    assert Path(env["ORCH_SERENA_RECEIPT"]).exists()
