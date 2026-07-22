"""Isolated writable-worktree preparation and validation contracts."""

from __future__ import annotations

from dataclasses import replace
import os
from pathlib import Path
import re
import subprocess
from types import SimpleNamespace

import pytest

from orch.worktrees import (
    DetachedWorktreeRecord,
    WorktreeError,
    WorktreeRecord,
    derive_worktree_names,
    prepare_detached_worktree,
    prepare_worktree,
    remove_inactive_worktree,
    validate_detached_worktree,
    validate_writable_worktree,
)


def _git(path: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(path), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout.strip()


@pytest.fixture
def repository(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "repository"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    _git(repo, "config", "user.email", "orch-tests@example.invalid")
    _git(repo, "config", "user.name", "Orch Tests")
    (repo / "tracked.txt").write_text("base\n", encoding="utf-8")
    _git(repo, "add", "tracked.txt")
    _git(repo, "commit", "-qm", "base")
    return repo, _git(repo, "rev-parse", "HEAD")


def test_derived_names_are_deterministic_and_git_safe():
    first = derive_worktree_names(node="Node_One.v2", lease_id="lease:alpha")
    second = derive_worktree_names(node="Node_One.v2", lease_id="lease:alpha")

    assert first == second
    branch, directory = first
    assert re.fullmatch(r"orch/node-one-v2-[0-9a-f]{12}", branch)
    assert re.fullmatch(r"node-one-v2-[0-9a-f]{12}", directory)


def test_prepare_records_exact_clean_isolated_worktree(repository, tmp_path):
    repo, base = repository
    root = tmp_path / "worktrees"

    record = prepare_worktree(
        repository_root=repo,
        operator_root=root,
        node="node-one",
        lease_id="lease-one",
        base=base,
    )

    metadata = os.stat(record.path, follow_symlinks=False)
    assert record == WorktreeRecord(
        lease_id="lease-one",
        node="node-one",
        repository_root=repo,
        operator_root=root,
        base=base,
        branch=record.branch,
        path=record.path,
        device=metadata.st_dev,
        inode=metadata.st_ino,
    )
    assert record.path.parent == root
    assert _git(record.path, "rev-parse", "HEAD") == base
    assert _git(record.path, "symbolic-ref", "--short", "HEAD") == record.branch
    assert _git(record.path, "status", "--porcelain=v1", "--untracked-files=all") == ""
    assert validate_writable_worktree(record) == record


def test_prepare_records_exact_clean_detached_review_worktree(repository, tmp_path):
    repo, base = repository
    root = tmp_path / "review-worktrees"

    record = prepare_detached_worktree(
        repository_root=repo,
        operator_root=root,
        node="node-one",
        lease_id="review-lease-one",
        subject_revision=base,
    )

    metadata = os.stat(record.path, follow_symlinks=False)
    assert record == DetachedWorktreeRecord(
        lease_id="review-lease-one",
        node="node-one",
        repository_root=repo,
        operator_root=root,
        subject_revision=base,
        path=record.path,
        device=metadata.st_dev,
        inode=metadata.st_ino,
    )
    assert record.path != repo
    assert _git(record.path, "rev-parse", "HEAD") == base
    assert _git(record.path, "branch", "--show-current") == ""
    assert _git(record.path, "status", "--porcelain=v1", "--untracked-files=all") == ""
    assert validate_detached_worktree(record) == record


@pytest.mark.parametrize("mutation", ["modified", "moved", "replaced"])
def test_validate_detached_review_refuses_mutation(
    repository, tmp_path, mutation
):
    repo, base = repository
    record = prepare_detached_worktree(
        repository_root=repo,
        operator_root=tmp_path / "review-worktrees",
        node="node-one",
        lease_id="review-lease-one",
        subject_revision=base,
    )
    if mutation == "modified":
        (record.path / "untracked.txt").write_text("mutation\n", encoding="utf-8")
    elif mutation == "moved":
        _git(record.path, "switch", "-c", "review-tampered")
    else:
        original = record.path.with_name(record.path.name + "-original")
        record.path.rename(original)
        record.path.mkdir()

    with pytest.raises(WorktreeError, match="dirty|detached|identity changed"):
        validate_detached_worktree(record)


def test_prepare_requires_an_exact_base_sha(repository, tmp_path):
    repo, _base = repository

    with pytest.raises(WorktreeError, match="exact 40-character"):
        prepare_worktree(
            repository_root=repo,
            operator_root=tmp_path / "worktrees",
            node="node-one",
            lease_id="lease-one",
            base="HEAD",
        )


def test_prepare_refuses_symlinked_operator_root(repository, tmp_path):
    repo, base = repository
    actual = tmp_path / "actual-worktrees"
    actual.mkdir()
    linked = tmp_path / "linked-worktrees"
    linked.symlink_to(actual, target_is_directory=True)

    with pytest.raises(WorktreeError, match="symlink|trusted"):
        prepare_worktree(
            repository_root=repo,
            operator_root=linked,
            node="node-one",
            lease_id="lease-one",
            base=base,
        )

    assert list(actual.iterdir()) == []


def test_prepare_refuses_root_inside_primary_checkout(repository):
    repo, base = repository
    primary_before = _git(repo, "status", "--porcelain=v1", "--untracked-files=all")

    with pytest.raises(WorktreeError, match="primary checkout"):
        prepare_worktree(
            repository_root=repo,
            operator_root=repo / ".worktrees",
            node="node-one",
            lease_id="lease-one",
            base=base,
        )

    assert _git(repo, "status", "--porcelain=v1", "--untracked-files=all") == primary_before
    assert not (repo / ".worktrees").exists()


def test_validate_refuses_primary_checkout(repository, tmp_path):
    repo, base = repository
    metadata = os.stat(repo, follow_symlinks=False)
    record = WorktreeRecord(
        lease_id="lease-primary",
        node="node-one",
        repository_root=repo,
        operator_root=tmp_path,
        base=base,
        branch=_git(repo, "branch", "--show-current"),
        path=repo,
        device=metadata.st_dev,
        inode=metadata.st_ino,
    )

    with pytest.raises(WorktreeError, match="primary checkout"):
        validate_writable_worktree(record)


def test_validate_refuses_dirty_worktree(repository, tmp_path):
    repo, base = repository
    record = prepare_worktree(
        repository_root=repo,
        operator_root=tmp_path / "worktrees",
        node="node-one",
        lease_id="lease-one",
        base=base,
    )
    (record.path / "untracked.txt").write_text("not clean\n", encoding="utf-8")

    with pytest.raises(WorktreeError, match="dirty"):
        validate_writable_worktree(record)


@pytest.mark.parametrize("collision", ["path", "inode", "branch"])
def test_validate_refuses_double_leased_checkout(repository, tmp_path, collision):
    repo, base = repository
    record = prepare_worktree(
        repository_root=repo,
        operator_root=tmp_path / "worktrees",
        node="node-one",
        lease_id="lease-one",
        base=base,
    )
    other = replace(
        record,
        lease_id="lease-other",
        node="node-other",
        branch="orch/other-000000000000",
        path=tmp_path / "different-path",
        device=record.device + 1,
        inode=record.inode + 1,
    )
    if collision == "path":
        other = replace(other, path=record.path)
    elif collision == "inode":
        other = replace(other, device=record.device, inode=record.inode)
    else:
        other = replace(other, branch=record.branch)

    with pytest.raises(WorktreeError, match="already leased"):
        validate_writable_worktree(record, active_records=(other,))


def test_prepare_refuses_reusing_existing_namespaced_resource(repository, tmp_path):
    repo, base = repository
    root = tmp_path / "worktrees"
    record = prepare_worktree(
        repository_root=repo,
        operator_root=root,
        node="node-one",
        lease_id="lease-one",
        base=base,
    )

    with pytest.raises(WorktreeError, match="already exists|already registered"):
        prepare_worktree(
            repository_root=repo,
            operator_root=root,
            node="node-one",
            lease_id="lease-one",
            base=base,
        )

    assert record.path.is_dir()
    assert _git(record.path, "rev-parse", "HEAD") == base


def test_prepare_refuses_active_lease_before_creating_root(repository, tmp_path):
    repo, base = repository
    root = tmp_path / "new-worktrees"
    branch, directory = derive_worktree_names(node="node-one", lease_id="lease-one")
    held = WorktreeRecord(
        lease_id="another-lease",
        node="node-other",
        repository_root=repo,
        operator_root=tmp_path / "elsewhere",
        base=base,
        branch=branch,
        path=root / directory,
        device=1,
        inode=2,
    )

    with pytest.raises(WorktreeError, match="already leased"):
        prepare_worktree(
            repository_root=repo,
            operator_root=root,
            node="node-one",
            lease_id="lease-one",
            base=base,
            active_records=(held,),
        )

    assert not root.exists()


def test_prepare_refuses_low_disk_before_git_worktree_mutation(
    repository, tmp_path, monkeypatch
):
    repo, base = repository
    root = tmp_path / "worktrees"
    branch, _directory = derive_worktree_names(
        node="low-space", lease_id="lease-low-space"
    )
    monkeypatch.setenv("ORCH_WORKTREE_MIN_FREE_BYTES", "2048")
    monkeypatch.setattr(
        "orch.worktrees.os.fstatvfs",
        lambda _fd: SimpleNamespace(f_bavail=1, f_frsize=1024),
    )

    with pytest.raises(WorktreeError, match="insufficient free space"):
        prepare_worktree(
            repository_root=repo,
            operator_root=root,
            node="low-space",
            lease_id="lease-low-space",
            base=base,
        )

    assert branch not in _git(repo, "branch", "--format=%(refname:short)").splitlines()


def test_remove_inactive_worktree_preserves_branch_and_commit(repository, tmp_path):
    repo, base = repository
    record = prepare_worktree(
        repository_root=repo,
        operator_root=tmp_path / "worktrees",
        node="finished-node",
        lease_id="finished-lease",
        base=base,
    )
    (record.path / "tracked.txt").write_text("finished\n", encoding="utf-8")
    _git(record.path, "add", "tracked.txt")
    _git(record.path, "commit", "-qm", "finished")
    tip = _git(record.path, "rev-parse", "HEAD")

    assert remove_inactive_worktree(record) == record.path
    assert not record.path.exists()
    assert _git(repo, "rev-parse", record.branch) == tip


def test_remove_inactive_worktree_refuses_dirty_checkout(repository, tmp_path):
    repo, base = repository
    record = prepare_worktree(
        repository_root=repo,
        operator_root=tmp_path / "worktrees",
        node="dirty-node",
        lease_id="dirty-lease",
        base=base,
    )
    (record.path / "untracked.txt").write_text("keep me\n", encoding="utf-8")

    with pytest.raises(WorktreeError, match="dirty"):
        remove_inactive_worktree(record)

    assert record.path.exists()
