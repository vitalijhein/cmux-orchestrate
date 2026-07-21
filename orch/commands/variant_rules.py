"""CLI for durable variant-analysis guard packs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from orch.variant_rules import committed_guard_packet, corpus_digest, initialize_overlay, resolve_rule_corpus, test_rule_corpus


def _init(args: argparse.Namespace) -> int:
    path = initialize_overlay(args.root)
    print(f"project variant-rule overlay ready: {path.relative_to(args.root.resolve())}")
    return 0


def _check(args: argparse.Namespace) -> int:
    rules = resolve_rule_corpus(args.root)
    payload = {
        "schema_version": 1,
        "corpus_sha256": corpus_digest(args.root),
        "rule_ids": [rule.id for rule, _ in rules],
    }
    print(json.dumps(payload, indent=2, sort_keys=True) if args.json else f"variant rule corpus valid: {len(rules)} rule(s), {payload['corpus_sha256']}")
    return 0


def _test(args: argparse.Namespace) -> int:
    payload = test_rule_corpus(args.root)
    print(json.dumps(payload, indent=2, sort_keys=True) if args.json else f"variant rule corpus passed: {len(payload['results'])} rule(s)")
    return 0


def _packet(args: argparse.Namespace) -> int:
    packet = committed_guard_packet(args.root, tuple(args.guard), revision=args.revision)
    payload = {"stage": "impl", "variant_guard": packet} if args.claim_data else packet
    print(json.dumps(payload, indent=None if args.claim_data else 2, sort_keys=True))
    return 0


def register(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("variant-rules", help="check and test durable defect-class guards")
    commands = parser.add_subparsers(dest="variant_rules_command", required=True)
    init = commands.add_parser("init", help="create a project-owned additive rule manifest")
    init.add_argument("--root", type=Path, default=Path.cwd())
    init.set_defaults(func=_init)
    for name, help_text, func in (
        ("check", "validate baseline and project rule manifests", _check),
        ("test", "run positive and near-negative fixture tests", _test),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("--root", type=Path, default=Path.cwd())
        command.add_argument("--json", action="store_true")
        command.set_defaults(func=func)
    packet = commands.add_parser("packet", help="emit an implementation guard packet")
    packet.add_argument("--root", type=Path, default=Path.cwd())
    packet.add_argument("--guard", action="append", required=True)
    packet.add_argument("--revision", default="HEAD")
    packet.add_argument(
        "--claim-data", action="store_true",
        help="wrap the packet as an impl work_done --data object",
    )
    packet.set_defaults(func=_packet)
