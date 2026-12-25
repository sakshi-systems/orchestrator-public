"""Parse and update .ai-factory/ROADMAP.md files."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .errors import RunDataRefusal

CHECKBOX_RE = re.compile(r"^- \[([ x])\] \*\*(.+?)\*\*\s*[—–-]\s*(.+)$")
PHASE_HEADING_RE = re.compile(r"^Phase (\d+)\b")
# The number is anchored to the contract line's own form: it is ``N.M`` or
# a split child's ``N.M.k``, followed by the dash that joins it to the rest
# of the title, so a flat title that begins like a number ("2.0 migration
# notes") carries no number, and so does a done line a letter closes
# ("104.1a — …"): no letter closes a number, the line is a flat task
# addressed by its title.
NUMBER_RE = re.compile(r"(\d+(?:\.\d+){1,2})(?=\s+[—–-]\s)")
BREAKPOINT_MARKER = "---STOP---"


def roadmap_path_refusal(source: Path, value: object) -> SystemExit:
    """The refusal of a person's file whose ``roadmap_path`` is not a main
    roadmap of the set, naming the file and the value as given. The one place
    its line is spelled."""
    return SystemExit(
        f"Invalid 'roadmap_path' in {source}: {value!r} (must be ROADMAP.md or roadmaps/<name>.md)"
    )


def validate_roadmap_path(value: object, source: Path) -> str:
    """The guard a roadmap path passes, in the form the settings take.

    A roadmap is named by its path relative to `.ai-factory`, one of
    ``ROADMAP.md``, ``ROADMAP_TESTS.md`` and ``roadmaps/<name>.md`` with
    `<name>` one non-empty path component. The value is normalized with
    ``str(Path(value))`` — the one place a roadmap value is normalized — and
    the normalized form is returned, so ``./ROADMAP.md`` comes back as
    ``ROADMAP.md``. Any other value, a non-string included, raises the line
    `roadmap_path_refusal` spells for `source`, naming the value as given.
    """
    if isinstance(value, str):
        normalized = str(Path(value))
        if normalized in ("ROADMAP.md", "ROADMAP_TESTS.md"):
            return normalized
        parts = Path(normalized).parts
        if len(parts) == 2 and parts[0] == "roadmaps" and parts[1].endswith(".md") and len(parts[1]) > len(".md"):
            return normalized
    raise roadmap_path_refusal(source, value)


def is_tests_roadmap(relpath: str) -> bool:
    """Whether a roadmap is a test roadmap: ``ROADMAP_TESTS.md`` or a path
    whose stem ends in ``-tests``. It reads a roadmap's path relative to
    `.ai-factory`, already in its final form, and normalizes nothing."""
    return relpath == "ROADMAP_TESTS.md" or Path(relpath).stem.endswith("-tests")


@dataclass
class Task:
    title: str
    description: str
    done: bool
    line_number: int  # 0-based line index in file
    section: str | None = None

    @property
    def slug(self) -> str:
        """Convert title to a filename-safe slug."""
        s = self.title.lower()
        s = re.sub(r"[^a-z0-9]+", "-", s)
        return s.strip("-")

    @property
    def number(self) -> str | None:
        """The leading ``N.M`` or split child's ``N.M.k`` of the title as
        the contract line writes it — a number the line's own dash
        follows, no letter closing it — or None where the title carries
        none, a flat task."""
        found = NUMBER_RE.match(self.title)
        return found.group(1) if found else None

    @property
    def address(self) -> str:
        """The address a task is named by: its number or, with none, its
        title."""
        return self.number if self.number is not None else self.title

    @property
    def phase(self) -> int | None:
        """The ``N`` of the section heading ``Phase N —`` the task sits under,
        or None where the section names no phase."""
        if self.section is None:
            return None
        found = PHASE_HEADING_RE.match(self.section)
        return int(found.group(1)) if found else None


@dataclass
class ParseResult:
    tasks: list[Task]
    breakpoint_hit: bool
    tasks_after_breakpoint: int


@dataclass
class Phase:
    number: int
    waits: bool


def _heading(stripped: str) -> str | None:
    """The text of the heading a stripped line is, or None where it is none."""
    if stripped.startswith("## ") or stripped.startswith("### "):
        return stripped.lstrip("#").strip()
    return None


def parse_roadmap(path: Path, *, keep_after_breakpoint: bool = False) -> ParseResult:
    """Parse ROADMAP.md and return ParseResult.

    When a ``---STOP---`` marker is present and at least one task follows it,
    only tasks before the marker are returned and ``breakpoint_hit`` is True,
    unless ``keep_after_breakpoint`` keeps the tasks after the marker among
    the returned ones — the run's queue hides them whatever a reader asks for.
    A marker with nothing after it is treated as if it weren't there.
    """
    lines = path.read_text().splitlines()
    tasks: list[Task] = []
    marker_found = False
    tasks_after_breakpoint = 0
    current_section: str | None = None

    for i, line in enumerate(lines):
        stripped = line.strip()
        heading = _heading(stripped)
        if heading is not None:
            current_section = heading

        if marker_found and not keep_after_breakpoint:
            if CHECKBOX_RE.match(stripped):
                tasks_after_breakpoint += 1
            continue

        if stripped == BREAKPOINT_MARKER:
            marker_found = True
            continue

        m = CHECKBOX_RE.match(stripped)
        if m:
            if marker_found:
                tasks_after_breakpoint += 1
            done = m.group(1) == "x"
            title = m.group(2).strip()
            description = m.group(3).strip()
            tasks.append(Task(title=title, description=description, done=done, line_number=i, section=current_section))

    breakpoint_hit = marker_found and tasks_after_breakpoint > 0
    return ParseResult(tasks=tasks, breakpoint_hit=breakpoint_hit, tasks_after_breakpoint=tasks_after_breakpoint)


def phases_before_breakpoint(path: Path) -> list[Phase]:
    """The phases whose headings stand above the first ``---STOP---``, in file
    order, each with whether it waits.

    A phase waits where it holds an open task above the marker, or no task at
    all, those past the marker counted. The marker holds whatever follows it,
    also where no task does; with none the whole file is read. A heading that
    names no phase ends the phase before it and is none itself.
    """
    numbers: list[int] = []
    # Both hold positions in `numbers`.
    filled: set[int] = set()
    open_above: set[int] = set()
    current: int | None = None
    marker_found = False

    for line in path.read_text().splitlines():
        stripped = line.strip()
        heading = _heading(stripped)
        if heading is not None:
            current = None
            found = PHASE_HEADING_RE.match(heading)
            if found and not marker_found:
                current = len(numbers)
                numbers.append(int(found.group(1)))
        elif stripped == BREAKPOINT_MARKER:
            marker_found = True
        elif current is not None:
            task = CHECKBOX_RE.match(stripped)
            if task:
                filled.add(current)
                if task.group(1) == " " and not marker_found:
                    open_above.add(current)

    return [
        Phase(number=number, waits=position in open_above or position not in filled)
        for position, number in enumerate(numbers)
    ]


def find_task(tasks: list[Task], address: str) -> Task:
    """The task an address names: its ``N.M`` or split child's ``N.M.k``,
    or a flat task's title as its line gives it.

    Raises RunDataRefusal where no line of the roadmap matches the address,
    and where the address, a number or a flat title, stands on more than one
    line, naming each line's number as the file counts them.
    """
    matched = [task for task in tasks if task.address == address]
    if len(matched) > 1:
        lines = ", ".join(str(task.line_number + 1) for task in matched)
        raise RunDataRefusal(f"Task {address!r} stands on more than one line of the roadmap: lines {lines}")
    if matched:
        return matched[0]
    raise RunDataRefusal(f"No task {address!r} in the roadmap")


def _find_task_line(lines: list[str], task: Task) -> int | None:
    """Return the 0-based index of the unchecked task line matching *task.title*.

    Strips each line before matching (mirrors ``parse_roadmap``).  Returns ``None``
    when no unchecked line with that title is found.
    """
    for i, line in enumerate(lines):
        m = CHECKBOX_RE.match(line.strip())
        if m and m.group(1) == " " and m.group(2).strip() == task.title:
            return i
    return None


def mark_done(path: Path, task: Task, elapsed_secs: int | None = None) -> None:
    """Mark a task as completed in ROADMAP.md.

    The unchecked line of the task's title is marked, else the task's own line.
    A task whose line is marked already is left as it is, neither stamped nor
    rewritten.
    """
    lines = path.read_text().splitlines()
    idx = _find_task_line(lines, task)
    if idx is None:
        # Before the fall back to the task's line number: a stale one must not
        # mark another task.
        for line in lines:
            m = CHECKBOX_RE.match(line.strip())
            if m and m.group(1) == "x" and m.group(2).strip() == task.title:
                return
        idx = task.line_number
        m = CHECKBOX_RE.match(lines[idx].strip())
        if m and m.group(1) == "x":
            return
    line = lines[idx]
    new_line = line.replace("- [ ]", "- [x]", 1)
    if elapsed_secs is not None:
        mins, secs = divmod(elapsed_secs, 60)
        hours, mins = divmod(mins, 60)
        time_str = f"{hours}h {mins}m {secs}s" if hours else f"{mins}m {secs}s"
        new_line = new_line.rstrip() + f" [{time_str}]"
    lines[idx] = new_line
    path.write_text("\n".join(lines) + "\n")
