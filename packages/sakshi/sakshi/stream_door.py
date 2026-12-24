"""A door whose connections stay open: a Unix socket that carries lines both
ways, its bounds and its end.

Standard library only, beside the line door, whose way of binding a socket it
shares.  What a line means belongs to the caller: the door hands each
connection to the caller's conversation, whose return ends that connection.
"""

from __future__ import annotations

import asyncio
import os
import socket
from collections.abc import Awaitable, Callable
from pathlib import Path

from .line_door import bind_socket

#: The bytes a line may hold, without its newline.
LINE_LIMIT = 64 * 1024 * 1024
#: How long a connection that ends is given to take what is written to it.
CLOSE_SECONDS = 1.0


class StreamConnection:
    """One open connection, as its conversation has it."""

    def __init__(self, reader: asyncio.StreamReader,
                 writer: asyncio.StreamWriter,
                 closing: asyncio.Event) -> None:
        self._reader = reader
        self._writer = writer
        self._closing = closing

    @property
    def closing(self) -> bool:
        """Whether the door is closing its open connections."""
        return self._closing.is_set()

    async def read(self) -> bytes | None:
        """The next line without its newline, or ``None`` once nothing more is
        to be read: the other side closed or is gone, a line passed the bound,
        the last line had no newline, or the door closes its connections."""
        if self.closing:
            return None
        line = asyncio.ensure_future(self._reader.readline())
        closing = asyncio.ensure_future(self._closing.wait())
        try:
            await asyncio.wait({line, closing},
                               return_when=asyncio.FIRST_COMPLETED)
            if not line.done():
                return None
            received = line.result()
        except (ValueError, OSError):
            return None
        finally:
            for task in (line, closing):
                if not task.done():
                    task.cancel()
        return received[:-1] if received.endswith(b"\n") else None

    async def write(self, line: bytes) -> None:
        """Write a line and wait until this connection takes more.

        Several tasks may call it, and their lines never mix.  A line for an
        other side that is gone is dropped and nothing is raised: ``read()``
        tells the end.
        """
        if self._writer.is_closing():
            return
        self._writer.write(line + b"\n")
        try:
            await self._writer.drain()
        except OSError:
            pass

    def abort(self) -> None:
        """End the connection now and drop what has not gone out."""
        self._writer.transport.abort()

    async def end(self) -> None:
        """Close the connection once what is written has gone out, and abort
        it where that takes longer than ``CLOSE_SECONDS``."""
        self._writer.close()
        # One task, waited for twice.  asyncio.wait_for would cancel, at its
        # timeout, the future by which the stream tells its own close, and the
        # next wait for that close would raise CancelledError.
        closed = asyncio.ensure_future(self._writer.wait_closed())
        await asyncio.wait({closed}, timeout=CLOSE_SECONDS)
        if not closed.done():
            self.abort()
            await asyncio.wait({closed})
        # Read, so that it is not reported; how the connection was lost is of
        # no interest.
        closed.exception()


class StreamDoor:
    """One bound socket whose connections stay open until their conversation
    returns, or until ``close_connections()`` ends them.

    ``converse`` holds the talk of one connection.
    """

    def __init__(self, listener: socket.socket, path: Path,
                 converse: Callable[[StreamConnection],
                                    Awaitable[None]]) -> None:
        self.listener = listener
        self.path = path
        self._converse = converse
        self._server: asyncio.AbstractServer | None = None
        self._closing = asyncio.Event()
        # Every connection by the task that holds its talk, until it is closed.
        self._open: dict[asyncio.Task, StreamConnection] = {}

    async def serve(self) -> None:
        """Take connections until ``aclose()``, and return after
        ``close_connections()``, once every open connection has ended or its
        ``CLOSE_SECONDS`` have passed."""
        server = await asyncio.start_unix_server(
            self._talk, sock=self.listener, limit=LINE_LIMIT)
        self._server = server
        try:
            await self._closing.wait()
            if self._open:
                _ended, left = await asyncio.wait(
                    set(self._open), timeout=CLOSE_SECONDS)
                for task in left:
                    self._open[task].abort()
                    task.cancel()
                if left:
                    await asyncio.wait(left)
        finally:
            server.close()
            self._server = None

    def aclose(self) -> None:
        """Close the listener and remove the socket file.  No new connection
        is taken; the open ones and ``serve()`` go on."""
        if self._server is not None:
            self._server.close()
        else:
            self.listener.close()
        try:
            os.unlink(self.path)
        except FileNotFoundError:
            pass

    def close_connections(self) -> None:
        """Tell every open connection to end.  What it still has to send is
        waited for in ``serve()``."""
        self._closing.set()

    async def _talk(self, reader: asyncio.StreamReader,
                    writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        connection = StreamConnection(reader, writer, self._closing)
        self._open[task] = connection
        try:
            await self._converse(connection)
        finally:
            # A connection still closing counts as open.
            try:
                await connection.end()
            finally:
                del self._open[task]


def bind_stream_door(
        directory: Path, name: str, label: str,
        converse: Callable[[StreamConnection], Awaitable[None]],
) -> StreamDoor:
    """Bind the socket ``name`` in the state directory and return its
    door."""
    listener = bind_socket(directory, name, label)
    return StreamDoor(listener, directory / name, converse)
