"""The locks a `run` holds on the trees it commits into, so no two runs meet
in one tree, and the holder that keeps a process's locks: the trees' and, in a
launched command, the invocation directory's behind them.

Each tree of the run's tree is locked by an exclusive `flock`, taken without
blocking, on the file `orchestrator-run` in the git directory
`git rev-parse --git-dir` names for it. The file stays empty and is never
removed: a file left behind holds nothing, while one removed under a living
run would let a second run in. The lock belongs to the open file, so a
descriptor left open in this process refuses the next `run`. The descriptors
are non-inheritable in every process that holds them, so no child of a run
holds one. The launcher and its waiter alone pass them on, each by naming them
in `pass_fds`. The behaviour is docs/launcher/reference.md, "Project lock"
and "The locks' descriptors".
"""

from __future__ import annotations

import fcntl
import os
import subprocess
from pathlib import Path
from typing import Sequence

from foundation.git_runner import run_git_sync

from .errors import TreeHeldRefusal, TreeLockRefusal
from .repositories import find_run_tree

_LOCK_FILE = "orchestrator-run"


class HeldLocks:
    """The locks a process holds, held until they are closed: those of a run's
    trees and, in a launched command, that of the invocation's directory behind
    them. They are let go in that order, "The locks' descriptors" in
    docs/launcher/reference.md."""

    def __init__(self, descriptors: tuple[int, ...]) -> None:
        self.descriptors = descriptors

    def close(self) -> None:
        """Let every lock go. A second call does nothing."""
        # Emptied first, so a descriptor number the process has reused since is
        # never closed.
        descriptors, self.descriptors = self.descriptors, ()
        for descriptor in descriptors:
            os.close(descriptor)


def _cannot_be_locked(tree: str | Path, said: str) -> TreeLockRefusal:
    """The refusal of a tree that cannot be locked, with the first line of what
    git or the system said."""
    lines = said.splitlines()
    return TreeLockRefusal(f"The tree {tree} cannot be locked: {lines[0] if lines else ''}")


def _ask_git(question: str, cwd: Path, tree: str | Path) -> str:
    """What `git rev-parse <question>` answers in `cwd`; a non-zero exit refuses
    `tree`."""
    result = run_git_sync(["rev-parse", question], cwd=cwd)
    if result.returncode != 0:
        raise _cannot_be_locked(tree, result.stderr.strip() or f"git exited {result.returncode}")
    return result.stdout.removesuffix("\n")


def take_lock(path: Path, flags: int) -> int:
    """Open `path` with `flags`, take an exclusive lock on it without blocking
    and return the descriptor that holds it.

    Raises `BlockingIOError` where the lock is held, and any other `OSError` as
    it comes.
    """
    opened = os.open(path, flags, 0o666)
    try:
        # Above the standard streams: a child's own streams are laid over
        # 0, 1 and 2, so a lock on one of those would be lost where it is
        # passed on. The duplicate is of the same open file, so it holds
        # the same lock.
        descriptor = fcntl.fcntl(opened, fcntl.F_DUPFD_CLOEXEC, 3)
    finally:
        os.close(opened)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


def _lock_tree(directory: Path) -> int:
    """Take the lock of the tree `directory` lies in and return the descriptor
    that holds it."""
    # The tree is named by its directory until git has told its toplevel.
    tree: str | Path = directory
    try:
        tree = _ask_git("--show-toplevel", directory, tree)
        # Joining keeps an absolute answer and reads a relative one from the
        # directory it was asked in.
        git_dir = directory / _ask_git("--git-dir", directory, tree)
        # Only around the lock's taking does `BlockingIOError` mean the lock
        # is held: it is raised for `EAGAIN` also where a process cannot be
        # started, so a wider catch would report a git call that failed to
        # start as held.
        try:
            # Opened for reading alone, so any user who can commit to the tree
            # can take the lock.
            descriptor = take_lock(git_dir / _LOCK_FILE, os.O_RDONLY | os.O_CREAT)
        except BlockingIOError:
            raise TreeHeldRefusal(f"Another run holds the tree {tree}") from None
    except (OSError, subprocess.TimeoutExpired) as error:
        raise _cannot_be_locked(tree, str(error)) from error
    return descriptor


def hold_trees(project_dir: Path) -> HeldLocks:
    """Lock every tree a run in `project_dir` commits into, in the tree's order,
    without blocking.

    Raises `TreeHeldRefusal` where another run holds a tree and
    `TreeLockRefusal` where a tree cannot be locked for any other reason. Where
    a later tree raises, the locks already taken are let go.
    """
    try:
        tree = find_run_tree(project_dir)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise _cannot_be_locked(project_dir, str(error)) from error
    descriptors: list[int] = []
    try:
        for repository in tree:
            descriptors.append(_lock_tree(repository.directory))
    except BaseException:
        HeldLocks(tuple(descriptors)).close()
        raise
    return HeldLocks(tuple(descriptors))


def receive_locks(descriptors: Sequence[int]) -> HeldLocks:
    """Hold the locks another process has taken and passed on as `descriptors`,
    without locking again: the trees' and, in a launched command, the
    invocation directory's behind them, "The locks' descriptors" in
    docs/launcher/reference.md.

    Each is made non-inheritable at once: a descriptor received through
    `pass_fds` is inheritable in the process that received it, unlike one the
    process opened itself.

    Raises `TreeLockRefusal` where a number is not open. The numbers already
    taken are then closed.
    """
    for taken, descriptor in enumerate(descriptors):
        try:
            os.set_inheritable(descriptor, False)
        except (OSError, OverflowError) as error:
            # `OverflowError` is a number too large for a C int.
            HeldLocks(tuple(descriptors[:taken])).close()
            raise TreeLockRefusal(f"The lock descriptor {descriptor} is not open: {error}") from error
    return HeldLocks(tuple(descriptors))
