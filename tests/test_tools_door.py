"""The door of the heads' tools over a real loopback socket: both revisions of
the protocol, a request with no known key, each of two callers known by its own
key, the fields a call has to give, an act that raises, a long body, a caller
that gives its call up, a stop with a call under way and one over connections
that would hold it, a server that cannot start, and the process's signal
handlers left as they were."""

from __future__ import annotations

import asyncio
import contextlib
import json
import signal
import socket
from collections.abc import Mapping

import httpx
import pytest
from mcp.client import Client
from mcp.client.streamable_http import (
    create_mcp_http_client,
    streamable_http_client,
)
from mcp.server.lowlevel import Server

from sakshi.tool_parts import (
    HeadKeys,
    Tool,
    ToolAnswer,
    bind_tools_socket,
    tools_url,
)
from sakshi.tools_door import ToolsDoor, ToolsDoorFailed
from tests.held_fakes import settle

#: The bound of every wait, so a fault fails a test and never hangs it.
WAIT = 10.0

FOLDER = "/work/repo/.ai-factory/architects/someone/01"
OTHER_FOLDER = "/work/repo/.ai-factory/architects/someone/02"
INSTRUCTIONS = "What the tool of this stand is for."


class Echo:
    """A tool of the tests' own: it keeps each call, and may wait or raise."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, str]]] = []
        self.entered = asyncio.Event()
        self.gate: asyncio.Event | None = None
        self.error: Exception | None = None
        #: Set as a call is about to give its answer.
        self.ended = asyncio.Event()
        #: Whether a call was cancelled at the gate.
        self.cancelled = False

    async def act(self, folder: str, fields: Mapping[str, str]) -> ToolAnswer:
        self.calls.append((folder, dict(fields)))
        self.entered.set()
        if self.gate is not None:
            try:
                await self.gate.wait()
            except asyncio.CancelledError:
                self.cancelled = True
                raise
        if self.error is not None:
            raise self.error
        self.ended.set()
        return ToolAnswer(f"echo: {len(fields['text'])}")

    def tool(self) -> Tool:
        return Tool("echo", "Says how long the text is.",
                    {"text": "The text."}, self.act)


class Served:
    def __init__(self, echo: Echo) -> None:
        listener = bind_tools_socket()
        self.keys = HeadKeys()
        self.key = self.keys.make(FOLDER)
        self.url = tools_url(listener)
        self.address = listener.getsockname()
        self.door = ToolsDoor(listener, "stand", INSTRUCTIONS, (echo.tool(),),
                              self.keys.folder_of)


@contextlib.asynccontextmanager
async def _served(echo: Echo):
    """The door served until the block ends."""
    served = Served(echo)
    serving = asyncio.create_task(served.door.serve())
    try:
        yield served
    finally:
        served.door.aclose()
        served.door.close_connections()
        await asyncio.wait_for(serving, WAIT)


def _headers(key: str | None) -> dict[str, str]:
    headers = {"Accept": "application/json, text/event-stream",
               "Content-Type": "application/json"}
    if key is not None:
        headers["Authorization"] = f"Bearer {key}"
    return headers


async def _post(served: Served, key: str | None, method: str,
                params: dict) -> httpx.Response:
    async with httpx.AsyncClient(trust_env=False, timeout=WAIT) as client:
        return await client.post(served.url, headers=_headers(key), json={
            "jsonrpc": "2.0", "id": 1, "method": method, "params": params})


async def _call(served: Served, arguments: dict | None,
                name: str = "echo") -> tuple[str, bool]:
    """The text of a call's answer and whether it is an error of the tool."""
    params: dict = {"name": name}
    if arguments is not None:
        params["arguments"] = arguments
    response = await _post(served, served.key, "tools/call", params)
    assert response.status_code == 200
    result = response.json()["result"]
    [content] = result["content"]
    return content["text"], result.get("isError", False)


@pytest.mark.parametrize("mode", ["legacy", "auto"])
def test_both_revisions_are_served_to_the_library_s_client(mode) -> None:
    echo = Echo()

    async def scenario() -> None:
        async with _served(echo) as served, asyncio.timeout(WAIT):
            async with create_mcp_http_client(headers={
                    "Authorization": f"Bearer {served.key}"}) as http:
                async with Client(streamable_http_client(
                        served.url, http_client=http), mode=mode) as client:
                    # Under "auto" the second revision, so that no silent fall
                    # back to the handshake passes for it.
                    assert (client.protocol_version == "2026-07-28") is (
                        mode == "auto")
                    assert client.instructions == INSTRUCTIONS
                    [tool] = (await client.list_tools()).tools
                    assert tool.name == "echo"
                    assert tool.description == "Says how long the text is."
                    assert tool.input_schema == {
                        "type": "object",
                        "properties": {"text": {
                            "type": "string", "minLength": 1,
                            "description": "The text."}},
                        "required": ["text"],
                        "additionalProperties": False}
                    result = await client.call_tool("echo", {"text": "four"})
                    assert [part.text for part in result.content] == ["echo: 4"]
                    assert not result.is_error

    asyncio.run(scenario())
    assert echo.calls == [(FOLDER, {"text": "four"})]


@pytest.mark.parametrize("mode", ["legacy", "auto"])
def test_a_caller_that_gives_up_cuts_no_act(mode) -> None:
    echo = Echo()

    async def scenario() -> None:
        echo.gate = asyncio.Event()
        async with _served(echo) as served:
            async def call() -> None:
                async with create_mcp_http_client(headers={
                        "Authorization": f"Bearer {served.key}"}) as http:
                    transport = streamable_http_client(
                        served.url, http_client=http)
                    async with Client(transport, mode=mode) as client:
                        await client.call_tool("echo", {"text": "a"})

            calling = asyncio.create_task(call())
            async with asyncio.timeout(WAIT):
                await echo.entered.wait()
            calling.cancel()
            done, _ = await asyncio.wait({calling}, timeout=WAIT)
            assert done
            assert calling.cancelled()
            # Until the door itself has seen the disconnect, and then until a
            # cancellation begun by it would have reached the act: without
            # this the act could end before the door notices, and the test
            # would pass also where a disconnect cancels the act.
            async with asyncio.timeout(WAIT):
                while served.door._server.server_state.connections:
                    await asyncio.sleep(0.01)
            await settle()
            assert not echo.cancelled
            assert not echo.ended.is_set()

            echo.gate.set()
            async with asyncio.timeout(WAIT):
                await echo.ended.wait()
            assert not echo.cancelled

    asyncio.run(scenario())
    assert echo.calls == [(FOLDER, {"text": "a"})]


@pytest.mark.parametrize("kind", ["none", "foreign", "withdrawn"])
def test_a_request_with_no_known_key_is_answered_401_and_nothing(kind) -> None:
    echo = Echo()

    async def scenario() -> None:
        async with _served(echo) as served:
            key = {"none": None, "foreign": "no-such-key",
                   "withdrawn": served.key}[kind]
            if kind == "withdrawn":
                served.keys.withdraw(served.key)
            response = await _post(served, key, "tools/call", {
                "name": "echo", "arguments": {"text": "a"}})
            assert response.status_code == 401
            assert response.content == b""

    asyncio.run(scenario())
    assert echo.calls == []


@pytest.mark.parametrize("scheme", ["", "Basic "], ids=["bare", "basic"])
def test_a_known_key_outside_its_form_is_answered_401(scheme) -> None:
    echo = Echo()

    async def scenario() -> None:
        async with _served(echo) as served:
            async with httpx.AsyncClient(
                    trust_env=False, timeout=WAIT) as client:
                response = await client.post(
                    served.url, json={},
                    headers={**_headers(None),
                             "Authorization": f"{scheme}{served.key}"})
            assert response.status_code == 401

    asyncio.run(scenario())
    assert echo.calls == []


def test_a_call_is_its_own_key_s_while_another_head_calls() -> None:
    """The first caller's key is read, and before its body has come another
    head calls and is answered."""
    echo = Echo()

    async def scenario() -> None:
        async with _served(echo) as served, asyncio.timeout(WAIT):
            other = served.keys.make(OTHER_FOLDER)
            body = json.dumps({
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "echo",
                           "arguments": {"text": "first"}}}).encode()
            host, port = served.address
            headers = {**_headers(served.key), "Host": f"{host}:{port}",
                       "Content-Length": str(len(body)),
                       "Expect": "100-continue", "Connection": "close"}
            reader, writer = await asyncio.open_connection(host, port)
            try:
                writer.write("".join((
                    "POST /mcp HTTP/1.1\r\n",
                    *(f"{name}: {value}\r\n"
                      for name, value in headers.items()),
                    "\r\n")).encode())
                # The server asks for the body once the key has been read.
                asked = await reader.readuntil(b"\r\n\r\n")
                assert asked.startswith(b"HTTP/1.1 100 ")
                answer = await _post(served, other, "tools/call", {
                    "name": "echo", "arguments": {"text": "second"}})
                assert answer.status_code == 200
                writer.write(body)
                assert (await reader.read()).startswith(b"HTTP/1.1 200 ")
            finally:
                writer.close()

    asyncio.run(scenario())
    assert echo.calls == [(OTHER_FOLDER, {"text": "second"}),
                          (FOLDER, {"text": "first"})]


def test_the_401_does_not_wait_for_the_body() -> None:
    async def scenario() -> None:
        async with _served(Echo()) as served:
            reader, writer = await asyncio.open_connection(*served.address)
            try:
                writer.write(
                    b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                    b"Content-Length: 1000\r\n\r\n")
                async with asyncio.timeout(WAIT):
                    head = await reader.readuntil(b"\r\n\r\n")
                assert head.startswith(b"HTTP/1.1 401 ")
                assert b"content-length: 0\r\n" in head.lower()
            finally:
                writer.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("arguments", [
    None, {}, {"text": ""}, {"text": 1}, {"text": "a", "other": "b"},
], ids=["no-arguments", "missing", "empty", "not-a-string", "surplus"])
def test_fields_outside_the_schema_are_an_error_of_the_tool(arguments) -> None:
    echo = Echo()

    async def scenario() -> None:
        async with _served(echo) as served:
            text, failed = await _call(served, arguments)
            assert failed
            assert "text" in text

    asyncio.run(scenario())
    assert echo.calls == []


def test_an_unknown_tool_is_an_error_that_names_it() -> None:
    async def scenario() -> None:
        async with _served(Echo()) as served:
            text, failed = await _call(served, {}, name="nothing")
            assert failed
            assert "nothing" in text

    asyncio.run(scenario())


def test_an_act_that_raises_is_told_in_fixed_words_and_by_its_kind(
        capsys) -> None:
    echo = Echo()
    echo.error = ValueError("the words of a letter")

    async def scenario() -> None:
        async with _served(echo) as served:
            assert await _call(served, {"text": "a"}) == (
                "echo: it failed, and Sakshi's log has the kind", True)

    asyncio.run(scenario())
    assert capsys.readouterr().err == "The tool echo failed (ValueError)\n"


def test_a_body_over_4_mib_arrives_whole() -> None:
    echo = Echo()
    length = 5 * 1024 * 1024

    async def scenario() -> None:
        async with _served(echo) as served:
            assert await _call(served, {"text": "x" * length}) == (
                f"echo: {length}", False)

    asyncio.run(scenario())


def test_a_call_under_way_at_the_close_is_answered() -> None:
    echo = Echo()

    async def scenario() -> None:
        echo.gate = asyncio.Event()
        served = Served(echo)
        serving = asyncio.create_task(served.door.serve())
        asking = asyncio.create_task(_call(served, {"text": "a"}))
        async with asyncio.timeout(WAIT):
            await echo.entered.wait()
        served.door.aclose()
        # Past the tenth of a second in which the close is seen.
        await asyncio.sleep(0.5)
        assert not serving.done()
        echo.gate.set()
        assert await asyncio.wait_for(asking, WAIT) == ("echo: 1", False)
        await asyncio.wait_for(serving, WAIT)

    asyncio.run(scenario())


def test_a_close_before_serving_holds() -> None:
    async def scenario() -> None:
        served = Served(Echo())
        served.door.aclose()
        await asyncio.wait_for(served.door.serve(), WAIT)

    asyncio.run(scenario())


def test_serving_ends_over_connections_that_would_hold_it() -> None:
    """One connection with no key has sent many requests and reads nothing,
    and another sends nothing."""

    async def scenario() -> None:
        loop = asyncio.get_running_loop()
        served = Served(Echo())
        serving = asyncio.create_task(served.door.serve())
        with socket.socket() as deaf, socket.socket() as mute:
            deaf.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            for client in (deaf, mute):
                client.setblocking(False)
                await loop.sock_connect(client, served.address)
            request = (b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                       b"Content-Length: 0\r\n\r\n")
            sending = asyncio.create_task(
                loop.sock_sendall(deaf, request * 100_000))
            # Long enough for the answers to fill what lies between the two.
            await asyncio.wait({sending}, timeout=2.0)
            served.door.aclose()
            served.door.close_connections()
            try:
                await asyncio.wait_for(serving, WAIT)
            finally:
                sending.cancel()
                with contextlib.suppress(asyncio.CancelledError, OSError):
                    await sending

    asyncio.run(scenario())


def test_a_connection_taken_after_the_connections_were_ended_is_ended(
        ) -> None:
    async def scenario() -> None:
        async with _served(Echo()) as served, asyncio.timeout(WAIT):
            # Not closed to new ones, so that the late one is sure to be taken.
            served.door.close_connections()
            reader, writer = await asyncio.open_connection(*served.address)
            try:
                with contextlib.suppress(ConnectionResetError):
                    assert await reader.read() == b""
            finally:
                writer.close()

    asyncio.run(scenario())


def test_a_server_that_cannot_start_is_an_ordinary_failure(
        monkeypatch) -> None:
    async def broken(scope, receive, send) -> None:
        raise RuntimeError("no lifespan")

    monkeypatch.setattr(Server, "streamable_http_app",
                        lambda self, **kwargs: broken)

    async def scenario() -> None:
        served = Served(Echo())
        # A SystemExit is no Exception and would pass through this.
        with pytest.raises(ToolsDoorFailed):
            await asyncio.wait_for(served.door.serve(), WAIT)

    asyncio.run(scenario())
    assert issubclass(ToolsDoorFailed, Exception)
    assert not issubclass(ToolsDoorFailed, SystemExit)


def test_the_signal_handlers_are_left_as_they_were() -> None:
    def handlers() -> list[object]:
        return [signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)]

    async def scenario() -> None:
        before = handlers()
        async with _served(Echo()) as served:
            await _call(served, {"text": "a"})
            assert handlers() == before
        assert handlers() == before

    asyncio.run(scenario())
