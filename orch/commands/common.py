"""Shared parser and store-resolution plumbing for command families."""

from __future__ import annotations

import argparse
import os
from collections.abc import Callable, Mapping
from pathlib import Path

from orch.schema import OrchError
from orch.store import DEFAULT_ROOT_BASE, Store
from orch.store_resolve import BindingState, StoreResolution, resolve_store_outcome

ResolveStore = Callable[[argparse.Namespace], Store]


def add_store_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--store", type=Path, help="store directory (overrides --project)"
    )
    parser.add_argument("--project", help="project name under the root base")
    parser.add_argument(
        "--root-base",
        type=Path,
        default=DEFAULT_ROOT_BASE,
        help="base directory holding per-project stores",
    )


def store_resolution(
    args: argparse.Namespace,
    *,
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> StoreResolution:
    return resolve_store_outcome(
        cwd or Path.cwd(),
        os.environ if env is None else env,
        explicit_store=getattr(args, "store", None),
        explicit_project=getattr(args, "project", None),
        root_base=getattr(args, "root_base", DEFAULT_ROOT_BASE),
    )


def resolve_store_from_args(args: argparse.Namespace) -> Store:
    result = store_resolution(args)
    if result.state is BindingState.RESOLVED and result.store is not None:
        return result.store
    if result.state is BindingState.BROKEN:
        if result.cause is not None:
            raise result.cause
        raise OrchError(result.error or "store resolution failed")
    raise OrchError(
        "no orch store resolves for this session; pass --store DIR or"
        " --project NAME, set ORCH_STORE, or bind the project with 'orch use'"
    )
