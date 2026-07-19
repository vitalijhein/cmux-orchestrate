"""Locked baseline history and immutable per-launch settings publication."""

from __future__ import annotations

import errno
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import stat
import time
from typing import Any

from orch.launcher_contract import (
    COMPOUND_ENGINEERING_ID,
    LEGACY_PLUGIN_IDS,
    ProfileError,
)
from orch.private_files import listdir_at, pin_parent, prepare_bytes_at


DEFAULT_PROFILE_LOCK_TIMEOUT_SECONDS = 30
MAX_PROFILE_LOCK_TIMEOUT_SECONDS = 300
MAX_PROFILE_CLEANUP_BATCH = 256


class ProfileCleanupError(ProfileError):
    """Cleanup failed with an explicit deletion and durability outcome."""

    def __init__(
        self,
        message: str,
        *,
        removed: tuple[Path, ...],
        durability_confirmed: bool,
    ) -> None:
        super().__init__(message)
        self.removed = removed
        self.durability_confirmed = durability_confirmed


def profile_payload_from_listing(
    listing: object, *, self_identity: str
) -> dict[str, dict[str, bool]]:
    """Normalize one complete Claude listing into the authoritative payload."""
    if not isinstance(listing, list):
        raise ProfileError("claude plugin list --json must return a JSON array")
    ids: list[str] = []
    for index, record in enumerate(listing):
        if not isinstance(record, dict):
            raise ProfileError(f"installed plugin record {index} must be an object")
        installed_id = record.get("id")
        if not isinstance(installed_id, str) or not installed_id:
            raise ProfileError(f"installed plugin record {index} has no valid id")
        ids.append(installed_id)
    companion_count = sum(item == COMPOUND_ENGINEERING_ID for item in ids)
    if companion_count != 1:
        raise ProfileError(
            "expected exactly one installed Compound Engineering companion "
            f"{COMPOUND_ENGINEERING_ID!r} record; found {companion_count}"
        )
    names = set(ids) - LEGACY_PLUGIN_IDS
    if self_identity not in names:
        raise ProfileError(
            f"selected plugin {self_identity!r} disappeared from the listing"
        )
    wanted = {self_identity, COMPOUND_ENGINEERING_ID}
    return {"enabledPlugins": {name: name in wanted for name in sorted(names)}}


def _profile_lock_timeout() -> int:
    raw = os.environ.get(
        "CORCH_PROFILE_LOCK_TIMEOUT_SECONDS",
        str(DEFAULT_PROFILE_LOCK_TIMEOUT_SECONDS),
    )
    try:
        timeout = int(raw)
    except ValueError as exc:
        raise ProfileError(
            "CORCH_PROFILE_LOCK_TIMEOUT_SECONDS must be an integer between 1 "
            f"and {MAX_PROFILE_LOCK_TIMEOUT_SECONDS}, got {raw!r}"
        ) from exc
    if not 1 <= timeout <= MAX_PROFILE_LOCK_TIMEOUT_SECONDS:
        raise ProfileError(
            "CORCH_PROFILE_LOCK_TIMEOUT_SECONDS must be between 1 and "
            f"{MAX_PROFILE_LOCK_TIMEOUT_SECONDS}, got {raw!r}"
        )
    return timeout


def _safe_parent(path: Path) -> tuple[Path, int]:
    try:
        pinned = pin_parent(path, create=True, label="profile path")
    except OSError as exc:
        raise ProfileError(f"profile directory is unsafe: {exc}") from exc
    metadata = os.fstat(pinned.fd)
    if metadata.st_uid != os.getuid() or metadata.st_mode & 0o022:
        pinned.close()
        raise ProfileError(
            "profile directory must be owned by the current user and not "
            f"group/world writable: {pinned.path}"
        )
    return pinned.path, pinned.fd


def _safe_state_fd(parent_fd: int, name: str, *, create: bool) -> int:
    flags = os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    if create:
        try:
            fd = os.open(name, flags, dir_fd=parent_fd)
        except FileNotFoundError:
            # Darwin can return ENOENT when two O_CREAT|O_NOFOLLOW opens race.
            # Give creation one winner, then open its published inode.
            try:
                fd = os.open(
                    name,
                    flags | os.O_CREAT | os.O_EXCL,
                    0o600,
                    dir_fd=parent_fd,
                )
            except FileExistsError:
                fd = os.open(name, flags, dir_fd=parent_fd)
    else:
        fd = os.open(name, flags, dir_fd=parent_fd)
    metadata = os.fstat(fd)
    if (
        not stat.S_ISREG(metadata.st_mode)
        or metadata.st_uid != os.getuid()
        or metadata.st_mode & 0o077
    ):
        os.close(fd)
        raise ProfileError(f"profile state {name} must be an owner-only regular file")
    return fd


def _acquire_lock(fd: int, path: Path, timeout: int) -> None:
    deadline = time.monotonic() + timeout
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except OSError as exc:
            if exc.errno not in {errno.EACCES, errno.EAGAIN}:
                raise ProfileError(
                    f"cannot acquire profile lock {path}: {exc}"
                ) from exc
            if time.monotonic() >= deadline:
                raise ProfileError(
                    f"profile lock {path} timed out after {timeout} seconds"
                ) from exc
            time.sleep(0.05)


def _read_baseline(parent_fd: int, name: str, path: Path) -> set[str]:
    try:
        fd = _safe_state_fd(parent_fd, name, create=False)
    except FileNotFoundError:
        return set()
    try:
        with os.fdopen(fd, encoding="utf-8") as stream:
            payload = json.load(stream)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProfileError(
            f"existing profile baseline {path} is unreadable: {exc}"
        ) from exc
    if not isinstance(payload, dict):
        raise ProfileError(f"existing profile baseline {path} must be a JSON object")
    plugins = payload.get("enabledPlugins") or {}
    if not isinstance(plugins, dict):
        raise ProfileError("existing profile enabledPlugins must be an object")
    return set(plugins) - LEGACY_PLUGIN_IDS


def _prepare(parent_fd: int, prefix: str, content: bytes) -> str:
    return prepare_bytes_at(parent_fd, prefix=prefix, content=content, mode=0o600)


def _fsync_parent(parent_fd: int) -> None:
    os.fsync(parent_fd)


def write_launch_profile_from_listing(
    listing: object,
    *,
    self_identity: str,
    baseline_path: Path,
    allow_shrink: bool = False,
) -> tuple[dict[str, Any], Path]:
    """Commit shrink history and return one never-reused settings path."""
    payload = profile_payload_from_listing(listing, self_identity=self_identity)
    encoded = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode()
    parent, parent_fd = _safe_parent(baseline_path)
    baseline_path = parent / baseline_path.name
    unique_tmp = _prepare(parent_fd, f".{baseline_path.name}.launch.", encoded)
    unique_name = (
        f"{baseline_path.stem}.launch-{os.getpid()}-{secrets.token_hex(12)}.json"
    )
    unique_path = parent / unique_name
    lock_name = f"{baseline_path.name}.lock"
    lock_path = parent / lock_name
    lock_fd: int | None = None
    baseline_tmp: str | None = None
    unique_published = False
    committed = False
    try:
        lock_fd = _safe_state_fd(parent_fd, lock_name, create=True)
        _acquire_lock(lock_fd, lock_path, _profile_lock_timeout())
        previous = _read_baseline(parent_fd, baseline_path.name, baseline_path)
        current = set(payload["enabledPlugins"])
        lost = previous - current
        if lost and not allow_shrink:
            raise ProfileError(
                f"enumeration lost {sorted(lost)} versus the existing profile; "
                "set CORCH_ALLOW_PROFILE_SHRINK=1 only after confirming those "
                "plugins were uninstalled"
            )

        os.replace(
            unique_tmp,
            unique_name,
            src_dir_fd=parent_fd,
            dst_dir_fd=parent_fd,
        )
        unique_published = True
        unique_tmp = ""
        _fsync_parent(parent_fd)

        baseline_tmp = _prepare(parent_fd, f".{baseline_path.name}.baseline.", encoded)
        os.replace(
            baseline_tmp,
            baseline_path.name,
            src_dir_fd=parent_fd,
            dst_dir_fd=parent_fd,
        )
        committed = True
        baseline_tmp = None
        try:
            _fsync_parent(parent_fd)
        except OSError as exc:
            raise ProfileError(
                "profile transaction committed but directory durability could "
                f"not be confirmed: {exc}"
            ) from exc
        return payload, unique_path
    except BaseException:
        if unique_published and not committed:
            try:
                os.unlink(unique_name, dir_fd=parent_fd)
                _fsync_parent(parent_fd)
            except OSError:
                pass
        raise
    finally:
        if baseline_tmp is not None:
            try:
                os.unlink(baseline_tmp, dir_fd=parent_fd)
            except FileNotFoundError:
                pass
        if unique_tmp:
            try:
                os.unlink(unique_tmp, dir_fd=parent_fd)
            except FileNotFoundError:
                pass
        if lock_fd is not None:
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
            finally:
                os.close(lock_fd)
        os.close(parent_fd)


def lease_launch_profile(path: Path) -> int:
    """Lock one exact profile inode and keep the lease across exec."""
    parent, parent_fd = _safe_parent(path)
    del parent
    fd: int | None = None
    try:
        fd = _safe_state_fd(parent_fd, path.name, create=False)
        if fd <= 2:
            minimum = 3
            command = getattr(fcntl, "F_DUPFD_CLOEXEC", fcntl.F_DUPFD)
            duplicate = fcntl.fcntl(fd, command, minimum)
            os.close(fd)
            fd = duplicate
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.set_inheritable(fd, True)
        return fd
    except OSError as exc:
        if fd is not None:
            os.close(fd)
        raise ProfileError(f"cannot lease launch profile {path}: {exc}") from exc
    finally:
        os.close(parent_fd)


def discard_launch_profile(path: Path) -> None:
    """Remove a profile whose exec handoff failed."""
    parent, parent_fd = _safe_parent(path)
    del parent
    try:
        os.unlink(path.name, dir_fd=parent_fd)
        _fsync_parent(parent_fd)
    except FileNotFoundError:
        pass
    finally:
        os.close(parent_fd)


def cleanup_launch_profiles(
    baseline_path: Path, *, dry_run: bool, retention_seconds: int = 86_400
) -> list[Path]:
    """Report or remove stale, unlocked profiles in one pinned namespace."""
    parent, parent_fd = _safe_parent(baseline_path)
    pattern = re.compile(
        rf"{re.escape(baseline_path.stem)}\.launch-[1-9][0-9]*-[0-9a-f]{{24}}\.json"
    )
    reserved_prefix = f"{baseline_path.stem}.launch-"
    lock_name = f"{baseline_path.name}.lock"
    lock_path = parent / lock_name
    lock_fd: int | None = None
    candidates: list[Path] = []
    deleted: list[str] = []
    try:
        lock_fd = _safe_state_fd(parent_fd, lock_name, create=True)
        _acquire_lock(lock_fd, lock_path, _profile_lock_timeout())
        cutoff = time.time() - retention_seconds
        try:
            for name in sorted(listdir_at(parent_fd)):
                if pattern.fullmatch(name) is None:
                    if name.startswith(reserved_prefix):
                        raise ProfileError(
                            f"malformed launch profile candidate: {parent / name}"
                        )
                    continue
                if len(candidates) >= MAX_PROFILE_CLEANUP_BATCH:
                    break
                try:
                    fd = _safe_state_fd(parent_fd, name, create=False)
                except FileNotFoundError:
                    continue
                except OSError as exc:
                    raise ProfileError(
                        f"unsafe launch profile candidate {parent / name}: {exc}"
                    ) from exc
                try:
                    metadata = os.fstat(fd)
                    if metadata.st_mtime > cutoff:
                        continue
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except OSError as exc:
                        if exc.errno in {errno.EACCES, errno.EAGAIN}:
                            continue
                        raise
                    candidate = parent / name
                    candidates.append(candidate)
                    if dry_run:
                        continue
                    pathname = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
                    opened = os.fstat(fd)
                    if (pathname.st_dev, pathname.st_ino) != (
                        opened.st_dev,
                        opened.st_ino,
                    ):
                        raise ProfileError(
                            f"launch profile changed during cleanup: {candidate}"
                        )
                    os.unlink(name, dir_fd=parent_fd)
                    deleted.append(name)
                finally:
                    os.close(fd)
        except (OSError, ProfileError) as exc:
            if isinstance(exc, ProfileError) and not deleted:
                raise
            durability_confirmed = True
            if deleted:
                try:
                    _fsync_parent(parent_fd)
                except OSError as sync_exc:
                    durability_confirmed = False
                    exc.add_note(
                        "directory durability could not be confirmed after "
                        f"removing {len(deleted)} launch profile(s): {sync_exc}"
                    )
            removed = tuple(parent / name for name in deleted)
            raise ProfileCleanupError(
                "cleanup failed after removing "
                f"{len(removed)} launch profile(s); "
                f"deletion durability {'confirmed' if durability_confirmed else 'unconfirmed'}: "
                f"{exc}",
                removed=removed,
                durability_confirmed=durability_confirmed,
            ) from exc
        if deleted:
            removed = tuple(parent / name for name in deleted)
            try:
                _fsync_parent(parent_fd)
            except OSError as exc:
                raise ProfileCleanupError(
                    "cleanup removed "
                    f"{len(removed)} launch profile(s), but directory "
                    f"durability could not be confirmed: {exc}",
                    removed=removed,
                    durability_confirmed=False,
                ) from exc
        return candidates
    finally:
        if lock_fd is not None:
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
            finally:
                os.close(lock_fd)
        os.close(parent_fd)
