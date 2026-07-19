from pathlib import Path

import pytest

from orch import private_files


def test_secure_path_operations_fail_closed_without_nofollow(tmp_path, monkeypatch):
    monkeypatch.delattr(private_files.os, "O_NOFOLLOW")
    with pytest.raises(OSError, match="secure descriptor-relative"):
        private_files.pin_parent(tmp_path / "value", create=False, label="test")


def test_directory_listing_fails_closed_without_fd_support(tmp_path, monkeypatch):
    fd = private_files.os.open(tmp_path, private_files.os.O_RDONLY)
    monkeypatch.setattr(private_files, "_LISTDIR_FD_SUPPORTED", False)
    try:
        with pytest.raises(OSError, match="directory listing"):
            private_files.listdir_at(fd)
    finally:
        private_files.os.close(fd)


def test_atomic_write_supports_relative_paths(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    private_files.atomic_write_text(Path("private/value.txt"), "ok\n")
    assert (tmp_path / "private" / "value.txt").read_text() == "ok\n"


def test_pin_parent_rejects_world_writable_final_parent(tmp_path):
    parent = tmp_path / "unsafe"
    parent.mkdir(mode=0o700)
    parent.chmod(0o777)
    with pytest.raises(OSError, match="trusted non-writable"):
        private_files.pin_parent(parent / "value", create=False, label="test")


def test_validate_trusted_file_rejects_symlink_leaf_and_ancestor(tmp_path):
    real_parent = tmp_path / "real"
    real_parent.mkdir()
    trusted = real_parent / "python"
    trusted.write_text("trusted")
    trusted.chmod(0o755)
    leaf_link = real_parent / "python-link"
    leaf_link.symlink_to(trusted)
    ancestor_link = tmp_path / "linked-parent"
    ancestor_link.symlink_to(real_parent, target_is_directory=True)

    with pytest.raises(OSError):
        private_files.validate_trusted_file(leaf_link, label="interpreter")
    with pytest.raises(OSError):
        private_files.validate_trusted_file(
            ancestor_link / trusted.name, label="interpreter"
        )


def test_resolve_trusted_file_follows_symlinks_by_descriptor(tmp_path):
    real_parent = tmp_path / "real"
    real_parent.mkdir()
    trusted = real_parent / "python"
    trusted.write_text("trusted")
    trusted.chmod(0o755)
    ancestor_link = tmp_path / "linked-parent"
    ancestor_link.symlink_to(real_parent, target_is_directory=True)
    leaf_link = real_parent / "python-link"
    leaf_link.symlink_to(trusted.name)

    assert (
        private_files.resolve_trusted_file(
            ancestor_link / leaf_link.name, label="interpreter"
        )
        == trusted
    )


def test_resolve_trusted_file_rejects_untrusted_symlink_owner(tmp_path, monkeypatch):
    trusted = tmp_path / "python"
    trusted.write_text("trusted")
    trusted.chmod(0o755)
    linked = tmp_path / "python-link"
    linked.symlink_to(trusted.name)
    real_stat = private_files.os.stat

    def report_untrusted_symlink(*args, **kwargs):
        metadata = real_stat(*args, **kwargs)
        if private_files.stat.S_ISLNK(metadata.st_mode):
            fields = list(metadata)
            fields[4] = private_files.os.getuid() + 1
            return private_files.os.stat_result(fields)
        return metadata

    monkeypatch.setattr(private_files.os, "stat", report_untrusted_symlink)
    with pytest.raises(OSError, match="untrusted symlink"):
        private_files.resolve_trusted_file(linked, label="interpreter")


def test_atomic_write_marks_replace_failure_as_not_committed(tmp_path, monkeypatch):
    target = tmp_path / "value"
    target.write_text("old")

    def fail_replace(*args, **kwargs):
        raise OSError("replace failed")

    monkeypatch.setattr(private_files.os, "replace", fail_replace)
    with pytest.raises(private_files.AtomicWriteError) as caught:
        private_files.atomic_write_text(target, "new")
    assert caught.value.committed is False
    assert target.read_text() == "old"


def test_atomic_write_marks_parent_fsync_failure_as_committed(tmp_path, monkeypatch):
    target = tmp_path / "value"
    target.write_text("old")
    real_fsync = private_files.os.fsync
    calls = 0

    def fail_parent(fd):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("directory fsync failed")
        return real_fsync(fd)

    monkeypatch.setattr(private_files.os, "fsync", fail_parent)
    with pytest.raises(private_files.AtomicWriteError) as caught:
        private_files.atomic_write_text(target, "new")
    assert caught.value.committed is True
    assert target.read_text() == "new"
