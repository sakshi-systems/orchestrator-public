"""A door of one line each way: a Unix socket, its bounds and its
client.

Standard library only. What a line means and what answers it belong to
the caller: the door hands the line read to the caller's decision and
writes back the reply's bytes. A caller's label names its door in the
messages.
"""

from __future__ import annotations

import asyncio
import os
import socket
from collections.abc import Awaitable, Callable
from pathlib import Path

LINE_LIMIT = 64 * 1024
READ_SECONDS = 10.0
REPLY_LIMIT = 4096


class LineDoorUnavailable(Exception):
    """The door cannot be reached, or its reply is not one line within
    the limit."""


class LineDoor:
    """One bound socket: one line per connection, answered with one
    line, until aclose() closes the listener and removes the file.

    ``decide`` receives the line read, or ``b""`` where none was read
    within the limit and the seconds, and returns the reply without its
    newline, or ``None`` to close the connection with no reply.
    """

    def __init__(self, listener: socket.socket, path: Path,
                 decide: Callable[[bytes], Awaitable[bytes | None]]) -> None:
        self.listener = listener
        self.path = path
        self._decide = decide
        self._server: asyncio.AbstractServer | None = None
        self._closing = asyncio.Event()

    async def serve(self) -> None:
        """Answer connections until aclose() closes the listener, which
        takes no new connection; those already open are answered before
        this returns."""
        server = await asyncio.start_unix_server(
            self._answer, sock=self.listener, limit=LINE_LIMIT + 1)
        self._server = server
        try:
            # The server serves from its start.  Its exit closes it and
            # waits for every open connection; serve_forever() would
            # instead drop them when the server is closed.
            async with server:
                await self._closing.wait()
        finally:
            self._server = None

    def aclose(self) -> None:
        """Close the listener and remove the socket file.  No new
        connection is taken; those already open are answered before
        serve() returns."""
        if self._server is not None:
            self._server.close()
        else:
            self.listener.close()
        self._closing.set()
        try:
            os.unlink(self.path)
        except FileNotFoundError:
            pass

    def close_connections(self) -> None:
        """The stop's second act, asked of every door once the heads
        have stopped.  A line door does nothing at it: a connection
        already open is answered, and serve() waits for that."""

    async def _answer(self, reader: asyncio.StreamReader,
                      writer: asyncio.StreamWriter) -> None:
        try:
            line = await self._read_line(reader)
            reply = await self._decide(line)
            if reply is not None:
                await self._reply(writer, reply)
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass

    async def _read_line(self, reader: asyncio.StreamReader) -> bytes:
        """One line of at most the decided limit within the decided
        seconds; every other read is an empty line."""
        try:
            line = await asyncio.wait_for(reader.readline(),
                                          READ_SECONDS)
        except (TimeoutError, ValueError, asyncio.LimitOverrunError,
                asyncio.IncompleteReadError):
            return b""
        # The reader's limit is one byte larger than the line's.
        if len(line) > LINE_LIMIT:
            return b""
        return line

    async def _reply(self, writer: asyncio.StreamWriter,
                     reply: bytes) -> None:
        try:
            writer.write(reply + b"\n")
            await writer.drain()
        except OSError:
            pass


def bind_socket(directory: Path, name: str, label: str) -> socket.socket:
    """Bind the socket ``name`` in the state directory, owner-only, and
    return its listener.

    A stale socket file of that name is removed first; anything else
    of that name is refused. Sakshi holds its lock by then, so the
    socket replaced can never be a live Sakshi's. A path too long to
    bind is the operating system's error, reported naming the path.
    """
    path = directory / name
    if path.exists() or path.is_symlink():
        if path.is_socket():
            path.unlink()
        else:
            raise SystemExit(
                f"Cannot serve the {label} socket: {path} exists and is "
                f"not a socket")
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        listener.bind(str(path))
        listener.listen()
    except OSError as e:
        listener.close()
        raise SystemExit(f"Cannot bind the {label} socket {path}: {e}")
    os.chmod(path, 0o600)
    return listener


def bind_line_door(
        directory: Path, name: str, label: str,
        decide: Callable[[bytes], Awaitable[bytes | None]]) -> LineDoor:
    """Bind the socket ``name`` in the state directory and return its
    door."""
    listener = bind_socket(directory, name, label)
    return LineDoor(listener, directory / name, decide)


def exchange_line(path: Path, payload: bytes, timeout: float | None,
                  label: str) -> bytes:
    """One line of the payload out, one line of the reply in, neither
    with its newline; a ``timeout`` of None is no bound.

    A server that answers before the whole line is sent — a line past
    its limit is refused that way — still has its answer read; a failure
    with nothing to read is unavailable.
    """
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(timeout)
        try:
            client.connect(str(path))
        except OSError as e:
            raise LineDoorUnavailable(
                f"cannot reach the {label} door at {path}: {e}") from e
        try:
            client.sendall(payload + b"\n")
        except OSError:
            pass  # the answer may already be on its way; read it below
        received = bytearray()
        try:
            while b"\n" not in received:
                chunk = client.recv(4096)
                if not chunk:
                    break
                received += chunk
                if len(received) > REPLY_LIMIT:
                    break
        except OSError as e:
            raise LineDoorUnavailable(
                f"cannot reach the {label} door at {path}: {e}") from e
    line = bytes(received).split(b"\n", 1)[0]
    if b"\n" not in received or len(line) > REPLY_LIMIT:
        raise LineDoorUnavailable(
            f"the {label} door at {path} answered outside its form")
    return line
