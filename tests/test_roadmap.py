"""Unit tests for parse_roadmap, closed_phases, remove_closed_phases, Task.slug, find_task,
_find_task_line, and mark_done."""

from pathlib import Path

import pytest

from orchestrator.errors import RunDataRefusal
from orchestrator.roadmap import (
    ClosedPhase,
    PrunedRoadmap,
    Task,
    _find_task_line,
    closed_phases,
    find_task,
    mark_done,
    parse_roadmap,
    remove_closed_phases,
)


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
# closed_phases — which phases are closed
# ---------------------------------------------------------------------------


def test_closed_phases_lists_a_phase_only_when_it_has_tasks_and_every_one_is_done(tmp_path):
    """Should list the phase whose every task is done, and neither a phase with
    an open task among done ones, nor one open past the marker beneath its
    heading, nor one with no task."""
    path = _write_roadmap(tmp_path, [
        "### Phase 1 — every task done",
        "- [x] **1.1 — One** — description",
        "- [x] **1.2 — Two** — description",
        "### Phase 2 — one task open",
        "- [x] **2.1 — One** — description",
        "- [ ] **2.2 — Two** — description",
        "- [x] **2.3 — Three** — description",
        "### Phase 3 — no task",
        "Prose alone.",
        "### Phase 4 — open past the marker",
        "- [x] **4.1 — One** — description",
        "---STOP---",
        "- [ ] **4.2 — Two** — description",
    ])
    assert [phase.number for phase in closed_phases(path)] == [1]


def test_closed_phases_lists_a_phase_whose_done_tasks_all_stand_past_the_marker(tmp_path):
    """Should list a closed phase whose tasks all stand past ---STOP---."""
    path = _write_roadmap(tmp_path, [
        "### Phase 1 — before the marker",
        "- [x] **1.1 — One** — description",
        "---STOP---",
        "### Phase 2 — past the marker",
        "- [x] **2.1 — One** — description",
    ])
    assert [phase.number for phase in closed_phases(path)] == [1, 2]


def test_closed_phases_lists_no_done_task_that_stands_under_no_phase(tmp_path):
    """Should list nothing for done tasks before any heading and under a plain
    direction heading."""
    path = _write_roadmap(tmp_path, [
        "- [x] **Before any heading** — description",
        "## A direction",
        "- [x] **Under the direction** — description",
    ])
    assert closed_phases(path) == []


# ---------------------------------------------------------------------------
# closed_phases — how many lines each takes
# ---------------------------------------------------------------------------


def test_closed_phases_counts_to_the_next_phase_heading_and_to_the_file_end(tmp_path):
    """Should count the heading, blank and marker lines up to the next phase's
    heading, and the last phase's lines up to the file's end."""
    path = _write_roadmap(tmp_path, [
        "# Roadmap",
        "",
        "### Phase 1 — first",
        "",
        "- [x] **1.1 — One** — description",
        "",
        "---PR---",
        "",
        "### Phase 2 — last",
        "- [x] **2.1 — One** — description",
        "",
    ])
    assert closed_phases(path) == [
        ClosedPhase(number=1, title="Phase 1 — first", lines=6),
        ClosedPhase(number=2, title="Phase 2 — last", lines=3),
    ]


def test_closed_phases_ends_a_phase_at_a_heading_that_names_no_phase(tmp_path):
    """Should end a phase at a heading naming no phase, a lettered one or a
    direction's, the done task beneath it adding nothing."""
    path = _write_roadmap(tmp_path, [
        "### Phase 7 — before a lettered heading",
        "- [x] **7.1 — One** — description",
        "---STOP---",
        "### Phase 7b — names no phase",
        "- [x] **7.2 — Two** — description",
        "### Phase 8 — before a direction",
        "- [x] **8.1 — One** — description",
        "",
        "## A direction",
        "- [x] **Under the direction** — description",
    ])
    assert closed_phases(path) == [
        ClosedPhase(number=7, title="Phase 7 — before a lettered heading", lines=3),
        ClosedPhase(number=8, title="Phase 8 — before a direction", lines=3),
    ]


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


# ---------------------------------------------------------------------------
# remove_closed_phases — a roadmap's text before and after
# ---------------------------------------------------------------------------


def _removed(text: str) -> PrunedRoadmap:
    """The removal over `text`, checked to change nothing over its own result."""
    pruned = remove_closed_phases(text)
    assert remove_closed_phases(pruned.text) == PrunedRoadmap(pruned.text, (), ())
    return pruned


def test_the_markers_that_still_hold_stay_under_closed_phases():
    """Should keep a stop, a won't-fix and a bare release, and remove a tagged release and a pull request."""
    pruned = _removed(
        "# Roadmap\n\n"
        "### Phase 1 — Closed\n\n- [x] **1.1 — Alpha** — done\n\n"
        "---STOP---\nWait for the person here.\n\n"
        "---WON'T FIX---\nThe idea was dropped.\n\n"
        "---RELEASE---\n\n"
        "### Phase 2 — Closed too\n\n- [x] **2.1 — Beta** — done\n\n"
        "---PR---\nWhat the pull request holds.\n\n"
        "---RELEASE---\nv1.0.0\n\n"
        "### Phase 3 — Open\n\n- [ ] **3.1 — Gamma** — open\n"
    )

    assert pruned.text == (
        "> Highest pruned phase: 2\n"
        "# Roadmap\n\n"
        "---STOP---\nWait for the person here.\n\n"
        "---WON'T FIX---\nThe idea was dropped.\n\n"
        "---RELEASE---\n\n"
        "### Phase 3 — Open\n\n- [ ] **3.1 — Gamma** — open\n"
    )
    assert pruned.numbers == (1, 2)


def test_a_done_task_directly_beneath_a_stop_goes():
    """Should end a stop's text at a contract line."""
    pruned = _removed(
        "### Phase 4 — Open\n\n- [ ] **4.1 — Open** — open\n\n"
        "### Phase 5 — Closed\n\n---STOP---\n- [x] **5.1 — Under the stop** — done\n"
    )

    assert pruned.text == (
        "> Highest pruned phase: 5\n"
        "### Phase 4 — Open\n\n- [ ] **4.1 — Open** — open\n\n"
        "---STOP---\n\n"
    )


def test_a_direction_goes_with_its_last_phase():
    """Should remove a direction that loses its last phase, its markers staying, and no other."""
    pruned = _removed(
        "## Emptied direction\n\nIts preamble.\n\n---STOP---\nHeld here.\n\n"
        "### Phase 1 — Closed\n\n- [x] **1.1 — Alpha** — done\n\n"
        "## Kept direction\n\n"
        "### Phase 2 — Closed\n\n- [x] **2.1 — Beta** — done\n\n"
        "### Phase 3 — Open\n\n- [ ] **3.1 — Gamma** — open\n\n"
        "## Untouched direction\n\nWords alone.\n"
    )

    assert pruned.text == (
        "> Highest pruned phase: 2\n"
        "---STOP---\nHeld here.\n\n"
        "## Kept direction\n\n"
        "### Phase 3 — Open\n\n- [ ] **3.1 — Gamma** — open\n\n"
        "## Untouched direction\n\nWords alone.\n"
    )
    assert "Its preamble." in pruned.gone
    assert "---STOP---" not in pruned.gone


@pytest.mark.parametrize(("head", "expected"), [
    ("> Highest pruned phase: 2\n", "> Highest pruned phase: 7\n"),
    ("> Highest pruned phase: 9\n", "> Highest pruned phase: 9\n"),
    ("> Owner: a@example.com\n", "> Owner: a@example.com\n> Highest pruned phase: 7\n"),
    ("", "> Highest pruned phase: 7\n"),
], ids=["raised", "not-lowered", "made-under-the-owner", "made-first"])
def test_the_highest_pruned_phase_is_raised(head, expected):
    """Should raise the stored number, never lower it, and make its line where it is missing."""
    pruned = _removed(f"{head}\n### Phase 7 — Closed\n\n- [x] **7.1 — Alpha** — done\n")

    assert pruned.text == f"{expected}\n"
