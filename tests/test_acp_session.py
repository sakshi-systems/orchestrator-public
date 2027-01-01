"""The agent session over sakshi-acp: what the library is given, the server of
Sakshi's tools among it, the reason each
failure is told by, the agent closed after a failed or cut opening, a thread
for each blocking call, a turn's outcomes, its cancel, the cancel of a running
turn before a close, the retry of a close, what the session says, told on the
loop, its updates handed on as they came with the end of the history between
them, the end of a turn told where the turn ended with an answer and dropped
where it did not, and the updates by which a prompt is shown."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple

import pytest
import sakshi_acp

from sakshi import acp_session
from sakshi.acp_session import AcpOpener
from sakshi.agent_session import (
    PAGE_BOUNDS,
    AgentFailure,
    CompactionCompleted,
    ContextFill,
    HeadSaid,
    HoldReason,
    TurnEnd,
    TurnFailed,
    TurnLost,
)
from sakshi.claude_runtime import ClaudeRuntime
from sakshi.hermes_runtime import HermesRuntime
from sakshi.tool_parts import GivenTools

#: The bound of every wait, so a fault fails a test and never hangs it.
WAIT = 5.0

CWD = Path("/work/repo")
ENVIRONMENT = {"SAKSHI_HEAD": "/work/repo/.ai-factory/architects/someone/01"}

#: Updates of a session's stream: a fill in the middle of a turn, the same at a
#: turn's end, a message and a completed compaction.
USAGE = {"sessionUpdate": "usage_update", "used": 10, "size": 100}
END = {**USAGE, "cost": {"amount": 0.5, "currency": "USD"}}
SAID = {"sessionUpdate": "agent_message_chunk", "messageId": "m1",
        "content": {"type": "text", "text": "said"}}
COMPACTED = {"sessionUpdate": "tool_call_update", "status": "completed",
             "_meta": {"claudeCode": {"toolName": "compact"}}}
FILL = ContextFill(10, 100)

#: Stands among the kept updates where the history's end was told.
HISTORY_END = "the history's end"


class Updates:
    """What takes a session's updates: it keeps each one as it came and a mark
    for the history's end, with the thread of each call, and raises on the
    update named in ``failing`` once it is kept."""

    def __init__(self, failing: dict | None = None) -> None:
        self.failing = failing
        self.calls: list[tuple[object, threading.Thread]] = []

    def add(self, update: dict) -> None:
        self.calls.append((update, threading.current_thread()))
        if update is self.failing:
            raise ValueError("what was said")

    def end_history(self) -> None:
        self.calls.append((HISTORY_END, threading.current_thread()))

    @property
    def kept(self) -> list[object]:
        return [what for what, _thread in self.calls]


class Call(NamedTuple):
    name: str
    args: tuple
    kwargs: dict
    thread: threading.Thread


class FakeSession:
    def __init__(self, agent: FakeAgent, session_id: str) -> None:
        self.agent = agent
        self.id = session_id

    def prompt(self, text: str | list[dict]) -> sakshi_acp.TurnResult:
        self.agent.record("prompt", text)
        if self.agent.prompt_blocks:
            self.agent.prompting.set()
            assert self.agent.released.wait(WAIT)
            if self.agent.connection.closed:
                raise sakshi_acp.Fault("other", {"message": "closed"})
        # Delivered first, so that a turn that fails can have said something.
        self.agent.deliver(
            self.agent.live if self.agent.on_prompt is None
            else self.agent.on_prompt(text))
        if self.agent.fault is not None:
            raise self.agent.fault
        return sakshi_acp.TurnResult(
            text="answer", stop_reason=self.agent.stop_reason, usage=None,
            quota=None, tool_calls=[])

    def cancel(self) -> None:
        self.agent.record("cancel")
        self.agent.cancelling.set()
        if self.agent.cancel_error is not None:
            raise self.agent.cancel_error


class FakeAgent:
    """An agent whose ``close`` releases a blocked request as the library's
    does: the connection closes first, then the ending may fail."""

    def __init__(self) -> None:
        self.calls: list[Call] = []
        self.connection = SimpleNamespace(closed=False)
        self.ended = False
        self.session_error: Exception | None = None
        self.session_blocks = False
        #: A prompt stays open until ``released`` is set.
        self.prompt_blocks = False
        self.prompting = threading.Event()
        self.cancelling = threading.Event()
        self.fault: sakshi_acp.Fault | None = None
        self.stop_reason = "end_turn"
        self.cancel_error: Exception | None = None
        #: The handler of updates the session was asked with, and what it is
        #: handed while the session is opened and during a prompt.
        self.on_update = None
        self.history: list[dict] = []
        self.live: list[dict] = []
        #: What a prompt is answered by, where set, in place of ``live``.
        self.on_prompt: Callable[[str | list[dict]], list[dict]] | None = None
        self.close_failures = 0
        self.closes = 0  # closes that have returned or raised
        self.requesting = threading.Event()
        self.released = threading.Event()
        self.closing = threading.Event()
        self.close_gate = threading.Event()
        self.close_gate.set()

    def record(self, name: str, *args: object, **kwargs: object) -> None:
        self.calls.append(Call(name, args, kwargs, threading.current_thread()))

    def called(self, name: str) -> list[Call]:
        return [call for call in self.calls if call.name == name]

    def new_session(self, cwd: str, **kwargs: object) -> FakeSession:
        self.record("new_session", cwd, **kwargs)
        self.on_update = kwargs["on_update"]
        return self._open("s-new", "session/new")

    def load_session(self, session_id: str, cwd: str,
                     **kwargs: object) -> FakeSession:
        self.record("load_session", session_id, cwd, **kwargs)
        self.on_update = kwargs["on_update"]
        return self._open(session_id, "session/load")

    def _open(self, session_id: str, step: str) -> FakeSession:
        self.requesting.set()
        if self.session_blocks:
            assert self.released.wait(WAIT)
            raise sakshi_acp.StartRefused(step, {"message": "closed"})
        if self.session_error is not None:
            raise self.session_error
        self.deliver(self.history)
        return FakeSession(self, session_id)

    def deliver(self, updates: list[dict]) -> None:
        """Hand each update to the handler on another thread, as the library's
        reader thread does."""
        handler = self.on_update
        if handler is None:
            return

        def read() -> None:
            for update in updates:
                handler(update)

        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        reader.join(WAIT)

    def close(self) -> None:
        self.record("close")
        self.connection.closed = True
        self.released.set()
        self.closing.set()
        assert self.close_gate.wait(WAIT)
        self.closes += 1
        if self.close_failures:
            self.close_failures -= 1
            raise sakshi_acp.AgentNotEnded("still running", self.close)


class FakeLibrary:
    """What stands in place of ``sakshi_acp``: its real exception classes and
    a fake ``start``."""

    def __init__(self) -> None:
        self.agent = FakeAgent()
        self.calls: list[Call] = []
        self.start_error: Exception | None = None
        self.starting = threading.Event()
        self.start_gate = threading.Event()
        self.start_gate.set()

    def start(self, agent: str, **kwargs: object) -> FakeAgent:
        self.calls.append(
            Call("start", (agent,), kwargs, threading.current_thread()))
        self.starting.set()
        assert self.start_gate.wait(WAIT)
        if self.start_error is not None:
            raise self.start_error
        return self.agent


@pytest.fixture
def library(monkeypatch: pytest.MonkeyPatch) -> FakeLibrary:
    fake = FakeLibrary()
    monkeypatch.setattr(acp_session, "sakshi_acp", SimpleNamespace(
        start=fake.start,
        StartRefused=sakshi_acp.StartRefused,
        Fault=sakshi_acp.Fault,
        AgentNotEnded=sakshi_acp.AgentNotEnded,
        CancelNotSent=sakshi_acp.CancelNotSent,
        Given=sakshi_acp.Given,
    ))
    return fake


def _open(library: FakeLibrary, session_id: str | None = None,
          *, tell=None, updates=None, runtime=ClaudeRuntime(), tools=None,
          **bounds: float):
    opener = AcpOpener(PAGE_BOUNDS._replace(**bounds))
    return opener.open(
        cwd=CWD, model="opus", effort="high", session_id=session_id,
        environment=ENVIRONMENT, runtime=runtime, tell=tell,
        updates=updates, tools=tools)


async def _bounded(awaitable):
    return await asyncio.wait_for(awaitable, WAIT)


async def _until(event: threading.Event) -> None:
    async def poll() -> None:
        while not event.is_set():
            await asyncio.sleep(0.005)

    await _bounded(poll())


async def _failure(awaitable) -> AgentFailure:
    with pytest.raises(AgentFailure) as caught:
        await _bounded(awaitable)
    return caught.value


# -- what the library is given ------------------------------------------------


def test_a_new_session_is_opened_with_what_the_caller_gave(library) -> None:
    async def scenario() -> None:
        session = await _bounded(_open(library))

        assert [(c.args, c.kwargs) for c in library.calls] == [
            (("claude",), {"agent_env": ENVIRONMENT,
                           "timeout": PAGE_BOUNDS.start})]
        assert [(c.name, c.args, c.kwargs) for c in library.agent.calls] == [
            ("new_session", (str(CWD),),
             {"model": "opus", "effort": "high", "on_update": None,
              "given": sakshi_acp.Given(mcp_servers=())})]
        assert session.session_id == "s-new"

    asyncio.run(scenario())


def test_a_session_with_an_id_is_loaded(library) -> None:
    async def scenario() -> None:
        session = await _bounded(_open(library, "s-old"))

        assert [(c.name, c.args, c.kwargs) for c in library.agent.calls] == [
            ("load_session", ("s-old", str(CWD)),
             {"model": "opus", "effort": "high", "on_update": None,
              "given": sakshi_acp.Given(mcp_servers=())})]
        assert session.session_id == "s-old"

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("session_id", "request_name"),
    [(None, "new_session"), ("s-old", "load_session")], ids=["new", "loaded"])
def test_a_session_is_given_the_server_of_the_tools(
        library, session_id, request_name) -> None:
    tools = GivenTools("sakshi", "http://127.0.0.1:5000/mcp", "the-key")

    async def scenario() -> None:
        await _bounded(_open(library, session_id, tools=tools))

        [call] = library.agent.called(request_name)
        assert call.kwargs["given"] == sakshi_acp.Given(mcp_servers=({
            "type": "http", "name": "sakshi",
            "url": "http://127.0.0.1:5000/mcp",
            "headers": [{"name": "Authorization",
                         "value": "Bearer the-key"}]},))

    asyncio.run(scenario())


# -- the failures of the start ------------------------------------------------


def test_a_launch_that_fails_is_a_missing_adapter(library) -> None:
    library.start_error = FileNotFoundError("claude-agent-acp")

    async def scenario() -> None:
        failure = await _failure(_open(library))

        assert failure.reason is HoldReason.ADAPTER_MISSING
        assert failure.detail == "claude-agent-acp"
        assert failure.retry is None

    asyncio.run(scenario())


def test_a_refused_start_is_an_unanswered_load(library) -> None:
    library.start_error = sakshi_acp.StartRefused(
        "initialize", {"message": "no"})

    async def scenario() -> None:
        failure = await _failure(_open(library))

        assert failure.reason is HoldReason.LOAD_UNANSWERED
        assert failure.detail == str(library.start_error)

    asyncio.run(scenario())


def test_a_start_that_cannot_end_its_agent_hands_over_the_retry(library) -> None:
    closed: list[bool] = []
    library.start_error = sakshi_acp.AgentNotEnded(
        "still running", lambda: closed.append(True))

    async def scenario() -> None:
        failure = await _failure(_open(library))

        assert failure.reason is HoldReason.AGENT_NOT_ENDED
        assert closed == []
        await _bounded(failure.retry())
        assert closed == [True]

    asyncio.run(scenario())


# -- the failures of the session ----------------------------------------------


_REFUSALS = [
    (None, sakshi_acp.StartRefused("session/new", {"message": "no"})),
    ("s-old", sakshi_acp.StartRefused("session/load", {"message": "no"})),
    ("s-old", sakshi_acp.Fault("other", {"message": "no"})),
]
_REFUSAL_IDS = ["new-refused", "load-refused", "load-fault"]


@pytest.mark.parametrize(("closed", "reason"), [
    (False, HoldReason.LOAD_REFUSED),
    (True, HoldReason.LOAD_UNANSWERED),
], ids=["open", "closed"])
@pytest.mark.parametrize(("session_id", "error"), _REFUSALS, ids=_REFUSAL_IDS)
def test_a_failed_session_closes_the_agent_and_gives_its_reason(
        library, session_id, error, closed, reason) -> None:
    library.agent.session_error = error
    library.agent.connection.closed = closed

    async def scenario() -> None:
        failure = await _failure(_open(library, session_id))

        assert failure.reason is reason
        assert library.agent.closes == 1

    asyncio.run(scenario())


@pytest.mark.parametrize(("session_id", "error"), _REFUSALS, ids=_REFUSAL_IDS)
def test_a_failed_session_whose_agent_cannot_be_ended(
        library, session_id, error) -> None:
    library.agent.session_error = error
    library.agent.close_failures = 1

    async def scenario() -> None:
        failure = await _failure(_open(library, session_id))

        assert failure.reason is HoldReason.AGENT_NOT_ENDED
        await _bounded(failure.retry())
        assert library.agent.closes == 2

    asyncio.run(scenario())


def test_an_unexpected_error_closes_the_agent_and_propagates(library) -> None:
    library.agent.session_error = ValueError("odd")

    async def scenario() -> None:
        with pytest.raises(ValueError, match="odd"):
            await _bounded(_open(library))
        assert library.agent.closes == 1

    asyncio.run(scenario())


# -- the opening's bound ------------------------------------------------------


def test_a_request_that_never_answers_is_cut_at_the_bound(library) -> None:
    library.agent.session_blocks = True

    async def scenario() -> None:
        failure = await _failure(_open(library, opening=0.1))

        assert failure.reason is HoldReason.LOAD_UNANSWERED
        assert library.agent.closes == 1

    asyncio.run(scenario())


def test_a_start_that_outlasts_the_bound_is_waited_for_and_closed(
        library) -> None:
    library.start_gate.clear()

    async def scenario() -> None:
        opening = asyncio.ensure_future(_open(library, opening=0.05))
        await _until(library.starting)
        await asyncio.sleep(0.2)
        assert not opening.done()
        library.start_gate.set()

        failure = await _failure(opening)

        assert failure.reason is HoldReason.LOAD_UNANSWERED
        assert [c.name for c in library.agent.calls] == ["close"]

    asyncio.run(scenario())


# -- a cancelled opening ------------------------------------------------------


@pytest.mark.parametrize("close_failures", [0, 1], ids=["ended", "not-ended"])
@pytest.mark.parametrize("phase", ["start", "request"])
def test_a_cancelled_opening_surfaces_only_after_the_close(
        library, phase, close_failures) -> None:
    agent = library.agent
    agent.close_failures = close_failures
    agent.close_gate.clear()
    if phase == "start":
        library.start_gate.clear()
    else:
        agent.session_blocks = True

    async def scenario() -> None:
        opening = asyncio.ensure_future(_open(library))
        await _until(library.starting if phase == "start" else agent.requesting)
        opening.cancel()
        if phase == "start":
            # a start in flight hands back no agent: it is waited for
            await asyncio.sleep(0.05)
            assert not opening.done()
            assert agent.calls == []
            library.start_gate.set()
        await _until(agent.closing)
        await asyncio.sleep(0.05)
        assert not opening.done()
        # a second cancellation does not cut the close
        opening.cancel()
        await asyncio.sleep(0.05)
        assert not opening.done()
        agent.close_gate.set()

        if close_failures:
            failure = await _failure(opening)
            assert failure.reason is HoldReason.AGENT_NOT_ENDED
        else:
            with pytest.raises(asyncio.CancelledError):
                await _bounded(opening)
        assert agent.closes == 1

    asyncio.run(scenario())


# -- threads ------------------------------------------------------------------


def test_each_blocking_call_has_a_thread_of_its_own(library) -> None:
    async def scenario() -> None:
        session = await _bounded(_open(library))
        await _bounded(session.turn("one"))
        await _bounded(session.turn("two"))
        await _bounded(session.close())

        calls = library.calls + library.agent.calls
        assert [c.name for c in calls] == [
            "start", "new_session", "prompt", "prompt", "close"]
        threads = [c.thread for c in calls]
        assert len(set(threads)) == len(threads)
        assert all(thread.daemon for thread in threads)
        assert threading.current_thread() not in threads

    asyncio.run(scenario())


# -- a turn, the end of the agent and the close -------------------------------


def test_a_turn_returns_the_answer_and_the_stop_reason(library) -> None:
    async def scenario() -> None:
        session = await _bounded(_open(library))

        assert await _bounded(session.turn("hello")) == TurnEnd(
            "answer", "end_turn")
        assert [c.args for c in library.agent.called("prompt")] == [("hello",)]

    asyncio.run(scenario())


def test_a_prompt_of_blocks_goes_to_the_library_as_it_is(library) -> None:
    blocks = [{"type": "text", "text": "look"},
              {"type": "image", "mimeType": "image/png", "data": "AAAA"}]

    async def scenario() -> None:
        session = await _bounded(_open(library))
        await _bounded(session.turn(blocks))

        [call] = library.agent.called("prompt")
        [given] = call.args
        assert given is blocks

    asyncio.run(scenario())


def test_a_cancel_asks_the_library_once_on_the_loops_thread(library) -> None:
    async def scenario() -> None:
        session = await _bounded(_open(library))
        session.cancel()

        [call] = library.agent.called("cancel")
        assert (call.args, call.kwargs) == ((), {})
        assert call.thread is threading.current_thread()
        assert library.agent.called("prompt") == []

    asyncio.run(scenario())


def test_a_cancel_that_cannot_be_sent_is_passed_over(library) -> None:
    library.agent.cancel_error = sakshi_acp.CancelNotSent("closed")

    async def scenario() -> None:
        session = await _bounded(_open(library))
        session.cancel()

        assert len(library.agent.called("cancel")) == 1

    asyncio.run(scenario())


def test_a_fault_with_the_connection_closed_loses_the_turn(library) -> None:
    async def scenario() -> None:
        session = await _bounded(_open(library))
        library.agent.fault = sakshi_acp.Fault("other", {"message": "gone"})
        library.agent.connection.closed = True

        with pytest.raises(TurnLost):
            await _bounded(session.turn("hello"))
        assert len(library.agent.called("prompt")) == 1

    asyncio.run(scenario())


@pytest.mark.parametrize("kind", ["quota", "transient", "other"])
def test_a_fault_with_the_connection_open_fails_the_turn(library, kind) -> None:
    async def scenario() -> None:
        session = await _bounded(_open(library))
        library.agent.fault = sakshi_acp.Fault(kind, {"message": "limit"})

        with pytest.raises(TurnFailed) as caught:
            await _bounded(session.turn("hello"))
        assert (caught.value.kind, caught.value.detail) == (kind, "limit")
        assert len(library.agent.called("prompt")) == 1

    asyncio.run(scenario())


def test_ended_follows_the_connection(library) -> None:
    async def scenario() -> None:
        session = await _bounded(_open(library))
        assert not session.ended()

        library.agent.connection.closed = True

        assert not library.agent.ended
        assert session.ended()

    asyncio.run(scenario())


def test_a_failed_close_is_retried_by_the_failure(library) -> None:
    async def scenario() -> None:
        session = await _bounded(_open(library))
        library.agent.close_failures = 2

        failure = await _failure(session.close())
        assert failure.reason is HoldReason.AGENT_NOT_ENDED
        again = await _failure(failure.retry())
        assert again.reason is HoldReason.AGENT_NOT_ENDED
        await _bounded(again.retry())
        assert library.agent.closes == 3

    asyncio.run(scenario())


def test_close_tries_again_after_a_failure_and_rests_after_a_success(
        library) -> None:
    async def scenario() -> None:
        session = await _bounded(_open(library))
        library.agent.close_failures = 1

        await _failure(session.close())
        await _bounded(session.close())
        assert library.agent.closes == 2
        await _bounded(session.close())
        assert library.agent.closes == 2

    asyncio.run(scenario())


# -- a close under a running turn ---------------------------------------------


async def _running_turn(library: FakeLibrary, **opening):
    """A session with a turn whose prompt stays open, and that turn's task."""
    library.agent.prompt_blocks = True
    session = await _bounded(_open(library, **opening))
    turn = asyncio.ensure_future(session.turn("hello"))
    await _until(library.agent.prompting)
    return session, turn


def _after_the_opening(agent: FakeAgent) -> list[str]:
    return [call.name for call in agent.calls[1:]]


@pytest.mark.parametrize("fault", [
    None,
    sakshi_acp.Fault("other", {"message": "cancelled"}),
], ids=["answer", "fault"])
def test_a_close_waits_for_the_cancelled_turns_end(library, fault) -> None:
    agent = library.agent
    agent.fault = fault

    async def scenario() -> None:
        session, turn = await _running_turn(library)
        closing = asyncio.ensure_future(session.close())
        await _until(agent.cancelling)
        for _ in range(3):
            await asyncio.sleep(0.01)
        assert agent.called("close") == []
        assert not closing.done()
        assert not turn.done()

        agent.released.set()
        await _bounded(closing)

        assert _after_the_opening(agent) == ["prompt", "cancel", "close"]
        with pytest.raises(TurnLost):
            await _bounded(turn)

    asyncio.run(scenario())


def test_a_turn_that_does_not_end_is_closed_over_at_the_bound(library) -> None:
    async def scenario() -> None:
        session, turn = await _running_turn(library, cancelled_turn=0.05)

        await _bounded(session.close())

        assert _after_the_opening(library.agent) == [
            "prompt", "cancel", "close"]
        with pytest.raises(TurnLost):
            await _bounded(turn)

    asyncio.run(scenario())


def test_a_retry_and_a_second_close_cancel_nothing_anew(library) -> None:
    library.agent.close_failures = 1

    async def scenario() -> None:
        session, turn = await _running_turn(library, cancelled_turn=0.05)

        failure = await _failure(session.close())
        assert failure.reason is HoldReason.AGENT_NOT_ENDED
        await _bounded(failure.retry())
        await _bounded(session.close())

        assert len(library.agent.called("cancel")) == 1
        with pytest.raises(TurnLost):
            await _bounded(turn)

    asyncio.run(scenario())


@pytest.mark.parametrize("turns", [0, 1], ids=["no-turn", "ended-turn"])
def test_an_idle_session_is_closed_with_no_cancel(library, turns) -> None:
    async def scenario() -> None:
        session = await _bounded(_open(library))
        for _ in range(turns):
            await _bounded(session.turn("hello"))

        await _bounded(session.close())

        assert len(library.agent.called("close")) == 1
        assert library.agent.called("cancel") == []

    asyncio.run(scenario())


def test_an_agent_that_has_ended_is_sent_no_cancel(library) -> None:
    async def scenario() -> None:
        session, turn = await _running_turn(library)
        library.agent.connection.closed = True

        await _bounded(session.close())

        assert library.agent.called("cancel") == []
        with pytest.raises(TurnLost):
            await _bounded(turn)

    asyncio.run(scenario())


# -- what the session says ----------------------------------------------------


def test_a_prompts_event_is_told_on_the_loop_before_its_answer(
        library) -> None:
    told: list[tuple[object, threading.Thread]] = []
    library.agent.live = [USAGE]

    def tell(event: object) -> None:
        told.append((event, threading.current_thread()))

    async def scenario() -> None:
        session = await _bounded(_open(library, tell=tell))
        await _bounded(session.turn("hello"))

        assert told == [(FILL, threading.current_thread())]

    asyncio.run(scenario())


def test_nothing_of_a_replayed_history_is_told(library) -> None:
    told: list[object] = []
    library.agent.history = [SAID, COMPACTED, END]

    async def scenario() -> None:
        await _bounded(_open(library, "s-old", tell=told.append))

        assert library.agent.on_update is not None
        assert told == []

    asyncio.run(scenario())


def test_the_historys_last_message_is_not_said_in_a_live_turn(library) -> None:
    told: list[object] = []
    library.agent.history = [SAID]
    library.agent.live = [END]

    async def scenario() -> None:
        session = await _bounded(_open(library, "s-old", tell=told.append))
        await _bounded(session.turn("hello"))

        assert told == [FILL]

    asyncio.run(scenario())


def test_a_live_turns_compaction_and_words_are_told_in_order(library) -> None:
    told: list[object] = []
    library.agent.live = [COMPACTED, SAID, END]

    async def scenario() -> None:
        session = await _bounded(_open(library, tell=told.append))
        await _bounded(session.turn("hello"))

        assert told == [CompactionCompleted(), FILL, HeadSaid("said")]

    asyncio.run(scenario())


def test_an_update_that_cannot_be_read_is_one_line(library, capsys) -> None:
    told: list[object] = []
    library.agent.live = [{"sessionUpdate": "usage_update", "size": 100}, USAGE]

    async def scenario() -> None:
        session = await _bounded(_open(library, tell=told.append))
        await _bounded(session.turn("hello"))

        assert told == [FILL]
        assert capsys.readouterr().err == (
            "A held session's update was not told (KeyError)\n")

    asyncio.run(scenario())


def test_a_told_function_that_raises_is_one_line(library, capsys) -> None:
    told: list[object] = []
    library.agent.live = [SAID, END, USAGE]

    def tell(event: object) -> None:
        told.append(event)
        if len(told) == 1:
            raise ValueError("what was said")

    async def scenario() -> None:
        session = await _bounded(_open(library, tell=tell))
        await _bounded(session.turn("hello"))

        assert told == [FILL, HeadSaid("said"), FILL]
        assert capsys.readouterr().err == (
            "A held session's update was not told (ValueError)\n")

    asyncio.run(scenario())


def test_an_opening_with_nobody_to_tell_goes_on(library) -> None:
    library.agent.live = [USAGE]

    async def scenario() -> None:
        session = await _bounded(_open(library))

        assert library.agent.on_update is None
        assert await _bounded(session.turn("hello")) == TurnEnd(
            "answer", "end_turn")

    asyncio.run(scenario())


# -- the end of a turn --------------------------------------------------------


def test_an_answered_turns_last_words_are_told_before_it_returns(
        library) -> None:
    told: list[object] = []
    library.agent.live = [USAGE, SAID]

    async def scenario() -> None:
        session = await _bounded(
            _open(library, tell=told.append, runtime=HermesRuntime()))
        await _bounded(session.turn("hello"))

        assert told == [FILL, HeadSaid("said")]

    asyncio.run(scenario())


@pytest.mark.parametrize(("fault", "stop_reason"), [
    (sakshi_acp.Fault("other", {"message": "limit"}), "end_turn"),
    (None, "cancelled"),
], ids=["failed", "cancelled"])
def test_a_turn_with_no_answer_leaves_nothing_to_be_told(
        library, fault, stop_reason) -> None:
    told: list[object] = []
    agent = library.agent
    agent.live = [USAGE, SAID]
    agent.fault = fault
    agent.stop_reason = stop_reason

    async def scenario() -> None:
        session = await _bounded(
            _open(library, tell=told.append, runtime=HermesRuntime()))
        if fault is None:
            await _bounded(session.turn("one"))
        else:
            with pytest.raises(TurnFailed):
                await _bounded(session.turn("one"))
        assert told == [FILL]

        agent.live = [USAGE]
        agent.fault = None
        agent.stop_reason = "end_turn"
        await _bounded(session.turn("two"))

        assert told == [FILL, FILL]

    asyncio.run(scenario())


def test_a_turn_a_close_cancelled_tells_no_words_though_it_answered(
        library) -> None:
    told: list[object] = []
    agent = library.agent
    agent.live = [USAGE, SAID]

    async def scenario() -> None:
        session, turn = await _running_turn(
            library, tell=told.append, runtime=HermesRuntime())
        closing = asyncio.ensure_future(session.close())
        await _until(agent.cancelling)
        # Released by hand, so the prompt answers with the connection open.
        agent.released.set()
        await _bounded(closing)

        with pytest.raises(TurnLost):
            await _bounded(turn)
        assert told == [FILL]

    asyncio.run(scenario())


def test_words_at_a_turns_end_that_cannot_be_told_are_one_line(
        library, capsys) -> None:
    library.agent.live = [USAGE, SAID]

    def tell(event: object) -> None:
        if isinstance(event, HeadSaid):
            raise ValueError("what was said")

    async def scenario() -> None:
        session = await _bounded(
            _open(library, tell=tell, runtime=HermesRuntime()))

        assert await _bounded(session.turn("hello")) == TurnEnd(
            "answer", "end_turn")
        assert capsys.readouterr().err == (
            "A held session's update was not told (ValueError)\n")

    asyncio.run(scenario())


def test_a_claude_turns_end_tells_nothing_and_keeps_the_message(
        library) -> None:
    told: list[object] = []
    library.agent.live = [SAID]

    async def scenario() -> None:
        session = await _bounded(_open(library, tell=told.append))
        await _bounded(session.turn("one"))
        assert told == []

        library.agent.live = [END]
        await _bounded(session.turn("two"))

        assert told == [FILL, HeadSaid("said")]

    asyncio.run(scenario())


# -- the updates as they came -------------------------------------------------


def test_the_historys_updates_come_before_its_end_and_the_live_ones_after(
        library) -> None:
    updates = Updates()
    library.agent.history = [SAID, END]
    library.agent.live = [USAGE]

    async def scenario() -> None:
        session = await _bounded(_open(library, "s-old", updates=updates))
        assert updates.kept == [SAID, END, HISTORY_END]
        await _bounded(session.turn("hello"))

        assert updates.kept == [SAID, END, HISTORY_END, USAGE]
        assert {thread for _what, thread in updates.calls} == {
            threading.current_thread()}

    asyncio.run(scenario())


def test_a_new_session_has_the_end_of_its_empty_history_told_once(
        library) -> None:
    updates = Updates()

    async def scenario() -> None:
        session = await _bounded(_open(library, updates=updates))

        assert updates.kept == [HISTORY_END]
        assert await _bounded(session.turn("hello")) == TurnEnd(
            "answer", "end_turn")
        assert updates.kept == [HISTORY_END]

    asyncio.run(scenario())


def test_the_events_are_told_as_before_beside_the_updates(library) -> None:
    told: list[object] = []
    updates = Updates()
    library.agent.history = [SAID]
    library.agent.live = [END]

    async def scenario() -> None:
        session = await _bounded(
            _open(library, "s-old", tell=told.append, updates=updates))
        await _bounded(session.turn("hello"))

        assert told == [FILL]
        assert updates.kept == [SAID, HISTORY_END, END]

    asyncio.run(scenario())


def test_an_update_that_cannot_be_handed_on_is_one_line(
        library, capsys) -> None:
    told: list[object] = []
    updates = Updates(failing=USAGE)
    library.agent.live = [USAGE, END]

    async def scenario() -> None:
        session = await _bounded(
            _open(library, tell=told.append, updates=updates))
        await _bounded(session.turn("hello"))

        assert told == [FILL, FILL]
        assert updates.kept == [HISTORY_END, USAGE, END]
        assert capsys.readouterr().err == (
            "A held session's update was not told (ValueError)\n")

    asyncio.run(scenario())


def test_an_opening_the_agent_refuses_tells_no_end(library) -> None:
    updates = Updates()
    library.agent.session_error = sakshi_acp.StartRefused(
        "session/load", {"message": "no"})

    async def scenario() -> None:
        await _failure(_open(library, "s-old", updates=updates))

        assert updates.kept == []

    asyncio.run(scenario())


def test_a_prompt_is_shown_by_one_update_a_block_under_one_id(library) -> None:
    text = {"type": "text", "text": "look"}
    picture = {"type": "image", "mimeType": "image/png", "data": "AAAA"}

    async def scenario() -> None:
        session = await _bounded(_open(library))
        first = session.prompt_updates([text, picture])
        second = session.prompt_updates("hello")

        assert [update["sessionUpdate"] for update in first + second] == [
            "user_message_chunk"] * 3
        assert [update["content"] for update in first] == [text, picture]
        assert [update["content"] for update in second] == [
            {"type": "text", "text": "hello"}]
        [first_id] = {update["messageId"] for update in first}
        [second_id] = {update["messageId"] for update in second}
        assert first_id != second_id
        assert library.agent.called("prompt") == []

    asyncio.run(scenario())
