"""The landing of a task: its line marked, its record closed, its work committed
and its refs cleared, by the one order both engines use.
"""

from __future__ import annotations

from pathlib import Path

from .iteration_ref import remove_iteration_refs
from .ports import Repository
from .protocol import _write_session
from .repositories import commit_task
from .roadmap import Task, mark_done


def land_task(
    project_dir: Path,
    tree: tuple[Repository, ...],
    roadmap_path: Path,
    task: Task,
    plan_path: Path,
    elapsed: int | None,
) -> None:
    """Land a task: mark its roadmap line, stamped where `elapsed` is given,
    set its record's step to `done`, commit the run's tree under the task's
    title and remove the task's refs.

    The order is what puts the mark and the closed record in the task's own
    commit. A repeat finds the mark made and commits nothing.
    """
    mark_done(roadmap_path, task, elapsed)
    _write_session(plan_path, "step", "done")
    commit_task(tree, task.title)
    remove_iteration_refs(project_dir, tree, plan_path)
