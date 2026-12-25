"""Which ticket a project's team has: the three states of a project, the one
function that moves it from a state by what was seen, and the record's file,
read strictly and written whole.

Sakshi alone writes the record. Nothing here calls a command, reads a clock or
makes an id: what he saw and the id of a new start are handed in.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import NoReturn

from foundation.whole_file import write_whole

_RECORD_KEYS = ("checkout", "state", "ticket", "start", "from_start", "taken")
#: The fields that tell of the ticket in hand: ``null`` when free.
_IN_HAND_KEYS = ("ticket", "start", "from_start")
#: The one form of a moment, so that the order of the texts is the order in
#: time.
MOMENT = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


class ProjectState(StrEnum):
    """A project's state, as its record holds it."""

    FREE = "free"
    WORKING = "working"
    WAITING = "waiting"


@dataclass(frozen=True)
class ProjectRecord:
    """A project's state with the ticket he has given it, the id of its last
    start, whether that start begins at the top, and for each ticket the
    moment of the latest mention taken there.

    ``ticket``, ``start`` and ``from_start`` are ``None`` when free."""

    state: ProjectState
    ticket: int | None
    start: str | None
    from_start: bool | None
    taken: Mapping[int, str]


#: A free project that has taken nothing.
FREE_PROJECT = ProjectRecord(state=ProjectState.FREE, ticket=None, start=None,
                             from_start=None, taken=MappingProxyType({}))


class StartWord(StrEnum):
    """The launcher's word on how a start stands. Stated here because
    Sakshi's package imports nothing of the orchestrator's."""

    UNKNOWN = "UNKNOWN"
    RUNNING = "RUNNING"
    SUCCESS = "SUCCESS"
    ESCALATION = "ESCALATION"
    FAIL = "FAIL"


@dataclass(frozen=True)
class MentionedTicket:
    """A ticket with a standing mention: the moments of its oldest and of its
    latest standing mention."""

    number: int
    oldest: str
    latest: str


@dataclass(frozen=True)
class SeenFree:
    """What he saw for a free project: the listed tickets that have a standing
    mention, and no other."""

    tickets: tuple[MentionedTicket, ...]


@dataclass(frozen=True)
class SeenWorking:
    """What he saw for a working project: the word on the start, and whether
    the ticket is open, ``None`` where it was not asked. It is asked on
    ``UNKNOWN``."""

    word: StartWord
    is_open: bool | None = None


@dataclass(frozen=True)
class SeenWaiting:
    """What he saw for a waiting project: whether its ticket is open, and the
    moment of its latest standing mention, ``None`` where none stands."""

    is_open: bool
    latest: str | None = None


class Act(StrEnum):
    """What a move asks of him beside writing the record."""

    NOTHING = "nothing"
    START = "start"
    TELL_FAILED = "tell_failed"


def next_step(record: ProjectRecord,
              seen: SeenFree | SeenWorking | SeenWaiting,
              fresh_start: str) -> tuple[ProjectRecord, Act]:
    """The next record and the one act, from the record, what was seen and the
    id a new start would have.

    What was seen in another state's form, and a word ``UNKNOWN`` with the
    ticket's openness not asked, are refused with a ``ValueError``."""
    match record.state, seen:
        case ProjectState.FREE, SeenFree():
            return _from_free(record, seen, fresh_start)
        case ProjectState.WORKING, SeenWorking():
            return _from_working(record, seen)
        case ProjectState.WAITING, SeenWaiting():
            return _from_waiting(record, seen, fresh_start)
        case _:
            raise ValueError(f"a project that is {record.state} cannot move "
                             f"by {type(seen).__name__}")


def _from_free(record: ProjectRecord, seen: SeenFree,
               fresh_start: str) -> tuple[ProjectRecord, Act]:
    if not seen.tickets:
        return record, Act.NOTHING
    chosen = min(seen.tickets,
                 key=lambda ticket: (ticket.oldest, ticket.number))
    return ProjectRecord(
        state=ProjectState.WORKING, ticket=chosen.number, start=fresh_start,
        from_start=True,
        taken={**record.taken, chosen.number: chosen.latest}), Act.START


def _from_working(record: ProjectRecord,
                  seen: SeenWorking) -> tuple[ProjectRecord, Act]:
    match seen.word:
        case StartWord.RUNNING:
            return record, Act.NOTHING
        case StartWord.SUCCESS:
            return _freed(record), Act.NOTHING
        case StartWord.ESCALATION:
            return replace(record, state=ProjectState.WAITING), Act.NOTHING
        case StartWord.FAIL:
            return replace(record, state=ProjectState.WAITING), Act.TELL_FAILED
        case StartWord.UNKNOWN if seen.is_open is not None:
            # The start that never came about is made again by its own id.
            if seen.is_open:
                return record, Act.START
            return _freed(record), Act.NOTHING
        case _:
            raise ValueError(f"no move by the word {seen.word!r} with the "
                             f"ticket's openness {seen.is_open!r}")


def _from_waiting(record: ProjectRecord, seen: SeenWaiting,
                  fresh_start: str) -> tuple[ProjectRecord, Act]:
    if not seen.is_open:
        return _freed(record), Act.NOTHING
    if seen.latest is None:
        return record, Act.NOTHING
    return replace(
        record, state=ProjectState.WORKING, start=fresh_start,
        from_start=False,
        taken={**record.taken, record.ticket: seen.latest}), Act.START


def _freed(record: ProjectRecord) -> ProjectRecord:
    """The record of a project that has become free: all it has taken stays."""
    return replace(record, state=ProjectState.FREE, ticket=None, start=None,
                   from_start=None)


def record_path(directory: Path, checkout: Path) -> Path:
    """The file of a checkout's record in the directory of the records."""
    digest = hashlib.sha256(os.fsencode(checkout.resolve())).hexdigest()
    return directory / f"{digest}.json"


def write_record(directory: Path, checkout: Path,
                 record: ProjectRecord) -> None:
    """Write a project's record as a whole, replacing what stands there."""
    # The default ASCII escaping stays: a path may hold surrogate escapes,
    # which the file's UTF-8 encoding refuses unescaped.
    write_whole(record_path(directory, checkout), json.dumps({
        "checkout": str(checkout.resolve()),
        "state": record.state.value,
        "ticket": record.ticket,
        "start": record.start,
        "from_start": record.from_start,
        "taken": {str(number): moment
                  for number, moment in record.taken.items()},
    }, indent=2))


def read_record(directory: Path, checkout: Path) -> ProjectRecord:
    """Read a project's record, writing nothing.

    A path where nothing exists is a free project that has taken nothing. What
    stands there and is not a record in its form raises a ``ValueError`` that
    names the file; a file the system does not let him read raises its
    ``OSError``."""
    path = record_path(directory, checkout)
    try:
        os.lstat(path)
    except FileNotFoundError:
        return FREE_PROJECT
    try:
        data = json.loads(path.read_text(encoding="utf-8"),
                          object_pairs_hook=_unique_keys(path))
    except (ValueError, RecursionError) as e:
        raise ValueError(f"Cannot read the ticket record {path}: {e}") from e
    return _record_of(data, path)


def _fail(key: str, requirement: str, path: Path) -> NoReturn:
    raise ValueError(f"Invalid '{key}' in {path} ({requirement})")


def _missing(key: str, path: Path) -> NoReturn:
    raise ValueError(f"Missing '{key}' in {path}")


def _unique_keys(path: Path) -> Callable[[list[tuple[str, object]]],
                                          dict[str, object]]:
    """Refuse a key written twice in one object while the file is read, which
    ``json`` would otherwise settle by the last without a word."""

    def hook(pairs: list[tuple[str, object]]) -> dict[str, object]:
        seen: set[str] = set()
        for key, _value in pairs:
            if key in seen:
                raise ValueError(f"Invalid '{key}' in {path}: written twice")
            seen.add(key)
        return dict(pairs)

    return hook


def _record_of(data: object, path: Path) -> ProjectRecord:
    """The record of a parsed file that is in the form."""
    if not isinstance(data, dict):
        raise ValueError(
            f"Invalid ticket record in {path} (must be an object)")
    for key in data:
        if key not in _RECORD_KEYS:
            _fail(key, "unknown key", path)
    for key in _RECORD_KEYS:
        if key not in data:
            _missing(key, path)
    if not isinstance(data["checkout"], str):
        _fail("checkout", "must be a string", path)
    state = data["state"]
    if not isinstance(state, str) or state not in tuple(ProjectState):
        _fail("state", f"must be one of: {', '.join(ProjectState)}", path)
    state = ProjectState(state)
    ticket = data["ticket"]
    start = data["start"]
    from_start = data["from_start"]
    if state is ProjectState.FREE:
        for key in _IN_HAND_KEYS:
            if data[key] is not None:
                _fail(key, "must be null when the state is free", path)
    else:
        # ``type``, since a boolean is an ``int`` too.
        if type(ticket) is not int or ticket < 1:
            _fail("ticket", "must be a whole number of at least 1", path)
        if not isinstance(start, str) or not _is_canonical_uuid(start):
            _fail("start", "must be a canonical UUID", path)
        if not isinstance(from_start, bool):
            _fail("from_start", "must be a boolean", path)
    return ProjectRecord(state=state, ticket=ticket, start=start,
                         from_start=from_start,
                         taken=_taken_of(data["taken"], path))


def _taken_of(value: object, path: Path) -> dict[int, str]:
    if not isinstance(value, dict):
        _fail("taken", "must be an object", path)
    taken: dict[int, str] = {}
    for key, moment in value.items():
        number = _ticket_number(key)
        if number is None:
            _fail(f"taken.{key}", "must be keyed by a ticket's number", path)
        if not isinstance(moment, str) or not MOMENT.fullmatch(moment):
            _fail(f"taken.{key}",
                  "must be a moment of the form YYYY-MM-DDTHH:MM:SSZ", path)
        taken[number] = moment
    return taken


def _ticket_number(key: str) -> int | None:
    """The ticket's number a key is the canonical decimal text of, so that no
    two keys stand for one ticket; ``None`` for any other key."""
    try:
        number = int(key)
    except ValueError:
        return None
    return number if number >= 1 and str(number) == key else None


def _is_canonical_uuid(value: str) -> bool:
    try:
        return str(uuid.UUID(value)) == value
    except ValueError:
        return False
