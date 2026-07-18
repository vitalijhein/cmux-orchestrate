"""Locked baseline history and immutable per-launch settings publication."""

from __future__ import annotations

import errno
import fcntl
import json
import os
from pathlib import Path
import secrets
import stat
import tempfile
import time
from typing import Any

from orch.launcher_contract import (
    COMPOUND_ENGINEERING_ID,
    LEGACY_PLUGIN_IDS,
    ProfileError,
)


DEFAULT_PROFILE_LOCK_TIMEOUT_SECONDS = 30
MAX_PROFILE_LOCK_TIMEOUT_SECONDS = 300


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
    return {
        "enabledPlugins": {
            name: name in wanted for name in sorted(names)
        }
    }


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
    parent = path.parent
    if not parent.is_absolute():
        raise ProfileError(f"profile path must be absolute: {path}")
    try:
        parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    except OSError as exc:
        raise ProfileError(f"cannot create private profile directory: {exc}") from exc
    try:
        named = parent.lstat()
        resolved = parent.resolve(strict=True)
    except OSError as exc:
        raise ProfileError(f"profile directory is unsafe: {parent}: {exc}") from exc
    if resolved != parent or not stat.S_ISDIR(named.st_mode):
        raise ProfileError(
            f"profile directory must be a real, non-symlink directory: {parent}"
        )
    if named.st_uid != os.getuid():
        raise ProfileError(f"profile directory is not owned by this user: {parent}")
    if named.st_mode & 0o022:
        raise ProfileError(
            f"profile directory must not be group/world writable: {parent}"
        )
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        parent_fd = os.open(parent, flags)
        pinned = os.fstat(parent_fd)
    except OSError as exc:
        raise ProfileError(f"cannot pin profile directory {parent}: {exc}") from exc
    if not os.path.samestat(named, pinned):
        os.close(parent_fd)
        raise ProfileError(f"profile directory changed during validation: {parent}")
    return parent, parent_fd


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
        raise ProfileError(
            f"profile state {name} must be an owner-only regular file"
        )
    return fd


def _acquire_lock(fd: int, path: Path, timeout: int) -> None:
    deadline = time.monotonic() + timeout
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except OSError as exc:
            if exc.errno not in {errno.EACCES, errno.EAGAIN}:
                raise ProfileError(f"cannot acquire profile lock {path}: {exc}") from exc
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
        raise ProfileError(f"existing profile baseline {path} is unreadable: {exc}") from exc
    if not isinstance(payload, dict):
        raise ProfileError(f"existing profile baseline {path} must be a JSON object")
    plugins = payload.get("enabledPlugins") or {}
    if not isinstance(plugins, dict):
        raise ProfileError("existing profile enabledPlugins must be an object")
    return set(plugins) - LEGACY_PLUGIN_IDS


def _prepare(parent: Path, prefix: str, content: bytes) -> Path:
    fd, raw_path = tempfile.mkstemp(prefix=prefix, dir=parent)
    path = Path(raw_path)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        raise
    return path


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
    unique_tmp = _prepare(parent, f".{baseline_path.name}.launch.", encoded)
    unique_name = (
        f"{baseline_path.stem}.launch-{os.getpid()}-{secrets.token_hex(12)}.json"
    )
    unique_path = parent / unique_name
    lock_name = f"{baseline_path.name}.lock"
    lock_path = parent / lock_name
    lock_fd: int | None = None
    baseline_tmp: Path | None = None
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

        os.link(
            unique_tmp,
            unique_name,
            dst_dir_fd=parent_fd,
            follow_symlinks=False,
        )
        unique_published = True
        unique_tmp.unlink()
        _fsync_parent(parent_fd)

        baseline_tmp = _prepare(parent, f".{baseline_path.name}.baseline.", encoded)
        os.replace(
            baseline_tmp,
            baseline_path.name,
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
                baseline_tmp.unlink()
            except FileNotFoundError:
                pass
        try:
            unique_tmp.unlink()
        except FileNotFoundError:
            pass
        if lock_fd is not None:
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
            finally:
                os.close(lock_fd)
        os.close(parent_fd)
