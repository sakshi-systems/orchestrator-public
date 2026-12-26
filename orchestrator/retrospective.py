"""What a retrospective reads, listed, and both measures of the project from the
last prune of its memory to today.

The list writes nothing; the measures lay their files under the path the list
gave. The behaviour is docs/scenario-engine/retrospective-scenario.md.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import NamedTuple

from foundation.locator import is_head_number
from foundation.whole_file import write_whole

from .artifact_layout import next_number
from .errors import HaltError, MeasureRefusal
from .measure_code import code_object
from .measure_prose import prose_object
from .prune import last_prune
from .ref_files import commit_as_old_as, commit_holds, commit_of, first_commit_of
from .run_data import closed_object, object_text
from .user_slug import USER_SLUG_MISSING, user_slug

_MEASURES_NOT_TAKEN = "The measures could not be taken"
_CODE_PATH = "."
_PROSE_PATH = "docs"
_MEMORY_NAME = ".ai-factory"


class _Start(NamedTuple):
    # The path every file of the retrospective begins with, up to its number.
    retro: str
    account: str


class _Measures(NamedTuple):
    from_commit: str
    to_commit: str
    files: tuple[Path, ...]


def start_retrospective(project_dir: Path) -> _Start:
    """Give the next retrospective of the project's user its path and list what
    it reads. Nothing is created."""
    slug = user_slug(project_dir)
    if slug is None:
        raise HaltError(USER_SLUG_MISSING)
    factory = project_dir / _MEMORY_NAME
    folder = factory / "retrospectives" / slug
    retro = folder / f"{next_number(folder):04d}"
    account = "\n\n".join([
        object_text(closed_object(project_dir)).removesuffix("\n"),
        _listed("The rescue reports:", _rescue_reports(factory)),
        _listed("The chronicle's files:", _chronicle_files(factory)),
        _listed("The heads' folders:", _head_folders(factory)),
    ])
    return _Start(str(retro), account)


def measure_retrospective(project_dir: Path, retro: str) -> _Measures:
    """Measure the project's code and prose from its commit that stood at the
    last prune of its memory, or from its first, to `HEAD`, and lay what they
    give under `retro`. A measure that refuses halts the run with no file
    written."""
    pruned = last_prune(project_dir)
    try:
        # Once, so that both files tell of one commit.
        to_commit = commit_of(project_dir, "HEAD")
        from_commit = _range_start(project_dir, to_commit, pruned)
        laid = {Path(f"{retro}-code.json"): code_object(
            project_dir, from_ref=from_commit, to_ref=to_commit, paths=[_CODE_PATH],
            left_out=_is_no_code,
        )}
        if any(commit_holds(project_dir, commit, _PROSE_PATH) for commit in (from_commit, to_commit)):
            laid[Path(f"{retro}-prose.json")] = prose_object(
                project_dir, from_ref=from_commit, to_ref=to_commit, paths=[_PROSE_PATH],
            )
    except MeasureRefusal as refusal:
        raise HaltError(f"{_MEASURES_NOT_TAKEN}\n{refusal}") from refusal
    # Only after both measurements: a refused one leaves neither file.
    for path, measured in laid.items():
        write_whole(path, object_text(measured))
    return _Measures(from_commit, to_commit, tuple(laid))


def _range_start(project_dir: Path, to_commit: str, pruned: int | None) -> str:
    """The commit that stood at the prune, or the first one where there was no
    prune or the project is younger than it."""
    if pruned is not None:
        stood = commit_as_old_as(project_dir, to_commit, pruned)
        if stood is not None:
            return stood
    return first_commit_of(project_dir, to_commit)


def _is_no_code(name: str) -> bool:
    """Whether a file of this name stays out of the code's measure: a memory's
    file, at any depth, and Markdown."""
    return _MEMORY_NAME in name.split("/") or name.endswith(".md")


def _listed(heading: str, paths: Iterable[Path]) -> str:
    lines = sorted(str(path) for path in paths)
    return "\n".join([heading, *(lines or ["none"])])


def _rescue_reports(factory: Path) -> list[Path]:
    return [path for path in (factory / "rescue-reports").rglob("*") if path.is_file()]


def _chronicle_files(factory: Path) -> list[Path]:
    return [path for path in (factory / "chronicle").glob("*.md") if path.is_file()]


def _head_folders(factory: Path) -> list[Path]:
    """The folders `architects/<owner>/<number>`; other files stand beside
    them."""
    return [path for path in (factory / "architects").glob("*/*")
            if is_head_number(path.name) and path.is_dir()]
