"""The heads' door: the form of a request, one line in and one answer or none
out, and the client's strictness about what comes back."""

from __future__ import annotations

import asyncio
import contextlib
import json
import shutil
import socket
import tempfile
from pathlib import Path

import pytest

from sakshi.heads_door import (
    HEADS_SOCKET_NAME,
    HeadsAnswer,
    HeadsDoorUnavailable,
    HeadsRefusal,
    HeadsRefused,
    HeadsRequest,
    HeadsUnanswered,
    ask_heads,
    parse_heads_request,
    serve_heads,
)

#: The bound of every wait, so a fault fails a test and never hangs it.
WAIT = 5.0
FOLDER = "/work/repo/.ai-factory/architects/someone/01"
HOLD: dict[str, object] = {"command": "hold", "folder": FOLDER}
RELEASE: dict[str, object] = {"command": "release", "folder": FOLDER}
RUNTIMES = ("claude", "other")
INVALID_LINE = b'{"accepted": false, "refusal": "invalid-request"}\n'


@pytest.fixture
def short_dir():
    """A short-lived directory under /tmp; pytest's own paths are long enough
    that the socket's name would not fit."""
    path = Path(tempfile.mkdtemp(dir="/tmp"))
    yield path
    shutil.rmtree(path, ignore_errors=True)


class _Handler:
    """Records each request and returns or raises what the test sets."""

    def __init__(self, outcome: HeadsAnswer | Exception = HeadsAnswer(
            None, "session-1")) -> None:
        self.outcome = outcome
        self.calls: list[tuple[str, HeadsRequest]] = []

    async def hold(self, request: HeadsRequest) -> HeadsAnswer:
        return self._answer("hold", request)

    async def release(self, request: HeadsRequest) -> HeadsAnswer:
        return self._answer("release", request)

    def _answer(self, method: str, request: HeadsRequest) -> HeadsAnswer:
        self.calls.append((method, request))
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


@contextlib.asynccontextmanager
async def _serving(directory: Path, handler: _Handler):
    door = serve_heads(directory, handler, RUNTIMES)
    task = asyncio.create_task(door.serve())
    try:
        yield
    finally:
        door.aclose()
        await asyncio.wait_for(task, WAIT)


@contextlib.asynccontextmanager
async def _replying(directory: Path, reply: bytes):
    """A server at the socket's name that answers with fixed bytes, or closes
    with none."""

    async def answer(reader: asyncio.StreamReader,
                     writer: asyncio.StreamWriter) -> None:
        await reader.readline()
        writer.write(reply)
        await writer.drain()
        writer.close()

    server = await asyncio.start_unix_server(
        answer, path=str(directory / HEADS_SOCKET_NAME))
    try:
        yield
    finally:
        server.close()
        await asyncio.wait_for(server.wait_closed(), WAIT)


def _raw_exchange(directory: Path, payload: bytes) -> bytes:
    """Send the bytes as they are and read to the connection's close."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(WAIT)
        client.connect(str(directory / HEADS_SOCKET_NAME))
        try:
            client.sendall(payload)
        except OSError:
            pass  # a line past the limit may be answered before it is sent
        received = bytearray()
        try:
            while chunk := client.recv(4096):
                received += chunk
        except ConnectionResetError:
            pass
        return bytes(received)


async def _sent(directory: Path, payload: bytes) -> bytes:
    return await asyncio.wait_for(
        asyncio.to_thread(_raw_exchange, directory, payload), WAIT)


async def _asked(directory: Path,
                 fields: dict[str, object]) -> HeadsAnswer:
    return await asyncio.wait_for(
        asyncio.to_thread(ask_heads, directory, fields), WAIT)


def _line(fields: object) -> bytes:
    return json.dumps(fields).encode() + b"\n"


@pytest.mark.parametrize("fields, request_read", [
    (HOLD, HeadsRequest("hold", FOLDER, None, None, None, None, False)),
    ({**HOLD, "model": "opus", "effort": "high", "session": "session-1"},
     HeadsRequest("hold", FOLDER, None, "opus", "high", "session-1", False)),
    ({**HOLD, "runtime": "claude"},
     HeadsRequest("hold", FOLDER, "claude", None, None, None, False)),
    ({**HOLD, "model": "opus"},
     HeadsRequest("hold", FOLDER, None, "opus", None, None, False)),
    ({**HOLD, "new": True},
     HeadsRequest("hold", FOLDER, None, None, None, None, True)),
    ({**HOLD, "roles": ["architect"]},
     HeadsRequest("hold", FOLDER, None, None, None, None, False,
                  roles=("architect",))),
    ({**HOLD, "roles": ["razor", "navigator"]},
     HeadsRequest("hold", FOLDER, None, None, None, None, False,
                  roles=("razor", "navigator"))),
    (RELEASE, HeadsRequest("release", FOLDER, None, None, None, None, False)),
    # Whether a string is a head's folder is not the form's to say.
    ({"command": "hold", "folder": "relative"},
     HeadsRequest("hold", "relative", None, None, None, None, False)),
])
def test_a_request_of_the_form_is_read(
        fields: dict[str, object], request_read: HeadsRequest) -> None:
    assert parse_heads_request(fields, RUNTIMES) == request_read


@pytest.mark.parametrize("fields", [
    {},
    {"folder": FOLDER},
    {"command": "hold"},
    {**HOLD, "other": 1},
    {**HOLD, "command": "stop"},
    {**HOLD, "command": 1},
    {**HOLD, "command": ["hold"]},
    {**HOLD, "command": None},
    {**HOLD, "folder": 1},
    {**HOLD, "folder": None},
    {**HOLD, "folder": [FOLDER]},
    {**HOLD, "runtime": "unknown"},
    {**HOLD, "runtime": ""},
    {**HOLD, "runtime": None},
    {**HOLD, "runtime": 1},
    {**HOLD, "runtime": ["claude"]},
    {**HOLD, "model": ""},
    {**HOLD, "model": None},
    {**HOLD, "model": 1},
    {**HOLD, "effort": ""},
    {**HOLD, "effort": None},
    {**HOLD, "effort": ["high"]},
    {**HOLD, "session": ""},
    {**HOLD, "session": None},
    {**HOLD, "session": 7},
    {**HOLD, "new": False},
    {**HOLD, "new": 1},
    {**HOLD, "new": "true"},
    {**HOLD, "new": None},
    {**HOLD, "new": True, "session": "session-1"},
    {**HOLD, "roles": []},
    {**HOLD, "roles": ["architect", "architect"]},
    {**HOLD, "roles": ["Architect"]},
    {**HOLD, "roles": [1]},
    {**HOLD, "roles": [["architect"]]},
    {**HOLD, "roles": "architect"},
    {**HOLD, "roles": None},
    {**RELEASE, "roles": ["architect"]},
    {**RELEASE, "runtime": "claude"},
    {**RELEASE, "model": "opus"},
    {**RELEASE, "effort": "high"},
    {**RELEASE, "session": "session-1"},
    {**RELEASE, "new": True},
    [],
    ["command", "folder"],
    "hold",
    1,
    None,
])
def test_a_request_outside_the_form_is_refused(fields: object) -> None:
    with pytest.raises(HeadsRefused) as refused:
        parse_heads_request(fields, RUNTIMES)
    assert refused.value.refusal is HeadsRefusal.INVALID_REQUEST


@pytest.mark.parametrize("fields, method, outcome, line", [
    (HOLD, "hold", HeadsAnswer(None, "session-1"),
     b'{"accepted": true, "session": "session-1"}\n'),
    (RELEASE, "release", HeadsAnswer(None, None), b'{"accepted": true}\n'),
    (RELEASE, "release", HeadsAnswer(HeadsRefusal.HEAD_NOT_LISTED, None),
     b'{"accepted": false, "refusal": "head-not-listed"}\n'),
])
def test_the_door_writes_each_answer(
        short_dir: Path, fields: dict[str, object], method: str,
        outcome: HeadsAnswer, line: bytes) -> None:
    handler = _Handler(outcome)

    async def main() -> None:
        async with _serving(short_dir, handler):
            assert await _sent(short_dir, _line(fields)) == line

    asyncio.run(main())
    assert handler.calls == [
        (method, parse_heads_request(fields, RUNTIMES))]


@pytest.mark.parametrize("payload", [
    b"not json\n",
    b"\xff\n",
    b"[1]\n",
    _line({"command": "hold"}),
    b" " * (64 * 1024) + _line(HOLD),
], ids=["not-json", "not-utf-8", "not-an-object", "outside-the-form",
        "past-the-limit"])
def test_a_line_that_is_no_request_is_answered_invalid(
        short_dir: Path, payload: bytes) -> None:
    handler = _Handler()

    async def main() -> None:
        async with _serving(short_dir, handler):
            assert await _sent(short_dir, payload) == INVALID_LINE

    asyncio.run(main())
    assert handler.calls == []


def test_the_socket_is_the_heads(short_dir: Path) -> None:
    door = serve_heads(short_dir, _Handler(), RUNTIMES)
    try:
        assert HEADS_SOCKET_NAME == "heads.sock"
        assert (short_dir / "heads.sock").is_socket()
    finally:
        door.aclose()


def test_an_unanswered_act_closes_with_no_byte_and_no_report(
        short_dir: Path) -> None:
    handler = _Handler(HeadsUnanswered())
    reported: list[dict] = []

    async def main() -> None:
        asyncio.get_running_loop().set_exception_handler(
            lambda _loop, context: reported.append(context))
        async with _serving(short_dir, handler):
            assert await _sent(short_dir, _line(HOLD)) == b""
            with pytest.raises(HeadsDoorUnavailable):
                await _asked(short_dir, HOLD)

    asyncio.run(main())
    assert len(handler.calls) == 2
    assert reported == []


@pytest.mark.parametrize("fields, outcome", [
    (HOLD, HeadsAnswer(None, "session-1")),
    (RELEASE, HeadsAnswer(None, None)),
    (HOLD, HeadsAnswer(HeadsRefusal.LOAD_REFUSED, None)),
    (RELEASE, HeadsAnswer(HeadsRefusal.AGENT_NOT_ENDED, None)),
])
def test_the_client_reads_each_answer_back(
        short_dir: Path, fields: dict[str, object],
        outcome: HeadsAnswer) -> None:

    async def main() -> None:
        async with _serving(short_dir, _Handler(outcome)):
            assert await _asked(short_dir, fields) == outcome

    asyncio.run(main())


def test_a_socket_nothing_listens_at_is_unavailable(short_dir: Path) -> None:
    with pytest.raises(HeadsDoorUnavailable) as unavailable:
        ask_heads(short_dir, HOLD)
    assert str(short_dir / HEADS_SOCKET_NAME) in str(unavailable.value)


@pytest.mark.parametrize("fields, reply", [
    (HOLD, b""),
    (HOLD, b"garbage\n"),
    (HOLD, b"\xff\n"),
    (HOLD, b"[true]\n"),
    (HOLD, b'{"accepted": true, "session": "s", "extra": 1}\n'),
    (HOLD, b'{"accepted": 1, "session": "s"}\n'),
    (HOLD, b'{"accepted": "true", "session": "s"}\n'),
    (HOLD, b'{"accepted": false, "refusal": "nonsense"}\n'),
    (HOLD, b'{"accepted": false, "refusal": 1}\n'),
    (HOLD, b'{"accepted": 0, "refusal": "stopping"}\n'),
    (HOLD, b'{"accepted": false, "refusal": "stopping", "session": "s"}\n'),
    (HOLD, b'{"accepted": true, "session": ""}\n'),
    (HOLD, b'{"accepted": true, "session": 1}\n'),
    (HOLD, b'{"accepted": true}\n'),
    (RELEASE, b'{"accepted": true, "session": "s"}\n'),
    (RELEASE, b'{"accepted": 1}\n'),
])
def test_a_reply_outside_the_form_is_unavailable(
        short_dir: Path, fields: dict[str, object], reply: bytes) -> None:

    async def main() -> None:
        async with _replying(short_dir, reply):
            with pytest.raises(HeadsDoorUnavailable) as unavailable:
                await _asked(short_dir, fields)
            assert str(short_dir / HEADS_SOCKET_NAME) in str(unavailable.value)

    asyncio.run(main())
