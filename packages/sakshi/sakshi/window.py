"""The window's door: the agent's side of the Agent Client Protocol, by which
Zed lists the heads and opens one.

One connection's side of the protocol is a table of its methods, one JSON-RPC
message to a line.  A window is a place in a head's record: the history, what
follows live and several windows on one head are that one thing.  Each place
sends from a task of its own, so nothing here delays the head or another
connection.

A prompt goes to the head with the place it was sent from as its sender, and is
answered after what the record held when its turn ended.  A cancel reaches the
prompts of the place that stands for the head now, and the running turn of a
letter to that head.  The turn is the heads' and not the connection's, so a
connection that ends withdraws nothing.

It reaches the heads through ``WindowHeadsProtocol`` alone and imports nothing
of the client library.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Coroutine, Sequence
from enum import StrEnum
from importlib.metadata import version
from pathlib import Path
from typing import NamedTuple, Protocol

from .session_record import RecordReader
from .stream_door import StreamConnection, StreamDoor, bind_stream_door

WINDOW_SOCKET_NAME = "window.sock"

_PROTOCOL_VERSION = 1

# The protocol reads -32000 as a login that is needed, and Zed then shows its
# login page in place of the message, so no refusal ever has it.
_METHOD_NOT_FOUND = -32601
_INVALID_PARAMS = -32602
_REFUSED = -32603

_NEW_CHAT = (
    "Sakshi begins no chat of its own. Put a head on its list with: "
    "sakshi hold <folder> --runtime <runtime> --model <model> "
    "--effort <effort>. "
    "Then import Sakshi's threads again.")
_NOT_LISTED = "This head is not on Sakshi's list."
_NOT_HELD = "This head is not held. Load it again with: sakshi hold {folder}"
_NOT_HELD_FOR = (
    "This head is not held: {clause}. Load it again with: sakshi hold {folder}")
_STOPPING = "Sakshi is stopping."
_DROPPED = "This chat was closed before it was opened."
_RELEASED = "The head was released."
_IN_HISTORY = "Whether this message reached it is in its history."
_LOST = (
    "The head's agent ended during this turn. What became of the turn is not "
    "known, and it was not sent again.")

#: The update that carries a session's title.  The agent's own is not passed
#: on, since a head's title is Sakshi's.
_TITLE_UPDATE = "session_info_update"

#: A method of the protocol, given a request's id and its parameters.  It gives
#: the answer's result, or ``None`` where a task gives the answer later.
_Method = Callable[[object, dict], Awaitable[dict | None]]


class WindowHead(NamedTuple):
    """One listed head as a window shows it."""

    folder: str
    repository: str
    title: str


class HeadRefusal(StrEnum):
    """Why a head gives no reader, or a prompt to it no stop reason."""

    NOT_LISTED = "not-listed"
    NOT_HELD = "not-held"
    STOPPING = "stopping"
    RELEASED = "released"
    #: The turn failed.
    FAILED = "failed"
    #: The turn's outcome was lost.
    LOST = "lost"


class HeadRefused(Exception):
    """A head that gives no reader, or a prompt that ended with no stop reason,
    for ``refusal``.

    ``words`` are the provider's own of a turn that failed, where the refusal is
    ``FAILED``, and the fixed clause of why the head is not held, where it is
    ``NOT_HELD``, ``None`` where there is no reason.  They are for the window
    alone and stay out of this exception's text, so no traceback ever prints
    them.
    """

    def __init__(self, refusal: HeadRefusal, words: str | None = None) -> None:
        self.refusal = refusal
        self.words = words
        super().__init__(refusal.value)


class WindowHeadsProtocol(Protocol):
    """What a window needs of the heads."""

    def listed(self) -> Sequence[WindowHead]:
        """Every listed head in the list's order, its title as it stands
        now."""

    async def reader(self, folder: str) -> RecordReader:
        """A reader at the beginning of that head's record.  It loads a head
        with no agent and joins a load under way.  Raises ``HeadRefused``.  A
        cancelled call gives up its own wait alone."""

    async def prompt(self, folder: str, blocks: list,
                     sender: object | None, *,
                     window_text: str | None = None) -> str:
        """Hand the blocks to that head as they came, as one turn of this
        sender, and give the turn's stop reason once it has ended.  Raises
        ``HeadRefused``.

        Prompts take their places among the head's acts in the order the calls
        began.  A cancelled call gives up its own wait alone: the turn goes on,
        and one that waits is still handed over."""

    def cancel(self, folder: str, sender: object) -> None:
        """Cancel this sender's prompt to that head, one that waits or one that
        runs, stop the running turn of a letter to it, and nothing else.  It
        returns at once and raises nothing."""


class _Refused(Exception):
    """A request answered with an error, its code and the message Zed shows."""

    def __init__(self, code: int, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def _refused(refused: HeadRefused, folder: str) -> _Refused:
    """A head's refusal of a load in the words and the code of the wire."""
    if refused.refusal is HeadRefusal.NOT_HELD:
        sentence = _NOT_HELD if refused.words is None else _NOT_HELD_FOR
        return _Refused(
            _REFUSED, sentence.format(clause=refused.words, folder=folder))
    if refused.refusal is HeadRefusal.STOPPING:
        return _Refused(_REFUSED, _STOPPING)
    # A released head is off the list by the time it refuses.
    return _Refused(_INVALID_PARAMS, _NOT_LISTED)


def _prompt_refused(refused: HeadRefused, folder: str) -> _Refused:
    """A refusal of a prompt in the words and the code of the wire."""
    if refused.refusal is HeadRefusal.STOPPING:
        return _Refused(_REFUSED, f"{_STOPPING} {_IN_HISTORY}")
    if refused.refusal is HeadRefusal.RELEASED:
        return _Refused(_REFUSED, f"{_RELEASED} {_IN_HISTORY}")
    if refused.refusal is HeadRefusal.FAILED:
        return _Refused(_REFUSED, refused.words)
    if refused.refusal is HeadRefusal.LOST:
        return _Refused(_REFUSED, _LOST)
    return _refused(refused, folder)


class _Place:
    """One load: the watching of one head on one connection, and the sender of
    the prompts sent from it.

    It counts what it has shown of the head's record, so that the answer to a
    prompt can wait for what the record held when the prompt's turn ended.
    """

    def __init__(self, request: object, folder: str) -> None:
        self.request = request
        self.folder = folder
        #: Set as soon as the place is made, with nothing awaited between.
        self.task: asyncio.Task
        #: The load has its answer, a refusal included.
        self.answered = asyncio.Event()
        #: ``None`` until the head has given it.
        self.reader: RecordReader | None = None
        #: How many of the reader's entries are dealt with, those held back
        #: included.
        self.shown = 0
        #: The place was dropped, or its load was refused.
        self.over = False
        # Pulsed at every change of the three above.
        self._changed = asyncio.Event()

    def begin(self, reader: RecordReader) -> None:
        """Keep the reader the head gave."""
        self.reader = reader
        self._wake()

    def count(self) -> None:
        """Count one more entry as dealt with."""
        self.shown += 1
        self._wake()

    def end(self) -> None:
        """Say that nothing more is shown here."""
        self.over = True
        self._wake()

    async def caught_up(self) -> bool:
        """Wait until this place has shown everything the record holds at this
        call, and return ``True``; ``False`` where the place is over first.

        The record is measured in this call's first step where the reader is
        there, and otherwise as soon as it is.
        """
        while self.reader is None:
            if self.over:
                return False
            await self._changed.wait()
        total = self.reader.total()
        while self.shown < total:
            if self.over:
                return False
            await self._changed.wait()
        return True

    def _wake(self) -> None:
        # Set and cleared at once, this wakes everyone who waits now and nobody
        # later.  No wake is lost: a waiter awaits nothing between its look and
        # its wait.
        self._changed.set()
        self._changed.clear()


def _folder_of(params: dict) -> str:
    """The head's folder a request names."""
    folder = params.get("sessionId")
    if not isinstance(folder, str):
        raise _Refused(_INVALID_PARAMS, "invalid params")
    return folder


class _Window:
    """One connection's side of the protocol, from its opening to its end."""

    def __init__(self, heads: WindowHeadsProtocol,
                 connection: StreamConnection) -> None:
        self._heads = heads
        self._connection = connection
        self._group = asyncio.TaskGroup()
        # The place this connection has in each head it watches.
        self._places: dict[str, _Place] = {}
        # The task of every place, one that is no longer among the places
        # included: a refused load leaves them while its task may still wait
        # for the window to take the refusal.  Beside them the task of every
        # prompt.
        self._tasks: set[asyncio.Task] = set()
        # The tasks of the prompts that have no answer yet.
        self._unanswered: set[asyncio.Task] = set()
        self._methods: dict[str, _Method] = {
            "initialize": self._initialize,
            "session/list": self._list,
            "session/load": self._load,
            "session/prompt": self._prompt,
            "session/close": self._close,
            "session/new": self._new,
        }

    async def run(self) -> None:
        """Answer the window until its connection ends.

        The tasks of the places and of the prompts are one group with this, so
        a fault in one ends the connection and is logged, and leaves no chat
        that is silent for good.  The end gives up the waits for the prompts'
        turns and never the turns themselves.  Where the door closes the
        connection, every prompt is answered first.
        """
        async with self._group:
            while (line := await self._connection.read()) is not None:
                try:
                    message = json.loads(line.decode("utf-8"))
                except (ValueError, RecursionError):
                    break
                if not isinstance(message, dict):
                    break
                await self._take(message)
            if self._connection.closing:
                # The heads have stopped, so each load that waited has its
                # refusal and each prompt its outcome, but a load's task may
                # not have had its turn of the loop yet, and a prompt's may
                # still wait for the entries that go out before its answer.
                # The door bounds both waits.
                for place in list(self._places.values()):
                    await place.answered.wait()
                if self._unanswered:
                    await asyncio.wait(set(self._unanswered))
            # Every task, not the standing places' alone: that of a refused
            # load whose window reads nothing would hold the group, and with it
            # the connection, without end.  Nothing answered is lost: a write
            # hands its line over before it first waits, and the connection's
            # end gives what was handed over its time to go out.  A prompt with
            # no answer yet loses its wait alone: its turn is the heads' and
            # goes on.
            for task in list(self._tasks):
                task.cancel()

    # The messages

    async def _take(self, message: dict) -> None:
        """Answer one message.  One with no method is passed over, and one with
        no id is a notification, which is never answered."""
        if "method" not in message:
            return
        if "id" not in message:
            self._notified(message)
            return
        request = message["id"]
        try:
            result = await self._call(request, message)
        except _Refused as refused:
            await self._refuse(request, refused)
        else:
            if result is not None:
                await self._answer(request, result)

    def _notified(self, message: dict) -> None:
        """Act on a cancel for a head this connection watches, and pass over
        every other notification."""
        params = message.get("params")
        if message["method"] != "session/cancel" or not isinstance(
                params, dict):
            return
        folder = params.get("sessionId")
        # A list or an object cannot be looked up.
        if (isinstance(folder, str)
                and (place := self._places.get(folder)) is not None):
            self._heads.cancel(folder, place)

    async def _call(self, request: object, message: dict) -> dict | None:
        name = message["method"]
        # A list or an object cannot be looked up.
        method = self._methods.get(name) if isinstance(name, str) else None
        if method is None:
            raise _Refused(_METHOD_NOT_FOUND, "method not found")
        params = message.get("params")
        if params is None:
            params = {}
        if not isinstance(params, dict):
            raise _Refused(_INVALID_PARAMS, "invalid params")
        return await method(request, params)

    async def _send(self, message: dict) -> None:
        await self._connection.write(
            json.dumps({"jsonrpc": "2.0", **message}).encode("utf-8"))

    async def _answer(self, request: object, result: dict) -> None:
        await self._send({"id": request, "result": result})

    async def _refuse(self, request: object, refused: _Refused) -> None:
        await self._send({"id": request, "error": {
            "code": refused.code, "message": refused.message}})

    async def _update(self, folder: str, update: dict) -> None:
        await self._send({"method": "session/update", "params": {
            "sessionId": folder, "update": update}})

    def _begin(self, work: Coroutine[object, object, None]) -> asyncio.Task:
        """Start a task of this connection, which its end cancels."""
        task = self._group.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    # The methods

    async def _initialize(self, _request: object, _params: dict) -> dict:
        return {
            "protocolVersion": _PROTOCOL_VERSION,
            "agentInfo": {
                "name": "sakshi", "version": version("sakshi")},
            "agentCapabilities": {
                "loadSession": True,
                "promptCapabilities": {
                    "image": True, "embeddedContext": True},
                "sessionCapabilities": {"list": {}, "close": {}},
            },
            "authMethods": [],
        }

    async def _list(self, _request: object, _params: dict) -> dict:
        return {"sessions": [
            {"sessionId": head.folder, "cwd": head.repository,
             "title": head.title}
            for head in self._heads.listed()]}

    async def _load(self, request: object, params: dict) -> None:
        """Begin the place of a head anew.  Its task gives the answer."""
        folder = _folder_of(params)
        await self._drop(folder)
        place = _Place(request, folder)
        self._places[folder] = place
        place.task = self._begin(self._watch(place))

    async def _prompt(self, request: object, params: dict) -> None:
        """Send a prompt from the place that stands for its head now.  Its task
        gives the answer, and the connection reads on meanwhile."""
        folder = _folder_of(params)
        blocks = params.get("prompt")
        if not isinstance(blocks, list):
            raise _Refused(_INVALID_PARAMS, "invalid params")
        # The prompt stands among the head's acts before a cancel, another
        # prompt or an end right behind it is acted on: ``read()`` waits for a
        # task of its own, made after this one, so the loop takes this task's
        # first step, and that of the turn's task the heads make in it, before
        # the wait for the next line can return.  Where ``read()`` returns at
        # once the door is closing, and the prompts are waited for.
        task = self._begin(self._ask(
            request, folder, blocks, self._places.get(folder)))
        self._unanswered.add(task)
        task.add_done_callback(self._unanswered.discard)

    async def _close(self, _request: object, params: dict) -> dict:
        await self._drop(_folder_of(params))
        return {}

    async def _new(self, _request: object, _params: dict) -> dict:
        raise _Refused(_REFUSED, _NEW_CHAT)

    # The prompts

    async def _ask(self, request: object, folder: str, blocks: list,
                   sender: _Place | None) -> None:
        """Hand a prompt to its head and answer it once its turn has ended and
        everything the turn said has been sent."""
        window_text = "\n\n".join(
            block["text"] for block in blocks
            if isinstance(block, dict) and block.get("type") == "text"
            and isinstance(block.get("text"), str)
        )
        outcome: str | _Refused
        try:
            outcome = await self._heads.prompt(
                folder, blocks, sender, window_text=window_text)
        except HeadRefused as refused:
            outcome = _prompt_refused(refused, folder)
        # Nothing is awaited from the turn's return to the first look, so the
        # record is measured as the turn left it.  A place that is over is
        # looked for again, since a new load may have taken it.
        while (place := self._places.get(folder)) is not None:
            if await place.caught_up():
                break
        if isinstance(outcome, _Refused):
            await self._refuse(request, outcome)
        else:
            await self._answer(request, {"stopReason": outcome})

    # The places

    async def _drop(self, folder: str) -> None:
        """End the watching of a head, where there is one.  Nothing of it is
        sent after this but the refusal of a load that has no answer yet."""
        place = self._places.pop(folder, None)
        if place is None:
            return
        place.end()
        place.task.cancel()
        if not place.answered.is_set():
            place.answered.set()
            await self._refuse(place.request, _Refused(_REFUSED, _DROPPED))

    async def _watch(self, place: _Place) -> None:
        """Send a head's history, its title and the load's answer, then what
        follows, without end."""
        try:
            reader = await self._heads.reader(place.folder)
            place.begin(reader)
            # No await since the reader was given, so the head is asked for as
            # it stood then.
            title = self._title_of(place.folder)
        except HeadRefused as refused:
            # Nothing is awaited from here to the refusal's writing, so a drop
            # finds this place answered or does not find it.
            if self._places.get(place.folder) is place:
                del self._places[place.folder]
            place.end()
            place.answered.set()
            await self._refuse(
                place.request, _refused(refused, place.folder))
            return
        for _ in range(reader.held):
            await self._show(place, reader)
        await self._update(
            place.folder, {"sessionUpdate": _TITLE_UPDATE, "title": title})
        # Set with nothing awaited before the answer's writing, so a drop never
        # answers a second time.
        place.answered.set()
        await self._answer(place.request, {})
        while True:
            await self._show(place, reader)

    def _title_of(self, folder: str) -> str:
        for head in self._heads.listed():
            if head.folder == folder:
                return head.title
        raise HeadRefused(HeadRefusal.NOT_LISTED)

    async def _show(self, place: _Place, reader: RecordReader) -> None:
        """Send the reader's next entry, but the agent's own title and what was
        sent from this very place, whose window has drawn it already."""
        update, sender = await reader.next()
        if (update.get("sessionUpdate") != _TITLE_UPDATE
                and sender is not place):
            await self._update(place.folder, update)
        # After the write has returned, so that an answer that waits for this
        # entry goes out behind it.
        place.count()
        # A write returns without giving up the loop while the connection's
        # buffer is not full, so a long history would hold it.
        await asyncio.sleep(0)


def serve_window(directory: Path, heads: WindowHeadsProtocol) -> StreamDoor:
    """Bind the window's socket in the state directory and return its door."""

    async def converse(connection: StreamConnection) -> None:
        await _Window(heads, connection).run()

    return bind_stream_door(directory, WINDOW_SOCKET_NAME, "window", converse)
