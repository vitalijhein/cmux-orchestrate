"""Git extractor: merge commits and branch tips as reconstruction candidates."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from orch.schema import OrchError


class GitExtractError(OrchError):
    pass


@dataclass(frozen=True)
class MergeCommit:
    sha: str
    subject: str
    ts: str  # canonical ISO-8601 UTC Z


def merge_commits(
    repo: Path, *, base: str | None = None, tip: str = "HEAD", limit: int = 500
) -> tuple[MergeCommit, ...]:
    rev_range = f"{base}..{tip}" if base is not None else tip
    cmd = [
        "git", "-C", str(repo), "log", "--merges",
        "--format=%H%x1f%s%x1f%cI", "-n", str(limit), rev_range,
    ]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=60)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as exc:
        raise GitExtractError(f"git log failed for {rev_range!r}: {exc}") from exc
    merges: list[MergeCommit] = []
    for line in out.stdout.splitlines():
        if not line.strip():
            continue
        try:
            sha, subject, committed = line.split("\x1f")
        except ValueError as exc:
            raise GitExtractError(f"unparseable git log line: {line!r}") from exc
        ts = (
            datetime.fromisoformat(committed)
            .astimezone(timezone.utc)
            .isoformat(timespec="microseconds")
            .replace("+00:00", "Z")
        )
        merges.append(MergeCommit(sha=sha, subject=subject, ts=ts))
    return tuple(merges)
