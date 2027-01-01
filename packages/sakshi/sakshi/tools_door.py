"""The door of the heads' tools: one MCP server over streamable HTTP at a bound
loopback socket, which answers only a request that carries a known key.  The
package's one importer of ``mcp`` and of ``uvicorn``, which serves it.

It is handed the tools, each with its fields and its act, and the question
whose a key is, and knows no head and no letter.
"""

from __future__ import annotations

import asyncio
import contextlib
import socket
import sys
from collections.abc import Callable, Iterator, Sequence

import uvicorn
from mcp import types
from mcp.server.lowlevel import Server

from .tool_parts import Tool

#: Where a request's scope says which folder asks.
_FOLDER = "sakshi.folder"
#: The seconds between two aborts of the connections still held.
_ABORT_INTERVAL = 0.05


class ToolsDoorFailed(Exception):
    """The door's server did not start."""


class _SignallessServer(uvicorn.Server):
    """A server that takes no signal: they are the process's own to handle."""

    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        yield


def _schema(tool: Tool) -> dict:
    """The input of a tool: its fields, every one a required string that is not
    empty, and no other."""
    return {
        "type": "object",
        "properties": {
            name: {"type": "string", "minLength": 1, "description": words}
            for name, words in tool.fields.items()},
        "required": list(tool.fields),
        "additionalProperties": False,
    }


def _result(text: str, *, failed: bool) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=text)], is_error=failed)


class ToolsDoor:
    """The tools served at one listening socket.  Satisfies
    ``DoorProtocol``.

    ``whose`` gives the folder a key names, or ``None`` for a key that is not
    known.
    """

    def __init__(self, listener: socket.socket, name: str, instructions: str,
                 tools: Sequence[Tool],
                 whose: Callable[[str], str | None]) -> None:
        self._listener = listener
        self._tools = {tool.name: tool for tool in tools}
        self._whose = whose
        library = Server(
            name, instructions=instructions,
            on_list_tools=self._list, on_call_tool=self._call)
        # No session of the protocol between two requests, plain JSON for an
        # answer, and no bound on a body that a long text could meet.
        self._application = library.streamable_http_app(
            json_response=True, stateless_http=True,
            # Named, so that a writer whose agent gives the call up still has
            # its letter sent: no act is cancelled by a caller's disconnect.
            json_cancel_on_disconnect=False,
            max_request_body_size=sys.maxsize)
        # Made here, so that a close before serving is heard by it.
        self._server = _SignallessServer(uvicorn.Config(
            # Named: left to guess, uvicorn takes a bound method for the older
            # kind of application and calls it with the scope alone.
            self._guard, interface="asgi3",
            # Named, so that another parser installed beside it changes nothing
            # in how connections are ended.
            http="h11", ws="none",
            # Without its lifespan the library answers nothing, and a lifespan
            # that fails has to fail the start.
            lifespan="on", log_config=None, access_log=False))
        self._ending = asyncio.Event()

    async def serve(self) -> None:
        """Answer requests until ``aclose``, and return once the last
        connection has ended.  Raises ``ToolsDoorFailed`` where the server does
        not start."""
        ending = asyncio.get_running_loop().create_task(self._abort())
        try:
            await self._server.serve(sockets=[self._listener])
        except SystemExit as error:
            # uvicorn leaves a failed start by exiting.  A SystemExit would be
            # taken for a refused start of the whole process.
            raise ToolsDoorFailed("its server did not start") from error
        finally:
            ending.cancel()
            # A start that failed leaves the socket open.
            self._listener.close()

    def aclose(self) -> None:
        """Take no new connection, which the server sees within a tenth of a
        second; a call under way is still answered."""
        self._server.should_exit = True

    def close_connections(self) -> None:
        """End the connections still open, and every one still taken, until
        ``serve`` has returned."""
        self._ending.set()

    async def _abort(self) -> None:
        # uvicorn waits for an open connection with no bound, and one that
        # reads nothing or says nothing, which needs no key, would hold the
        # stop for ever.  So every connection is aborted, again and again,
        # since one can still be taken while the server closes.
        await self._ending.wait()
        while True:
            for connection in list(self._server.server_state.connections):
                connection.transport.abort()
            await asyncio.sleep(_ABORT_INTERVAL)

    async def _guard(self, scope, receive, send) -> None:
        """Let a request with a known key through to the library, and answer
        every other with 401 and nothing, its body unread."""
        if scope["type"] == "http":
            folder = self._asker(scope)
            if folder is None:
                await send({
                    "type": "http.response.start", "status": 401,
                    "headers": [(b"content-length", b"0")]})
                await send({"type": "http.response.body", "body": b""})
                return
            scope = {**scope, _FOLDER: folder}
        await self._application(scope, receive, send)

    def _asker(self, scope) -> str | None:
        """The folder of the request's key, or ``None``."""
        header = next(
            (value for name, value in scope["headers"]
             if name == b"authorization"), b"")
        scheme, _, key = header.decode("latin-1").partition(" ")
        if scheme != "Bearer" or not key:
            return None
        return self._whose(key)

    async def _list(self, _context, _params) -> types.ListToolsResult:
        return types.ListToolsResult(tools=[
            types.Tool(name=tool.name, description=tool.description,
                       input_schema=_schema(tool))
            for tool in self._tools.values()])

    async def _call(self, context,
                    params: types.CallToolRequestParams,
                    ) -> types.CallToolResult:
        tool = self._tools.get(params.name)
        if tool is None:
            return _result(f"There is no tool {params.name}", failed=True)
        # The library's low-level server checks no argument.
        arguments = params.arguments or {}
        if (arguments.keys() != tool.fields.keys()
                or not all(isinstance(value, str) and value
                           for value in arguments.values())):
            return _result(
                f"{tool.name}: its fields are {', '.join(tool.fields)}, each "
                f"a string that is not empty, and no other", failed=True)
        try:
            answer = await tool.act(context.request.scope[_FOLDER], arguments)
        except Exception as error:
            # The kind alone: the error's own text may hold a letter.
            print(f"The tool {tool.name} failed ({type(error).__name__})",
                  file=sys.stderr, flush=True)
            return _result(
                f"{tool.name}: it failed, and Sakshi's log has the kind",
                failed=True)
        return _result(answer.text, failed=answer.failed)
