"""Historical completion reconciliation command family."""

from __future__ import annotations

import argparse
from pathlib import Path

from orch.commands.common import ResolveStore, add_store_args
from orch.historical_completion import request_historical_completion


def _cmd_historical_completion(
    args: argparse.Namespace, resolve_store: ResolveStore
) -> int:
    request = request_historical_completion(
        resolve_store(args), node=args.node_id, tip=args.tip, base=args.base,
        repo=args.repo, reason=args.reason,
    )
    data = request.data or {}
    payload = data["payload"]
    print(
        f"historical-completion request pending for {args.node_id};"
        " no lifecycle state changed"
        f"\ntip: {payload['tip_sha']}"
        f"\ncanonical commit: {payload['base_sha']}"
        f"\nnonce: {data['nonce']}"
    )
    return 0


def register(sub: argparse._SubParsersAction, resolve_store: ResolveStore) -> None:
    parser = sub.add_parser(
        "reconcile", help="reconcile externally observed historical facts"
    )
    commands = parser.add_subparsers(dest="reconcile_command", required=True)
    historical = commands.add_parser(
        "historical-completion",
        help="request operator-approved closure for already integrated work",
    )
    historical.add_argument("node_id")
    historical.add_argument("--tip", required=True, help="historical work commit")
    historical.add_argument(
        "--base", required=True, help="canonical ref that must contain the tip"
    )
    historical.add_argument(
        "--repo", type=Path, default=Path.cwd(), help="repository top-level path"
    )
    historical.add_argument("--reason", required=True)
    add_store_args(historical)
    historical.set_defaults(
        func=lambda args: _cmd_historical_completion(args, resolve_store)
    )
