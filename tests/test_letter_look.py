"""The look at the letters for heads with no agent: one letter loads its head
once, only a head with no agent is loaded, the queue is not read where every
head has one, and a queue that cannot be read is said and reported once."""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import pytest

from sakshi.held_runtime import WaitingLetter
from sakshi.letter_look import LetterLook

FIRST = "/work/repo/.ai-factory/architects/someone/01"
SECOND = "/work/repo/.ai-factory/architects/someone/02"


class _Ended(Exception):
    """The sleep that ends the loop."""


class _Sleep:
    """Lets ``left`` looks happen and ends the loop at the sleep after them."""

    def __init__(self) -> None:
        self.left = 0

    async def __call__(self, seconds: float) -> None:
        if not self.left:
            raise _Ended
        self.left -= 1


class _Queue:
    """A queue that gives the letters in ``holds``, or raises the error that
    stands there, and counts its reads."""

    name = "Codex's queue"
    sent_by = "codex queue"
    path = Path("/codex/queue_1.sqlite")

    def __init__(self) -> None:
        self.holds: list[WaitingLetter] | Exception = []
        self.reads = 0

    def read(self) -> list[WaitingLetter]:
        self.reads += 1
        if isinstance(self.holds, Exception):
            raise self.holds
        return list(self.holds)


class _Heads:
    """The heads with no agent, as the test sets them in ``idle``, each one's
    session with its folder, and the loads asked for."""

    def __init__(self) -> None:
        self.idle: dict[str, str] = {}
        self.loads: list[str] = []

    def unloaded(self, runtime: str) -> dict[str, str]:
        return dict(self.idle)

    def begin_load(self, folder: str) -> None:
        self.loads.append(folder)


class _Looked:
    """A look over the stand-ins."""

    def __init__(self) -> None:
        self.queue = _Queue()
        self.heads = _Heads()
        self.sleep = _Sleep()
        self.reports = 0
        self.look = LetterLook(
            queue=self.queue, runtime="codex", heads=self.heads,
            report=self._report, interval=5.0, sleep=self.sleep)

    def _report(self) -> None:
        self.reports += 1

    def run(self, looks: int = 1) -> None:
        self.sleep.left = looks
        with pytest.raises(_Ended):
            asyncio.run(self.look.run())


def test_one_letter_loads_its_head_once():
    looked = _Looked()
    looked.heads.idle = {"session-1": FIRST}
    looked.queue.holds = [WaitingLetter("letter-1", "session-1")]

    looked.run(3)
    assert looked.heads.loads == [FIRST]

    looked.queue.holds.append(WaitingLetter("letter-2", "session-1"))
    looked.run(2)
    assert looked.heads.loads == [FIRST, FIRST]

    looked.queue.holds += [WaitingLetter("letter-3", "session-1"),
                           WaitingLetter("letter-4", "session-1")]
    looked.run()
    assert looked.heads.loads == [FIRST, FIRST, FIRST]


def test_a_letter_for_no_head_with_no_agent_loads_none():
    looked = _Looked()
    # The head of ``session-2`` stands, so it is not among the idle ones.
    looked.heads.idle = {"session-1": FIRST}
    looked.queue.holds = [WaitingLetter("letter-1", "session-nobody"),
                          WaitingLetter("letter-2", "session-2")]

    looked.run(2)

    assert looked.queue.reads == 2
    assert looked.heads.loads == []


def test_a_letter_seen_while_its_head_loads_loads_it_no_second_time():
    looked = _Looked()
    # The first head is being loaded; the second brings the read about.
    looked.heads.idle = {"session-2": SECOND}
    looked.queue.holds = [WaitingLetter("letter-1", "session-1")]
    looked.run()

    # Its load failed, and it has no agent again.
    looked.heads.idle = {"session-1": FIRST, "session-2": SECOND}
    looked.run(2)

    assert looked.heads.loads == []


def test_the_queue_is_not_read_while_every_head_has_an_agent():
    looked = _Looked()

    looked.run(3)

    assert looked.queue.reads == 0


def test_a_queue_that_cannot_be_read_is_said_and_reported_once(
        capsys: pytest.CaptureFixture[str]):
    looked = _Looked()
    looked.heads.idle = {"session-1": FIRST}
    looked.queue.holds = sqlite3.OperationalError(
        "no such table: queued_items")

    looked.run(3)

    assert looked.queue.reads == 3
    assert capsys.readouterr().err == (
        f"Codex's queue cannot be read: {looked.queue.path}: "
        "no such table: queued_items\n")
    assert looked.reports == 1

    looked.queue.holds = [WaitingLetter("letter-1", "session-1")]
    looked.run()
    assert looked.heads.loads == [FIRST]
