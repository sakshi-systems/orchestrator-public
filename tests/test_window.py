"""The window's door: the heads listed with their titles, a load that gives a
head's history, its title, the answer and what follows live, the close of one,
a prompt with its answer after everything its turn said, the cancel that
reaches that chat's prompt alone, the refusals in the reference's words, and a
slow window that holds up nobody.

The clients speak to the real door.  Behind it stands a stand-in for the heads,
or ``HeldHeads`` itself where the titles and the end of a wait are asked."""

from __future__ import annotations

import asyncio
import contextlib
import gc
import json
import shutil
import socket
import tempfile
from importlib.metadata import version
from pathlib import Path
from typing import NamedTuple

import pytest

from sakshi import stream_door
from sakshi.agent_session import NOT_HELD_CLAUSES, HoldReason, TurnFailed
from sakshi.held_list import HeldEntry
from sakshi.session_record import RecordEntry, RecordReader, SessionRecord
from sakshi.team_record import RECORD_NAME
from sakshi.window import (
    WINDOW_SOCKET_NAME,
    HeadRefusal,
    HeadRefused,
    WindowHead,
    WindowHeadsProtocol,
    serve_window,
)
from tests.held_fakes import (
    ENTRY,
    FOLDER,
    LOAD_WAIT,
    PUT,
    TURN,
    WAIT,
    Stand,
    future,
    said,
    settle,
    soon,
    until,
)
from tests.test_held_heads import first_loaded, heads_of, release_of

REPOSITORY = "/work/repo"
TITLE = "someone/01 — razor"
UNLISTED = "/work/repo/.ai-factory/architects/someone/09"

NEW_CHAT = (
    "Sakshi begins no chat of its own. Put a head on its list with: sakshi "
    "hold <folder> --runtime <runtime> --model <model> --effort <effort>. "
    "Then import Sakshi's threads again.")
NOT_LISTED = "This head is not on Sakshi's list."
NOT_HELD = (
    f"This head is not held. Load it again with: sakshi hold {FOLDER}")
NOT_HELD_FOR_REFUSED_LOAD = (
    f"This head is not held: {NOT_HELD_CLAUSES[HoldReason.LOAD_REFUSED]}. "
    f"Load it again with: sakshi hold {FOLDER}")
STOPPING = "Sakshi is stopping."
DROPPED = "This chat was closed before it was opened."
STOP_MET = (
    "Sakshi is stopping. Whether this message reached it is in its history.")
RELEASE_MET = (
    "The head was released. Whether this message reached it is in its "
    "history.")
LOST = (
    "The head's agent ended during this turn. What became of the turn is not "
    "known, and it was not sent again.")
#: What a provider says of a turn that failed.
PROVIDERS = "You have reached the provider's limit"

OWN_TITLE = {"sessionUpdate": "session_info_update", "title": "the agent's"}


@pytest.fixture
def short_dir():
    """A short-lived directory under /tmp; pytest's own paths are long enough
    that the socket's name would not fit."""
    path = Path(tempfile.mkdtemp(dir="/tmp"))
    yield path
    shutil.rmtree(path, ignore_errors=True)


class _Reader:
    """The record's own reader, which counts the entries it has given."""

    def __init__(self, reader: RecordReader) -> None:
        self._reader = reader
        self.held = reader.held
        self.given = 0

    async def next(self) -> RecordEntry:
        entry = await self._reader.next()
        self.given += 1
        return entry

    def total(self) -> int:
        return self._reader.total()


class _Asked(NamedTuple):
    """A prompt the stand-in was handed, whose outcome a test sets."""

    folder: str
    blocks: list
    sender: object | None
    window_text: str | None
    outcome: asyncio.Future


class _Heads:
    """A stand-in for the heads: a record for each folder, a wait and a refusal
    a test can set, every reader it gave, and every prompt and cancel it was
    handed.  It writes no prompt into a record."""

    def __init__(self, *updates: dict) -> None:
        self.record = SessionRecord()
        for update in updates:
            self.record.add(update)
        self.records = {FOLDER: self.record}
        self.readers: list[_Reader] = []
        #: A reader waits for this event while one is set here.
        self.gate: asyncio.Event | None = None
        self.refusal: HeadRefusal | None = None
        self.asked: list[_Asked] = []
        #: The folder and the sender of each cancel.
        self.cancels: list[tuple[str, object]] = []

    def listed(self) -> list[WindowHead]:
        return [WindowHead(folder, REPOSITORY, TITLE)
                for folder in self.records]

    async def reader(self, folder: str) -> _Reader:
        if self.gate is not None:
            await self.gate.wait()
        if self.refusal is not None:
            raise HeadRefused(self.refusal)
        if folder not in self.records:
            raise HeadRefused(HeadRefusal.NOT_LISTED)
        reader = _Reader(self.records[folder].reader(0))
        self.readers.append(reader)
        return reader

    async def prompt(self, folder: str, blocks: list,
                     sender: object | None, *,
                     window_text: str | None = None) -> str:
        outcome = future()
        self.asked.append(_Asked(folder, blocks, sender, window_text, outcome))
        return await outcome

    def cancel(self, folder: str, sender: object) -> None:
        self.cancels.append((folder, sender))


class _Client:
    """One window's end of a connection."""

    def __init__(self, reader: asyncio.StreamReader,
                 writer: asyncio.StreamWriter) -> None:
        self._reader = reader
        self._writer = writer

    async def send_line(self, line: bytes) -> None:
        """Send a line; a door that ends the connection meanwhile is no
        fault."""
        self._writer.write(line)
        with contextlib.suppress(ConnectionError):
            await soon(self._writer.drain())

    async def send(self, message: object) -> None:
        await self.send_line(_line(message))

    async def ask(self, request: object, method: object,
                  params: object = None) -> None:
        """Send a request and read nothing."""
        await self.send(_request(request, method, params))

    async def prompt(self, request: object, text: str,
                     folder: str = FOLDER) -> None:
        """Send a prompt of one text block and read nothing."""
        await self.ask(request, "session/prompt", {
            "sessionId": folder, "prompt": [_text(text)]})

    async def cancel(self, folder: str = FOLDER) -> None:
        """Send the notification of a cancel."""
        await self.send({"jsonrpc": "2.0", "method": "session/cancel",
                         "params": {"sessionId": folder}})

    async def leave(self) -> None:
        """Send nothing more and wait until the door has ended the
        connection."""
        self._writer.write_eof()
        await self.to_the_end()

    async def read(self) -> dict:
        """The next message."""
        return json.loads(await soon(self._reader.readline()))

    async def read_many(self, count: int) -> list[dict]:
        return [await self.read() for _ in range(count)]

    async def opened(self, request: object = 1,
                     folder: str = FOLDER) -> list[dict]:
        """Load a head and give every message up to the answer, which is the
        last."""
        await self.ask(request, "session/load", {"sessionId": folder})
        messages = [await self.read()]
        while "id" not in messages[-1]:
            messages.append(await self.read())
        return messages

    async def sees_nothing_more(self) -> None:
        """The answer of a list asked for now is the next message, so nothing
        was sent before it."""
        await self.ask("the list", "session/list")
        message = await self.read()
        assert message["id"] == "the list"
        assert "sessions" in message["result"]

    async def to_the_end(self) -> list[dict]:
        """The messages until the connection's end, which is an empty read or a
        ``ConnectionError``."""
        messages = []
        with contextlib.suppress(ConnectionError):
            while line := await soon(self._reader.readline()):
                messages.append(json.loads(line))
        return messages


def _line(message: object) -> bytes:
    return json.dumps(message).encode() + b"\n"


def _request(request: object, method: object, params: object = None) -> dict:
    message = {"jsonrpc": "2.0", "id": request, "method": method}
    if params is not None:
        message["params"] = params
    return message


def _load_line(request: object, folder: str) -> bytes:
    return _line(_request(request, "session/load", {"sessionId": folder}))


def _text(text: str) -> dict:
    """The block of a text in a prompt."""
    return {"type": "text", "text": text}


def _content(message: dict) -> object:
    """What an update shows, without its id, which the stand-in numbers."""
    return message["params"]["update"]["content"]


def _update(update: dict, folder: str = FOLDER) -> dict:
    """The notification an update goes out in."""
    return {"jsonrpc": "2.0", "method": "session/update",
            "params": {"sessionId": folder, "update": update}}


def _title(title: str = TITLE, folder: str = FOLDER) -> dict:
    return _update(
        {"sessionUpdate": "session_info_update", "title": title}, folder)


def _answer(request: object, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": request, "result": result}


def _stopped(request: object, reason: str = "end_turn") -> dict:
    """The answer to a prompt whose turn ended for this reason."""
    return _answer(request, {"stopReason": reason})


def _error(request: object, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": request,
            "error": {"code": code, "message": message}}


def _long_history() -> list[dict]:
    """4 MiB in 256 entries: past what a client that must not read, or one that
    reads ahead by itself, can take with the buffers of the socket and the
    door."""
    return [{"sessionUpdate": "agent_message_chunk", "messageId": f"long-{n}",
             "content": {"type": "text", "text": "x" * (16 * 1024)}}
            for n in range(256)]


@contextlib.asynccontextmanager
async def _serving(directory: Path, heads: WindowHeadsProtocol):
    """The window's door with the task of its ``serve()``, both acts done at
    the end."""
    door = serve_window(directory, heads)
    task = asyncio.create_task(door.serve())
    try:
        yield door, task
    finally:
        door.aclose()
        door.close_connections()
        await soon(task)


@contextlib.asynccontextmanager
async def _connected(directory: Path):
    reader, writer = await soon(asyncio.open_unix_connection(
        str(directory / WINDOW_SOCKET_NAME)))
    try:
        yield _Client(reader, writer)
    finally:
        writer.close()
        with contextlib.suppress(ConnectionError):
            await soon(writer.wait_closed())


@contextlib.contextmanager
def _never_reading(directory: Path):
    """A client that must not read: a plain socket, since an asyncio client
    reads ahead by itself."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.connect(str(directory / WINDOW_SOCKET_NAME))
        yield client


async def _held_up(heads: _Heads) -> _Reader:
    """Wait until the first reader has given something and gives no more, its
    window taking nothing."""
    async with asyncio.timeout(WAIT):
        while True:
            before = heads.readers[0].given if heads.readers else 0
            await settle()
            if before > 0 and heads.readers[0].given == before:
                return heads.readers[0]


def test_initialize_names_what_zed_needs(short_dir: Path) -> None:

    async def main() -> None:
        async with (_serving(short_dir, _Heads()),
                    _connected(short_dir) as client):
            await client.ask(0, "initialize", {"protocolVersion": 1})
            message = await client.read()
            assert message["id"] == 0
            result = message["result"]
            assert result["protocolVersion"] == 1
            assert result["agentInfo"] == {
                "name": "sakshi", "version": version("sakshi")}
            assert result["agentCapabilities"]["loadSession"] is True
            assert result["agentCapabilities"]["sessionCapabilities"] == {
                "list": {}, "close": {}}
            assert result["agentCapabilities"]["promptCapabilities"] == {
                "image": True, "embeddedContext": True}
            assert result["authMethods"] == []

    asyncio.run(main())


def test_a_load_gives_the_history_the_title_the_answer_and_what_follows(
        short_dir: Path) -> None:
    history = [said("one"), said("two")]

    async def main() -> None:
        heads = _Heads(*history)
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as client):
            assert await client.opened(7) == [
                *map(_update, history), _title(), _answer(7, {})]

            heads.record.add(said("three"))
            assert await client.read() == _update(said("three"))
            await client.sees_nothing_more()

    asyncio.run(main())


def test_an_entry_added_in_the_middle_of_the_history_comes_once(
        short_dir: Path) -> None:
    history = _long_history()

    async def main() -> None:
        heads = _Heads(*history)
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as client):
            await client.ask(1, "session/load", {"sessionId": FOLDER})
            assert await client.read() == _update(history[0])
            [reader] = heads.readers
            assert reader.given < reader.held
            heads.record.add(said("meanwhile"))

            assert await client.read_many(len(history) - 1) == [
                *map(_update, history[1:])]
            assert await client.read_many(3) == [
                _title(), _answer(1, {}), _update(said("meanwhile"))]
            await client.sees_nothing_more()

    asyncio.run(main())


def test_the_agents_own_title_is_not_sent(short_dir: Path) -> None:

    async def main() -> None:
        heads = _Heads(said("one"), OWN_TITLE, said("two"))
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as client):
            assert await client.opened() == [
                _update(said("one")), _update(said("two")), _title(),
                _answer(1, {})]

            heads.record.add(OWN_TITLE)
            heads.record.add(said("three"))
            assert await client.read() == _update(said("three"))
            await client.sees_nothing_more()

    asyncio.run(main())


def test_two_connections_on_one_head_both_get_everything(
        short_dir: Path) -> None:

    async def main() -> None:
        heads = _Heads(said("one"))
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as first,
                    _connected(short_dir) as second):
            whole = [_update(said("one")), _title(), _answer(1, {})]
            assert await first.opened() == whole
            assert await second.opened() == whole

            heads.record.add(said("two"))
            assert await first.read() == _update(said("two"))
            assert await second.read() == _update(said("two"))

    asyncio.run(main())


def test_a_window_that_never_reads_delays_nobody(short_dir: Path) -> None:
    history = _long_history()

    async def main() -> None:
        heads = _Heads(*history)
        async with _serving(short_dir, heads):
            with _never_reading(short_dir) as slow:
                slow.sendall(_load_line(1, FOLDER))
                await until(lambda: heads.readers)
                async with _connected(short_dir) as client:
                    assert await client.opened(2) == [
                        *map(_update, history), _title(), _answer(2, {})]
                    heads.record.add(said("live"))
                    assert await client.read() == _update(said("live"))
                slowest = heads.readers[0]
                assert slowest.given < slowest.held

    asyncio.run(main())


def test_a_refused_load_does_not_keep_a_connection_nobody_reads(
        short_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stream_door, "CLOSE_SECONDS", 0.05)

    async def main() -> None:
        heads = _Heads(*_long_history())
        async with _serving(short_dir, heads):
            with _never_reading(short_dir) as client:
                client.sendall(_load_line(1, FOLDER))
                await _held_up(heads)
                client.sendall(_load_line(2, UNLISTED))
                # The refusal waits in its write by now.
                await settle()
                client.sendall(b"not json\n")

                # The end is seen without reading: a send fails at it.
                client.setblocking(False)
                async with asyncio.timeout(WAIT):
                    while True:
                        try:
                            client.send(b" ")
                        except BlockingIOError:
                            pass
                        except ConnectionError:
                            break
                        await asyncio.sleep(0.01)

    asyncio.run(main())


def test_a_long_history_leaves_the_loop_free(short_dir: Path) -> None:
    history = [said(str(n)) for n in range(300)]

    async def main() -> None:
        steps = 0

        async def count() -> None:
            nonlocal steps
            while True:
                steps += 1
                await asyncio.sleep(0)

        async with (_serving(short_dir, _Heads(*history)),
                    _connected(short_dir) as client):
            counting = asyncio.create_task(count())
            messages = await client.opened()
            counted = steps
            counting.cancel()
            assert len(messages) == len(history) + 2
            assert counted >= len(history)

    asyncio.run(main())


def test_a_close_ends_the_sending_and_a_load_after_it_begins_anew(
        short_dir: Path) -> None:

    async def main() -> None:
        heads = _Heads(said("one"))
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as client):
            await client.opened()
            await client.ask(2, "session/close", {"sessionId": FOLDER})
            assert await client.read() == _answer(2, {})
            heads.record.add(said("unseen"))
            await client.sees_nothing_more()

            assert await client.opened(3) == [
                _update(said("one")), _update(said("unseen")), _title(),
                _answer(3, {})]
            heads.record.add(said("live"))
            assert await client.read() == _update(said("live"))
            await client.sees_nothing_more()

    asyncio.run(main())


def test_a_second_load_takes_the_place_of_the_first(short_dir: Path) -> None:

    async def main() -> None:
        heads = _Heads(said("one"))
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as client):
            await client.opened(1)
            assert await client.opened(2) == [
                _update(said("one")), _title(), _answer(2, {})]
            heads.record.add(said("live"))
            assert await client.read() == _update(said("live"))
            await client.sees_nothing_more()

    asyncio.run(main())


def test_a_close_of_a_head_not_watched_is_answered(short_dir: Path) -> None:

    async def main() -> None:
        async with (_serving(short_dir, _Heads()),
                    _connected(short_dir) as client):
            await client.ask(1, "session/close", {"sessionId": FOLDER})
            assert await client.read() == _answer(1, {})

    asyncio.run(main())


def test_a_load_that_waits_when_its_close_comes_is_answered(
        short_dir: Path) -> None:

    async def main() -> None:
        heads = _Heads(said("one"))
        heads.gate = asyncio.Event()
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as client):
            await client.ask(1, "session/load", {"sessionId": FOLDER})
            await client.sees_nothing_more()

            await client.ask(2, "session/close", {"sessionId": FOLDER})
            assert await client.read() == _error(1, -32603, DROPPED)
            assert await client.read() == _answer(2, {})
            heads.gate.set()
            await client.sees_nothing_more()

    asyncio.run(main())


@pytest.mark.parametrize("method, params, code, message", [
    ("session/new", {"cwd": REPOSITORY, "mcpServers": []}, -32603, NEW_CHAT),
    ("session/fork", {}, -32601, "method not found"),
    (["session/list"], {}, -32601, "method not found"),
    ("session/prompt", {"sessionId": FOLDER, "prompt": "hello"}, -32602,
     "invalid params"),
    ("session/prompt", {"sessionId": FOLDER}, -32602, "invalid params"),
    ("session/prompt", {"prompt": []}, -32602, "invalid params"),
    ("session/load", {"cwd": REPOSITORY}, -32602, "invalid params"),
    ("session/load", None, -32602, "invalid params"),
    ("session/load", [FOLDER], -32602, "invalid params"),
])
def test_a_request_is_refused(
        short_dir: Path, method: object, params: object, code: int,
        message: str) -> None:

    async def main() -> None:
        async with (_serving(short_dir, _Heads()),
                    _connected(short_dir) as client):
            await client.ask(1, method, params)
            assert await client.read() == _error(1, code, message)
            await client.sees_nothing_more()

    asyncio.run(main())


@pytest.mark.parametrize("message", [
    {"jsonrpc": "2.0", "method": "session/cancel",
     "params": {"sessionId": UNLISTED}},
    {"jsonrpc": "2.0", "method": "session/cancel"},
    {"jsonrpc": "2.0", "method": "session/other",
     "params": {"sessionId": FOLDER}},
    {"jsonrpc": "2.0", "id": 5, "result": {}},
], ids=["a-cancel-of-a-head-not-watched", "a-cancel-with-no-params",
        "another-notification", "no-method"])
def test_a_message_that_is_no_request_is_passed_over(
        short_dir: Path, message: dict) -> None:

    async def main() -> None:
        heads = _Heads()
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as client):
            await client.opened()
            await client.send(message)
            await client.sees_nothing_more()
            assert heads.cancels == []

    asyncio.run(main())


@pytest.mark.parametrize("line", [b"not json\n", b"[1]\n"],
                         ids=["not-json", "a-list"])
def test_a_line_that_is_no_object_ends_the_connection(
        short_dir: Path, line: bytes) -> None:

    async def main() -> None:
        async with (_serving(short_dir, _Heads()),
                    _connected(short_dir) as client):
            await client.send_line(line)
            assert await client.to_the_end() == []

    asyncio.run(main())


def test_a_load_the_stop_met_has_its_refusal_before_the_end(
        short_dir: Path) -> None:

    async def main() -> None:
        heads = _Heads()
        heads.gate = asyncio.Event()
        async with (_serving(short_dir, heads) as (door, task),
                    _connected(short_dir) as client):
            await client.ask(1, "session/load", {"sessionId": FOLDER})
            await client.sees_nothing_more()

            # In one step, so the load has had no turn of the loop between.
            heads.refusal = HeadRefusal.STOPPING
            heads.gate.set()
            door.aclose()
            door.close_connections()

            assert await client.to_the_end() == [_error(1, -32603, STOPPING)]
            await soon(task)

    asyncio.run(main())


def test_the_answer_of_a_prompt_comes_after_its_last_entry_read_slowly(
        short_dir: Path) -> None:
    told = _long_history()

    async def main() -> None:
        heads = _Heads()
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as client):
            await client.opened(1)
            await client.prompt(2, "hello")
            await until(lambda: heads.asked)

            for update in told:
                heads.record.add(update)
            heads.asked[0].outcome.set_result("end_turn")
            reader = await _held_up(heads)
            assert reader.given < len(told)

            assert await client.read_many(len(told)) == [*map(_update, told)]
            assert await client.read() == _stopped(2)

    asyncio.run(main())


def test_the_head_is_given_the_blocks_as_they_came_and_the_chat_as_sender(
        short_dir: Path) -> None:
    blocks = [
        _text("  [sakshi]\nlook "),
        {"type": "image", "mimeType": "image/png", "data": "aGVsbG8="},
        {"type": "resource", "resource": {
            "uri": "file:///work/repo/a.py", "text": "a = 1"}},
        {"type": "resource_link", "name": "notes.md",
         "uri": "file:///work/repo/notes.md"},
        _text("\tagain\n"),
        {"type": "text", "text": 42},
        None,
    ]

    async def main() -> None:
        heads = _Heads()
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as client):
            await client.opened(1)
            await client.ask(2, "session/prompt", {
                "sessionId": FOLDER, "prompt": blocks})
            await client.prompt(3, "again")
            await client.sees_nothing_more()
            await client.opened(4)
            await client.prompt(5, "anew")
            await client.cancel()
            await client.sees_nothing_more()

            first, second, third = heads.asked
            assert (first.folder, first.blocks) == (FOLDER, blocks)
            assert first.window_text == "  [sakshi]\nlook \n\n\tagain\n"
            assert first.sender is not None
            assert second.sender is first.sender
            assert third.sender is not None
            assert third.sender is not first.sender
            [(folder, sender)] = heads.cancels
            assert folder == FOLDER
            assert sender is third.sender
            await client.leave()

    asyncio.run(main())


def test_an_attachment_only_prompt_without_a_chat_has_empty_window_text(
        short_dir: Path) -> None:
    async def main() -> None:
        heads = _Heads()
        blocks = [{"type": "image", "mimeType": "image/png", "data": "AAAA"}]
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as client):
            await client.ask(1, "session/prompt", {
                "sessionId": FOLDER, "prompt": blocks})
            await client.sees_nothing_more()
            [asked] = heads.asked
            assert asked.blocks == blocks
            assert asked.sender is None
            assert asked.window_text == ""
            asked.outcome.set_result("end_turn")
            assert await client.read() == _stopped(1)

    asyncio.run(main())


def test_an_entry_is_held_back_from_the_chat_that_sent_it_alone(
        short_dir: Path) -> None:

    async def main() -> None:
        heads = _Heads()
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as client):
            await client.opened(1)
            await client.prompt(2, "his")
            await client.sees_nothing_more()
            [asked] = heads.asked
            heads.record.add(said("his"), asked.sender)
            heads.record.add(said("another's"), object())
            heads.record.add(said("the agent's"))
            assert await client.read_many(2) == [
                _update(said("another's")), _update(said("the agent's"))]
            asked.outcome.set_result("end_turn")
            assert await client.read() == _stopped(2)

            await client.ask(3, "session/close", {"sessionId": FOLDER})
            assert await client.read() == _answer(3, {})
            assert await client.opened(4) == [
                _update(said("his")), _update(said("another's")),
                _update(said("the agent's")), _title(), _answer(4, {})]

    asyncio.run(main())


def test_a_chat_closed_meanwhile_gets_its_answer_and_nothing_more(
        short_dir: Path) -> None:

    async def main() -> None:
        heads = _Heads()
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as client):
            await client.opened(1)
            await client.prompt(2, "hello")
            await until(lambda: heads.asked)
            heads.record.add(said("before"))
            assert await client.read() == _update(said("before"))
            await client.ask(3, "session/close", {"sessionId": FOLDER})
            assert await client.read() == _answer(3, {})

            heads.record.add(said("after"))
            await client.sees_nothing_more()
            heads.asked[0].outcome.set_result("end_turn")
            assert await client.read() == _stopped(2)
            await client.sees_nothing_more()

    asyncio.run(main())


def test_a_prompt_the_stop_met_has_its_refusal_before_the_end(
        short_dir: Path) -> None:

    async def main() -> None:
        heads = _Heads()
        async with (_serving(short_dir, heads) as (door, task),
                    _connected(short_dir) as client):
            await client.opened(1)
            await client.prompt(2, "hello")
            await client.sees_nothing_more()

            # In one step, so the prompt has had no turn of the loop between.
            heads.asked[0].outcome.set_exception(
                HeadRefused(HeadRefusal.STOPPING))
            door.aclose()
            door.close_connections()

            assert await client.to_the_end() == [_error(2, -32603, STOP_MET)]
            await soon(task)

    asyncio.run(main())


# Over the heads themselves, whose titles, waits and turns are their own.  A
# prompt stands in the gate once the connection that sent it has been answered
# a later request.


def test_the_list_gives_each_heads_folder_repository_and_title(
        short_dir: Path, tmp_path: Path) -> None:
    repository = tmp_path / "repo"
    architects = repository / ".ai-factory" / "architects"
    records = {
        "amy": json.dumps({"heads": [
            {"folder": "01", "roles": ["razor", "navigator"]}]}),
        "joe": None,
        "zed": "{",
    }
    for owner, text in records.items():
        (architects / owner).mkdir(parents=True)
        if text is not None:
            (architects / owner / RECORD_NAME).write_text(
                text, encoding="utf-8")
    folders = {owner: f"{architects}/{owner}/01" for owner in records}

    async def main() -> None:
        stand = Stand(tmp_path, *(
            HeldEntry(folder, "claude", f"session-{owner}", "opus", "high",
                      False, PUT)
            for owner, folder in folders.items()))
        async with (_serving(short_dir, heads_of(stand)),
                    _connected(short_dir) as client):
            await client.ask(1, "session/list", {})
            assert await client.read() == _answer(1, {"sessions": [
                {"sessionId": folders[owner], "cwd": str(repository),
                 "title": title}
                for owner, title in [("amy", "amy/01 — razor, navigator"),
                                     ("joe", "joe/01"), ("zed", "zed/01")]]})

    asyncio.run(main())


def test_a_head_not_listed_and_one_not_held_refuse_a_load(
        short_dir: Path, tmp_path: Path) -> None:

    async def main() -> None:
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as client):
            assert await client.opened(1, UNLISTED) == [
                _error(1, -32602, NOT_LISTED)]
            assert await client.opened(2, "no head's folder") == [
                _error(2, -32602, NOT_LISTED)]
            # The listed head is loaded by the chat, and that load fails.
            for request, failure, message in (
                    (3, HoldReason.LOAD_REFUSED, NOT_HELD_FOR_REFUSED_LOAD),
                    (4, ValueError("no clause"), NOT_HELD)):
                stand.opener.failures = [failure]
                await client.ask(
                    request, "session/load", {"sessionId": FOLDER})
                await client.sees_nothing_more()
                await stand.clock.advance(LOAD_WAIT)
                assert await client.read() == _error(request, -32603, message)
            await soon(heads.stop())

    asyncio.run(main())


@pytest.mark.parametrize("by, code, message", [
    ("stop", -32603, STOPPING),
    ("release", -32602, NOT_LISTED),
])
def test_a_load_that_waits_is_refused_by_what_cuts_the_wait(
        short_dir: Path, tmp_path: Path, by: str, code: int,
        message: str) -> None:

    async def main() -> None:
        heads = heads_of(Stand(tmp_path, ENTRY))
        heads.begin_load(FOLDER)
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as client):
            await client.ask(1, "session/load", {"sessionId": FOLDER})
            await client.ask(2, "session/list")
            assert (await client.read())["id"] == 2

            if by == "stop":
                await soon(heads.stop())
            else:
                await soon(heads.release(release_of(FOLDER)))
            assert await client.read() == _error(1, code, message)
            await soon(heads.stop())

    asyncio.run(main())


def test_his_own_prompt_reaches_the_other_window_and_not_his(
        short_dir: Path, tmp_path: Path) -> None:

    async def main() -> None:
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        await first_loaded(stand, heads)
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as his,
                    _connected(short_dir) as other):
            await his.opened(1)
            await other.opened(1)

            await his.prompt(2, "hello")
            assert _content(await other.read()) == _text("hello")
            assert await his.read() == _stopped(2)
            await soon(heads.stop())

    asyncio.run(main())


def test_a_chat_closed_and_opened_again_shows_what_he_sent_before(
        short_dir: Path, tmp_path: Path) -> None:

    async def main() -> None:
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        session.blocked |= {"one", "two"}
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as client):
            await client.opened(1)
            await client.prompt(2, "one")
            await client.prompt(3, "two")
            await client.sees_nothing_more()
            await until(lambda: session.texts == ["one"])

            await client.ask(4, "session/close", {"sessionId": FOLDER})
            assert await client.read() == _answer(4, {})
            shown, *rest = await client.opened(5)
            assert _content(shown) == _text("one")
            assert rest == [_title("someone/01"), _answer(5, {})]

            # The chat opened anew has no prompt of its own.
            await client.cancel()
            await client.sees_nothing_more()
            assert session.cancels == 0

            session.updates.add(said("the end of one"))
            session.release_turn()
            assert await client.read() == _update(said("the end of one"))
            # The next act may begin before the turn's caller has its outcome.
            after = await client.read_many(2)
            assert _stopped(2) in after
            [prompt] = [message for message in after if "id" not in message]
            assert _content(prompt) == _text("two")

            session.release_turn()
            assert await client.read() == _stopped(3)
            await soon(heads.stop())

    asyncio.run(main())


def test_the_prompts_of_two_windows_are_handed_over_as_they_came(
        short_dir: Path, tmp_path: Path) -> None:

    async def main() -> None:
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        session.blocked.add("one")
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as first,
                    _connected(short_dir) as second):
            await first.opened(1)
            await second.opened(1)

            await first.prompt(2, "one")
            await first.sees_nothing_more()
            assert _content(await second.read()) == _text("one")
            await second.prompt(2, "two")
            await second.sees_nothing_more()
            await first.prompt(3, "three")
            await first.sees_nothing_more()
            assert session.texts == ["one"]

            session.release_turn()
            await until(lambda: len(session.texts) == 3)
            assert session.texts == ["one", "two", "three"]
            await soon(heads.stop())

    asyncio.run(main())


def test_a_cancel_reaches_his_own_prompt_alone(
        short_dir: Path, tmp_path: Path) -> None:

    async def main() -> None:
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        session.blocked |= {"one", "three"}
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as his,
                    _connected(short_dir) as other):
            await his.opened(1)
            await other.opened(1)

            # His waiting prompt is taken out, and the other window's runs on.
            await other.prompt(2, "one")
            assert _content(await his.read()) == _text("one")
            await his.prompt(2, "two")
            await his.sees_nothing_more()
            await his.cancel()
            assert await his.read() == _stopped(2, "cancelled")
            assert session.cancels == 0
            session.release_turn()
            assert await other.read() == _stopped(2)

            # His running one is stopped by his cancel and by no other.
            await his.prompt(3, "three")
            assert _content(await other.read()) == _text("three")
            await other.cancel()
            await other.sees_nothing_more()
            assert session.cancels == 0
            await his.cancel()
            assert await his.read() == _stopped(3, "cancelled")
            assert session.cancels == 1
            assert session.texts == ["one", "three"]
            await soon(heads.stop())

    asyncio.run(main())


def test_a_connection_that_ends_withdraws_no_prompt(
        short_dir: Path, tmp_path: Path) -> None:

    async def main() -> None:
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        session.blocked.add("one")
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as client):
            await client.opened(1)
            await client.prompt(2, "one")
            await client.prompt(3, "two")
            await client.sees_nothing_more()

            await client.leave()
            assert session.texts == ["one"]
            assert session.cancels == 0
            session.release_turn()
            await until(lambda: session.texts == ["one", "two"])
            await soon(heads.stop())

    asyncio.run(main())


def test_a_head_not_listed_and_one_not_held_refuse_a_prompt(
        short_dir: Path, tmp_path: Path) -> None:

    async def main() -> None:
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as client):
            await client.prompt(1, "hello", UNLISTED)
            assert await client.read() == _error(1, -32602, NOT_LISTED)
            # The listed head is loaded by the prompt, and that load fails.
            for request, failure, message in (
                    (2, HoldReason.LOAD_REFUSED, NOT_HELD_FOR_REFUSED_LOAD),
                    (3, ValueError("no clause"), NOT_HELD)):
                stand.opener.failures = [failure]
                await client.prompt(request, "hello")
                await client.sees_nothing_more()
                await stand.clock.advance(LOAD_WAIT)
                assert await client.read() == _error(request, -32603, message)
            await soon(heads.stop())

    asyncio.run(main())


def test_a_turn_that_failed_is_refused_in_the_providers_words(
        short_dir: Path, tmp_path: Path) -> None:

    async def main() -> None:
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        session.blocked.add("hello")
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as client):
            await client.opened(1)
            await client.prompt(2, "hello")
            await until(lambda: session.texts)

            session.updates.add(said("so far"))
            session.release_turn(TurnFailed("quota", PROVIDERS))
            assert await client.read() == _update(said("so far"))
            assert await client.read() == _error(2, -32603, PROVIDERS)
            await soon(heads.stop())

    asyncio.run(main())


def test_a_turn_that_was_lost_is_refused_as_unknown(
        short_dir: Path, tmp_path: Path) -> None:

    async def main() -> None:
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        session.blocked.add("hello")
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as client):
            await client.opened(1)
            await client.prompt(2, "hello")
            await until(lambda: session.texts)

            session.end()
            assert await client.read() == _error(2, -32603, LOST)
            await soon(heads.stop())

    asyncio.run(main())


@pytest.mark.parametrize("by, message", [
    ("stop", STOP_MET),
    ("release", RELEASE_MET),
])
def test_a_prompt_is_refused_by_what_met_it(
        short_dir: Path, tmp_path: Path, by: str, message: str) -> None:

    async def main() -> None:
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        session.blocked.add("one")
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as client):
            await client.opened(1)
            await client.prompt(2, "one")
            await client.prompt(3, "two")
            await client.sees_nothing_more()

            ending = asyncio.create_task(
                heads.stop() if by == "stop"
                else heads.release(release_of(FOLDER)))
            # The one that waits at once, the one that runs at the bound.
            assert await client.read() == _error(3, -32603, message)
            await client.sees_nothing_more()
            await stand.clock.advance(TURN)
            assert await client.read() == _error(2, -32603, message)
            await soon(ending)
            assert session.texts == ["one"]
            await soon(heads.stop())

    asyncio.run(main())


@pytest.mark.parametrize("leaves", [False, True], ids=["there", "gone"])
def test_the_providers_words_are_never_printed(
        short_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str],
        caplog: pytest.LogCaptureFixture, leaves: bool) -> None:

    async def main() -> None:
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        session.blocked.add("hello")
        async with (_serving(short_dir, heads),
                    _connected(short_dir) as client):
            await client.opened(1)
            await client.prompt(2, "hello")
            await until(lambda: session.texts)

            if leaves:
                await client.leave()
            session.release_turn(TurnFailed("other", PROVIDERS))
            if not leaves:
                assert await client.read() == _error(2, -32603, PROVIDERS)
            await settle()
            await soon(heads.stop())

    asyncio.run(main())
    # A failure nobody read is reported once it is collected.
    gc.collect()
    printed = capsys.readouterr()
    assert PROVIDERS not in printed.out + printed.err
    assert PROVIDERS not in caplog.text
