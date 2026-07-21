#!/usr/bin/env python3
"""Generate or check the canonical schema-v2 plugin runtime inventory."""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from orch.private_files import atomic_write_text  # noqa: E402
from orch.runtime_attestation import (  # noqa: E402
    RUNTIME_EXECUTABLES,
    build_inventory,
    canonical_inventory_text,
    is_runtime_path,
)


def _source_paths(root: Path) -> set[str]:
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=root,
        check=False,
        capture_output=True,
    )
    if result.returncode == 0:
        return {
            raw.decode("utf-8")
            for raw in result.stdout.split(b"\0")
            if raw
        }
    return {
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() or path.is_symlink()
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    root = args.root.resolve(strict=True)
    candidates = _source_paths(root)
    required = sorted(path for path in candidates if is_runtime_path(path))
    inventory = build_inventory(root, required, RUNTIME_EXECUTABLES)
    expected = canonical_inventory_text(inventory)
    target = root / ".claude-plugin" / "runtime.json"
    if args.check:
        actual = target.read_text(encoding="utf-8") if target.is_file() else ""
        if actual != expected:
            print("runtime inventory is stale; regenerate it", file=sys.stderr)
            return 1
        return 0
    atomic_write_text(target, expected, mode=0o644)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
