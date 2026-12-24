"""The stream door: a line past asyncio's own limit arrives whole and one past
the bound ends its connection, an open connection outlives the end of taking
new ones, and the second act ends it and the door's task, also where its other
side reads nothing."""

from __future__ import annotations

import asyncio
import contextlib
import shutil
import socket
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest

from sakshi import stream_door
from sakshi.stream_door import StreamConnection, bind_stream_door
from tests.held_fakes import settle, soon, until

NAME = "stream.sock"
KIB = 1024
#: The limit of a client's reader, past every line these tests send back.
CLIENT_LIMIT = 1024 * KIB


@pytest.fixture
def short_dir():
    """A short-lived directory under /tmp; pytest's own paths are long enough
    that the socket's name would not fit."""
    path = Path(tempfile.mkdtemp(dir="/tmp"))
    yield path
    shutil.rmtree(path, ignore_errors=True)


@contextlib.asynccontextmanager
async def _serving(directory: Path,
                   converse: Callable[[StreamConnection], Awaitable[None]]):
    """A door with the task of its ``serve()``, both acts done at the end."""
    door = bind_stream_door(directory, NAME, "stream", converse)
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
        str(directory / NAME), limit=CLIENT_LIMIT))
    try:
        yield reader, writer
    finally:
        writer.close()
        with contextlib.suppress(ConnectionError):
            await soon(writer.wait_closed())


async def _send(writer: asyncio.StreamWriter, line: bytes) -> None:
    """Send a line; a door that ends the connection meanwhile is no fault."""
    writer.write(line + b"\n")
    with contextlib.suppress(ConnectionError):
        await soon(writer.drain())


async def _to_the_end(reader: asyncio.StreamReader) -> bytes:
    """What comes until the connection's end, which is an empty read or a
    ``ConnectionError``."""
    received = bytearray()
    with contextlib.suppress(ConnectionError):
        while chunk := await soon(reader.read(64 * KIB)):
            received += chunk
    return bytes(received)


async def _echo(connection: StreamConnection) -> None:
    while (line := await connection.read()) is not None:
        await connection.write(line)


async def _echoed(reader: asyncio.StreamReader, writer: asyncio.StreamWriter,
                  line: bytes) -> None:
    """Send a line and see it come back whole."""
    await _send(writer, line)
    assert await soon(reader.readline()) == line + b"\n"


def test_a_line_past_asyncios_own_limit_arrives_whole(
        short_dir: Path) -> None:

    async def main() -> None:
        async with (_serving(short_dir, _echo),
                    _connected(short_dir) as (reader, writer)):
            await _echoed(reader, writer, b"x" * (300 * KIB))
            await _echoed(reader, writer, b"the next line")

    asyncio.run(main())


def test_a_line_past_the_bound_ends_the_connection(
        short_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stream_door, "LINE_LIMIT", 100 * KIB)
    lines: list[bytes | None] = []

    async def converse(connection: StreamConnection) -> None:
        lines.append(await connection.read())

    async def main() -> None:
        async with (_serving(short_dir, converse),
                    _connected(short_dir) as (reader, writer)):
            await _send(writer, b"x" * (300 * KIB))
            assert await _to_the_end(reader) == b""
            assert lines == [None]

    asyncio.run(main())


def test_an_open_connection_outlives_the_first_act_and_not_the_second(
        short_dir: Path) -> None:

    async def main() -> None:
        async with (_serving(short_dir, _echo) as (door, task),
                    _connected(short_dir) as (reader, writer)):
            await _echoed(reader, writer, b"before")

            door.aclose()
            assert not (short_dir / NAME).exists()
            with pytest.raises(OSError):
                await soon(asyncio.open_unix_connection(
                    str(short_dir / NAME)))
            await _echoed(reader, writer, b"after")
            assert not task.done()

            door.close_connections()
            assert await _to_the_end(reader) == b""
            await soon(task)

    asyncio.run(main())


def test_what_is_written_at_the_second_act_goes_out_before_the_end(
        short_dir: Path) -> None:

    async def converse(connection: StreamConnection) -> None:
        await _echo(connection)
        assert connection.closing
        await connection.write(b"the last word")

    async def main() -> None:
        async with (_serving(short_dir, converse) as (door, task),
                    _connected(short_dir) as (reader, writer)):
            await _echoed(reader, writer, b"before")

            door.aclose()
            door.close_connections()
            assert await _to_the_end(reader) == b"the last word\n"
            await soon(task)

    asyncio.run(main())


def test_a_client_that_reads_nothing_does_not_hold_the_door(
        short_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stream_door, "CLOSE_SECONDS", 0.05)
    steps: list[str] = []

    async def converse(connection: StreamConnection) -> None:
        await connection.read()
        steps.append("begun")
        await connection.write(b"x" * (8 * 1024 * KIB))
        steps.append("returned")

    async def main() -> None:
        async with _serving(short_dir, converse) as (door, task):
            # A plain socket: an asyncio client reads ahead by itself.
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.connect(str(short_dir / NAME))
                client.sendall(b"go\n")
                await until(lambda: steps)
                await settle()
                assert steps == ["begun"]

                door.aclose()
                door.close_connections()
                await soon(task)

    asyncio.run(main())
