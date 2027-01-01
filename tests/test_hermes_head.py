"""A head on Hermes: a `hermes` that the agent's `PATH` does not hold is a
missing adapter, and over the stand-in library a held head is started with its
folder and roles, compacted on its word and started again, with no session
named, whether or not the model streams."""

from __future__ import annotations

import asyncio
import os

import pytest

from sakshi.acp_session import AcpOpener
from sakshi.agent_session import PAGE_BOUNDS, AgentFailure, ContextFill, HoldReason
from sakshi.heads_door import HeadsAnswer, HeadsRequest
from sakshi.held_heads import HeldHeads
from sakshi.hermes_runtime import HermesRuntime
from tests.held_fakes import PARENT, WALL, Stand, soon, until
from tests.test_acp_session import WAIT, FakeLibrary, library
from tests.test_hermes_reader import COMPACTION, PLAIN_TURN

NOTICE = "[sakshi]\nYour context is"

MESSAGE, USAGE = PLAIN_TURN


def _turn(text: str, used: int, *, streamed: bool) -> list[dict]:
    """The plain turn with its message and fill changed.  With a model that
    does not stream, the fill comes first and the message after it."""
    message = {**MESSAGE, "content": {**MESSAGE["content"], "text": text}}
    fill = {**USAGE, "used": used}
    return [message, fill] if streamed else [fill, message]


def test_a_hermes_that_is_not_on_the_path_is_a_missing_adapter(
        tmp_path) -> None:
    empty = tmp_path / "bin"
    empty.mkdir()

    async def scenario() -> None:
        with pytest.raises(AgentFailure) as raised:
            await soon(AcpOpener(PAGE_BOUNDS).open(
                cwd=tmp_path, model="provider:model", effort="high",
                session_id=None, environment={"PATH": str(empty)},
                runtime=HermesRuntime()))

        assert raised.value.reason is HoldReason.ADAPTER_MISSING
        assert "hermes" in raised.value.detail

    asyncio.run(scenario())


@pytest.mark.parametrize("streamed", [True, False],
                         ids=["streamed", "unstreamed"])
def test_a_hermes_head_is_held_compacted_and_started_again(
        library: FakeLibrary, tmp_path, streamed) -> None:
    head_folder = tmp_path / "repo/.ai-factory/architects/someone/01"
    head_folder.mkdir(parents=True)
    folder = str(head_folder)
    # Newer than the floor recorded when the head is listed.
    snapshot = head_folder / "snapshot.md"
    snapshot.write_text("snapshot", encoding="utf-8")
    os.utime(snapshot, (WALL + 1, WALL + 1))
    start = (f"/agent-architect Your folder: {folder}. "
             "Your roles: razor, navigator.")
    initial = f"{start}\n\nStartup notice"
    compacted = f"{start}\n\nCompaction notice"
    starts: list[str] = []
    script_calls: list[tuple[str, str, str]] = []

    async def start_scripts(folder: str, session_id: str,
                            source: str) -> str:
        script_calls.append((folder, session_id, source))
        return {"startup": "Startup notice", "compact": "Compaction notice"}[source]

    def answer(prompt: str | list[dict]) -> list[dict]:
        if prompt in (initial, compacted):
            starts.append(prompt)
            # half of the window on the first start, little on the second
            return _turn("started", 300000 if len(starts) == 1 else 1010,
                         streamed=streamed)
        if prompt == "/compact":
            return COMPACTION
        assert prompt.startswith(NOTICE)
        return _turn(f"ready\nCOMPACT_READY {snapshot}", 300000,
                     streamed=streamed)

    library.agent.on_prompt = answer

    def prompts() -> list:
        return [call.args[0] for call in library.agent.called("prompt")]

    fills: list[ContextFill | None] = []

    async def stop_scripts(address: str, session_id: str,
                           fill: ContextFill | None) -> str | None:
        assert (address, session_id) == (folder, "s-new")
        fills.append(fill)
        if fill is not None and fill.used * 2 >= fill.size:
            return "Your context is half full. Prepare to compact."
        return None

    async def scenario() -> None:
        stand = Stand(tmp_path)
        heads = HeldHeads(
            opener=AcpOpener(PAGE_BOUNDS),
            runtimes={"hermes": HermesRuntime(start_scripts)},
            entries=stand.entries, bounds=PAGE_BOUNDS,
            report=stand.report,
            report_not_compacted=stand.not_compacted.append,
            write_address=stand.write_address,
            clock=stand.clock, wall_clock=stand.wall,
            sleep=stand.clock.sleep,
            stop_scripts=stop_scripts,
            parent_environment={**PARENT, "SAKSHI_HEAD": "/another/head"})

        held = await soon(heads.hold(HeadsRequest(
            "hold", folder, "hermes", "provider:model", "high", None, False,
            ("razor", "navigator"))))
        assert held == HeadsAnswer(None, "s-new")

        # The agent's calls run on threads of their own and the head's clock
        # is the test's, so the clock is moved until the notice is out.
        async with asyncio.timeout(WAIT):
            while not any(prompt.startswith(NOTICE) for prompt in prompts()):
                await stand.clock.advance(PAGE_BOUNDS.idle_look)
                await asyncio.sleep(0.001)

        await until(lambda: len(prompts()) >= 4)
        await until(lambda: (entry := stand.entries.get(folder)) is not None
                    and not entry.start_owed)

        async with asyncio.timeout(WAIT):
            while len(fills) < 2:
                await stand.clock.advance(PAGE_BOUNDS.idle_look)
                await asyncio.sleep(0.001)
        assert fills == [ContextFill(300000, 600000), ContextFill(1010, 600000)]

        given = prompts()
        assert len(given) == 4
        assert given[1].startswith(NOTICE)
        assert [given[0], *given[2:]] == [initial, "/compact", compacted]
        assert script_calls == [
            (folder, "s-new", "startup"), (folder, "s-new", "compact")]
        assert not any(prompt.startswith("/rename") for prompt in given)

        [call] = library.calls
        assert call.args == ("hermes",)
        assert call.kwargs["command"] == [
            "hermes", "-p", "sakshi-heads", "acp"]
        # Neither the parent's address nor the head's own is passed, and only
        # the two names that keep the machine off the proxy are added.
        assert call.kwargs["agent_env"] == {
            **PARENT, "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}

        assert stand.entries.get(folder).runtime == "hermes"

        await soon(heads.stop())
        assert stand.not_compacted == []
        assert stand.report.calls == []

    asyncio.run(scenario())
