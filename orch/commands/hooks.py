"""Claude Code hook protocol adapters."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path

from orch.hooks import hook_lane_stop, hook_pretool, hook_session_start, hook_stop
from orch.store_resolve import resolve_store_outcome

_HOOK_HANDLERS = {
    "session-start": hook_session_start,
    "stop": hook_stop,
    "pretool": hook_pretool,
    "lane-stop": hook_lane_stop,
}


def _invalid_hook_payload(event: str, detail: str) -> dict[str, object]:
    """Return a protocol-valid, fail-closed decision for malformed stdin."""

    reason = f"orch refused malformed {event} hook input: {detail}"
    if event == "pretool":
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }
    if event in {"stop", "lane-stop"}:
        return {"decision": "block", "reason": reason}
    return {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": reason,
        }
    }


def _cmd_hook(args: argparse.Namespace) -> int:
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(json.dumps(_invalid_hook_payload(args.hook_event, str(exc))))
        return 0
    if not isinstance(payload, dict):
        print(
            json.dumps(
                _invalid_hook_payload(
                    args.hook_event, "top-level hook payload is not an object"
                )
            )
        )
        return 0
    if "cwd" in payload and not isinstance(payload["cwd"], str):
        print(json.dumps(_invalid_hook_payload(args.hook_event, "cwd is not a string")))
        return 0
    if args.hook_event == "pretool":
        tool_name = payload.get("tool_name")
        if not isinstance(tool_name, str) or not tool_name:
            print(
                json.dumps(
                    _invalid_hook_payload(
                        args.hook_event, "tool_name is not a non-empty string"
                    )
                )
            )
            return 0
        tool_input = payload.get("tool_input")
        if not isinstance(tool_input, Mapping):
            print(
                json.dumps(
                    _invalid_hook_payload(args.hook_event, "tool_input is not an object")
                )
            )
            return 0
        command = tool_input.get("command")
        if ("command" in tool_input and not isinstance(command, str)) or (
            tool_name == "Bash" and not isinstance(command, str)
        ):
            print(
                json.dumps(
                    _invalid_hook_payload(
                        args.hook_event, "Bash command is not a string"
                    )
                )
            )
            return 0
    cwd = Path(str(payload.get("cwd") or os.getcwd()))
    resolution = resolve_store_outcome(cwd, os.environ)
    handler = _HOOK_HANDLERS[args.hook_event]
    print(json.dumps(handler(payload, resolution)))
    return 0


def register(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser(
        "hook", help="Claude Code hook adapters (stdin JSON -> decision JSON)"
    )
    parser.add_argument("hook_event", choices=sorted(_HOOK_HANDLERS))
    parser.set_defaults(func=_cmd_hook)
