"""Lease-bound receipt and mutation filtering for the managed Serena proxy."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from typing import Mapping

from orch.private_files import atomic_write_text
from orch.profile import ProfileError


class ProxyError(ProfileError):
    pass


READ_ONLY_TOOLS = frozenset({
    "check_onboarding_performed", "find_file", "find_referencing_symbols",
    "find_symbol", "get_current_config", "get_symbols_overview", "list_dir",
    "list_memories", "read_memory", "search_for_pattern",
    "think_about_collected_information", "think_about_task_adherence",
    "think_about_whether_you_are_done",
})
_REQUIRED = (
    "ORCH_LEASE_ID", "ORCH_SERENA_NONCE", "ORCH_SUBJECT_REVISION",
    "ORCH_ANALYSIS_ROOT", "ORCH_SERENA_REGISTRATION_GENERATION", "ORCH_SERENA_RECEIPT",
)
MAX_PENDING_REQUESTS = 64


def proxy_identity(
    environ: Mapping[str, str], *, cwd: Path
) -> tuple[dict, bool]:
    """Resolve transparent normal mode or an exact fail-closed lease identity."""
    present = [key for key in _REQUIRED if environ.get(key)]
    if not present:
        return {"root": str(cwd.resolve())}, False
    return _identity(environ), True


def _identity(environ: Mapping[str, str]) -> dict:
    missing = [key for key in _REQUIRED if not environ.get(key)]
    if missing:
        raise ProxyError(f"lease-identity-missing: {missing}")
    root = Path(environ["ORCH_ANALYSIS_ROOT"])
    if not root.is_absolute() or not root.is_dir():
        raise ProxyError("analysis-root-invalid")
    try:
        generation = int(environ["ORCH_SERENA_REGISTRATION_GENERATION"])
    except ValueError as exc:
        raise ProxyError("registration-generation-invalid") from exc
    return {
        "lease_id": environ["ORCH_LEASE_ID"], "nonce": environ["ORCH_SERENA_NONCE"],
        "subject_revision": environ["ORCH_SUBJECT_REVISION"],
        "root": str(root.resolve()), "registration_generation": generation,
    }


def record_tool_receipt(
    tool: str, environ: Mapping[str, str] | None = None,
    arguments: object | None = None, result: object | None = None,
) -> dict:
    source = os.environ if environ is None else environ
    if tool not in READ_ONLY_TOOLS:
        raise ProxyError(f"tool-not-allowlisted: {tool}")
    identity = _identity(source)
    call = {
        "tool": tool,
        "result": result,
        "arguments_sha256": hashlib.sha256(
            json.dumps(arguments, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
        "result_sha256": hashlib.sha256(
            json.dumps(result, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
        "challenge_sha256": hashlib.sha256(
            f"{identity['lease_id']}\0{identity['nonce']}\0{tool}".encode()
        ).hexdigest(),
    }
    receipt_path = Path(source["ORCH_SERENA_RECEIPT"])
    calls: list[dict] = []
    if receipt_path.exists():
        prior = validate_live_receipt(receipt_path, source)
        calls = list(prior.get("calls", []))
    calls.append(call)
    payload = {
        "schema_version": 2, **identity, **call, "calls": calls,
    }
    atomic_write_text(receipt_path, json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n", mode=0o600)
    return payload


def filter_tools_list(message: dict) -> dict:
    """Return only explicitly allowlisted Serena tools from one MCP response."""
    result = message.get("result")
    if not isinstance(result, dict) or not isinstance(result.get("tools"), list):
        raise ProxyError("tools-list-invalid")
    tools = []
    for tool in result["tools"]:
        if not isinstance(tool, dict) or not isinstance(tool.get("name"), str):
            raise ProxyError("tools-list-invalid")
        if tool["name"] in READ_ONLY_TOOLS:
            tools.append(tool)
    if not tools:
        raise ProxyError("tools-list-empty-after-filter")
    return {**message, "result": {**result, "tools": tools}}


def attest_successful_tool_response(
    message: dict, pending: dict[object, tuple[str, object]],
    environ: Mapping[str, str] | None = None,
) -> None:
    request_id = message.get("id")
    if request_id not in pending:
        return
    tool, arguments = pending.pop(request_id)
    if "error" in message or "result" not in message:
        return
    record_tool_receipt(tool, environ, arguments=arguments, result=message["result"])


def validate_live_receipt(path: Path, environ: Mapping[str, str]) -> dict:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ProxyError(f"receipt-invalid: {exc}") from exc
    identity = _identity(environ)
    for key, expected in identity.items():
        if payload.get(key) != expected:
            raise ProxyError(f"receipt-mismatch: {key}")
    return payload


def fresh_process_environment(
    *, lease_id: str, nonce: str, revision: str, root: Path,
    generation: int, receipt: Path,
) -> dict[str, str]:
    """Environment contract for a newly launched full Codex/Claude process."""
    return {
        "ORCH_LEASE_ID": lease_id, "ORCH_SERENA_NONCE": nonce,
        "ORCH_SUBJECT_REVISION": revision, "ORCH_ANALYSIS_ROOT": str(root.resolve()),
        "ORCH_SERENA_REGISTRATION_GENERATION": str(generation),
        "ORCH_SERENA_RECEIPT": str(receipt.resolve()),
    }


def lease_receipt_path(store_root: Path, lease_id: str) -> Path:
    return store_root / "evidence" / "serena-live" / f"{lease_id}.json"


def lease_nonce(lease_id: str, launch_id: str) -> str:
    return hashlib.sha256(f"serena-live\0{lease_id}\0{launch_id}".encode()).hexdigest()


def serve(*, context: str, serena: Path) -> int:
    """Relay newline-framed MCP while refusing mutation calls and receipting reads."""
    identity, lease_bound = proxy_identity(os.environ, cwd=Path.cwd())
    child = subprocess.Popen(
        [str(serena), "start-mcp-server", f"--context={context}", "--project-from-cwd"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=sys.stderr.buffer,
        cwd=identity["root"],
    )
    assert child.stdin is not None and child.stdout is not None

    pending_tools_list: set[object] = set()
    pending_tool_calls: dict[object, tuple[str, object]] = {}
    pending_lock = threading.Lock()

    def relay_output() -> None:
        for line in child.stdout:
            try:
                message = json.loads(line)
                if lease_bound:
                    with pending_lock:
                        is_tools_list = message.get("id") in pending_tools_list
                        if is_tools_list:
                            pending_tools_list.remove(message.get("id"))
                        attest_successful_tool_response(message, pending_tool_calls)
                    if is_tools_list:
                        message = filter_tools_list(message)
                        line = (json.dumps(message, separators=(",", ":")) + "\n").encode()
            except (json.JSONDecodeError, ProxyError):
                child.terminate()
                return
            sys.stdout.buffer.write(line)
            sys.stdout.buffer.flush()

    thread = threading.Thread(target=relay_output, daemon=True)
    thread.start()
    try:
        for line in sys.stdin.buffer:
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                child.terminate()
                raise ProxyError("mcp-frame-invalid")
            if lease_bound and message.get("method") == "tools/call":
                tool = (message.get("params") or {}).get("name", "")
                try:
                    if tool not in READ_ONLY_TOOLS:
                        raise ProxyError(f"tool-not-allowlisted: {tool}")
                    if "id" not in message:
                        raise ProxyError("tool-call-id-missing")
                except ProxyError as exc:
                    response = {"jsonrpc":"2.0", "id":message.get("id"), "error":{"code":-32001, "message":str(exc)}}
                    sys.stdout.write(json.dumps(response, separators=(",", ":")) + "\n")
                    sys.stdout.flush()
                    continue
                with pending_lock:
                    if (
                        message["id"] in pending_tool_calls
                        or len(pending_tool_calls) + len(pending_tools_list)
                        >= MAX_PENDING_REQUESTS
                    ):
                        child.terminate()
                        raise ProxyError("pending-request-limit-or-duplicate")
                    pending_tool_calls[message["id"]] = (
                        tool, (message.get("params") or {}).get("arguments")
                    )
            elif lease_bound and message.get("method") == "tools/list":
                if "id" not in message:
                    child.terminate()
                    raise ProxyError("tools-list-id-missing")
                with pending_lock:
                    if (
                        message["id"] in pending_tools_list
                        or len(pending_tool_calls) + len(pending_tools_list)
                        >= MAX_PENDING_REQUESTS
                    ):
                        child.terminate()
                        raise ProxyError("pending-request-limit-or-duplicate")
                    pending_tools_list.add(message["id"])
            child.stdin.write(line)
            child.stdin.flush()
    finally:
        child.stdin.close()
    return child.wait()
