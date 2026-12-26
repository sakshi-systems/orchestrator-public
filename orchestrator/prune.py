"""The prune of a project's memory: the closed phases of every roadmap leave it
with their notes, their specs and their run artifacts, and with them the rescue
reports of phases that stand in no roadmap, the chronicle's entries and every
head's snapshots but the latest; the features table takes the commits that
closed the phases, and the memory is committed.

One plan is made whole before the first write, of what the memory's `HEAD`
holds, and then carried out. The module also tells when the memory was last
pruned, by the message it commits a prune with. The behaviour is
docs/scenario-engine/prune-scenario.md.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import NamedTuple

from foundation.git_runner import as_bytes, run_git_sync
from foundation.locator import is_head_number, snapshot_number

from .errors import HaltError
from .layout import _roadmap_names, _roadmap_relpath
from .repositories import commit_task, find_run_tree, project_memory
from .roadmap import (
    NOTE_POINTER,
    SPEC_TAG,
    PrunedRoadmap,
    Task,
    _with_newline,
    closed_phases,
    phase_numbers,
    remove_closed_phases,
)
from .run_data import finished_groups, phase_tasks, remove_group

_COMMIT_MESSAGE = "Roadmap prune"
_MEMORY_PREFIX = ".ai-factory/"
_NUMBERED_FILE = re.compile(r"[0-9]+-.*\.md")
# The beginning of a rescue report's name: its own number, then its phase's.
_REPORT_OF_PHASE = re.compile(r"[0-9]+-([0-9]+)-")
# The characters of a task's address that git's expression reads as its own.
_EXPRESSION_CHARACTER = re.compile(r"[.^$*+?()\[\]{}|\\]")

_FEATURES_HEADING = re.compile(r"## Features(?: \(roadmap-prune v[0-9]+\))?")
_TABLE_HEAD = ("| Feature | Hashes |\n", "|---------|--------|\n")
_INTERNAL = "**Internal**"
_DROP_HISTORY = "Roadmap drop history"
_LINK = "What the system can do, each feature by the commits that closed it: [FEATURES.md](FEATURES.md).\n"


class _PrunePlan(NamedTuple):
    """What a prune does, all of it found before the first write: the phases it
    removes, each as `<roadmap>/<N>`, the files of the features table with their
    new texts in the order they are written, the run groups with their
    roadmap's path, the files that go whole (notes, specs, rescue reports and
    snapshots), the chronicle files with their new bytes, and the roadmaps with
    their new texts."""

    phases: tuple[str, ...]
    tables: tuple[tuple[Path, str], ...]
    groups: tuple[tuple[str, Path], ...]
    files: tuple[Path, ...]
    chronicles: tuple[tuple[Path, bytes], ...]
    roadmaps: tuple[tuple[Path, str], ...]


def prune_memory(project_dir: Path) -> tuple[str, ...]:
    """Prune the project's memory and return the phases removed, each as
    `<roadmap>/<N>`. A row of the features table that names a phase which is
    not closed, a git that does not answer and a task's record that cannot be
    read each halt before anything is written."""
    plan = _plan(project_dir)
    _carry_out(project_dir, plan)
    return plan.phases


def last_prune(project_dir: Path) -> int | None:
    """When the project's memory was last pruned, as the committer time in
    seconds of the newest commit of its folder whose whole subject is a prune's,
    or None where none is."""
    factory = project_dir / ".ai-factory"
    # The `.` keeps to this memory's folder, since one repository may hold
    # several memories. No bound: how long the walk takes is the size of the
    # history's.
    history = _ask_git(["log", "--format=%ct %s", "--", "."], factory, bounded=False)
    # Compared here: `--grep` would also take a longer subject that begins with
    # the message, and a line of a body that holds it.
    for line in history.split("\n"):
        committed, _, subject = line.partition(" ")
        if subject == _COMMIT_MESSAGE:
            return int(committed)
    return None


def _plan(project_dir: Path) -> _PrunePlan:
    factory = project_dir / ".ai-factory"
    head = _ask_git(["rev-parse", "--short", "HEAD"], factory).strip()
    listing = _ask_git(["ls-tree", "-r", "-z", "--name-only", head], factory)
    held = set(os.fsdecode(as_bytes(listing)).split("\0")) - {""}
    differing = _ask_git(["diff", "--name-only", "-z", "--relative", "--no-renames", head, "--", "."], factory)
    # Written on since the commit: what was added there no commit holds.
    changed = {factory / name for name in os.fsdecode(as_bytes(differing)).split("\0") if name}

    roadmaps: list[tuple[Path, str]] = []
    texts: list[str] = []
    gone: list[str] = []
    phases: list[str] = []
    # Every closed phase of every roadmap, by `<roadmap>/<N>`, with its
    # roadmap's path and its tasks.
    closed: dict[str, tuple[str, list[Task]]] = {}
    paths: set[Path] = set()
    for name in _roadmap_names(project_dir):
        relpath = _roadmap_relpath(name)
        path = factory / relpath
        paths.add(path)
        text = _read(path)
        pruned = remove_closed_phases(text) if relpath in held else PrunedRoadmap(text, (), ())
        texts.append(pruned.text)
        if pruned.text != text:
            roadmaps.append((path, pruned.text))
        gone += pruned.gone
        phases += [f"{name}/{number}" for number in pruned.numbers]
        tasks = phase_tasks(project_dir, relpath)
        for phase in closed_phases(path):
            closed[f"{name}/{phase.number}"] = (relpath, tasks[phase.number])

    files = tuple(path for path in (
        *_files_that_go(factory, held, gone, texts, paths),
        *_reports_that_go(factory, held, texts),
        *_snapshots_that_go(factory, held),
    ) if path not in changed)
    chronicles = _chronicles_without_entries(factory, held, head)
    groups: list[tuple[str, Path]] = []
    for address in phases:
        relpath, tasks_of_phase = closed[address]
        groups += [(relpath, plan) for plan in finished_groups(project_dir, relpath, tasks_of_phase)]

    # Also due where someone has already removed a file the last commit holds.
    due = bool(phases or files or chronicles) or any(not os.path.lexists(factory / name) for name in held)

    def commit_of(address: str, row: str) -> str:
        if address not in closed:
            raise HaltError(f"A row of the features table names a phase that is not closed\n{row.rstrip()}")
        commit = _closing_commit(factory, *closed[address])
        if not commit:
            raise HaltError(f"No commit closed a phase a row of the features table names\n{row.rstrip()}")
        return commit

    tables = _table_writes(factory, commit_of, head, due)
    return _PrunePlan(tuple(phases), tables, tuple(groups), files, chronicles, tuple(roadmaps))


def _carry_out(project_dir: Path, plan: _PrunePlan) -> None:
    for path, text in plan.tables:
        _write(path, text)
    for path, content in plan.chronicles:
        path.write_bytes(content)
    tree = find_run_tree(project_dir)
    for relpath, plan_path in plan.groups:
        remove_group(project_dir, relpath, plan_path, tree)
    for path in plan.files:
        path.unlink(missing_ok=True)
    # Last of the writes: while a roadmap keeps its closed phases, a prune
    # that was cut finds them again.
    for path, text in plan.roadmaps:
        _write(path, text)
    commit_task(project_memory(project_dir), _COMMIT_MESSAGE)


def _read(path: Path) -> str:
    """A file's text with its line ends as they stand."""
    return path.read_bytes().decode("utf-8")


def _write(path: Path, text: str) -> None:
    path.write_bytes(text.encode("utf-8"))


def _ask_git(arguments: Sequence[str], factory: Path, *, bounded: bool = True) -> str:
    """What git prints in the project's memory. A git that cannot be started
    there, passes its bound or ends with another status than 0 halts."""
    try:
        if bounded:
            result = run_git_sync(arguments, cwd=factory)
        else:
            result = run_git_sync(arguments, cwd=factory, timeout=None)
    except (OSError, subprocess.TimeoutExpired) as error:
        said = str(error)
    else:
        if result.returncode == 0:
            return result.stdout
        said = result.stderr.strip() or f"git exited {result.returncode}"
    raise HaltError(f"Git did not answer about the project's memory\n{said[:500]}")


def _closing_commit(factory: Path, relpath: str, tasks: list[Task]) -> str:
    """The commit that marked the last task of a phase done, empty where no
    commit did: the latest that changed how many lines mark one of the phase's
    tasks done."""
    addresses = "|".join(_EXPRESSION_CHARACTER.sub(r"\\\g<0>", task.address) for task in tasks)
    expression = rf"^- \[x\] \*\*({addresses})( |\*\*)"
    # No bound: how long the search takes is the size of the history's.
    return _ask_git(
        ["log", "-1", "--format=%h", "--pickaxe-regex", f"-S{expression}", "--", relpath],
        factory, bounded=False,
    ).strip()


def _stands_in(name: str, texts: Sequence[str]) -> bool:
    return any(name in text for text in texts)


def _numbered_files(factory: Path, roadmaps: set[Path]) -> Iterator[Path]:
    """The numbered files of the memory on the disk, the roadmaps aside: those
    are read only as they will be."""
    for root, folders, names in os.walk(factory):
        folders[:] = [folder for folder in folders if folder != ".git"]
        for name in names:
            path = Path(root) / name
            if _NUMBERED_FILE.fullmatch(name) and path.is_file() and path not in roadmaps:
                yield path


def _files_that_go(
    factory: Path, held: set[str], gone: Sequence[str], texts: Sequence[str], roadmaps: set[Path],
) -> tuple[Path, ...]:
    """The notes and specs that the lines which go name, that `HEAD` holds and
    that nothing which stays still names: neither a roadmap's new text nor a
    numbered file such a text names."""
    named = dict.fromkeys(
        path.removeprefix(_MEMORY_PREFIX)
        for line in gone
        for pattern in (SPEC_TAG, NOTE_POINTER)
        for path in pattern.findall(line)
        if path.startswith(_MEMORY_PREFIX)
    )
    # A name `HEAD` lists has no `..` in it, so nothing outside the memory goes.
    candidates = [name for name in named if name in held and not _stands_in(Path(name).name, texts)]
    if not candidates:
        return ()
    standing = [
        path.read_bytes().decode("utf-8", errors="replace")
        for path in _numbered_files(factory, roadmaps)
        if _stands_in(path.name, texts)
    ]
    return tuple(factory / name for name in candidates if not _stands_in(Path(name).name, standing))


def _reports_that_go(factory: Path, held: set[str], texts: Sequence[str]) -> tuple[Path, ...]:
    """The rescue reports that `HEAD` holds of phases that none of the
    roadmaps' new texts holds. A report whose name gives no phase stays."""
    standing = set().union(*(phase_numbers(text) for text in texts))
    return tuple(
        factory / name
        for name in held
        if name.startswith("rescue-reports/")
        and (found := _REPORT_OF_PHASE.match(name.rpartition("/")[2]))
        and int(found.group(1)) not in standing
    )


def _is_snapshots_folder(folder: str) -> bool:
    """Whether a folder of the memory, named from there, is a head's or that of
    its editor."""
    match folder.split("/"):
        case ["architects", _, number] | ["architects", _, number, "editor"]:
            return is_head_number(number)
    return False


def _snapshots_that_go(factory: Path, held: set[str]) -> tuple[Path, ...]:
    """The snapshots that `HEAD` holds and that are older than the latest of
    their folder. The latest is told among all that stand there, those `HEAD`
    does not hold included."""
    folders = {
        folder
        for folder, _, name in (entry.rpartition("/") for entry in held)
        if snapshot_number(name) is not None and _is_snapshots_folder(folder)
    }
    gone: list[Path] = []
    for folder in folders:
        directory = factory / folder
        if not directory.is_dir():
            continue
        snapshots = [
            (number, path)
            for path in directory.iterdir()
            if (number := snapshot_number(path.name)) is not None and path.is_file()
        ]
        latest = max((number for number, _ in snapshots), default=0)
        gone += [path for number, path in snapshots if number < latest and f"{folder}/{path.name}" in held]
    return tuple(gone)


def _chronicles_without_entries(factory: Path, held: set[str], head: str) -> tuple[tuple[Path, bytes], ...]:
    """The chronicle files that lose entries, each with its new bytes: the
    file on the disk without the lines beginning with `- ` that `head` holds
    in it."""
    writes: list[tuple[Path, bytes]] = []
    for name in held:
        folder, _, file_name = name.rpartition("/")
        path = factory / name
        if folder != "chronicle" or not file_name.endswith(".md") or not path.is_file():
            continue
        # `./` reads the name from the memory's folder, not the repository's.
        committed = as_bytes(_ask_git(["cat-file", "blob", f"{head}:./{name}"], factory))
        entries = set(committed.splitlines())
        standing = path.read_bytes()
        left = b"".join(
            line for line in standing.splitlines(keepends=True)
            if not (line.startswith(b"- ") and line.rstrip(b"\r\n") in entries)
        )
        if left != standing:
            writes.append((path, left))
    return tuple(writes)


def _features_section(lines: list[str]) -> tuple[int, int] | None:
    """Where the features section stands among a file's lines, from its heading
    to the next `## ` heading or the last line."""
    start = next(
        (index for index, line in enumerate(lines) if _FEATURES_HEADING.fullmatch(line.rstrip("\r\n"))), None,
    )
    if start is None:
        return None
    end = next((index for index in range(start + 1, len(lines)) if lines[index].startswith("## ")), len(lines))
    return start, end


def _trimmed(lines: list[str]) -> list[str]:
    """The lines without the blank ones at their end, the last with a newline."""
    end = len(lines)
    while end and not lines[end - 1].strip():
        end -= 1
    return [*lines[:end - 1], _with_newline(lines[end - 1])] if end else []


def _with_commits(row: str, commit_of: Callable[[str, str], str]) -> str:
    """The row with each word of its last cell that holds a slash turned into
    the commit that closed the phase the word names."""
    parts = row.rsplit("|", 2)
    if len(parts) < 3:
        return row
    before, cell, after = parts

    def replaced(word: re.Match[str]) -> str:
        return commit_of(word.group(), row) if "/" in word.group() else word.group()

    cell = re.sub(r"\S+", replaced, cell)
    return f"{before}|{cell}|{after}"


def _first_cell(row: str) -> str:
    return row.split("|")[1].strip()


def _with_history(section: list[str], head: str) -> list[str]:
    """The table's section with `head` in the drop history, the row and the
    Internal row above it made where they are missing."""
    rows = [index for index, line in enumerate(section) if line.startswith("|")]
    for index in rows:
        if _first_cell(section[index]) != _DROP_HISTORY:
            continue
        before, cell, after = section[index].rsplit("|", 2)
        if head in re.split(r"[,\s]+", cell):
            return section
        cell = f"{cell.rstrip()}, {head} " if cell.strip() else f" {head} "
        return [*section[:index], f"{before}|{cell}|{after}", *section[index + 1:]]
    added = [f"| {_DROP_HISTORY} | {head} |\n"]
    if not any(_first_cell(section[index]) == _INTERNAL for index in rows):
        added.insert(0, f"| {_INTERNAL} | |\n")
    last = rows[-1]
    return [*section[:last], _with_newline(section[last]), *added, *section[last + 1:]]


def _with_new_table(text: str, head: str) -> str:
    """The text of a features file that has no table, with one that holds the
    drop history alone: in its features section where it has one, else at its
    end."""
    lines = text.splitlines(keepends=True)
    table = [*_TABLE_HEAD, f"| {_INTERNAL} | |\n", f"| {_DROP_HISTORY} | {head} |\n"]
    section = _features_section(lines)
    if section is None:
        standing = _trimmed(lines)
        return "".join([*standing, *(["\n"] if standing else []), "## Features\n", "\n", *table])
    start, end = section
    after = lines[end:]
    return "".join([
        *lines[:start], *_trimmed(lines[start:end]), "\n", *table, *(["\n"] if after else []), *after,
    ])


def _table_writes(
    factory: Path, commit_of: Callable[[str, str], str], head: str, due: bool,
) -> tuple[tuple[Path, str], ...]:
    """The files of the features table to write, with their new texts, in the
    order they are written. A table that stands in `ARCHITECTURE.md`, there
    being no `FEATURES.md`, moves into that file whole and leaves a link."""
    features = factory / "FEATURES.md"
    architecture = factory / "ARCHITECTURE.md"
    moves = not features.exists()
    source = architecture if moves else features
    text = _read(source) if source.exists() else ""
    lines = text.splitlines(keepends=True)
    section = _features_section(lines)
    if section is None or not any(line.startswith("|") for line in lines[section[0]:section[1]]):
        if not due:
            return ()
        return ((features, _with_new_table("" if moves else text, head)),)
    start, end = section
    table = [
        _with_commits(line, commit_of) if line.startswith("|") else line for line in lines[start:end]
    ]
    if due:
        table = _with_history(table, head)
    if not moves:
        updated = "".join([*lines[:start], *table, *lines[end:]])
        return ((features, updated),) if updated != text else ()
    link = ["## Features\n", "\n", _LINK, *(["\n"] if lines[end:] else [])]
    return (
        (features, "".join(_trimmed(table))),
        (architecture, "".join([*lines[:start], *link, *lines[end:]])),
    )
