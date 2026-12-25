"""A project's states and its record: each move of the table, and what of the
record's file reads, what is refused with the file and the field named, and
what reading leaves."""

import hashlib
import json
import os
from pathlib import Path

import pytest

from sakshi.ticket_state import (
    FREE_PROJECT,
    Act,
    MentionedTicket,
    ProjectRecord,
    ProjectState,
    SeenFree,
    SeenWaiting,
    SeenWorking,
    StartWord,
    next_step,
    read_record,
    record_path,
    write_record,
)

_KEYS = ("checkout", "state", "ticket", "start", "from_start", "taken")
_START = "11111111-2222-3333-4444-5555555555aa"
_FRESH = "99999999-8888-7777-6666-5555555555bb"
_EARLY = "2026-01-01T10:00:00Z"
_LATER = "2026-01-02T10:00:00Z"
_LATEST = "2026-01-03T10:00:00Z"
_LAST = "2026-01-04T10:00:00Z"
#: What a project has taken in another ticket than the one in hand.
_OTHER = {3: _EARLY}


def _free(taken=None) -> ProjectRecord:
    return ProjectRecord(state=ProjectState.FREE, ticket=None, start=None,
                         from_start=None,
                         taken=dict(_OTHER if taken is None else taken))


def _working(from_start=True, start=_START, taken=None) -> ProjectRecord:
    return ProjectRecord(
        state=ProjectState.WORKING, ticket=7, start=start,
        from_start=from_start,
        taken=dict({**_OTHER, 7: _EARLY} if taken is None else taken))


def _waiting(from_start=True, taken=None) -> ProjectRecord:
    return ProjectRecord(
        state=ProjectState.WAITING, ticket=7, start=_START,
        from_start=from_start,
        taken=dict({**_OTHER, 7: _EARLY} if taken is None else taken))


def test_free_with_no_ticket_stays_as_it_was() -> None:
    assert next_step(_free(), SeenFree(()), _FRESH) == (_free(), Act.NOTHING)


def test_free_with_a_ticket_takes_it_and_starts_it() -> None:
    record = _free()

    moved = next_step(record, SeenFree((MentionedTicket(7, _EARLY, _LATER),)),
                      _FRESH)

    assert moved == (_working(start=_FRESH, taken={**_OTHER, 7: _LATER}),
                     Act.START)
    assert record == _free()


def test_working_running_does_nothing() -> None:
    assert next_step(_working(), SeenWorking(StartWord.RUNNING), _FRESH) == (
        _working(), Act.NOTHING)


def test_working_success_frees_the_project() -> None:
    record = _working()

    moved = next_step(record, SeenWorking(StartWord.SUCCESS), _FRESH)

    assert moved == (_free({**_OTHER, 7: _EARLY}), Act.NOTHING)
    assert record == _working()


def test_working_escalation_waits() -> None:
    assert next_step(_working(), SeenWorking(StartWord.ESCALATION),
                     _FRESH) == (_waiting(), Act.NOTHING)


def test_working_fail_waits_and_tells() -> None:
    assert next_step(_working(), SeenWorking(StartWord.FAIL), _FRESH) == (
        _waiting(), Act.TELL_FAILED)


@pytest.mark.parametrize("from_start", [True, False])
def test_working_unknown_with_the_ticket_open_makes_the_same_start_again(
        from_start) -> None:
    moved, act = next_step(_working(from_start),
                           SeenWorking(StartWord.UNKNOWN, is_open=True),
                           _FRESH)

    assert (moved, act) == (_working(from_start), Act.START)
    assert moved.start == _START
    assert _FRESH not in repr(moved)


def test_working_unknown_with_the_ticket_not_open_frees_the_project() -> None:
    record = _working()

    moved = next_step(record, SeenWorking(StartWord.UNKNOWN, is_open=False),
                      _FRESH)

    assert moved == (_free({**_OTHER, 7: _EARLY}), Act.NOTHING)
    assert record == _working()


@pytest.mark.parametrize("latest", [None, _LATER])
def test_waiting_with_the_ticket_not_open_frees_the_project(latest) -> None:
    record = _waiting()

    moved = next_step(record, SeenWaiting(is_open=False, latest=latest),
                      _FRESH)

    assert moved == (_free({**_OTHER, 7: _EARLY}), Act.NOTHING)
    assert record == _waiting()


def test_waiting_with_the_ticket_open_and_no_mention_stays() -> None:
    assert next_step(_waiting(), SeenWaiting(is_open=True), _FRESH) == (
        _waiting(), Act.NOTHING)


def test_waiting_with_the_ticket_open_and_a_mention_goes_on() -> None:
    record = _waiting()

    moved = next_step(record, SeenWaiting(is_open=True, latest=_LATER), _FRESH)

    assert moved == (_working(from_start=False, start=_FRESH,
                              taken={**_OTHER, 7: _LATER}), Act.START)
    assert record == _waiting()


def test_the_ticket_is_chosen_by_its_oldest_mention_and_its_latest_is_taken(
        ) -> None:
    seen = SeenFree((MentionedTicket(5, _LATER, _LATEST),
                     MentionedTicket(9, _EARLY, _LAST)))

    moved, _act = next_step(_free(), seen, _FRESH)

    assert moved.ticket == 9
    assert moved.taken == {**_OTHER, 9: _LAST}


@pytest.mark.parametrize("numbers", [(5, 9), (9, 5)])
def test_of_two_tickets_of_one_moment_the_lower_number_goes_first(
        numbers) -> None:
    seen = SeenFree(tuple(MentionedTicket(number, _EARLY, _LATER)
                          for number in numbers))

    moved, _act = next_step(_free(), seen, _FRESH)

    assert moved.ticket == 5
    assert moved.taken == {**_OTHER, 5: _LATER}


@pytest.mark.parametrize("record, seen", [
    (_free(), SeenWorking(StartWord.RUNNING)),
    (_free(), SeenWaiting(is_open=True)),
    (_working(), SeenFree(())),
    (_working(), SeenWaiting(is_open=True)),
    (_waiting(), SeenFree(())),
    (_waiting(), SeenWorking(StartWord.SUCCESS)),
    (_working(), SeenWorking(StartWord.UNKNOWN)),
])
def test_what_was_seen_outside_the_states_form_is_refused(record, seen) -> None:
    with pytest.raises(ValueError):
        next_step(record, seen, _FRESH)


def _directory(tmp_path) -> Path:
    return tmp_path / "tickets"


def _checkout(tmp_path) -> Path:
    return tmp_path / "checkout"


def _record_file(tmp_path, content: bytes) -> Path:
    path = record_path(_directory(tmp_path), _checkout(tmp_path))
    path.parent.mkdir(parents=True)
    path.write_bytes(content)
    return path


def _free_fields(**changes) -> dict:
    fields = {"checkout": "/srv/code/name", "state": "free", "ticket": None,
              "start": None, "from_start": None, "taken": {}}
    fields.update(changes)
    return fields


def _working_fields(**changes) -> dict:
    fields = _free_fields(state="working", ticket=7, start=_START,
                          from_start=True, taken={"7": _EARLY})
    fields.update(changes)
    return fields


def _without(key: str) -> dict:
    fields = _working_fields()
    del fields[key]
    return fields


def _refusal(tmp_path, content: bytes) -> str:
    """The message a file of this content is refused with, the file left as it
    was."""
    path = _record_file(tmp_path, content)

    with pytest.raises(ValueError) as raised:
        read_record(_directory(tmp_path), _checkout(tmp_path))

    assert path.read_bytes() == content
    message = str(raised.value)
    assert str(path) in message
    return message


@pytest.mark.parametrize("directory_exists", [True, False])
def test_an_absent_file_is_a_free_project_and_nothing_is_created(
        tmp_path, directory_exists) -> None:
    directory = _directory(tmp_path)
    if directory_exists:
        directory.mkdir()

    assert read_record(directory, _checkout(tmp_path)) == FREE_PROJECT
    assert directory.exists() is directory_exists
    assert not record_path(directory, _checkout(tmp_path)).exists()


@pytest.mark.parametrize("record", [
    FREE_PROJECT,
    _free({3: _EARLY, 12: _LATER}),
    _working(),
    _working(from_start=False),
    _waiting(),
    _waiting(from_start=False),
])
def test_a_record_reads_back_as_it_was_written(tmp_path, record) -> None:
    write_record(_directory(tmp_path), _checkout(tmp_path), record)

    assert read_record(_directory(tmp_path), _checkout(tmp_path)) == record


def test_the_file_is_named_by_the_digest_of_the_resolved_checkout(
        tmp_path) -> None:
    target = _checkout(tmp_path)
    target.mkdir()
    link = tmp_path / "link"
    link.symlink_to(target)
    directory = _directory(tmp_path)
    digest = hashlib.sha256(os.fsencode(target.resolve())).hexdigest()

    assert record_path(directory, target) == directory / f"{digest}.json"
    assert record_path(directory, link) == directory / f"{digest}.json"

    write_record(directory, link, _working())

    written = json.loads(
        record_path(directory, target).read_text(encoding="utf-8"))
    assert written["checkout"] == str(target.resolve())


@pytest.mark.parametrize("record, in_hand", [
    (_free(), (None, None, None)),
    (_working(), (7, _START, True)),
])
def test_the_file_holds_exactly_the_six_keys(tmp_path, record,
                                             in_hand) -> None:
    write_record(_directory(tmp_path), _checkout(tmp_path), record)

    written = json.loads(record_path(
        _directory(tmp_path), _checkout(tmp_path)).read_text(encoding="utf-8"))

    assert list(written) == list(_KEYS)
    assert written["state"] == record.state.value
    assert (written["ticket"], written["start"],
            written["from_start"]) == in_hand
    assert written["taken"] == {str(number): moment
                                for number, moment in record.taken.items()}


@pytest.mark.parametrize("content", [
    b"{",
    b"",
    b"\xff\xfe",
    b"[]",
])
def test_a_file_that_is_no_json_object_is_refused(tmp_path, content) -> None:
    _refusal(tmp_path, content)


@pytest.mark.parametrize("fields, key", [
    (_working_fields(since=1), "since"),
    *[(_without(name), name) for name in _KEYS],
    (_working_fields(checkout=1), "checkout"),
    (_working_fields(state=1), "state"),
    (_working_fields(state="stopped"), "state"),
    *[(_working_fields(ticket=value), "ticket")
      for value in (True, 7.0, "7", 0, -1)],
    (_working_fields(from_start=1), "from_start"),
    (_working_fields(start=1), "start"),
    *[(_working_fields(start=value), "start")
      for value in (_START.upper(), _START.replace("-", ""), "no uuid")],
    (_working_fields(taken=[]), "taken"),
    *[(_working_fields(state=state, **{name: None}), name)
      for state in ("working", "waiting")
      for name in ("ticket", "start", "from_start")],
    (_free_fields(ticket=7), "ticket"),
    (_free_fields(start=_START), "start"),
    (_free_fields(from_start=False), "from_start"),
    *[(_working_fields(taken={number: _EARLY}), f"taken.{number}")
      for number in ("007", "0", "-1", "x", "")],
    *[(_working_fields(taken={"7": value}), "taken.7")
      for value in (1, "2026-01-01T10:00:00", "2026-01-01T10:00:00.5Z",
                    "2026-01-01T10:00:00+00:00", f"{_EARLY}\n")],
])
def test_a_record_outside_the_form_is_refused_by_field(tmp_path, fields,
                                                       key) -> None:
    message = _refusal(tmp_path, json.dumps(fields).encode("utf-8"))

    assert f"'{key}'" in message


@pytest.mark.parametrize("text, key", [
    ('{"state": "free", "state": "free"}', "state"),
    ('{"taken": {"7": "a", "7": "b"}}', "7"),
])
def test_a_key_written_twice_is_refused(tmp_path, text, key) -> None:
    message = _refusal(tmp_path, text.encode("utf-8"))

    assert f"'{key}'" in message
    assert "written twice" in message
