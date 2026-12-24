"""The iteration's state as a commit on the run's ref."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

from foundation.git_runner import as_bytes, run_git_sync

from .artifact_layout import PLANS_DIRNAME, artifact_dir
from .errors import IterationCommitNotMadeError
from .ports import IterationState, Repository
from .repositories import _raise_git_failure


def ref_name_of(project_dir: Path, plan_path: Path) -> str:
    """The task's own name: the plan's stem under its roadmap's artifact segment.

    A plan in the default pair names itself by its stem alone, `01-slug`; a
    plan a named roadmap holds, under `plans/<segment>/`, carries that segment
    before its stem, `john-doe/01-slug`, so two roadmaps whose tasks share a
    stem never share a name.
    """
    segment = plan_path.parent.relative_to(artifact_dir(project_dir, PLANS_DIRNAME, None))
    return "/".join((*segment.parts, plan_path.stem))


def ref_of(name: str) -> str:
    """The ref the task's iterations are committed on: refs/orchestrator-iteration/<name>."""
    return f"refs/orchestrator-iteration/{name}"


def _halted(result, ref: str) -> None:
    """Halt as the iteration's commit could not be made, naming the ref and
    git's own text cut at the detail limit."""
    if result.returncode != 0:
        raise IterationCommitNotMadeError(
            f"The iteration's commit could not be made\n{ref}\n{result.stderr.strip()[:500]}"
        )


def make_iteration_commit(repository: Repository, task_name: str, iteration: int | None, base: str) -> IterationState:
    """Write the iteration's state as a commit on the task's ref in one
    repository of the run's tree, `task_name` named as that repository names
    it — the project's own name, the folder before it in another — `base`
    the commit the task began on in that repository, as the task's record
    holds it.

    The commit's message is `<task_name>: iteration <N>`, and `task_name`
    alone where `iteration` is None, `task_name` in both as it is passed.

    The tree is the repository's own: the real index's, as the run's staging
    left it, in the project's repository, and — where the repository is one
    several projects share — the base commit's tree with the folder's staged
    state in place of the base's folder, so another project's staged change
    stays out of the ref a reviewer reads as this task's work; the parent is
    the base the task began on, so each iteration's commit holds the task's
    whole state since the base; and the ref
    `refs/orchestrator-iteration/<name>` is set to it, one ref for the task
    in that repository, moved to each iteration's commit in
    turn. Nothing is staged, HEAD does not move, and no call names a pathspec,
    so literal pathspecs change none of them. A call that exits non-zero halts
    as IterationCommitNotMadeError; a timeout surfaces as the
    subprocess.TimeoutExpired it is.
    """
    ref = ref_of(repository.named(task_name))
    directory = repository.directory

    tree = _iteration_tree(repository, base, ref)
    message = task_name if iteration is None else f"{task_name}: iteration {iteration}"
    commit = run_git_sync(
        ["commit-tree", tree, "-p", base, "-m", message],
        cwd=directory,
    )
    _halted(commit, ref)
    updated = run_git_sync(["update-ref", ref, commit.stdout.strip()], cwd=directory)
    _halted(updated, ref)
    return IterationState(
        repository=repository,
        base=base,
        commit=commit.stdout.strip(),
        ref=ref,
    )


def _iteration_tree(repository: Repository, base: str, ref: str) -> str:
    """The tree an iteration's commit takes in `repository`.

    In the project's repository — and in one whose whole self is the
    `.ai-factory` of a single project, its index shared with no other — the
    tree is the real index's, as the run's staging left it. In a repository
    several projects share, the tree is the base commit's with the folder's
    staged state in place of the base's folder: `write-tree` of that index
    holds every project's staged change, so the build reads the folder's
    entries out of it and lays them over the base's tree in a temporary
    index the calls name — a name the caller chose, not an ambient
    `GIT_INDEX_FILE`, which stays stripped — the base's own folder entries
    removed first, so a deletion the staging laid is taken too. The shared
    index is only read; the temporary index goes when the build ends.
    """
    directory = repository.directory
    if not repository.folder:
        written = run_git_sync(["write-tree"], cwd=directory)
        _halted(written, ref)
        return written.stdout.strip()

    descriptor, name = tempfile.mkstemp(prefix="orchestrator-iteration-index.")
    os.close(descriptor)
    index = Path(name)
    try:
        seeded = run_git_sync(["read-tree", base], cwd=directory, index=index)
        _halted(seeded, ref)
        held = run_git_sync(["ls-tree", "-r", "--name-only", "-z", base, "--", "."], cwd=directory)
        _halted(held, ref)
        if held.stdout:
            dropped = run_git_sync(
                ["update-index", "--force-remove", "-z", "--stdin"],
                cwd=directory, index=index, stdin=as_bytes(held.stdout),
            )
            _halted(dropped, ref)
        staged = run_git_sync(["ls-files", "-s", "-z", "--full-name", "--", "."], cwd=directory)
        _halted(staged, ref)
        if staged.stdout:
            overlaid = run_git_sync(
                ["update-index", "-z", "--index-info"],
                cwd=directory, index=index, stdin=as_bytes(staged.stdout),
            )
            _halted(overlaid, ref)
        written = run_git_sync(["write-tree"], cwd=directory, index=index)
        _halted(written, ref)
        return written.stdout.strip()
    finally:
        index.unlink(missing_ok=True)


def share_iteration_state(
    project_dir: Path, tree: tuple[Repository, ...], plan_path: Path, iteration: int | None, bases: tuple[str, ...],
) -> tuple[IterationState, ...]:
    """Share the task's state: in each repository of the run's tree, in its
    order, stage what the run takes of it and make the iteration's commit on the
    task's ref over the base at the same index in `bases`, one repository
    finished before the next. Return the states in the tree's order. A fault of
    either act surfaces as it is raised."""
    task_name = ref_name_of(project_dir, plan_path)
    states = []
    for index, repository in enumerate(tree):
        _raise_git_failure(run_git_sync(list(repository.stage), cwd=repository.directory))
        states.append(make_iteration_commit(repository, task_name, iteration, bases[index]))
    return tuple(states)


def remove_iteration_refs(project_dir: Path, tree: tuple[Repository, ...], plan_path: Path) -> None:
    """Remove the task's iteration ref in each repository of the run's tree,
    under the repository's own name for it — the folder before the task's in
    another repository — so one project's removal never takes another's ref.
    A call that exits non-zero or times out prints one warning line naming that
    repository's ref, once for each repository it fails in, and no such fault
    raises.
    """
    task_name = ref_name_of(project_dir, plan_path)
    for repository in tree:
        _remove_repository_refs(repository.directory, ref_of(repository.named(task_name)))


def _remove_repository_refs(directory: Path, ref: str) -> None:
    """Remove one repository's iteration ref of the task, warning where it cannot."""
    try:
        failed = run_git_sync(["update-ref", "-d", ref], cwd=directory).returncode != 0
    except subprocess.TimeoutExpired:
        failed = True
    if failed:
        print(f">>> WARNING: the iteration's ref {ref} could not be removed, continuing anyway.")
