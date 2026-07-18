"""Ledger reconstruction command family."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from orch.commands.common import ResolveStore, add_store_args
from orch.schema import OrchError


def _cmd_reconstruct_ledger(args: argparse.Namespace) -> int:
    from orch.reconstruct.ledger import parse_ledger, section_candidates

    text = args.file.read_text(encoding="utf-8")
    sections = parse_ledger(text, source=str(args.file))
    candidates = section_candidates(sections)
    if args.json:
        print(json.dumps(candidates, indent=2, sort_keys=True))
        return 0
    dated = [section for section in sections if section.ts is not None]
    undated = [section for section in sections if section.ts is None]
    date_only = [section for section in sections if section.date_only]
    with_jobs = [candidate for candidate in candidates if "job_ids" in candidate["data"]]
    print(
        f"sections: {len(sections)} ({len(dated)} dated,"
        f" {len(date_only)} date-only, {len(undated)} undated/structural)"
    )
    print(f"candidates with job ids: {len(with_jobs)}")
    for section in undated:
        print(f"  undated: {section.source_ref} {section.title!r}")
    return 0


def _cmd_reconstruct_ingest(
    args: argparse.Namespace, resolve_store: ResolveStore
) -> int:
    from orch.reconstruct.ledger import ingest_reconstructed

    store = resolve_store(args)
    try:
        items = json.loads(args.file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise OrchError(f"cannot read ingest items {args.file}: {exc}") from exc
    if not isinstance(items, list):
        raise OrchError("reconstruct ingest expects a JSON array of event items")
    events, findings = ingest_reconstructed(store, items)
    print(f"ingested {len(events)} reconstructed events; {len(findings)} findings")
    for finding in findings:
        print(f"  {finding.kind} {finding.file}: {finding.detail}", file=sys.stderr)
    return 0 if not findings else 3


def register(sub: argparse._SubParsersAction, resolve_store: ResolveStore) -> None:
    parser = sub.add_parser("reconstruct", help="reconstruction verbs")
    recon_sub = parser.add_subparsers(dest="reconstruct_command", required=True)
    p_ledger = recon_sub.add_parser(
        "ledger", help="parse a ledger; emit candidates (LLM maps, CLI validates)"
    )
    p_ledger.add_argument("file", type=Path)
    p_ledger.add_argument("--json", action="store_true")
    p_ledger.set_defaults(func=_cmd_reconstruct_ledger)
    p_ingest = recon_sub.add_parser(
        "ingest", help="validate + append LLM-mapped reconstructed events"
    )
    p_ingest.add_argument("file", type=Path)
    add_store_args(p_ingest)
    p_ingest.set_defaults(func=lambda args: _cmd_reconstruct_ingest(args, resolve_store))
