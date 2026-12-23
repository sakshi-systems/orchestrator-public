"""Tests for orchestrator.review_workspace: real git against a local
bare origin that holds the pull request's head."""

from __future__ import annotations

import asyncio
import os
import stat
from collections.abc import Sequence
from pathlib import Path

import pytest

from orchestrator import review_workspace
from orchestrator.git_runner import GitError
from orchestrator.review_workspace import (ReviewWorkspaceError,
                                           ReviewWorkspaces, Workspace)
from orchestrator.reviews import ReviewRequest

from tests.conftest import GitStand, git_in


def _request(stand: GitStand, commit: str | None = None,
             number: int = 1) -> ReviewRequest:
    return ReviewRequest(repository="owner/name", number=number,
                         head_commit=commit or stand.head_commit,
                         head_repository="owner/name")


def _workspaces(tmp_path: Path) -> tuple[Path, ReviewWorkspaces]:
    root = tmp_path / "workspaces"
    root.mkdir()
    return root, ReviewWorkspaces(root)


def _registrations(checkout: Path) -> list[str]:
    """The names of the worktrees registered in the checkout's clone."""
    worktrees = checkout / ".git" / "worktrees"
    if not worktrees.is_dir():
        return []
    return sorted(entry.name for entry in worktrees.iterdir())


def _sakshi_refs(checkout: Path) -> list[str]:
    """The refs under refs/sakshi/ the checkout holds."""
    return [line for line in
            git_in(checkout, "for-each-ref", "refs/sakshi/").splitlines()
            if line.strip()]


def test_prepare_lays_the_tree_and_reviews_whatever_the_umask(
        git_stand: GitStand, tmp_path: Path) -> None:
    root, spaces = _workspaces(tmp_path)

    old = os.umask(0o077)
    try:
        workspace = asyncio.run(spaces.prepare(checkout=git_stand.checkout,
                                               request=_request(git_stand)))
    finally:
        os.umask(old)
    assert workspace.directory.parent == root
    assert workspace.tree == workspace.directory / "tree"
    assert workspace.reviews == workspace.directory / "reviews"
    assert workspace.checkout == git_stand.checkout
    assert stat.S_IMODE(workspace.directory.stat().st_mode) == 0o755
    assert stat.S_IMODE(workspace.reviews.stat().st_mode) == 0o755
    assert stat.S_IMODE(workspace.tree.stat().st_mode) == 0o755
    assert stat.S_IMODE((workspace.tree / "file.txt").stat().st_mode) == 0o644
    assert stat.S_IMODE((workspace.tree / "run.sh").stat().st_mode) == 0o755
    assert stat.S_IMODE((workspace.tree / "sub").stat().st_mode) == 0o755
    assert (workspace.tree / "file.txt").read_text(encoding="utf-8") == \
        "the pull request's content\n"
    assert (workspace.tree / "main-only.txt").exists() is False


def test_a_head_commit_absent_from_the_pr_head_is_refused_and_lays_nothing(
        git_stand: GitStand, tmp_path: Path) -> None:
    root, spaces = _workspaces(tmp_path)
    request = _request(git_stand, commit="e" * 40)
    with pytest.raises(ReviewWorkspaceError) as raised:
        asyncio.run(spaces.prepare(checkout=git_stand.checkout,
                                   request=request))
    assert "is not in the pull request's head" in str(raised.value)
    assert list(root.iterdir()) == []
    assert _registrations(git_stand.checkout) == []


def test_the_heads_parent_is_accepted(git_stand: GitStand,
                                      tmp_path: Path) -> None:
    root, spaces = _workspaces(tmp_path)
    workspace = asyncio.run(
        spaces.prepare(checkout=git_stand.checkout,
                       request=_request(git_stand, git_stand.base_commit)))
    assert (workspace.tree / "file.txt").read_text(encoding="utf-8") == \
        "the first content\n"


def test_a_moved_pr_ref_refuses_the_earlier_head(
        git_stand: GitStand, tmp_path: Path) -> None:
    root, spaces = _workspaces(tmp_path)
    git_in(git_stand.seed, "checkout", "-b", "moved",
           git_stand.base_commit)
    (git_stand.seed / "moved.txt").write_text("an unrelated line\n",
                                              encoding="utf-8")
    git_in(git_stand.seed, "add", "-A")
    git_in(git_stand.seed, "commit", "-m", "the head has moved")
    git_in(git_stand.seed, "push", "--force", str(git_stand.origin),
           "HEAD:refs/pull/1/head")
    with pytest.raises(ReviewWorkspaceError) as raised:
        asyncio.run(spaces.prepare(checkout=git_stand.checkout,
                                   request=_request(git_stand)))
    assert "is not in the pull request's head" in str(raised.value)
    assert list(root.iterdir()) == []


def test_two_concurrent_prepares_on_one_checkout_both_succeed(
        git_stand: GitStand, tmp_path: Path) -> None:
    root, spaces = _workspaces(tmp_path)

    async def scenario() -> tuple[Workspace, Workspace]:
        return await asyncio.gather(
            spaces.prepare(checkout=git_stand.checkout,
                           request=_request(git_stand)),
            spaces.prepare(checkout=git_stand.checkout,
                           request=_request(git_stand)))

    one, two = asyncio.run(scenario())
    assert one.directory != two.directory
    assert (one.tree / "file.txt").exists()
    assert (two.tree / "file.txt").exists()
    assert len(list(root.iterdir())) == 2


def test_a_prepare_leaves_the_checkouts_fetch_head_as_it_was(
        git_stand: GitStand, tmp_path: Path) -> None:
    """The fetch names a destination ref of its own and writes no
    FETCH_HEAD, so the checkout's own record of its last fetch is the
    operator's, not the review's."""
    root, spaces = _workspaces(tmp_path)
    git_in(git_stand.checkout, "fetch", "origin", "main")
    fetch_head = git_stand.checkout / ".git" / "FETCH_HEAD"
    before = fetch_head.read_text(encoding="utf-8")
    workspace = asyncio.run(spaces.prepare(
        checkout=git_stand.checkout, request=_request(git_stand)))
    assert fetch_head.read_text(encoding="utf-8") == before
    assert (workspace.tree / "file.txt").exists()
    assert _sakshi_refs(git_stand.checkout) == []


def _status_refused(git_stand: GitStand, root: Path,
                    spaces: ReviewWorkspaces,
                    monkeypatch: pytest.MonkeyPatch,
                    alter) -> None:
    real = review_workspace.run_git

    async def altering(arguments: Sequence[str], *, cwd: Path,
                       timeout: float) -> str:
        result = await real(arguments, cwd=cwd, timeout=timeout)
        if list(arguments[:2]) == ["worktree", "add"]:
            alter(Path(arguments[3]))
        return result

    monkeypatch.setattr(review_workspace, "run_git", altering)
    with pytest.raises(ReviewWorkspaceError) as raised:
        asyncio.run(spaces.prepare(checkout=git_stand.checkout,
                                   request=_request(git_stand)))
    assert "the tree differs from the head commit" in str(raised.value)
    assert list(root.iterdir()) == []
    assert _registrations(git_stand.checkout) == []


def test_a_tree_that_differs_from_its_commit_is_refused(
        git_stand: GitStand, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch) -> None:
    root, spaces = _workspaces(tmp_path)

    def remove_a_tracked_file(tree: Path) -> None:
        (tree / "file.txt").unlink()

    _status_refused(git_stand, root, spaces, monkeypatch,
                    remove_a_tracked_file)


def _install_hook(checkout: Path, body: str) -> None:
    hook = checkout / ".git" / "hooks" / "post-checkout"
    hook.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    hook.chmod(0o755)


def test_a_failing_post_checkout_hook_leaves_nothing(
        git_stand: GitStand, tmp_path: Path) -> None:
    """A hook that fails makes the worktree add fail with the
    registration and the directory both left behind, and the cleanup
    takes them apart."""
    root, spaces = _workspaces(tmp_path)
    _install_hook(git_stand.checkout, "exit 1\n")
    with pytest.raises(ReviewWorkspaceError) as raised:
        asyncio.run(spaces.prepare(checkout=git_stand.checkout,
                                   request=_request(git_stand)))
    assert "worktree add failed" in str(raised.value)
    assert list(root.iterdir()) == []
    assert _registrations(git_stand.checkout) == []


def test_a_cancelled_prepare_leaves_no_directory_and_no_registration(
        git_stand: GitStand, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch) -> None:
    root, spaces = _workspaces(tmp_path)
    real = review_workspace.run_git

    added = asyncio.Event()

    async def waiting(arguments: Sequence[str], *, cwd: Path,
                      timeout: float) -> str:
        result = await real(arguments, cwd=cwd, timeout=timeout)
        if list(arguments[:2]) == ["worktree", "add"]:
            added.set()
            await asyncio.sleep(30)
        return result

    monkeypatch.setattr(review_workspace, "run_git", waiting)

    async def scenario() -> None:
        task = asyncio.create_task(
            spaces.prepare(checkout=git_stand.checkout,
                           request=_request(git_stand)))
        await added.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    assert list(root.iterdir()) == []
    assert _registrations(git_stand.checkout) == []


def test_remove_leaves_no_directory_and_no_worktree(
        git_stand: GitStand, tmp_path: Path) -> None:
    root, spaces = _workspaces(tmp_path)
    workspace = asyncio.run(spaces.prepare(checkout=git_stand.checkout,
                                           request=_request(git_stand)))
    asyncio.run(spaces.remove(workspace))
    assert not workspace.directory.exists()
    assert _registrations(git_stand.checkout) == []
    assert list(root.iterdir()) == []


def test_a_failed_remove_still_deletes_the_directory_and_raises(
        git_stand: GitStand, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the first unregistration fails: the second, after the
    directory is gone, lists the tree afresh and ends the
    registration."""
    root, spaces = _workspaces(tmp_path)
    workspace = asyncio.run(spaces.prepare(checkout=git_stand.checkout,
                                           request=_request(git_stand)))
    real = review_workspace.run_git
    removals = 0

    async def failing(arguments: Sequence[str], *, cwd: Path,
                      timeout: float) -> str:
        nonlocal removals
        if list(arguments[:2]) == ["worktree", "remove"]:
            removals += 1
            if removals == 1:
                raise GitError(128, "boom")
        return await real(arguments, cwd=cwd, timeout=timeout)

    monkeypatch.setattr(review_workspace, "run_git", failing)
    with pytest.raises(ReviewWorkspaceError) as raised:
        asyncio.run(spaces.remove(workspace))
    assert "boom" in str(raised.value)
    assert not workspace.directory.exists()
    assert _registrations(git_stand.checkout) == []


def test_a_failed_prepare_leaves_no_directory_or_registration(
        git_stand: GitStand, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """The worktree add never registers anything, so the cleanup finds
    the tree unlisted and runs no removal."""
    root, spaces = _workspaces(tmp_path)
    real = review_workspace.run_git
    removals: list[list[str]] = []

    async def failing(arguments: Sequence[str], *, cwd: Path,
                      timeout: float) -> str:
        if list(arguments[:2]) == ["worktree", "add"]:
            raise GitError(128, "boom")
        if list(arguments[:2]) == ["worktree", "remove"]:
            removals.append(list(arguments))
        return await real(arguments, cwd=cwd, timeout=timeout)

    monkeypatch.setattr(review_workspace, "run_git", failing)
    with pytest.raises(ReviewWorkspaceError):
        asyncio.run(spaces.prepare(checkout=git_stand.checkout,
                                   request=_request(git_stand)))
    assert list(root.iterdir()) == []
    assert _registrations(git_stand.checkout) == []
    assert removals == []


def test_an_unrelated_registration_is_left_alone(
        git_stand: GitStand, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """No prune runs: a worktree of the checkout whose directory was
    renamed away stays registered through a review's prepare and
    remove, and through a failed prepare."""
    mount = tmp_path / "mount"
    mount.mkdir()
    git_in(git_stand.checkout, "worktree", "add", "--detach",
           str(mount / "op"), git_stand.base_commit)
    mount.rename(tmp_path / "away")
    assert _registrations(git_stand.checkout) == ["op"]
    root, spaces = _workspaces(tmp_path)

    workspace = asyncio.run(spaces.prepare(checkout=git_stand.checkout,
                                           request=_request(git_stand)))
    asyncio.run(spaces.remove(workspace))
    assert _registrations(git_stand.checkout) == ["op"]
    assert list(root.iterdir()) == []

    real = review_workspace.run_git

    async def failing(arguments: Sequence[str], *, cwd: Path,
                      timeout: float) -> str:
        if list(arguments[:2]) == ["worktree", "add"]:
            raise GitError(128, "boom")
        return await real(arguments, cwd=cwd, timeout=timeout)

    monkeypatch.setattr(review_workspace, "run_git", failing)
    with pytest.raises(ReviewWorkspaceError):
        asyncio.run(spaces.prepare(checkout=git_stand.checkout,
                                   request=_request(git_stand)))
    assert _registrations(git_stand.checkout) == ["op"]
    assert list(root.iterdir()) == []
