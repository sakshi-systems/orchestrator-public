"""The agent session port over sakshi-acp, the package's one importer of it.

The library blocks and is threaded, so each of its calls that blocks runs on a
daemon thread of its own: a thread of the loop's shared pool would be taken by
the turns at work, with the close that should cut one waiting behind it, and a
thread that is no daemon would hold the process at its exit until the call
returns.  Cancelling a wait leaves its thread running.  The cancel of a turn,
which only queues a message, is made on the loop's thread.

What the library hears of a session comes on its reader thread and hops to the
loop.  There each update is handed on as it came, the replayed history's
included, and, once the opening has its answer, read for the events it makes.
"""

from __future__ import annotations

import asyncio
import functools
import sys
import threading
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path

import sakshi_acp

from .agent_session import (
    AgentFailure,
    HeldBounds,
    HoldReason,
    SessionEvent,
    SessionUpdatesProtocol,
    TurnEnd,
    TurnFailed,
    TurnLost,
)
from .session_reader import SessionReader
from .waiting import wait_out


def _in_thread(call: Callable[[], object]) -> asyncio.Future:
    """Run one blocking call on a new daemon thread, its result or exception
    arriving in a future of the running loop."""
    loop = asyncio.get_running_loop()
    future = loop.create_future()

    def settle(result: object, error: BaseException | None) -> None:
        if future.done():
            return  # the waiter was cancelled
        if error is None:
            future.set_result(result)
        else:
            future.set_exception(error)

    def run() -> None:
        result, error = None, None
        try:
            result = call()
        except BaseException as exc:
            error = exc
        try:
            loop.call_soon_threadsafe(settle, result, error)
        except RuntimeError:
            pass  # the loop is closed: nobody waits

    future.add_done_callback(_retrieve)
    threading.Thread(target=run, daemon=True).start()
    return future


def _retrieve(future: asyncio.Future) -> None:
    """Mark the exception of an abandoned request as seen."""
    if not future.cancelled():
        future.exception()


def _not_ended(error: sakshi_acp.AgentNotEnded) -> AgentFailure:
    async def retry() -> None:
        await _close(error.close)

    return AgentFailure(HoldReason.AGENT_NOT_ENDED, str(error), retry)


async def _close(close: Callable[[], None]) -> None:
    try:
        await _in_thread(close)
    except sakshi_acp.AgentNotEnded as error:
        raise _not_ended(error) from error


async def _end(agent: sakshi_acp.Agent) -> None:
    """End the agent of an opening that failed or was cut.  A cancellation
    does not cut the close: it is raised once the agent has ended, and
    ``agent-not-ended`` takes its place where the agent has not."""
    closing = _in_thread(agent.close)
    cancelled = None
    try:
        await wait_out(closing)
    except asyncio.CancelledError as exc:
        cancelled = exc
    error = closing.exception()
    if isinstance(error, sakshi_acp.AgentNotEnded):
        raise _not_ended(error) from error
    if error is not None:
        raise error
    if cancelled is not None:
        raise cancelled


def _not_told(error: Exception) -> None:
    """One line for an update that could not be handed on or read, a history's
    end or an event that could not be told.  It names the type alone: a message
    may carry what the session said."""
    print(f"A held session's update was not told ({type(error).__name__})",
          file=sys.stderr, flush=True)


class _Telling:
    """What one session says, taken from the library's reader thread, handed on
    and told on the loop's.

    Each update hops by ``call_soon_threadsafe``, as a blocking call's result
    does, so what a prompt's updates make is told before its answer arrives.
    """

    def __init__(self, loop: asyncio.AbstractEventLoop,
                 tell: Callable[[SessionEvent], None] | None,
                 updates: SessionUpdatesProtocol | None) -> None:
        self._loop = loop
        self._tell = tell
        self._updates = updates
        self._reader: SessionReader | None = None

    def hear(self, update: dict) -> None:
        """The library's handler of updates, called on its reader thread."""
        self._hop(self._take, update)

    def history_ended(self) -> None:
        """Tell what takes the updates that the history ends here, called on
        the thread of the request that opened the session."""
        if self._updates is not None:
            self._hop(self._end_history)

    def begin(self) -> None:
        """Read for the events from here on, with no message held.  What came
        before was handed on and is not read for them."""
        self._reader = SessionReader()

    def _hop(self, call: Callable[..., None], *args: object) -> None:
        try:
            self._loop.call_soon_threadsafe(call, *args)
        except RuntimeError:
            pass  # the loop is closed: nobody waits

    def _take(self, update: dict) -> None:
        # Handed on first, so that what an event sets going comes after it.
        if self._updates is not None:
            try:
                self._updates.add(update)
            except Exception as error:
                _not_told(error)
        if self._tell is not None and self._reader is not None:
            self._read(update)

    def _end_history(self) -> None:
        try:
            self._updates.end_history()
        except Exception as error:
            _not_told(error)

    def _read(self, update: dict) -> None:
        try:
            events = self._reader.read(update)
        except Exception as error:
            _not_told(error)
            return
        for event in events:
            try:
                self._tell(event)
            except Exception as error:
                _not_told(error)


class AcpOpener:
    """Opens a Claude session in an agent process of its own.  Satisfies
    ``AgentOpenerProtocol``."""

    def __init__(self, bounds: HeldBounds) -> None:
        self._bounds = bounds

    async def open(
            self, *, cwd: Path, model: str, effort: str,
            session_id: str | None, environment: Mapping[str, str],
            tell: Callable[[SessionEvent], None] | None = None,
            updates: SessionUpdatesProtocol | None = None,
    ) -> _AcpSession:
        loop = asyncio.get_running_loop()
        telling = (None if tell is None and updates is None
                   else _Telling(loop, tell, updates))
        deadline = loop.time() + self._bounds.opening
        agent = await self._start(dict(environment), deadline)
        session = await self._session(
            agent, deadline, cwd=cwd, model=model, effort=effort,
            session_id=session_id, telling=telling)
        # Nothing is awaited between the request's answer and this return, so
        # no cancellation can drop a living agent.  The updates that came
        # before this point were handed on and not read for the events, so the
        # first live turn starts with no message held.
        if telling is not None:
            telling.begin()
        return _AcpSession(agent, session)

    async def _start(self, environment: dict[str, str],
                     deadline: float) -> sakshi_acp.Agent:
        def start() -> sakshi_acp.Agent:
            try:
                return sakshi_acp.start(
                    "claude", agent_env=environment, timeout=self._bounds.start)
            except OSError as error:
                raise AgentFailure(
                    HoldReason.ADAPTER_MISSING, str(error)) from error
            except sakshi_acp.StartRefused as error:
                # The session has not been asked for yet, so no failure here
                # is a refusal of it.
                raise AgentFailure(
                    HoldReason.LOAD_UNANSWERED, str(error)) from error
            except sakshi_acp.AgentNotEnded as error:
                raise _not_ended(error) from error

        starting = _in_thread(start)
        cancelled = None
        try:
            await asyncio.wait({starting}, timeout=self._left(deadline))
        except asyncio.CancelledError as exc:
            cancelled = exc
        else:
            if starting.done():
                return starting.result()

        # The opening is cut while the agent starts.  A start in flight hands
        # back no agent to close, so it is waited for, bounded by its timeout.
        try:
            await wait_out(starting)
        except asyncio.CancelledError as exc:
            cancelled = cancelled or exc
        error = starting.exception()
        if error is None:
            await _end(starting.result())
        elif (isinstance(error, AgentFailure)
              and error.reason is HoldReason.AGENT_NOT_ENDED):
            raise error
        if cancelled is not None:
            raise cancelled
        raise AgentFailure(
            HoldReason.LOAD_UNANSWERED, "the opening passed its bound")

    async def _session(self, agent: sakshi_acp.Agent, deadline: float, *,
                       cwd: Path, model: str, effort: str,
                       session_id: str | None,
                       telling: _Telling | None) -> sakshi_acp.Session:
        """Open the session in the started agent.  Whatever ends this other
        than the session itself ends the agent first."""
        on_update = None if telling is None else telling.hear

        def ask() -> sakshi_acp.Session:
            session = call()
            # Told from this thread, the history's end comes on the loop after
            # every update the reader thread handed over before the answer and
            # directly ahead of the answer itself.  The loop takes some steps
            # between that answer and the return of the opening, and an update
            # that comes in them is live, so telling it there would be late.
            if telling is not None:
                telling.history_ended()
            return session

        try:
            if session_id is None:
                call = functools.partial(
                    agent.new_session, str(cwd), model=model, effort=effort,
                    on_update=on_update)
            else:
                call = functools.partial(
                    agent.load_session, session_id, str(cwd),
                    model=model, effort=effort, on_update=on_update)
            request = _in_thread(ask)
            await asyncio.wait({request}, timeout=self._left(deadline))
            if not request.done():
                raise AgentFailure(
                    HoldReason.LOAD_UNANSWERED, "the opening passed its bound")
            try:
                return request.result()
            except (sakshi_acp.StartRefused, sakshi_acp.Fault) as error:
                # Read before our own close, which closes the connection too.
                reason = (HoldReason.LOAD_UNANSWERED if agent.connection.closed
                          else HoldReason.LOAD_REFUSED)
                raise AgentFailure(reason, str(error)) from error
        except BaseException:
            await _end(agent)
            raise

    def _left(self, deadline: float) -> float:
        return max(0.0, deadline - asyncio.get_running_loop().time())


class _AcpSession:
    """An agent with its one open session.  Satisfies
    ``AgentSessionProtocol``."""

    def __init__(self, agent: sakshi_acp.Agent,
                 session: sakshi_acp.Session) -> None:
        self._agent = agent
        self._session = session
        self._closed = False
        self.session_id: str = session.id

    async def turn(self, prompt: str | list[dict]) -> TurnEnd:
        try:
            result = await _in_thread(
                functools.partial(self._session.prompt, prompt))
        except sakshi_acp.Fault as fault:
            if self.ended():
                raise TurnLost("the agent's connection closed") from fault
            raise TurnFailed(fault.kind, fault.error.get("message")) from fault
        return TurnEnd(result.text, result.stop_reason)

    def cancel(self) -> None:
        # No thread of its own, unlike the other calls: the library only
        # queues the message under a lock.
        try:
            self._session.cancel()
        except sakshi_acp.CancelNotSent:
            pass  # the connection's end tells the turn by itself

    def prompt_updates(self, prompt: str | list[dict]) -> list[dict]:
        blocks = ([{"type": "text", "text": prompt}]
                  if isinstance(prompt, str) else prompt)
        # One id for the whole prompt: with one for each block, a text and its
        # picture would be shown as two messages, and with none two prompts in
        # a row as one.
        message_id = str(uuid.uuid4())
        return [{"sessionUpdate": "user_message_chunk",
                 "messageId": message_id, "content": block}
                for block in blocks]

    async def close(self) -> None:
        if self._closed:
            return
        await _close(self._agent.close)
        self._closed = True

    def ended(self) -> bool:
        # Not the library's own ``ended``, which stays false until its
        # ``close()``, however long ago the agent's pipe ended.
        return self._agent.connection.closed
