"""Tests for sakshi.memory_word: the next word from the one said and the level,
the level of what was counted, the text the heads are told and the record's
file over a real directory."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from sakshi.memory_word import (
    HeadSnapshots,
    RoadmapLines,
    Said,
    level_of,
    next_word,
    read_said,
    speaks,
    text_of,
    write_said,
)
from sakshi.ticket_state import record_path


# ---------------------------------------------------------------------------
# The word and the level
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("said", "level", "following", "speaking"), [
    (Said.NONE, 0, Said.NONE, False),
    (Said.NONE, 1, Said.TOLD, True),
    (Said.NONE, 2, Said.REMINDED, True),
    (Said.NONE, 3, Said.REMINDED, True),
    (Said.TOLD, 0, Said.NONE, False),
    (Said.TOLD, 1, Said.TOLD, False),
    (Said.TOLD, 2, Said.REMINDED, True),
    (Said.TOLD, 5, Said.REMINDED, True),
    (Said.REMINDED, 0, Said.NONE, False),
    (Said.REMINDED, 1, Said.REMINDED, False),
    (Said.REMINDED, 2, Said.REMINDED, False),
    (Said.REMINDED, 3, Said.REMINDED, False),
])
def test_the_word_said_and_the_level_give_the_next_word(
        said, level, following, speaking):
    assert next_word(said, level) is following
    assert speaks(said, following) is speaking


@pytest.mark.parametrize(("lines", "level"), [
    ((), 0),
    ((0,), 0),
    ((199,), 0),
    ((200,), 1),
    ((399,), 1),
    ((400,), 2),
    ((10, 450, 250), 2),
])
def test_the_level_is_the_largest_times_a_bound_is_reached(lines, level):
    roadmaps = [RoadmapLines(f"ROADMAP-{place}", count)
                for place, count in enumerate(lines)]
    assert level_of(roadmaps, []) == level


@pytest.mark.parametrize(("counts", "level"), [
    ((14,), 0),
    ((15,), 1),
    ((29,), 1),
    ((30,), 2),
    ((3, 45, 16), 3),
])
def test_the_level_of_heads_alone_is_the_largest_times_a_bound_is_reached(
        counts, level):
    heads = [HeadSnapshots("amy", f"{place:02}", count)
             for place, count in enumerate(counts)]
    assert level_of([], heads) == level


@pytest.mark.parametrize(("lines", "count", "level"), [
    pytest.param(200, 30, 2, id="the-head-larger"),
    pytest.param(400, 15, 2, id="the-roadmap-larger"),
])
def test_the_level_is_the_larger_of_a_roadmaps_and_a_heads(
        lines, count, level):
    assert level_of([RoadmapLines("ROADMAP", lines)],
                    [HeadSnapshots("amy", "01", count)]) == level


# ---------------------------------------------------------------------------
# The text
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("word", "last"), [
    (Said.TOLD, "I say this once more when as much again has piled up."),
    (Said.REMINDED, "I say this no more."),
])
def test_the_heads_are_told_what_is_at_its_bound_and_the_word(
        word, last):
    roadmaps = [
        RoadmapLines("sakshi-someone", 450),
        RoadmapLines("ROADMAP_TESTS", 199),
        RoadmapLines("ROADMAP", 200),
    ]
    heads = [
        HeadSnapshots("zed", "02", 31),
        HeadSnapshots("amy", "03", 14),
        HeadSnapshots("amy", "01", 15),
    ]
    assert text_of(Path("/work/repo"), roadmaps, heads, word) == (
        "The memory of /work/repo has grown, and it is time for a "
        "retrospective.\n"
        "sakshi-someone: its closed phases take 450 lines, of 200.\n"
        "ROADMAP: its closed phases take 200 lines, of 200.\n"
        "zed/02: 31 snapshots, of 15.\n"
        "amy/01: 15 snapshots, of 15.\n"
        "Agree on the moment with every head that works the phases, those I "
        "do not hold too: now, or after a phase or a moment you name. The "
        "builder begins that talk. One of you then starts it:\n"
        "orchestrator-launch run retrospective /work/repo\n"
        f"{last}")


def test_a_head_alone_is_told_with_its_line_and_no_roadmaps():
    text = text_of(Path("/work/repo"), [RoadmapLines("ROADMAP", 0)],
                   [HeadSnapshots("amy", "01", 15)], Said.TOLD)
    assert text == (
        "The memory of /work/repo has grown, and it is time for a "
        "retrospective.\n"
        "amy/01: 15 snapshots, of 15.\n"
        "Agree on the moment with every head that works the phases, those I "
        "do not hold too: now, or after a phase or a moment you name. The "
        "builder begins that talk. One of you then starts it:\n"
        "orchestrator-launch run retrospective /work/repo\n"
        "I say this once more when as much again has piled up.")


def test_the_line_that_starts_it_holds_a_path_with_a_space():
    text = text_of(Path("/work/my repo"), [], [HeadSnapshots("amy", "01", 15)], Said.TOLD)
    assert "\norchestrator-launch run retrospective '/work/my repo'\n" in text


# ---------------------------------------------------------------------------
# The record
# ---------------------------------------------------------------------------


@pytest.fixture
def records(tmp_path: Path) -> Path:
    return tmp_path / "retrospectives"


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    directory = tmp_path / "repo"
    directory.mkdir()
    return directory


def test_an_absent_record_is_none_and_reading_writes_nothing(
        records, repository):
    assert read_said(records, repository) is Said.NONE
    assert not records.exists()


@pytest.mark.parametrize("said", list(Said))
def test_a_word_is_written_and_read_back(records, repository, said):
    write_said(records, repository, said)
    assert read_said(records, repository) is said


def test_the_record_is_one_object_with_the_resolved_path(
        tmp_path, records, repository):
    link = tmp_path / "link"
    link.symlink_to(repository, target_is_directory=True)
    write_said(records, link, Said.TOLD)
    path = record_path(records, repository)
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "repository": str(repository.resolve()), "said": "told"}
    assert read_said(records, repository) is Said.TOLD


def _record(**fields: object) -> Callable[[str], bytes]:
    """A record of this repository with the fields laid over it."""
    return lambda resolved: json.dumps(
        {"repository": resolved, "said": "told", **fields}).encode()


@pytest.mark.parametrize("build", [
    pytest.param(lambda resolved: b"no json", id="no-json"),
    pytest.param(lambda resolved: b"\xff\xfe", id="no-utf-8"),
    pytest.param(lambda resolved: b'["told"]', id="no-object"),
    pytest.param(lambda resolved: b'{"said": "told"}', id="a-missing-key"),
    pytest.param(_record(extra=1), id="an-extra-key"),
    pytest.param(
        lambda resolved: (
            f'{{"repository": {json.dumps(resolved)}, "said": "told", '
            '"said": "told"}').encode(),
        id="a-key-written-twice"),
    pytest.param(_record(repository="/another/repo"),
                 id="another-repository"),
    pytest.param(_record(said="asked"), id="an-unknown-word"),
    pytest.param(_record(said=1), id="a-word-of-another-type"),
    pytest.param(_record(said=["told"]), id="a-word-in-a-list"),
])
def test_a_record_of_a_wrong_form_is_refused_and_left_as_it_was(
        records, repository, build):
    path = record_path(records, repository)
    path.parent.mkdir(parents=True)
    written = build(str(repository.resolve()))
    path.write_bytes(written)

    with pytest.raises(ValueError) as raised:
        read_said(records, repository)

    assert str(path) in str(raised.value)
    assert path.read_bytes() == written


def test_a_record_that_cannot_be_read_raises_its_own_error(
        records, repository):
    record_path(records, repository).mkdir(parents=True)
    with pytest.raises(OSError):
        read_said(records, repository)


def test_a_dangling_link_at_the_record_is_no_absent_record(
        tmp_path, records, repository):
    path = record_path(records, repository)
    path.parent.mkdir(parents=True)
    path.symlink_to(tmp_path / "gone")
    with pytest.raises(OSError):
        read_said(records, repository)
