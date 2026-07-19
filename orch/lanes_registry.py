"""Dependency-free filesystem backend for the cmux lane registry.

The CLI owns cmux discovery and terminal transport.  This module owns the
security-sensitive path validation, lock ownership, and atomic publication
mechanics so they can be reviewed and tested independently.
"""

from __future__ import annotations

import json
import os
import secrets
import stat
import time

from orch.lanes_contract import (
    LanesContractError,
    empty_lanes_document,
    normalize_discovered_lanes,
    validate_lanes_document,
)


PACKAGE_ROOT = os.path.dirname(os.path.realpath(__file__))
PLUGIN_ROOT = os.path.dirname(PACKAGE_ROOT)


def _plugin_default_lanes() -> str:
    source_default = os.path.join(PLUGIN_ROOT, "lanes.default.json")
    if os.path.isfile(source_default):
        return source_default
    return os.path.join(PACKAGE_ROOT, "_runtime", "lanes.default.json")


class LanesConfigError(RuntimeError):
    """A lane-registry file or mutation target is invalid or unsafe."""


def _validate_cfg(cfg: object, path: str) -> dict:
    try:
        return validate_lanes_document(cfg, source=path)
    except LanesContractError as exc:
        raise LanesConfigError(str(exc)) from exc


def load_cfg(path: str) -> dict:
    if not os.path.exists(path):
        return empty_lanes_document()
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LanesConfigError(
            f"lanes registry {path} could not be loaded: {exc}"
        ) from exc
    return _validate_cfg(raw, path)


def _path_within(path: str, root: str) -> bool:
    try:
        return os.path.commonpath(
            [os.path.realpath(path), os.path.realpath(root)]
        ) == os.path.realpath(root)
    except ValueError:
        return False


def _has_symlink_component(path: str) -> bool:
    current = os.path.abspath(path)
    while True:
        if os.path.islink(current):
            return True
        parent = os.path.dirname(current)
        if parent == current:
            return False
        current = parent


def _assert_parent_identity(parent: str, parent_fd: int) -> None:
    """Prove the pinned directory is still named by ``parent`` and is real."""

    try:
        named = os.stat(parent, follow_symlinks=False)
        pinned = os.fstat(parent_fd)
    except OSError as exc:
        raise LanesConfigError(
            f"lanes registry parent changed during publication: {parent}: {exc}"
        ) from exc
    if (
        not stat.S_ISDIR(named.st_mode)
        or not os.path.samestat(named, pinned)
        or _has_symlink_component(parent)
    ):
        raise LanesConfigError(
            f"lanes registry parent changed during publication: {parent}"
        )


def _validate_mutable_registry_path(path: str) -> str:
    """Return an absolute safe mutation target or fail before any cmux call."""

    absolute = os.path.abspath(path)
    if os.path.realpath(absolute) == os.path.realpath(_plugin_default_lanes()):
        raise LanesConfigError(
            f"lanes registry {path} is the read-only plugin default; use"
            " --config PATH, CMUX_LANES, or a project .orchestration/lanes.json"
        )
    if _has_symlink_component(absolute):
        raise LanesConfigError(
            f"lanes registry destination {path} contains a symlink and is unsafe"
        )

    forbidden = [PLUGIN_ROOT, os.path.expanduser("~/.claude/plugins/cache")]
    plugin_data = os.environ.get("CLAUDE_PLUGIN_DATA")
    if plugin_data:
        forbidden.append(plugin_data)
    for root in forbidden:
        if _path_within(absolute, root):
            raise LanesConfigError(
                f"lanes registry destination {path} is inside plugin/cache data"
            )
    return absolute


class _PinnedRegistryParent:
    """Create, validate, and pin the real parent used for every writer syscall."""

    def __init__(self, target: str):
        self.target = target
        self.parent = os.path.dirname(target)
        self.fd: int | None = None

    def __enter__(self) -> int:
        try:
            os.makedirs(self.parent, exist_ok=True)
        except OSError as exc:
            raise LanesConfigError(
                f"could not create lanes registry directory {self.parent}: {exc}"
            ) from exc
        _validate_mutable_registry_path(self.target)
        flags = os.O_RDONLY
        flags |= getattr(os, "O_DIRECTORY", 0)
        flags |= getattr(os, "O_NOFOLLOW", 0)
        try:
            self.fd = os.open(self.parent, flags)
            _assert_parent_identity(self.parent, self.fd)
        except BaseException as exc:
            if self.fd is not None:
                os.close(self.fd)
                self.fd = None
            if isinstance(exc, OSError):
                raise LanesConfigError(
                    f"could not safely pin lanes registry parent"
                    f" {self.parent}: {exc}"
                ) from exc
            raise
        return self.fd

    def __exit__(self, _exc_type, _exc, _tb):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


def _open_relative(parent_fd: int, name: str, flags: int, mode: int = 0o600) -> int:
    return os.open(
        name,
        flags | getattr(os, "O_NOFOLLOW", 0),
        mode,
        dir_fd=parent_fd,
    )


def _load_cfg_pinned(parent_fd: int, name: str, path: str) -> dict:
    try:
        fd = _open_relative(parent_fd, name, os.O_RDONLY)
    except FileNotFoundError:
        return empty_lanes_document()
    except OSError as exc:
        raise LanesConfigError(
            f"lanes registry {path} could not be loaded safely: {exc}"
        ) from exc
    try:
        with os.fdopen(fd, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LanesConfigError(
            f"lanes registry {path} could not be loaded: {exc}"
        ) from exc
    return _validate_cfg(raw, path)


def _process_is_live(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class _RegistryLock:
    """Owned mkdir lock; live owners refuse and dead owners are reclaimed."""

    def __init__(self, parent_fd: int, target_name: str, path: str):
        self.parent_fd = parent_fd
        self.name = f"{target_name}.lock"
        self.path = f"{path}.lock"
        self.token = secrets.token_hex(16)
        self.lock_fd: int | None = None
        self.held = False

    def _open_lock(self) -> int:
        flags = os.O_RDONLY
        flags |= getattr(os, "O_DIRECTORY", 0)
        return _open_relative(self.parent_fd, self.name, flags)

    def _path_matches_fd(self, lock_fd: int) -> bool:
        try:
            named = os.stat(
                self.name, dir_fd=self.parent_fd, follow_symlinks=False
            )
            pinned = os.fstat(lock_fd)
        except OSError:
            return False
        return stat.S_ISDIR(named.st_mode) and os.path.samestat(named, pinned)

    def _read_owner(self, lock_fd: int) -> dict:
        try:
            owner_fd = _open_relative(lock_fd, "owner.json", os.O_RDONLY)
            with os.fdopen(owner_fd, encoding="utf-8") as f:
                owner = json.load(f)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise LanesConfigError(
                f"lanes registry lock {self.path} has missing or malformed"
                " ownership; verify no writer is running, then remove this"
                f" lock directory manually: {exc}"
            ) from exc
        pid = owner.get("pid") if isinstance(owner, dict) else None
        token = owner.get("token") if isinstance(owner, dict) else None
        if (
            isinstance(pid, bool)
            or not isinstance(pid, int)
            or pid <= 0
            or not isinstance(token, str)
            or not token
        ):
            raise LanesConfigError(
                f"lanes registry lock {self.path} has invalid ownership; verify"
                " no writer is running, then remove it manually"
            )
        return owner

    def _remove_owned_lock(self, lock_fd: int, token: str) -> None:
        if not self._path_matches_fd(lock_fd):
            raise LanesConfigError(
                f"lanes registry lock ownership changed; refusing to remove"
                f" another writer's lock: {self.path}"
            )
        owner = self._read_owner(lock_fd)
        if owner["token"] != token:
            raise LanesConfigError(
                f"lanes registry lock token changed; refusing to remove another"
                f" writer's lock: {self.path}"
            )
        os.unlink("owner.json", dir_fd=lock_fd)
        os.fsync(lock_fd)
        if not self._path_matches_fd(lock_fd):
            raise LanesConfigError(
                f"lanes registry lock ownership changed during release;"
                f" refusing to remove another writer's lock: {self.path}"
            )
        os.rmdir(self.name, dir_fd=self.parent_fd)
        os.fsync(self.parent_fd)

    def _reclaim_if_stale(self) -> bool:
        try:
            lock_fd = self._open_lock()
        except FileNotFoundError:
            return True
        except OSError as exc:
            raise LanesConfigError(
                f"lanes registry lock {self.path} is unsafe or unreadable: {exc}"
            ) from exc
        try:
            if not self._path_matches_fd(lock_fd):
                raise LanesConfigError(
                    f"lanes registry lock changed while inspecting {self.path}"
                )
            owner = self._read_owner(lock_fd)
            pid = owner["pid"]
            if _process_is_live(pid):
                raise LanesConfigError(
                    f"live lanes registry writer holds {self.path}"
                    f" (pid={pid}, token={owner['token']}); wait for that process"
                    " to finish and retry"
                )
            self._remove_owned_lock(lock_fd, owner["token"])
            return True
        finally:
            os.close(lock_fd)

    def __enter__(self):
        while True:
            try:
                os.mkdir(self.name, 0o700, dir_fd=self.parent_fd)
                break
            except FileExistsError:
                if self._reclaim_if_stale():
                    continue
            except OSError as exc:
                raise LanesConfigError(
                    f"could not acquire lanes registry lock {self.path}: {exc}"
                ) from exc
        try:
            self.lock_fd = self._open_lock()
            if not self._path_matches_fd(self.lock_fd):
                raise LanesConfigError(
                    f"lanes registry lock changed while acquiring {self.path}"
                )
            owner = {
                "pid": os.getpid(),
                "token": self.token,
                "started": time.time(),
            }
            owner_fd = _open_relative(
                self.lock_fd,
                "owner.json",
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600,
            )
            with os.fdopen(owner_fd, "w", encoding="utf-8") as f:
                json.dump(owner, f, sort_keys=True)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            os.fsync(self.lock_fd)
            os.fsync(self.parent_fd)
        except BaseException:
            if self.lock_fd is not None:
                matches = self._path_matches_fd(self.lock_fd)
                if matches:
                    try:
                        os.unlink("owner.json", dir_fd=self.lock_fd)
                    except OSError:
                        pass
                os.close(self.lock_fd)
                self.lock_fd = None
                if matches:
                    try:
                        os.rmdir(self.name, dir_fd=self.parent_fd)
                    except OSError:
                        pass
            raise
        self.held = True
        return self

    def __exit__(self, _exc_type, _exc, _tb):
        if self.held and self.lock_fd is not None:
            lock_fd = self.lock_fd
            self.lock_fd = None
            self.held = False
            try:
                self._remove_owned_lock(lock_fd, self.token)
            except OSError as exc:
                raise LanesConfigError(
                    f"could not release lanes registry lock {self.path}: {exc}"
                ) from exc
            finally:
                os.close(lock_fd)


def _atomic_replace_cfg(
    cfg: dict,
    path: str,
    *,
    parent_fd: int,
    parent: str,
    target_name: str,
) -> None:
    candidate = _validate_cfg(
        normalize_discovered_lanes(cfg, source=path), path
    )
    staging = f".lanes.{os.getpid()}.{secrets.token_hex(12)}.tmp"
    fd = _open_relative(
        parent_fd,
        staging,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL,
        0o600,
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(candidate, f, indent=2, sort_keys=True)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        _assert_parent_identity(parent, parent_fd)
        os.replace(
            staging,
            target_name,
            src_dir_fd=parent_fd,
            dst_dir_fd=parent_fd,
        )
        os.fsync(parent_fd)
        _assert_parent_identity(parent, parent_fd)
    except BaseException:
        try:
            os.unlink(staging, dir_fd=parent_fd)
        except FileNotFoundError:
            pass
        raise


def save_cfg(cfg: dict, path: str, *, atomic_replace_cfg=_atomic_replace_cfg) -> None:
    """Publish ``cfg`` safely, optionally through an injected publisher."""

    target = _validate_mutable_registry_path(path)
    parent = os.path.dirname(target)
    target_name = os.path.basename(target)
    with _PinnedRegistryParent(target) as parent_fd:
        with _RegistryLock(parent_fd, target_name, target):
            _load_cfg_pinned(parent_fd, target_name, target)
            atomic_replace_cfg(
                cfg,
                target,
                parent_fd=parent_fd,
                parent=parent,
                target_name=target_name,
            )
