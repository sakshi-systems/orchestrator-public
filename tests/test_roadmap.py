"""Unit tests for parse_roadmap, Task.slug, find_task, _find_task_line, and mark_done."""

from pathlib import Path

import pytest

from orchestrator.errors import RunDataRefusal
from orchestrator.roadmap import _find_task_line, find_task, mark_done, parse_roadmap, Task


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _write_roadmap(tmp_path: Path, lines: list) -> Path:
    """Write lines to tmp_path/ROADMAP.md joined by newlines and return the path."""
    path = tmp_path / "ROADMAP.md"
    path.write_text("\n".join(lines) + "\n")
    return path


# ---------------------------------------------------------------------------
# parse_roadmap — task collection and done flags
# ---------------------------------------------------------------------------


def test_parse_roadmap_done_flags(tmp_path):
    """Should set done=True for [x] lines and done=False for [ ] lines when the file mixes both."""
    path = _write_roadmap(tmp_path, [
        "- [x] **Done task** — some description",
        "- [ ] **Pending task** — another description",
    ])
    result = parse_roadmap(path)
    assert len(result.tasks) == 2
    assert result.tasks[0].done is True
    assert result.tasks[1].done is False


# ---------------------------------------------------------------------------
# parse_roadmap — section assignment
# ---------------------------------------------------------------------------


def test_parse_roadmap_section_from_h3(tmp_path):
    """Should also assign section from a "### Subheading" heading."""
    path = _write_roadmap(tmp_path, [
        "### Subheading",
        "- [ ] **Task B** — description",
    ])
    result = parse_roadmap(path)
    assert result.tasks[0].section == "Subheading"


# ---------------------------------------------------------------------------
# parse_roadmap — ---STOP--- breakpoint behavior
# ---------------------------------------------------------------------------


def test_parse_roadmap_breakpoint_hit_excludes_after_marker(tmp_path):
    """Should set breakpoint_hit=True and exclude tasks after the marker when ---STOP--- is followed by task lines."""
    path = _write_roadmap(tmp_path, [
        "- [ ] **Before stop** — description",
        "---STOP---",
        "- [ ] **After stop** — description",
    ])
    result = parse_roadmap(path)
    assert result.breakpoint_hit is True
    assert len(result.tasks) == 1
    assert result.tasks[0].title == "Before stop"


# ---------------------------------------------------------------------------
# Task.slug generation
# ---------------------------------------------------------------------------


def test_slug_em_dash_and_spaces():
    """Should produce "config-file-replace-env-vars" when title is "Config file — replace env vars"."""
    m = Task(title="Config file — replace env vars", description="desc", done=False, line_number=0)
    assert m.slug == "config-file-replace-env-vars"


# ---------------------------------------------------------------------------
# find_task — an address names one task
# ---------------------------------------------------------------------------


def test_find_task_refuses_a_number_on_two_lines_naming_both(tmp_path):
    """Should refuse a number that stands on a done line and an open one, naming both lines as the file counts them."""
    path = _write_roadmap(tmp_path, [
        "## Phase 1 — First",
        "- [x] **1.1 — Alpha** — done",
        "## Phase 2 — Second",
        "- [ ] **1.1 — Beta** — open",
    ])

    with pytest.raises(RunDataRefusal) as refusal:
        find_task(parse_roadmap(path).tasks, "1.1")

    assert str(refusal.value) == "Task '1.1' stands on more than one line of the roadmap: lines 2, 4"


# ---------------------------------------------------------------------------
# _find_task_line lookup
# ---------------------------------------------------------------------------


def test_find_task_line_already_checked_returns_none():
    """Should return None when a line with the same title is already checked [x]."""
    lines = [
        "- [x] **My Feature** — description here",
    ]
    m = Task(title="My Feature", description="description here", done=False, line_number=0)
    assert _find_task_line(lines, m) is None


# ---------------------------------------------------------------------------
# mark_done line mutation
# ---------------------------------------------------------------------------


def test_mark_done_appends_time_minutes_seconds(tmp_path):
    """Should append " [2m 5s]" after converting the checkbox when elapsed_secs is 125."""
    path = _write_roadmap(tmp_path, [
        "- [ ] **My Task** — some description",
    ])
    m = Task(title="My Task", description="some description", done=False, line_number=0)
    mark_done(path, m, elapsed_secs=125)
    lines = path.read_text().splitlines()
    assert lines[0].endswith("[2m 5s]")
    assert "- [x]" in lines[0]


def test_mark_done_resolves_stale_line_number(tmp_path):
    """Should locate the line via _find_task_line and mark line 3 when task.line_number is a stale 0 but the title sits on line 3."""
    path = _write_roadmap(tmp_path, [
        "# Heading",
        "Some prose",
        "- [ ] **Another Task** — description",
        "- [ ] **My Task** — some description",
    ])
    m = Task(title="My Task", description="some description", done=False, line_number=0)
    mark_done(path, m)
    lines = path.read_text().splitlines()
    assert lines[3].startswith("- [x]")
    assert "My Task" in lines[3]
    assert lines[0] == "# Heading"


def test_mark_done_leaves_a_marked_and_stamped_line_as_it_was(tmp_path):
    """Should neither stamp nor rewrite a line that is marked already."""
    path = tmp_path / "ROADMAP.md"
    path.write_text("- [x] **My Task** — some description [2m 5s]")
    before = path.read_bytes()
    m = Task(title="My Task", description="some description", done=False, line_number=0)
    mark_done(path, m, elapsed_secs=300)
    assert path.read_bytes() == before


def test_mark_done_of_a_marked_task_with_a_stale_line_number_marks_no_other_task(tmp_path):
    """Should leave the open task the stale line number points at open."""
    path = _write_roadmap(tmp_path, [
        "- [ ] **Another Task** — description",
        "- [x] **My Task** — some description",
    ])
    m = Task(title="My Task", description="some description", done=False, line_number=0)
    mark_done(path, m)
    assert path.read_text().splitlines()[0] == "- [ ] **Another Task** — description"
