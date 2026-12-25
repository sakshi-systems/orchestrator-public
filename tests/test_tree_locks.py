"""The locks of a run's trees, against real git and real file locks."""

import errno
import os
import subprocess
from pathlib import Path

import pytest

from orchestrator import tree_locks as tree_locks_module
from orchestrator.errors import TreeHeldRefusal, TreeLockRefusal
from orchestrator.tree_locks import hold_trees
from tests.conftest import git_in, held_tree_lock


def _repository(tmp_path: Path, name: str) -> Path:
    """A repository at a base commit."""
    repository = tmp_path / name
    repository.mkdir()
    (repository / "code.txt").write_text("base\n", encoding="utf-8")
    git_in(repository, "init", "-q", "-b", "main", ".")
    git_in(repository, "add", "-A")
    git_in(repository, "commit", "-q", "-m", "the base")
    return repository


def test_a_held_second_tree_refuses_and_leaves_the_first_free(tmp_path):
    project = _repository(tmp_path, "project")
    shared = _repository(tmp_path, "shared")
    folder = shared / "ai-factory" / "project-a"
    folder.mkdir(parents=True)
    project.joinpath(".ai-factory").symlink_to(folder)

    with held_tree_lock(shared):
        with pytest.raises(TreeHeldRefusal) as refused:
            hold_trees(project)

        assert str(refused.value) == f"Another run holds the tree {shared.resolve()}"
        # Taking it raises `BlockingIOError` where the first tree is still held.
        with held_tree_lock(project):
            pass


def test_a_lock_taken_with_a_standard_stream_closed_lies_above_the_streams(tmp_path):
    project = _repository(tmp_path, "project")

    # With standard input closed, 0 is the number the next open would get.
    saved = os.dup(0)
    os.close(0)
    try:
        locks = hold_trees(project)
        try:
            assert [descriptor > 2 for descriptor in locks.descriptors] == [True]
            # The lock is held by the number that is kept.
            with pytest.raises(BlockingIOError):
                with held_tree_lock(project):
                    pass
        finally:
            locks.close()
    finally:
        os.dup2(saved, 0)
        os.close(saved)


def test_a_fault_of_the_lock_call_is_not_told_as_held(tmp_path, monkeypatch):
    project = _repository(tmp_path, "project")

    def unsupported(descriptor, operation):
        raise OSError(errno.ENOTSUP, "Operation not supported")

    monkeypatch.setattr(tree_locks_module.fcntl, "flock", unsupported)

    with pytest.raises(TreeLockRefusal) as refused:
        hold_trees(project)

    assert str(refused.value).startswith(f"The tree {project.resolve()} cannot be locked: ")


def test_a_git_that_cannot_start_for_want_of_processes_is_not_told_as_held(tmp_path, monkeypatch):
    project = _repository(tmp_path, "project")

    def no_process(*args, **kwargs):
        raise BlockingIOError(errno.EAGAIN, "Resource temporarily unavailable")

    monkeypatch.setattr(tree_locks_module, "run_git_sync", no_process)

    with pytest.raises(TreeLockRefusal) as refused:
        hold_trees(project)

    assert str(refused.value).startswith(f"The tree {project} cannot be locked: ")


def test_a_project_in_no_repository_cannot_be_locked(tmp_path):
    project = tmp_path / "project"
    project.mkdir()

    with pytest.raises(TreeLockRefusal) as refused:
        hold_trees(project)

    assert str(refused.value).startswith(f"The tree {project} cannot be locked: ")


def test_a_git_call_past_its_bound_cannot_lock_the_project(tmp_path, monkeypatch):
    def past_its_bound(project_dir):
        raise subprocess.TimeoutExpired(["git", "rev-parse", "--show-toplevel"], 120)

    monkeypatch.setattr(tree_locks_module, "find_run_tree", past_its_bound)

    with pytest.raises(TreeLockRefusal) as refused:
        hold_trees(tmp_path)

    assert str(refused.value).startswith(f"The tree {tmp_path} cannot be locked: ")
