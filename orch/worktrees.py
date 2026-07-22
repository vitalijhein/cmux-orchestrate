"""Prepare and validate isolated writable Git worktrees.

This module owns resource preparation, validation, and exact-record cleanup.
Cleanup is deliberately narrower than ``git worktree prune``: callers must
first establish lifecycle inactivity, and this module removes only a clean
checkout whose registered path and filesystem identity still match its lease.
Branches and commits are never deleted.
"""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
from typing import Iterable, Iterator

from orch.private_files import PinnedParent, pin_parent
from orch.schema import InvalidNodeIdError, OrchError, validate_node_id


_SHA40_RE = re.compile(r"^[0-9a-fA-F]{40}$")
_SLUG_RE = re.compile(r"[^a-z0-9]+")
_LEASE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@-]{0,127}$")
_GIT_TIMEOUT_SECONDS = 30
_DEFAULT_MIN_FREE_BYTES = 2 * 1024**3


class WorktreeError(OrchError):
    """A checkout cannot be safely prepared or validated."""


def _require_creation_capacity(directory_fd: int) -> None:
    """Refuse a new full checkout before Git mutates repository state."""

    raw = os.environ.get(
        "ORCH_WORKTREE_MIN_FREE_BYTES", str(_DEFAULT_MIN_FREE_BYTES)
    )
    try:
        floor = int(raw)
    except ValueError as exc:
        raise WorktreeError(
            "ORCH_WORKTREE_MIN_FREE_BYTES must be a non-negative integer"
        ) from exc
    if floor < 0:
        raise WorktreeError(
            "ORCH_WORKTREE_MIN_FREE_BYTES must be a non-negative integer"
        )
    try:
        filesystem = os.fstatvfs(directory_fd)
    except OSError as exc:
        raise WorktreeError(f"cannot inspect worktree filesystem capacity: {exc}") from exc
    free = filesystem.f_bavail * filesystem.f_frsize
    if free < floor:
        raise WorktreeError(
            "insufficient free space for a new lease worktree: "
            f"{free} bytes available, {floor} required; close or garbage-collect "
            "inactive lease worktrees, or explicitly lower "
            "ORCH_WORKTREE_MIN_FREE_BYTES"
        )


@dataclass(frozen=True)
class WorktreeRecord:
    """Stable evidence returned to the future dispatch-lease producer."""

    lease_id: str
    node: str
    repository_root: Path
    operator_root: Path
    base: str
    branch: str
    path: Path
    device: int
    inode: int


@dataclass(frozen=True)
class DetachedWorktreeRecord:
    """Stable identity for an isolated, read-only review checkout."""

    lease_id: str
    node: str
    repository_root: Path
    operator_root: Path
    subject_revision: str
    path: Path
    device: int
    inode: int


@dataclass(frozen=True)
class GitWorktree:
    path: Path
    head: str | None
    branch: str | None
    bare: bool = False
    detached: bool = False


def _lexical_absolute(path: Path | str, *, label: str) -> Path:
    value = Path(path).expanduser()
    if not value.is_absolute():
        value = Path.cwd() / value
    value = Path(os.path.normpath(value))
    if value == Path("/"):
        raise WorktreeError(f"{label} must not be the filesystem root")
    return value


@contextmanager
def _operator_owned_directory(
    path: Path, *, create: bool, label: str
) -> Iterator[PinnedParent]:
    """Pin a real, current-user-owned directory without following symlinks."""

    try:
        pinned = pin_parent(
            path / ".orch-directory-pin",
            create=create,
            label=label,
        )
    except OSError as exc:
        raise WorktreeError(f"unsafe {label} {path}: {exc}") from exc
    try:
        try:
            named = os.stat(path, follow_symlinks=False)
            held = os.fstat(pinned.fd)
        except OSError as exc:
            raise WorktreeError(f"cannot inspect {label} {path}: {exc}") from exc
        if (
            not stat.S_ISDIR(named.st_mode)
            or not os.path.samestat(named, held)
            or named.st_uid != os.getuid()
        ):
            raise WorktreeError(
                f"{label} must be a real directory owned by uid {os.getuid()}:"
                f" {path}"
            )
        yield pinned
    finally:
        pinned.close()


def _run_git(
    repository: Path,
    *args: str,
    allowed_returncodes: frozenset[int] = frozenset({0}),
) -> subprocess.CompletedProcess[str]:
    command = ["git", "-C", str(repository), *args]
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=_GIT_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise WorktreeError(f"git command failed to run: {' '.join(command)}: {exc}") from exc
    if completed.returncode not in allowed_returncodes:
        detail = (completed.stderr or completed.stdout).strip()
        raise WorktreeError(
            f"git command failed ({completed.returncode}):"
            f" {' '.join(command)}: {detail}"
        )
    return completed


def _parse_worktree_porcelain(raw: str) -> tuple[GitWorktree, ...]:
    records: list[GitWorktree] = []
    fields: dict[str, str | bool] = {}
    for item in raw.split("\0"):
        if not item:
            if fields:
                path = fields.get("worktree")
                if not isinstance(path, str) or not path:
                    raise WorktreeError("git worktree list returned a record without path")
                records.append(
                    GitWorktree(
                        path=Path(path),
                        head=fields.get("HEAD") if isinstance(fields.get("HEAD"), str) else None,
                        branch=(
                            fields.get("branch")
                            if isinstance(fields.get("branch"), str)
                            else None
                        ),
                        bare=fields.get("bare") is True,
                        detached=fields.get("detached") is True,
                    )
                )
                fields = {}
            continue
        key, separator, value = item.partition(" ")
        if key in fields:
            raise WorktreeError(f"git worktree list repeated field {key!r}")
        fields[key] = value if separator else True
    if fields:
        raise WorktreeError("git worktree list returned an unterminated record")
    if not records:
        raise WorktreeError("git worktree list returned no primary checkout")
    return tuple(records)


def inspect_worktrees(repository_root: Path | str) -> tuple[GitWorktree, ...]:
    """Read Git's authoritative worktree registry through one bounded call."""

    repository = _lexical_absolute(repository_root, label="repository root")
    with _operator_owned_directory(
        repository, create=False, label="repository root"
    ):
        top = _run_git(repository, "rev-parse", "--show-toplevel").stdout.strip()
        if Path(os.path.normpath(top)) != repository:
            raise WorktreeError(
                f"repository root must be the primary checkout top level:"
                f" requested {repository}, git reported {top}"
            )
        raw = _run_git(repository, "worktree", "list", "--porcelain", "-z").stdout
        return _parse_worktree_porcelain(raw)


def derive_worktree_names(*, node: str, lease_id: str) -> tuple[str, str]:
    """Return a deterministic namespaced branch and one safe path component."""

    try:
        validate_node_id(node)
    except InvalidNodeIdError as exc:
        raise WorktreeError(str(exc)) from exc
    if not isinstance(lease_id, str) or _LEASE_ID_RE.fullmatch(lease_id) is None:
        raise WorktreeError("lease_id must be a stable non-empty identity token")
    slug = _SLUG_RE.sub("-", node.lower()).strip("-")[:48]
    if not slug:
        raise WorktreeError(f"node {node!r} has no safe worktree name")
    digest = hashlib.sha256(f"{node}\0{lease_id}".encode()).hexdigest()[:12]
    directory = f"{slug}-{digest}"
    return f"orch/{directory}", directory


def _path_within(path: Path, parent: Path) -> bool:
    return path.is_relative_to(parent)


def _same_existing_directory(left: Path, right: Path) -> bool:
    try:
        return os.path.samestat(
            os.stat(left, follow_symlinks=False),
            os.stat(right, follow_symlinks=False),
        )
    except OSError:
        return left == right


def _validate_exact_base(repository: Path, base: str) -> str:
    if not isinstance(base, str) or _SHA40_RE.fullmatch(base) is None:
        raise WorktreeError(
            f"base must be an exact 40-character hexadecimal commit SHA, got {base!r}"
        )
    normalized = base.lower()
    resolved = _run_git(
        repository, "rev-parse", "--verify", f"{normalized}^{{commit}}"
    ).stdout.strip()
    if resolved.lower() != normalized:
        raise WorktreeError(
            f"base {base!r} does not resolve to that exact commit ({resolved})"
        )
    return normalized


def _branch_exists(repository: Path, branch: str) -> bool:
    result = _run_git(
        repository,
        "show-ref",
        "--verify",
        "--quiet",
        f"refs/heads/{branch}",
        allowed_returncodes=frozenset({0, 1}),
    )
    return result.returncode == 0


def _worktree_metadata(path: Path, *, label: str) -> os.stat_result:
    try:
        metadata = os.stat(path, follow_symlinks=False)
    except OSError as exc:
        raise WorktreeError(f"cannot inspect {label} {path}: {exc}") from exc
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.getuid():
        raise WorktreeError(
            f"{label} must be a real operator-owned directory: {path}"
        )
    return metadata


def _refuse_active_collision(
    record: WorktreeRecord, active_records: Iterable[WorktreeRecord]
) -> None:
    for active in active_records:
        if active.lease_id == record.lease_id:
            if active != record:
                raise WorktreeError(
                    f"lease {record.lease_id!r} is already recorded with different"
                    " worktree metadata"
                )
            continue
        collision = (
            active.path == record.path
            or (active.device, active.inode) == (record.device, record.inode)
            or active.branch == record.branch
        )
        if collision:
            raise WorktreeError(
                f"writable checkout {record.path} is already leased by"
                f" {active.lease_id!r}"
            )


def validate_writable_worktree(
    record: WorktreeRecord,
    *,
    active_records: Iterable[WorktreeRecord] = (),
) -> WorktreeRecord:
    """Revalidate one prepared checkout without mutating it."""

    repository = _lexical_absolute(record.repository_root, label="repository root")
    operator_root = _lexical_absolute(record.operator_root, label="operator root")
    path = _lexical_absolute(record.path, label="worktree path")
    if repository != record.repository_root or operator_root != record.operator_root:
        raise WorktreeError("worktree record roots must be normalized absolute paths")
    if path != record.path or path.parent != operator_root:
        raise WorktreeError("worktree record path must be one direct child of operator root")

    with ExitStack() as stack:
        stack.enter_context(
            _operator_owned_directory(
                repository, create=False, label="repository root"
            )
        )
        stack.enter_context(
            _operator_owned_directory(
                operator_root, create=False, label="operator worktree root"
            )
        )
        worktrees = inspect_worktrees(repository)
        primary = worktrees[0].path
        if _same_existing_directory(path, primary):
            raise WorktreeError(
                f"writable worktree must not be the operator's primary checkout: {path}"
            )
        matches = [item for item in worktrees if item.path == path]
        if len(matches) != 1:
            raise WorktreeError(
                f"writable worktree {path} is not exactly once in git worktree list"
            )
        metadata = _worktree_metadata(path, label="writable worktree")
        if (metadata.st_dev, metadata.st_ino) != (record.device, record.inode):
            raise WorktreeError(
                f"writable worktree identity changed for {path}; expected"
                f" {record.device}:{record.inode}, found"
                f" {metadata.st_dev}:{metadata.st_ino}"
            )
        for item in worktrees:
            if item.path == path or not item.path.exists():
                continue
            other = _worktree_metadata(item.path, label="registered worktree")
            if os.path.samestat(metadata, other):
                raise WorktreeError(
                    f"writable worktree {path} shares its directory identity with"
                    f" registered checkout {item.path}"
                )
        expected_ref = f"refs/heads/{record.branch}"
        if matches[0].branch != expected_ref:
            raise WorktreeError(
                f"writable worktree {path} is bound to {matches[0].branch!r},"
                f" not {expected_ref!r}"
            )
        _refuse_active_collision(record, active_records)
        ancestry = _run_git(
            path,
            "merge-base",
            "--is-ancestor",
            record.base,
            "HEAD",
            allowed_returncodes=frozenset({0, 1}),
        )
        if ancestry.returncode != 0:
            raise WorktreeError(
                f"recorded base {record.base} is not an ancestor of {path} HEAD"
            )
        dirty = _run_git(
            path, "status", "--porcelain=v1", "--untracked-files=all"
        ).stdout
        if dirty:
            raise WorktreeError(
                f"writable worktree {path} is dirty; refusing inherited/shared state"
            )
    return record


def validate_detached_worktree(record: DetachedWorktreeRecord) -> DetachedWorktreeRecord:
    """Revalidate an immutable review checkout without mutating it."""

    repository = _lexical_absolute(record.repository_root, label="repository root")
    operator_root = _lexical_absolute(record.operator_root, label="operator root")
    path = _lexical_absolute(record.path, label="review worktree path")
    if repository != record.repository_root or operator_root != record.operator_root:
        raise WorktreeError("review worktree record roots must be normalized absolute paths")
    if path != record.path or path.parent != operator_root:
        raise WorktreeError(
            "review worktree record path must be one direct child of operator root"
        )

    with ExitStack() as stack:
        stack.enter_context(
            _operator_owned_directory(repository, create=False, label="repository root")
        )
        stack.enter_context(
            _operator_owned_directory(
                operator_root, create=False, label="operator review worktree root"
            )
        )
        worktrees = inspect_worktrees(repository)
        if _same_existing_directory(path, worktrees[0].path):
            raise WorktreeError(
                f"review worktree must not be the operator's primary checkout: {path}"
            )
        matches = [item for item in worktrees if item.path == path]
        if len(matches) != 1:
            raise WorktreeError(
                f"review worktree {path} is not exactly once in git worktree list"
            )
        metadata = _worktree_metadata(path, label="review worktree")
        if (metadata.st_dev, metadata.st_ino) != (record.device, record.inode):
            raise WorktreeError(
                f"review worktree identity changed for {path}; expected"
                f" {record.device}:{record.inode}, found"
                f" {metadata.st_dev}:{metadata.st_ino}"
            )
        for item in worktrees:
            if item.path == path or not item.path.exists():
                continue
            other = _worktree_metadata(item.path, label="registered worktree")
            if os.path.samestat(metadata, other):
                raise WorktreeError(
                    f"review worktree {path} shares its directory identity with"
                    f" registered checkout {item.path}"
                )
        match = matches[0]
        if not match.detached or match.branch is not None:
            raise WorktreeError(f"review worktree {path} is no longer detached")
        expected = _validate_exact_base(repository, record.subject_revision)
        actual = _run_git(path, "rev-parse", "HEAD").stdout.strip().lower()
        if match.head is None or match.head.lower() != expected or actual != expected:
            raise WorktreeError(
                f"review worktree {path} is at {actual}, not pinned subject"
                f" revision {expected}"
            )
        dirty = _run_git(
            path, "status", "--porcelain=v1", "--untracked-files=all"
        ).stdout
        if dirty:
            raise WorktreeError(
                f"review worktree {path} is dirty; refusing mutated review evidence"
            )
    return record


def remove_inactive_worktree(
    record: WorktreeRecord | DetachedWorktreeRecord,
) -> Path:
    """Remove one clean, exactly identified inactive checkout.

    Lifecycle authority belongs to the caller.  This function supplies the
    filesystem/Git half of the proof and intentionally does not use ``--force``
    or delete the writable branch.
    """

    if isinstance(record, WorktreeRecord):
        validate_writable_worktree(record)
    else:
        validate_detached_worktree(record)
    _run_git(record.repository_root, "worktree", "remove", str(record.path))
    if record.path.exists():
        raise WorktreeError(f"git reported removal but worktree still exists: {record.path}")
    return record.path


def prepare_detached_worktree(
    *,
    repository_root: Path | str,
    operator_root: Path | str,
    node: str,
    lease_id: str,
    subject_revision: str,
) -> DetachedWorktreeRecord:
    """Create one clean detached checkout pinned to the reviewed revision."""

    repository = _lexical_absolute(repository_root, label="repository root")
    root = _lexical_absolute(operator_root, label="operator review worktree root")
    _branch, directory = derive_worktree_names(node=node, lease_id=lease_id)
    candidate = root / directory
    worktrees = inspect_worktrees(repository)
    primary = worktrees[0].path
    if _path_within(root, primary):
        raise WorktreeError(
            f"operator review worktree root must be outside the primary checkout"
            f" {primary}: {root}"
        )
    for item in worktrees:
        if _path_within(root, item.path):
            raise WorktreeError(
                f"operator review worktree root must be outside registered checkout"
                f" {item.path}: {root}"
            )

    with ExitStack() as stack:
        stack.enter_context(
            _operator_owned_directory(repository, create=False, label="repository root")
        )
        root_pin = stack.enter_context(
            _operator_owned_directory(
                root, create=True, label="operator review worktree root"
            )
        )
        subject = _validate_exact_base(repository, subject_revision)
        try:
            os.stat(directory, dir_fd=root_pin.fd, follow_symlinks=False)
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise WorktreeError(
                f"cannot safely inspect review worktree target {candidate}: {exc}"
            ) from exc
        else:
            raise WorktreeError(f"review worktree path already exists: {candidate}")
        if any(item.path == candidate for item in worktrees):
            raise WorktreeError(f"review worktree path is already registered: {candidate}")
        _require_creation_capacity(root_pin.fd)
        try:
            _run_git(
                repository,
                "worktree",
                "add",
                "--detach",
                str(candidate),
                subject,
            )
        except WorktreeError as exc:
            raise WorktreeError(
                f"could not prepare detached review worktree {candidate}; no cleanup"
                f" was attempted, inspect the resource manually: {exc}"
            ) from exc
        named_root = os.stat(root, follow_symlinks=False)
        if not os.path.samestat(named_root, os.fstat(root_pin.fd)):
            raise WorktreeError(
                f"operator review worktree root changed during preparation: {root};"
                f" created resource remains at {candidate} for manual inspection"
            )
        metadata = _worktree_metadata(candidate, label="prepared review worktree")
        record = DetachedWorktreeRecord(
            lease_id=lease_id,
            node=node,
            repository_root=repository,
            operator_root=root,
            subject_revision=subject,
            path=candidate,
            device=metadata.st_dev,
            inode=metadata.st_ino,
        )
    return validate_detached_worktree(record)


def prepare_worktree(
    *,
    repository_root: Path | str,
    operator_root: Path | str,
    node: str,
    lease_id: str,
    base: str,
    active_records: Iterable[WorktreeRecord] = (),
) -> WorktreeRecord:
    """Create one clean namespaced branch/worktree and return its evidence.

    Existing paths or branches are never adopted.  If Git fails after creating
    anything, the error names the expected resources and leaves them intact for
    operator inspection; this module intentionally has no cleanup operation.
    """

    repository = _lexical_absolute(repository_root, label="repository root")
    root = _lexical_absolute(operator_root, label="operator worktree root")
    branch, directory = derive_worktree_names(node=node, lease_id=lease_id)
    candidate = root / directory
    active = tuple(active_records)
    for held in active:
        if (
            held.lease_id == lease_id
            or held.branch == branch
            or held.path == candidate
        ):
            raise WorktreeError(
                f"worktree resource for {node!r} is already leased by"
                f" {held.lease_id!r}"
            )

    worktrees = inspect_worktrees(repository)
    primary = worktrees[0].path
    if _path_within(root, primary):
        raise WorktreeError(
            f"operator worktree root must be outside the primary checkout"
            f" {primary}: {root}"
        )
    for item in worktrees:
        if _path_within(root, item.path):
            raise WorktreeError(
                f"operator worktree root must be outside registered checkout"
                f" {item.path}: {root}"
            )

    with ExitStack() as stack:
        stack.enter_context(
            _operator_owned_directory(
                repository, create=False, label="repository root"
            )
        )
        root_pin = stack.enter_context(
            _operator_owned_directory(
                root, create=True, label="operator worktree root"
            )
        )
        base_sha = _validate_exact_base(repository, base)
        try:
            os.stat(directory, dir_fd=root_pin.fd, follow_symlinks=False)
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise WorktreeError(f"cannot safely inspect worktree target {candidate}: {exc}") from exc
        else:
            raise WorktreeError(f"worktree path already exists: {candidate}")
        if any(item.path == candidate for item in worktrees):
            raise WorktreeError(f"worktree path is already registered: {candidate}")
        if any(item.branch == f"refs/heads/{branch}" for item in worktrees):
            raise WorktreeError(f"worktree branch is already registered: {branch}")
        if _branch_exists(repository, branch):
            raise WorktreeError(f"worktree branch already exists: {branch}")
        _require_creation_capacity(root_pin.fd)
        try:
            _run_git(
                repository,
                "worktree",
                "add",
                "-b",
                branch,
                str(candidate),
                base_sha,
            )
        except WorktreeError as exc:
            raise WorktreeError(
                f"could not prepare worktree {candidate} on {branch}; no cleanup"
                f" was attempted, inspect both resources manually: {exc}"
            ) from exc
        named_root = os.stat(root, follow_symlinks=False)
        if not os.path.samestat(named_root, os.fstat(root_pin.fd)):
            raise WorktreeError(
                f"operator worktree root changed during preparation: {root};"
                f" created resource remains at {candidate} for manual inspection"
            )
        metadata = _worktree_metadata(candidate, label="prepared worktree")
        record = WorktreeRecord(
            lease_id=lease_id,
            node=node,
            repository_root=repository,
            operator_root=root,
            base=base_sha,
            branch=branch,
            path=candidate,
            device=metadata.st_dev,
            inode=metadata.st_ino,
        )
    return validate_writable_worktree(record, active_records=active)
