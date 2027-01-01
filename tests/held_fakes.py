"""Test doubles for holding heads: a clock a test advances, the port's opener
and session, the report, a list whose writes are counted and can fail, the
bounded waits, and the stand a head is tried on."""

from __future__ import annotations

import asyncio
import itertools
import threading
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import NamedTuple

import pytest

from foundation.locator import HeadIdentity
from sakshi.agent_session import (
    PAGE_BOUNDS,
    AgentFailure,
    CompactionCompleted,
    HoldReason,
    SessionEvent,
    SessionUpdatesProtocol,
    TurnEnd,
    TurnLost,
)
from sakshi.claude_runtime import ClaudeRuntime
from sakshi.head_address import HeadAddress
from sakshi.held_head import (
    ClosedBy, HeldHead, HeldWish, PromptScriptsProtocol, StopScriptsProtocol,
    ToolsGiverProtocol,
)
from sakshi.held_list import HeldEntry, HeldList
from sakshi.held_runtime import HeldRuntimeProtocol, StartScriptsProtocol
from sakshi.session_reader import SessionReader
from sakshi.session_record import RecordEntry
from sakshi.tool_parts import GivenTools

#: The bound of every wait, so a fault fails a test and never hangs it.
WAIT = 5.0

#: Numbers the prompts of every session, so that no two share an id.
_PROMPTS = itertools.count(1)


async def settle() -> None:
    """Let the loop run what is ready, to the point where it waits for the
    clock or for the test."""
    for _ in range(50):
        await asyncio.sleep(0)


async def soon(awaitable: Awaitable):
    """Await within the bound."""
    return await asyncio.wait_for(awaitable, WAIT)


async def until(predicate: Callable[[], object]) -> None:
    """Wait, within the bound, for what another thread does."""
    async with asyncio.timeout(WAIT):
        while not predicate():
            await asyncio.sleep(0.001)


class PromptCalls(list[tuple[str, str, str]]):
    async def record(self, folder: str, session_id: str, prompt: str) -> None:
        self.append((folder, session_id, prompt))


class FakeClock:
    """The time and the wait, moved by the test alone."""

    def __init__(self, now: float = 1000.0) -> None:
        self.now = now
        self._order = itertools.count()
        self._waits: list[tuple[float, int, asyncio.Future]] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        if seconds <= 0:
            await asyncio.sleep(0)
            return
        wait = (self.now + seconds, next(self._order),
                asyncio.get_running_loop().create_future())
        self._waits.append(wait)
        try:
            await wait[2]
        finally:
            self._waits.remove(wait)

    async def advance(self, seconds: float) -> None:
        """Move the time on, ending each wait that falls due in the order of
        time and letting the loop settle after each."""
        await settle()
        end = self.now + seconds
        while True:
            due = [wait for wait in self._waits
                   if wait[0] <= end and not wait[2].done()]
            if not due:
                break
            at, _order, future = min(due, key=lambda wait: wait[:2])
            self.now = max(self.now, at)
            future.set_result(None)
            await settle()
        self.now = end
        await settle()


class FakeSession:
    """One agent with its session.  It keeps each prompt it is handed, a text
    or a list of blocks, and records the word the turn is known by: the prompt
    itself where it is a text, and otherwise the texts of its blocks, joined.
    By that word it blocks the turns named in ``blocked`` and answers as
    ``answers`` says.  A cancel is counted and ends a blocked turn as
    cancelled.  It can end by itself and can fail its close."""

    def __init__(self, session_id: str, head: str) -> None:
        self.session_id = session_id
        self.head = head
        #: Each prompt as it was handed over, the same object.
        self.prompts: list[str | list[dict]] = []
        #: The word of each turn.
        self.texts: list[str] = []
        #: How often a cancel was asked for.
        self.cancels = 0
        #: Called with each word at the moment it is handed over.
        self.on_turn: Callable[[str], None] | None = None
        #: What the opening was given to be told of this session's events.
        self.tell: Callable[[SessionEvent], None] | None = None
        #: What the opening was given to take this session's updates.
        self.updates: SessionUpdatesProtocol | None = None
        self.blocked: set[str] = set()
        self.answers: dict[str, TurnEnd | Exception] = {}
        #: How many closes, from the next one, fail.
        self.close_failures = 0
        self.closes = 0
        self.closed = False
        #: A close waits for this event while one is set here.
        self.close_gate: asyncio.Event | None = None
        self._ended = False
        self._pending: asyncio.Future | None = None

    async def turn(self, prompt: str | list[dict]) -> TurnEnd:
        # A list is no key.
        word = (prompt if isinstance(prompt, str)
                else "".join(block["text"] for block in prompt
                             if block["type"] == "text"))
        self.prompts.append(prompt)
        self.texts.append(word)
        if self.on_turn is not None:
            self.on_turn(word)
        if self._ended:
            raise TurnLost("the agent's connection closed")
        answer = None
        if word in self.blocked:
            self._pending = asyncio.get_running_loop().create_future()
            try:
                answer = await self._pending
            finally:
                self._pending = None
        if answer is None:
            answer = self.answers.get(
                word, TurnEnd(f"answer to {word}", "end_turn"))
        if isinstance(answer, Exception):
            raise answer
        return answer

    def cancel(self) -> None:
        self.cancels += 1
        if self._pending is not None and not self._pending.done():
            self._pending.set_result(TurnEnd("", "cancelled"))

    def prompt_updates(self, prompt: str | list[dict]) -> list[dict]:
        blocks = ([{"type": "text", "text": prompt}]
                  if isinstance(prompt, str) else prompt)
        message_id = f"prompt-{next(_PROMPTS)}"
        return [{"sessionUpdate": "user_message_chunk",
                 "messageId": message_id, "content": block}
                for block in blocks]

    def release_turn(self, answer: TurnEnd | Exception | None = None) -> None:
        """End the blocked turn, with the given answer or the usual one."""
        assert self._pending is not None, "no turn is blocked"
        self._pending.set_result(answer)

    def end(self, *, lose_turn: bool = True) -> None:
        """Close the connection, which loses a blocked turn unless it is left
        blocked for the test to end."""
        self._ended = True
        if (lose_turn and self._pending is not None
                and not self._pending.done()):
            self._pending.set_exception(
                TurnLost("the agent's connection closed"))

    async def close(self) -> None:
        if self.closed:
            return
        self.end()
        self.closes += 1
        if self.close_gate is not None:
            await self.close_gate.wait()
        if self.close_failures > 0:
            self.close_failures -= 1
            raise self.not_ended()
        self.closed = True

    def not_ended(self) -> AgentFailure:
        return AgentFailure(
            HoldReason.AGENT_NOT_ENDED, "still running", self.close)

    def ended(self) -> bool:
        return self._ended


def compacts_on(session: FakeSession, word: str) -> None:
    """Have the session tell a completed compaction during the turn of a
    word."""
    def on_turn(text: str) -> None:
        if text == word:
            session.tell(CompactionCompleted())

    session.on_turn = on_turn


def said(text: str) -> dict:
    """The update of a message the agent says."""
    return {"sessionUpdate": "agent_message_chunk",
            "messageId": f"said-{text}",
            "content": {"type": "text", "text": text}}


async def shown(head: HeldHead) -> list[RecordEntry]:
    """What a reader of the head begun now finds standing."""
    reader = await soon(head.reader())
    return [await soon(reader.next()) for _ in range(reader.held)]


class OtherRuntime:
    """A second runtime of a held head, one that is not Claude's: it names no
    session, and its start carries the head's line.  Satisfies
    ``HeldRuntimeProtocol``."""

    name = "other"
    name_command = None
    letters = None
    loaded_at_start = False
    gets_tools = False

    def __init__(self, start_scripts: StartScriptsProtocol | None = None) -> None:
        self.start_scripts = start_scripts

    def role_start(self, skill: str, line: str) -> str:
        return f"${skill} {line}"

    def address(self, session_id: str, name: str) -> HeadAddress:
        return HeadAddress(runtime=self.name, session_id=session_id,
                           session_name=None, permission_mode=None)

    def command(self) -> None:
        return None

    def environment(self, base: Mapping[str, str]) -> dict[str, str]:
        return {**base, "OTHER_RUNTIME": "1"}

    def reader(self) -> SessionReader:
        return SessionReader()


RUNTIMES = {
    runtime.name: runtime for runtime in (ClaudeRuntime(), OtherRuntime())}


class Opening(NamedTuple):
    cwd: Path
    model: str
    effort: str
    session_id: str | None
    environment: dict[str, str]
    at: float
    #: The name of the runtime it was opened with.
    runtime: str
    #: What it was handed to reach Sakshi's tools.
    tools: GivenTools | None = None


class FakeOpener:
    """Records each opening.  It refuses, and notes as a violation, an opening
    beside an agent that has not been closed, of the same session or of the
    same head."""

    def __init__(self, clock: FakeClock, *,
                 heads_by_session: Mapping[str, str] | None = None) -> None:
        self._clock = clock
        self._heads_by_session = dict(heads_by_session or {})
        self.openings: list[Opening] = []
        self.sessions: list[FakeSession] = []
        self.violations: list[str] = []
        #: Called with each session before it is handed back.
        self.prepare: Callable[[FakeSession], None] | None = None
        #: An opening waits for this event while one is set here.
        self.gate: asyncio.Event | None = None
        #: The updates each opening replays, one that then fails included.
        self.history: list[dict] = []
        #: What the next openings fail with, a reason, or an error raised as
        #: it is.
        self.failures: list[HoldReason | Exception] = []
        #: How often the retry of an agent an opening left fails.
        self.left_close_failures = 0
        #: A cut opening cannot end its agent.
        self.cut_leaves_agent = False
        self.cuts = 0
        self._numbers = itertools.count(1)

    async def open(
            self, *, cwd: Path, model: str, effort: str,
            session_id: str | None, environment: Mapping[str, str],
            runtime: HeldRuntimeProtocol,
            tell: Callable[[SessionEvent], None] | None = None,
            updates: SessionUpdatesProtocol | None = None,
            tools: GivenTools | None = None,
    ) -> FakeSession:
        if session_id is not None and session_id in self._heads_by_session:
            head = self._heads_by_session[session_id]
        else:
            head = environment["SAKSHI_HEAD"]
        self.openings.append(Opening(
            cwd, model, effort, session_id, dict(environment),
            self._clock.now, runtime.name, tools))
        for alive in self.sessions:
            if not alive.closed and (alive.session_id == session_id
                                     or alive.head == head):
                self.violations.append(
                    f"opened beside the living agent of {alive.session_id}")
                raise AgentFailure(HoldReason.LOAD_REFUSED, "a living agent")
        if self.gate is not None:
            try:
                await self.gate.wait()
            except asyncio.CancelledError:
                self.cuts += 1
                if self.cut_leaves_agent:
                    raise self._left(session_id, head)
                raise
        if updates is not None:
            for update in self.history:
                updates.add(update)
        if self.failures:
            reason = self.failures.pop(0)
            if isinstance(reason, Exception):
                raise reason
            if reason is HoldReason.AGENT_NOT_ENDED:
                raise self._left(session_id, head)
            raise AgentFailure(reason, "the fake's failure")
        session = self._session(session_id, head)
        session.tell = tell
        session.updates = updates
        if updates is not None:
            updates.end_history()
        if self.prepare is not None:
            self.prepare(session)
        return session

    def _session(self, session_id: str | None, head: str) -> FakeSession:
        if session_id is None:
            session_id = f"new-{next(self._numbers)}"
        session = FakeSession(session_id, head)
        self.sessions.append(session)
        return session

    def _left(self, session_id: str | None, head: str) -> AgentFailure:
        """The failure of an opening whose agent could not be ended."""
        session = self._session(session_id, head)
        session.close_failures = self.left_close_failures
        return session.not_ended()


class FakeReport:
    """Records the folder, the reason and the thread of each report."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, HoldReason, threading.Thread]] = []

    def __call__(self, folder: str, reason: HoldReason) -> None:
        self.calls.append((folder, reason, threading.current_thread()))

    @property
    def reasons(self) -> list[HoldReason]:
        return [reason for _folder, reason, _thread in self.calls]


class CountingHeldList(HeldList):
    """A list that counts its writes and fails the ones numbered in
    ``failing``, the first write being 1."""

    def __init__(self, path: Path, entries: tuple[HeldEntry, ...] = ()) -> None:
        super().__init__(path, entries)
        self.writes = 0
        self.failing: set[int] = set()

    def _write(self, entries: dict[str, HeldEntry]) -> None:
        self.writes += 1
        if self.writes in self.failing:
            raise OSError("the write failed")
        super()._write(entries)


FOLDER = "/work/repo/.ai-factory/architects/someone/01"
PARENT = {"PATH": "/usr/bin", "HOME": "/home/someone"}
COMPACT = "/compact"
RENAME = "/rename repo-01"
START = "/agent-architect"

#: The ``since`` of the listed entries, and the wall clock's time.
PUT = 1_700_000_000.0
WALL = 1_800_000_000.0

ENTRY = HeldEntry(
    FOLDER, "claude", "session-1", "opus", "high", False, PUT)
OWING = HeldEntry(
    FOLDER, "claude", "session-1", "opus", "high", True, PUT)

NOTHING = HeldWish(None, None, None, None, False)
SONNET = HeldWish(None, "sonnet", None, None, False)

LOAD_WAIT = PAGE_BOUNDS.load_wait
TURN = PAGE_BOUNDS.turn
RETRY = PAGE_BOUNDS.close_retry

BOTH = pytest.mark.parametrize("by", [ClosedBy.RELEASE, ClosedBy.STOP])


class Stand:
    """A list, an opener, the two clocks and a report, and the heads over
    them."""

    def __init__(self, tmp_path: Path, *entries: HeldEntry,
                 runtimes: Mapping[str, HeldRuntimeProtocol] = RUNTIMES,
                 tools: ToolsGiverProtocol | None = None) -> None:
        self.clock = FakeClock()
        self.wall = FakeClock(WALL)
        self.opener = FakeOpener(self.clock)
        self.report = FakeReport()
        #: The folder of each report of a head not compacted.
        self.not_compacted: list[str] = []
        #: Each address written, with whose it is.
        self.addresses: list[tuple[HeadIdentity, HeadAddress]] = []
        #: Called at each write of an address, before it is recorded; it may
        #: raise.
        self.on_address: Callable[[], None] | None = None
        self.entries = CountingHeldList(tmp_path / "heads.json", entries)
        self.runtimes = runtimes
        self.tools = tools

    def head(self, folder: str = FOLDER, *,
             stop_scripts: StopScriptsProtocol | None = None,
             prompt_scripts: PromptScriptsProtocol | None = None) -> HeldHead:
        return HeldHead(
            folder, opener=self.opener, runtimes=self.runtimes,
            entries=self.entries,
            bounds=PAGE_BOUNDS, report=self.report,
            report_not_compacted=self.not_compacted.append,
            write_address=self.write_address, clock=self.clock,
            wall_clock=self.wall, sleep=self.clock.sleep,
            parent_environment=PARENT, stop_scripts=stop_scripts,
            prompt_scripts=prompt_scripts, tools=self.tools)

    def write_address(self, identity: HeadIdentity,
                      address: HeadAddress) -> None:
        """Keep an address in place of writing it: the folders of these tests
        are no directories."""
        if self.on_address is not None:
            self.on_address()
        self.addresses.append((identity, address))

    @property
    def entry(self) -> HeldEntry | None:
        return self.entries.get(FOLDER)

    async def loaded(self, head: HeldHead) -> FakeSession:
        """Load the head through its wait and give its agent."""
        load = asyncio.create_task(head.load())
        await self.clock.advance(LOAD_WAIT)
        await soon(load)
        return self.opener.sessions[-1]


def future() -> asyncio.Future:
    return asyncio.get_running_loop().create_future()


def end_of(head: HeldHead, by: ClosedBy):
    return head.release() if by is ClosedBy.RELEASE else head.stop()
