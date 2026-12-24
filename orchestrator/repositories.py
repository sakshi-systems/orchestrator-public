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
two — and that other repository does not ignore the folder. The staging of
``roadmap-prune`` — ``add -A`` where the toplevels are equal, ``add -A .``
where they differ, taking every change within the folder `.ai-factory`
resolves to and excluding the rest of its owning repository — is the other
implementation of the comparison of toplevels and of that staging, and both
follow those in lockstep; whether the folder is ignored is asked here alone.

The module also gives the project's memory alone, which stands outside that
rule: it is always taken by its folder, also where the toplevels are equal, so
that the product's changes stay out. A memory that the git of the repository it
lies in ignores is in no repository.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from foundation.git_runner import run_git_sync

from .errors import HaltError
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
    included and empty at a toplevel of its own; None where a call cannot
    run, where `rev-parse` exits non-zero, or where the git of the repository
    `cwd` lies in ignores the folder. An ignored folder that holds tracked
    files is not one git calls ignored, so it keeps its prefix. A fatal exit
    of the question whether the folder is ignored means git could not answer,
    never that the folder is ignored."""
    try:
        result = run_git_sync(["rev-parse", "--show-prefix"], cwd=cwd)
        if result.returncode != 0:
            return None
        # `run_git_sync` makes pathspecs literal, which `check-ignore` refuses
        # with a fatal exit, and that exit would read as "not ignored".
        ignored = run_git_sync(["--no-literal-pathspecs", "check-ignore", "-q", "."], cwd=cwd)
    except OSError:
        return None
    if ignored.returncode == 0:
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
    not exist among them), equal toplevels and a `.ai-factory` that the
    repository it leads to ignores leave the project's repository alone; a
    call that passes its bound surfaces as the `subprocess.TimeoutExpired` it
    is.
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


def project_memory(project_dir: Path) -> tuple[Repository, ...]:
    """The project's memory, `<project>/.ai-factory`, as a tuple of at most one
    repository, taken by its folder.

    A memory that is a repository of its own gives that repository, with an
    empty folder. A memory that is a folder of the project's or of another
    repository gives that repository, with the folder. A memory in no
    repository, an absent `.ai-factory` included, gives the empty tuple, and
    a memory that the git of the repository it lies in ignores counts as one
    in no repository.
    """
    factory = project_dir / ".ai-factory"
    folder = _folder(factory)
    if folder is None:
        return ()
    return (Repository(directory=factory, folder=folder),)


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


def require_matching_bases(bases: tuple[str, ...], tree: tuple[Repository, ...], record_path: Path) -> None:
    """Halt unless `bases` holds one commit for each repository of the run's
    tree, naming the record that holds them and the two counts."""
    if len(bases) != len(tree):
        raise HaltError(
            "The task's recorded bases do not match the run's tree\n"
            f"{record_path}\n{len(bases)} recorded, {len(tree)} repositories"
        )


def require_clean_tree(tree: tuple[Repository, ...]) -> None:
    """Halt unless every repository of the run's tree is clean, naming each
    one that is not, in the tree's order, with git's own lines for it.

    The check sees what `Repository.stage` would stage: untracked files are
    counted, whatever the user's configuration says of showing them, and
    ignored ones are not, and neither are the changes outside the folder a
    repository is taken by. A repository whose status cannot be read halts
    too, so a failed call never reads as a clean tree."""
    unclean = []
    for repository in tree:
        status = run_git_sync(
            ["status", "--porcelain", "--untracked-files=normal", *repository.scope],
            cwd=repository.directory,
        )
        if status.returncode != 0:
            raise HaltError(
                "The task's tree could not be checked\n"
                f"{repository.label}\n{status.stderr.strip()[:500]}"
            )
        if status.stdout:
            # A status line may begin with a space, so only the end is trimmed.
            lines = status.stdout.rstrip("\n")[:500]
            unclean.append(f"{repository.label}\n{lines}")
    if unclean:
        raise HaltError("\n".join(["A task's first start needs a clean tree", *unclean]))


def _raise_git_failure(result: subprocess.CompletedProcess) -> None:
    """Fail a scrubbed git call the way ``check=True`` failed: the captured
    standard error, when the call holds one, goes to the console first, as
    git wrote it — a call left uncaptured has already put it there directly —
    then the completed process raises its ``CalledProcessError`` — the
    command, the status and the captured output aboard."""
    if result.stderr:
        sys.stderr.write(result.stderr)
    result.check_returncode()


def _push(repository: Repository) -> None:
    """Push the repository's branch, warning where the push fails or passes
    its bound.  Both pushes of `commit_task` go through here, so their
    warnings cannot differ."""
    try:
        push_result = run_git_sync(["push", "-u", "origin", "HEAD"], cwd=repository.directory)
    except subprocess.TimeoutExpired:
        print(">>> WARNING: git push failed, continuing anyway.")
        return
    if push_result.returncode != 0:
        print(">>> WARNING: git push failed, continuing anyway.")


def commit_task(tree: tuple[Repository, ...], title: str) -> None:
    """Stage, commit and push, once for each repository it is given, in their
    order.  A caller hands it the run's tree after a completed task, the
    project's repository first, or the project's memory alone.  A repository
    without a staged change of its own prints the skip line and still pushes
    what its remote lacks, a branch with no upstream counting as one the
    remote lacks; the loop then goes on to the next repository.  Where a
    repository is taken by its folder, the check and the commit are scoped to
    that folder, so whatever is staged outside it, another project's change or
    the product's, stays staged and out of the commit."""
    for repository in tree:
        _raise_git_failure(run_git_sync(list(repository.stage), cwd=repository.directory))
        # Check if there's anything to commit
        result = run_git_sync(["diff", "--cached", "--quiet", *repository.scope], cwd=repository.directory)
        if result.returncode == 0:
            print(">>> Nothing to commit, skipping.")
            ahead = run_git_sync(["rev-list", "--count", "@{u}..HEAD"], cwd=repository.directory)
            # A branch with no upstream exits non-zero and prints no count.
            if ahead.returncode != 0 or int(ahead.stdout.strip()) > 0:
                _push(repository)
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
        _push(repository)
