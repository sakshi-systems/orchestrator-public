"""How the run's tree is found and the acts at that tree, all under the one
rule of the tree: the project's repository and, where `.ai-factory` resolves
into a different git toplevel (a link into another repository, or a
repository of its own), that repository, of which the run takes only the
folder `.ai-factory` resolves to.

The rule, docs/shared-services/reference/target-project.md § "Git repository" its governing
text: the other repository enters the tree only where ``git rev-parse
--show-toplevel`` in the project's directory and in ``<project>/.ai-factory``
both exit 0 and name toplevels that differ through ``Path.resolve()`` — git
prints a physical path, so the comparison is by resolved path, never by the
strings, which read one repository reached through a symlinked ancestor as
two. The staging of ``roadmap-prune`` — ``add -A`` where the toplevels are
equal, ``add -A .`` where they differ, taking every change within the folder
`.ai-factory` resolves to and excluding the rest of its owning repository —
is the other implementation of the same rule, and both follow it in
lockstep.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from .errors import HaltError
from .git_runner import run_git_sync
from .ports import Repository


def _toplevel(cwd: Path) -> Path | None:
    """The toplevel of the repository `cwd` lies in, resolved; None where
    `cwd` lies in no repository, where the call cannot run — a directory
    that does not exist among them — or where git exits non-zero."""
    try:
        result = run_git_sync(["rev-parse", "--show-toplevel"], cwd=cwd)
    except OSError:
        return None
    if result.returncode != 0:
        return None
    text = result.stdout.removesuffix("\n")
    if not text:
        return None
    return Path(text).resolve()


def _folder(cwd: Path) -> str | None:
    """The `git rev-parse --show-prefix` text of `cwd`, its trailing slash
    included and empty at a toplevel of its own; None where the call cannot
    run or git exits non-zero."""
    try:
        result = run_git_sync(["rev-parse", "--show-prefix"], cwd=cwd)
    except OSError:
        return None
    if result.returncode != 0:
        return None
    return result.stdout.removesuffix("\n")


def find_run_tree(project_dir: Path) -> tuple[Repository, ...]:
    """Find the run's tree from the tree on disk: the project's repository
    first, and — where `git rev-parse --show-toplevel` in the project's
    directory and in `<project>/.ai-factory` both exit 0 and the two
    toplevels, each through `Path.resolve()`, differ — the repository
    `.ai-factory` leads to after it, of which the run takes only the folder
    `.ai-factory` resolves to.

    A non-zero exit of either call, an `OSError` (a `.ai-factory` that does
    not exist among them) and equal toplevels leave the project's repository
    alone; a call that passes its bound surfaces as the
    `subprocess.TimeoutExpired` it is.
    """
    project = Repository(directory=project_dir, folder=None)
    factory = project_dir / ".ai-factory"
    project_root = _toplevel(project_dir)
    if project_root is None:
        return (project,)
    other_root = _toplevel(factory)
    if other_root is None or other_root == project_root:
        return (project,)
    folder = _folder(factory)
    if folder is None:
        return (project,)
    return (project, Repository(directory=factory, folder=folder))


def task_bases(tree: tuple[Repository, ...]) -> tuple[str, ...]:
    """The commit each repository of the run's tree is at now, in the tree's
    order — the task's base where the record holds none yet, as a start's
    is taken. A repository whose `HEAD` cannot be read halts naming the
    repository and git's own text."""
    bases = []
    for repository in tree:
        head = run_git_sync(["rev-parse", "HEAD"], cwd=repository.directory)
        if head.returncode != 0:
            raise HaltError(
                "The task's base could not be recorded\n"
                f"{repository.label}\n{head.stderr.strip()[:500]}"
            )
        bases.append(head.stdout.strip())
    return tuple(bases)


def _raise_git_failure(result: subprocess.CompletedProcess) -> None:
    """Fail a scrubbed git call the way ``check=True`` failed: the captured
    standard error, when the call holds one, goes to the console first, as
    git wrote it — a call left uncaptured has already put it there directly —
    then the completed process raises its ``CalledProcessError`` — the
    command, the status and the captured output aboard."""
    if result.stderr:
        sys.stderr.write(result.stderr)
    result.check_returncode()


def commit_task(tree: tuple[Repository, ...], title: str) -> None:
    """Stage, commit and push after a completed task, once for each
    repository of the run's tree in its order — the project's first.  A
    repository without a staged change of its own prints the skip line and
    the loop goes on to the next repository, never skipping it; the other
    repository's check and commit are scoped to the folder `.ai-factory`
    resolves to, so another project's staged change stays staged and out of
    the task's commit."""
    for repository in tree:
        _raise_git_failure(run_git_sync(list(repository.stage), cwd=repository.directory))
        # Check if there's anything to commit
        result = run_git_sync(["diff", "--cached", "--quiet", *repository.scope], cwd=repository.directory)
        if result.returncode == 0:
            print(">>> Nothing to commit, skipping.")
            continue
        # The commit runs the target project's own hooks, so its duration is
        # theirs: it takes no bound.  It reads none of git's output either,
        # so the two streams stay uncaptured — a hook's background job then
        # holds no pipe the commit waits for.
        _raise_git_failure(run_git_sync(
            ["commit", "-m", title, *repository.scope], cwd=repository.directory, timeout=None,
            capture=False,
        ))
        print(f">>> COMMITTED: {title}")

        try:
            push_result = run_git_sync(["push", "-u", "origin", "HEAD"], cwd=repository.directory)
        except subprocess.TimeoutExpired:
            print(">>> WARNING: git push failed, continuing anyway.")
            continue
        if push_result.returncode != 0:
            print(">>> WARNING: git push failed, continuing anyway.")
