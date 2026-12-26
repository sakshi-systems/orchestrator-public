"""Tests for sakshi.memory_look: look after look at one repository over a
stand-in for the orchestrator, stand-ins for the way to the heads and the
reports, and over a real record and real heads' folders on disk."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import NamedTuple

import pytest

from foundation.outside_call import OutsideResult
from sakshi import memory_look as memory_look_module
from sakshi.memory_look import MemoryLook
from sakshi.memory_word import Said, read_said, write_said
from sakshi.sakshi_settings import PARENT_SESSION_NAMES
from sakshi.ticket_state import record_path

REPOSITORY = Path("/work/repo")
ONCE_MORE = "I say this once more when as much again has piled up."
NO_MORE = "I say this no more."
TIME = ("time", REPOSITORY)
NOT_LOOKED_AT = ("not looked at", REPOSITORY)


# ---------------------------------------------------------------------------
# Stand-ins
# ---------------------------------------------------------------------------


def answered(value: object = None, status: int = 0, errors: bytes = b"",
             output: bytes | None = None) -> OutsideResult:
    if output is None:
        output = json.dumps(value).encode()
    return OutsideResult(status, output, errors)


def counted(lines: object) -> dict:
    """What the command prints of one roadmap."""
    return {"version": 1,
            "roadmaps": [{"roadmap": "ROADMAP", "lines": lines}]}


class _Ended(Exception):
    """Raised by the stand-in sleep to end the loop."""


#: An answer that never comes.
_HANG = object()


class _Made(NamedTuple):
    argv: list[str]
    cwd: Path
    environment: dict[str, str]
    bound: float


class _Call:
    """The orchestrator: one roadmap of ``lines`` lines.  An answer is
    replaced once by a result or an error queued in ``next``."""

    def __init__(self) -> None:
        self.lines = 0
        self.next: list[object] = []
        self.made: list[_Made] = []
        self.hanging = asyncio.Event()

    async def __call__(self, argv, *, cwd, environment,
                       bound) -> OutsideResult:
        self.made.append(_Made(list(argv), cwd, dict(environment), bound))
        replaced = self.next.pop(0) if self.next else None
        if replaced is _HANG:
            self.hanging.set()
            await asyncio.Event().wait()
        if isinstance(replaced, BaseException):
            raise replaced
        if replaced is not None:
            return replaced
        return answered(counted(self.lines))


class _Loop:
    """The look at one repository over the stand-ins, with its records in
    ``records``.  Each ``run`` makes so many looks of the same
    ``MemoryLook``."""

    def __init__(
            self, call: _Call, records: Path, *, has_heads: bool = True,
            tell_heads: Callable[[Path, str], bool] | None = None,
            report_time: Callable[[Path], None] | None = None,
            report_not_looked_at: Callable[[Path], None] | None = None,
            parent_environment: Mapping[str, str] | None = None,
            repository: Path = REPOSITORY) -> None:
        self.repository = repository
        self.records = records
        self.slept: list[float] = []
        self.told: list[tuple[Path, str]] = []
        self.reported: list[tuple[str, Path]] = []
        self._has_heads = has_heads
        self._left = 0
        self.look = MemoryLook(
            repository=repository,
            records=records,
            call=call,
            tell_heads=tell_heads or self._tell_heads,
            report_time=report_time or (
                lambda repository:
                    self.reported.append(("time", repository))),
            report_not_looked_at=report_not_looked_at or (
                lambda repository:
                    self.reported.append(("not looked at", repository))),
            sleep=self._sleep,
            parent_environment=parent_environment or {},
        )

    def _tell_heads(self, repository: Path, text: str) -> bool:
        self.told.append((repository, text))
        return self._has_heads

    async def _sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self._left -= 1
        if not self._left:
            raise _Ended

    def run(self, looks: int = 1) -> None:
        self._left = looks
        with pytest.raises(_Ended):
            asyncio.run(self.look.run())

    @property
    def said(self) -> Said:
        return read_said(self.records, self.repository)

    @property
    def last_lines(self) -> list[str]:
        """The last line of each text the heads were told."""
        return [text.splitlines()[-1] for _repository, text in self.told]


@pytest.fixture
def call() -> _Call:
    return _Call()


@pytest.fixture
def records(tmp_path: Path) -> Path:
    return tmp_path / "retrospectives"


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    directory = tmp_path / "repo"
    directory.mkdir()
    return directory


def _folder(repository: Path, owner: str, number: str) -> Path:
    return repository / ".ai-factory" / "architects" / owner / number


def _head(repository: Path, owner: str, number: str, snapshots: int) -> Path:
    """A head's folder with so many numbered snapshots."""
    folder = _folder(repository, owner, number)
    folder.mkdir(parents=True, exist_ok=True)
    for place in range(1, snapshots + 1):
        (folder / f"{place:02}-snapshot.md").write_text("", encoding="utf-8")
    return folder


def _record(repository: Path, owner: str,
            roles: dict[str, list[str]]) -> None:
    folder = repository / ".ai-factory" / "architects" / owner
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "team.json").write_text(json.dumps({"heads": [
        {"folder": number, "roles": held}
        for number, held in roles.items()]}), encoding="utf-8")


# ---------------------------------------------------------------------------
# Told, reminded, silent
# ---------------------------------------------------------------------------


def test_he_tells_once_reminds_once_and_is_silent_after(call, records):
    loop = _Loop(call, records)
    call.lines = 200
    loop.run(3)
    assert loop.last_lines == [ONCE_MORE]
    assert loop.said is Said.TOLD

    call.lines = 400
    loop.run(3)
    assert loop.last_lines == [ONCE_MORE, NO_MORE]
    assert loop.said is Said.REMINDED

    call.lines = 800
    loop.run(2)
    assert len(loop.told) == 2
    assert loop.reported == []
    [repository, _] = loop.told[0]
    assert repository == REPOSITORY


def test_a_first_look_at_twice_the_bound_tells_once_and_no_more(
        call, records):
    call.lines = 400
    loop = _Loop(call, records)
    loop.run(2)
    assert loop.last_lines == [NO_MORE]
    assert loop.said is Said.REMINDED


def test_a_fall_is_written_with_nobody_told_and_growth_is_told_anew(
        call, records):
    loop = _Loop(call, records)
    call.lines = 200
    loop.run()
    call.lines = 100
    loop.run()
    assert len(loop.told) == 1
    assert loop.said is Said.NONE

    call.lines = 200
    loop.run()
    assert loop.last_lines == [ONCE_MORE, ONCE_MORE]


def test_what_he_has_said_is_kept_over_a_restart(call, records):
    call.lines = 200
    _Loop(call, records).run()
    again = _Loop(call, records)
    again.run()
    assert again.told == []
    assert again.reported == []


# ---------------------------------------------------------------------------
# He writes before he speaks
# ---------------------------------------------------------------------------


def test_the_record_holds_the_word_when_he_speaks(call, records):
    seen: list[Said] = []

    def tell_heads(repository: Path, text: str) -> bool:
        seen.append(read_said(records, REPOSITORY))
        return False

    def report_time(repository: Path) -> None:
        seen.append(read_said(records, REPOSITORY))

    call.lines = 200
    _Loop(call, records, tell_heads=tell_heads,
          report_time=report_time).run()
    assert seen == [Said.TOLD, Said.TOLD]


def test_a_record_that_cannot_be_written_tells_nobody(
        call, records, monkeypatch):
    def failing(directory: Path, repository: Path, said: Said) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(memory_look_module, "write_said", failing)
    call.lines = 200
    loop = _Loop(call, records)
    loop.run(3)
    assert loop.told == []
    assert loop.reported == [NOT_LOOKED_AT]


# ---------------------------------------------------------------------------
# Where the list has no head
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("has_heads", "reported"), [
    pytest.param(False, [TIME], id="no-head"),
    pytest.param(True, [], id="a-head"),
])
def test_the_person_is_told_where_the_list_has_no_head(
        call, records, has_heads, reported):
    call.lines = 200
    loop = _Loop(call, records, has_heads=has_heads)
    loop.run(3)
    assert loop.reported == reported


# ---------------------------------------------------------------------------
# A look that failed
# ---------------------------------------------------------------------------


def _of(**entry: object) -> dict:
    return {"roadmaps": [entry]}


_BOOM = b"the command says why"


@pytest.mark.parametrize("bad", [
    pytest.param(answered(counted(400), status=1, errors=_BOOM),
                 id="another-status"),
    pytest.param(answered(output=b"no json", errors=_BOOM), id="no-json"),
    pytest.param(answered(output=b"\xff", errors=_BOOM), id="no-utf-8"),
    pytest.param(answered([], errors=_BOOM), id="no-object"),
    pytest.param(answered({}, errors=_BOOM), id="roadmaps-absent"),
    pytest.param(answered({"roadmaps": {}}, errors=_BOOM),
                 id="roadmaps-no-list"),
    pytest.param(answered({"roadmaps": [1]}, errors=_BOOM),
                 id="an-entry-no-object"),
    pytest.param(answered(_of(lines=400), errors=_BOOM),
                 id="roadmap-absent"),
    pytest.param(answered(_of(roadmap=1, lines=400), errors=_BOOM),
                 id="roadmap-no-string"),
    pytest.param(answered(_of(roadmap="R"), errors=_BOOM),
                 id="lines-absent"),
    pytest.param(answered(counted(True), errors=_BOOM), id="lines-true"),
    pytest.param(answered(counted(400.0), errors=_BOOM), id="lines-a-float"),
    pytest.param(answered(counted("400"), errors=_BOOM),
                 id="lines-a-string"),
])
def test_a_wrong_answer_is_a_failed_look_that_moves_nothing(
        call, records, bad, capsys):
    write_said(records, REPOSITORY, Said.TOLD)
    written = record_path(records, REPOSITORY).read_bytes()
    call.next = [bad]
    loop = _Loop(call, records)
    loop.run()

    assert record_path(records, REPOSITORY).read_bytes() == written
    assert loop.told == []
    assert loop.reported == []
    log = capsys.readouterr().err
    assert f"Memory not looked at: {REPOSITORY}: orchestrator closed: " in log
    assert _BOOM.decode() in log


def test_a_call_that_raises_is_a_failed_look_under_the_commands_name(
        call, records, capsys):
    call.next = [OSError("no such command")]
    loop = _Loop(call, records)
    loop.run()
    assert loop.told == []
    assert loop.said is Said.NONE
    assert (f"Memory not looked at: {REPOSITORY}: orchestrator closed: "
            "no such command") in capsys.readouterr().err


def test_an_unknown_field_and_another_version_change_nothing(call, records):
    call.next = [answered({
        "version": 99, "extra": 1,
        "roadmaps": [{"roadmap": "R", "lines": 200, "extra": []}]})]
    loop = _Loop(call, records)
    loop.run()
    assert loop.said is Said.TOLD
    assert len(loop.told) == 1


def test_a_record_of_a_wrong_form_makes_no_call_and_stays(
        call, records, capsys):
    path = record_path(records, REPOSITORY)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"nonsense")
    call.lines = 200
    loop = _Loop(call, records)
    loop.run()

    assert call.made == []
    assert loop.told == []
    assert path.read_bytes() == b"nonsense"
    assert str(path) in capsys.readouterr().err


def test_the_third_failure_running_is_told_and_counted_anew_after_a_right_one(
        call, records):
    bad = answered(status=1)
    loop = _Loop(call, records)

    call.next = [bad] * 4
    loop.run(2)
    assert loop.reported == []
    loop.run()
    assert loop.reported == [NOT_LOOKED_AT]
    loop.run()
    assert loop.reported == [NOT_LOOKED_AT]

    loop.run()
    call.next = [bad] * 2
    loop.run(2)
    assert loop.reported == [NOT_LOOKED_AT]
    call.next = [bad]
    loop.run()
    assert loop.reported == [NOT_LOOKED_AT, NOT_LOOKED_AT]


def test_an_error_out_of_the_way_to_the_heads_is_a_failed_look(
        call, records, capsys):
    def tell_heads(repository: Path, text: str) -> bool:
        raise RuntimeError("no way to the heads")

    call.lines = 200
    loop = _Loop(call, records, tell_heads=tell_heads)
    loop.run(3)
    assert len(call.made) == 3
    assert (f"Memory not looked at: {REPOSITORY}: no way to the heads"
            ) in capsys.readouterr().err


@pytest.mark.parametrize("report", ["report_time", "report_not_looked_at"])
def test_a_report_that_raises_ends_nothing(call, records, report, capsys):
    told: list[Path] = []

    def raising(repository: Path) -> None:
        told.append(repository)
        raise OSError("no network")

    if report == "report_time":
        call.lines = 200
    else:
        call.next = [answered(status=1)] * 3
    loop = _Loop(call, records, has_heads=False, **{report: raising})
    loop.run(4)

    assert told == [REPOSITORY]
    assert len(call.made) == 4
    log = capsys.readouterr().err
    assert f"Memory: the report was not sent: {REPOSITORY}: no network" in log


# ---------------------------------------------------------------------------
# The loop and the call
# ---------------------------------------------------------------------------


def test_an_hour_lies_between_two_looks_and_the_call_is_the_commands(
        call, records):
    parent = {**{name: "of the parent" for name in PARENT_SESSION_NAMES},
              "ANOTHER": "kept"}
    loop = _Loop(call, records, parent_environment=parent)
    loop.run(2)

    assert loop.slept == [3600, 3600]
    assert call.made == [_Made(
        ["orchestrator", "closed", "--project-dir", str(REPOSITORY)],
        REPOSITORY, {"ANOTHER": "kept"}, 30)] * 2


def test_a_cancel_during_the_call_ends_the_loop_and_tells_nobody(
        call, records):
    # Two failed looks first, so that a cancel taken for a third would be
    # told.
    call.next = [answered(status=1), answered(status=1), _HANG]
    loop = _Loop(call, records)

    async def scenario() -> None:
        loop._left = 3
        running = asyncio.create_task(loop.look.run())
        await call.hanging.wait()
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running

    asyncio.run(scenario())
    assert loop.told == []
    assert loop.reported == []
    assert len(loop.slept) == 2


# ---------------------------------------------------------------------------
# The snapshots of the heads
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("snapshots", "said"), [
    (14, Said.NONE),
    (15, Said.TOLD),
    (29, Said.TOLD),
    (30, Said.REMINDED),
])
def test_a_head_alone_brings_the_word_while_no_roadmap_has_grown(
        call, records, repository, snapshots, said):
    _head(repository, "amy", "01", snapshots)
    loop = _Loop(call, records, repository=repository)
    loop.run(2)

    assert loop.said is said
    assert loop.reported == []
    if said is Said.NONE:
        assert loop.told == []
    else:
        [(_repository, text)] = loop.told
        assert f"amy/01: {snapshots} snapshots, of 15." in text.splitlines()


def test_only_the_numbered_files_of_the_heads_own_folder_count(
        call, records, repository):
    folder = _head(repository, "amy", "01", 14)
    for name in ("buffer.md", "15.md"):
        (folder / name).write_text("", encoding="utf-8")
    editor = folder / "editor"
    editor.mkdir()
    for place in range(1, 4):
        (editor / f"{place:02}-snapshot.md").write_text("", encoding="utf-8")
    loop = _Loop(call, records, repository=repository)
    loop.run()

    assert loop.told == []
    assert loop.said is Said.NONE


def test_one_text_holds_the_roadmaps_line_and_then_the_heads(
        call, records, repository):
    _head(repository, "amy", "01", 15)
    call.lines = 200
    loop = _Loop(call, records, repository=repository)
    loop.run()

    [(_repository, text)] = loop.told
    assert text.splitlines()[1:3] == [
        "ROADMAP: its closed phases take 200 lines, of 200.",
        "amy/01: 15 snapshots, of 15.",
    ]


@pytest.mark.parametrize("recorded", [
    pytest.param(False, id="no-architects"),
    pytest.param(True, id="a-head-without-a-folder"),
])
def test_where_no_folder_stands_the_look_goes_right(
        call, records, repository, recorded, capsys):
    if recorded:
        _record(repository, "amy", {"01": ["razor"]})
    call.lines = 200
    loop = _Loop(call, records, repository=repository)
    loop.run()

    assert loop.said is Said.TOLD
    assert len(loop.told) == 1
    assert "Memory not looked at" not in capsys.readouterr().err


def test_a_heads_folder_that_cannot_be_listed_is_a_failed_look(
        call, records, repository, monkeypatch, capsys):
    folder = _head(repository, "amy", "01", 30)
    write_said(records, repository, Said.TOLD)
    written = record_path(records, repository).read_bytes()
    listdir = os.listdir

    def refusing(path):
        if Path(path) == folder:
            raise PermissionError(13, "Permission denied", str(path))
        return listdir(path)

    monkeypatch.setattr(os, "listdir", refusing)
    loop = _Loop(call, records, repository=repository)
    loop.run()

    assert record_path(records, repository).read_bytes() == written
    assert loop.told == []
    log = capsys.readouterr().err
    assert f"Memory not looked at: {repository}: " in log
    assert str(folder) in log
