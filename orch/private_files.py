"""Descriptor-pinned owner-mode filesystem primitives."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import grp
import os
from pathlib import Path
import pwd
import secrets
import stat


_DIR_FD_SUPPORTED = all(
    operation in os.supports_dir_fd
    for operation in (os.open, os.mkdir, os.stat, os.unlink)
)
_LISTDIR_FD_SUPPORTED = os.listdir in os.supports_fd
_READLINK_DIR_FD_SUPPORTED = os.readlink in os.supports_dir_fd


class AtomicWriteError(OSError):
    """Atomic publication failed with an explicit commit boundary."""

    def __init__(self, message: str, *, committed: bool) -> None:
        super().__init__(message)
        self.committed = committed


def _secure_open_flags(*, directory: bool = False) -> int:
    """Return required Unix open flags or refuse instead of weakening trust."""
    missing = [
        name
        for name in (("O_NOFOLLOW", "O_DIRECTORY") if directory else ("O_NOFOLLOW",))
        if not getattr(os, name, 0)
    ]
    if os.name != "posix" or not _DIR_FD_SUPPORTED:
        missing.append("dir_fd operations")
    if missing:
        raise OSError(
            "secure descriptor-relative filesystem operations are unavailable: "
            + ", ".join(missing)
        )
    flags = os.O_RDONLY | os.O_NOFOLLOW
    if directory:
        flags |= os.O_DIRECTORY
    return flags


@dataclass(frozen=True)
class PinnedParent:
    path: Path
    fd: int
    name: str

    def close(self) -> None:
        os.close(self.fd)


@lru_cache(maxsize=None)
def _private_group(gid: int) -> bool:
    try:
        current = pwd.getpwuid(os.getuid()).pw_name
        members = set(grp.getgrgid(gid).gr_mem)
    except KeyError:
        return False
    members.update(entry.pw_name for entry in pwd.getpwall() if entry.pw_gid == gid)
    return not (members - {current, "root"})


def _trusted_directory(metadata: os.stat_result, *, is_final: bool) -> bool:
    if not stat.S_ISDIR(metadata.st_mode):
        return False
    uid = os.getuid()
    if metadata.st_uid not in {0, uid}:
        return False
    if metadata.st_mode & stat.S_IWOTH:
        return (
            not is_final
            and metadata.st_uid == 0
            and bool(metadata.st_mode & stat.S_ISVTX)
        )
    if metadata.st_mode & stat.S_IWGRP:
        return _private_group(metadata.st_gid)
    return True


def pin_parent(path: Path, *, create: bool, label: str) -> PinnedParent:
    """Pin every ancestor of path and return its trusted final parent."""
    lexical = path.expanduser()
    if lexical.name in {"", ".", ".."}:
        raise OSError(f"{label} must name a file: {path}")
    if not lexical.is_absolute():
        lexical = Path.cwd() / lexical
    lexical = Path(os.path.normpath(lexical))
    if lexical.name in {"", ".", ".."}:
        raise OSError(f"{label} must name a file: {path}")

    flags = _secure_open_flags(directory=True)
    current = os.open("/", flags)
    try:
        parts = lexical.parent.parts[1:]
        for index, part in enumerate(parts):
            final = index == len(parts) - 1
            try:
                child = os.open(part, flags, dir_fd=current)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(part, 0o700, dir_fd=current)
                    os.fsync(current)
                except FileExistsError:
                    pass
                child = os.open(part, flags, dir_fd=current)
            metadata = os.fstat(child)
            if not _trusted_directory(metadata, is_final=final):
                os.close(child)
                raise OSError(
                    f"{label} ancestor must be a trusted non-writable directory: "
                    f"{Path('/').joinpath(*parts[: index + 1])}"
                )
            os.close(current)
            current = child
        return PinnedParent(lexical.parent, current, lexical.name)
    except BaseException:
        try:
            os.close(current)
        except OSError:
            pass
        raise


def listdir_at(directory_fd: int) -> list[str]:
    """List one pinned directory or refuse unsupported fd semantics."""
    if not _LISTDIR_FD_SUPPORTED:
        raise OSError("descriptor-relative directory listing is unavailable")
    return os.listdir(directory_fd)


def _collapse_components(parts: list[str]) -> list[str]:
    collapsed: list[str] = []
    for part in parts:
        if part in {"", "."}:
            continue
        if part == "..":
            if collapsed:
                collapsed.pop()
            continue
        collapsed.append(part)
    return collapsed


def _trusted_file_path(path: Path, *, label: str, resolve_symlinks: bool) -> Path:
    lexical = path.expanduser()
    if not lexical.is_absolute():
        lexical = Path.cwd() / lexical
    lexical = Path(os.path.normpath(lexical))
    if lexical.name in {"", ".", ".."}:
        raise OSError(f"{label} must name a file: {path}")

    directory_flags = _secure_open_flags(directory=True)
    file_flags = _secure_open_flags()
    pending = list(lexical.parts[1:])
    canonical: list[str] = []
    symlink_hops = 0
    current = os.open("/", directory_flags)
    file_fd: int | None = None
    try:
        while pending:
            part = pending.pop(0)
            metadata = os.stat(part, dir_fd=current, follow_symlinks=False)
            if stat.S_ISLNK(metadata.st_mode):
                if not resolve_symlinks:
                    raise OSError(f"{label} path must not contain symlinks: {lexical}")
                if metadata.st_uid not in {0, os.getuid()}:
                    raise OSError(
                        f"{label} path contains an untrusted symlink: {lexical}"
                    )
                if not _READLINK_DIR_FD_SUPPORTED:
                    raise OSError(
                        "descriptor-relative symlink resolution is unavailable"
                    )
                symlink_hops += 1
                if symlink_hops > 40:
                    raise OSError(f"{label} path contains too many symlinks")
                target = Path(os.readlink(part, dir_fd=current))
                target_parts = (
                    list(target.parts[1:])
                    if target.is_absolute()
                    else [*canonical, *target.parts]
                )
                pending = _collapse_components([*target_parts, *pending])
                canonical = []
                root = os.open("/", directory_flags)
                os.close(current)
                current = root
                continue

            if pending:
                child = os.open(part, directory_flags, dir_fd=current)
                child_metadata = os.fstat(child)
                if not _trusted_directory(child_metadata, is_final=len(pending) == 1):
                    os.close(child)
                    raise OSError(
                        f"{label} ancestor must be a trusted non-writable "
                        f"directory: {Path('/').joinpath(*canonical, part)}"
                    )
                os.close(current)
                current = child
                canonical.append(part)
                continue

            file_fd = os.open(part, file_flags, dir_fd=current)
            file_metadata = os.fstat(file_fd)
            if (
                not stat.S_ISREG(file_metadata.st_mode)
                or file_metadata.st_uid not in {0, os.getuid()}
                or file_metadata.st_mode & 0o022
            ):
                raise OSError(f"{label} must be a trusted non-writable regular file")
            return Path("/").joinpath(*canonical, part)
        raise OSError(f"{label} must name a file: {path}")
    finally:
        if file_fd is not None:
            os.close(file_fd)
        os.close(current)


def validate_trusted_file(path: Path, *, label: str) -> Path:
    """Validate one lexical regular-file path without following symlinks."""
    return _trusted_file_path(path, label=label, resolve_symlinks=False)


def resolve_trusted_file(path: Path, *, label: str) -> Path:
    """Resolve symlinks by directory fd, then validate the canonical file."""
    return _trusted_file_path(path, label=label, resolve_symlinks=True)


def _existing_target_is_safe(parent_fd: int, name: str, *, label: str) -> None:
    try:
        metadata = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    if (
        not stat.S_ISREG(metadata.st_mode)
        or metadata.st_uid != os.getuid()
        or metadata.st_mode & 0o022
    ):
        raise OSError(f"existing {label} must be a trusted regular file")


def prepare_bytes_at(parent_fd: int, *, prefix: str, content: bytes, mode: int) -> str:
    """Create and fsync one private temporary through a directory fd."""
    name = f"{prefix}{secrets.token_hex(12)}"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _secure_open_flags()
    fd = os.open(name, flags, mode, dir_fd=parent_fd)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as stream:
            fd = -1
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        return name
    except BaseException:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            os.unlink(name, dir_fd=parent_fd)
        except OSError:
            pass
        raise


def atomic_write_text(path: Path, content: str, *, mode: int = 0o600) -> None:
    """Fsync and replace path using only a pinned parent descriptor."""
    try:
        pinned = pin_parent(path, create=True, label="target path")
        _existing_target_is_safe(pinned.fd, pinned.name, label="target")
    except OSError as exc:
        if "pinned" in locals():
            try:
                pinned.close()
            except OSError:
                pass
        raise AtomicWriteError(str(exc), committed=False) from exc

    temporary = f".{pinned.name}.{secrets.token_hex(12)}"
    committed = False
    try:
        temporary = prepare_bytes_at(
            pinned.fd,
            prefix=f".{pinned.name}.",
            content=content.encode("utf-8"),
            mode=mode,
        )
        os.replace(
            temporary,
            pinned.name,
            src_dir_fd=pinned.fd,
            dst_dir_fd=pinned.fd,
        )
        committed = True
        os.fsync(pinned.fd)
    except OSError as exc:
        raise AtomicWriteError(str(exc), committed=committed) from exc
    finally:
        try:
            os.unlink(temporary, dir_fd=pinned.fd)
        except OSError:
            pass
        try:
            pinned.close()
        except OSError:
            pass
