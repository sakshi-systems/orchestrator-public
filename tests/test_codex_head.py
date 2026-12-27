"""A head on Codex over the stand-in library: it is refused without the
adapter of this release, and held it is named, started, compacted on its word
and started again."""

from __future__ import annotations

import asyncio
import os

import pytest

from sakshi.acp_session import AcpOpener
from sakshi.agent_session import PAGE_BOUNDS, AgentFailure, ContextFill, HoldReason
from sakshi.codex_runtime import CodexRuntime
from sakshi.heads_door import HeadsAnswer, HeadsRequest
from sakshi.held_heads import HeldHeads
from tests.held_fakes import PARENT, RENAME, WALL, Stand, soon, until
from tests.test_acp_session import WAIT, FakeLibrary, library
from tests.test_adapter import lay
from tests.test_codex_reader import COMPACTION, PLAIN_TURN

CURRENT = {"@agentclientprotocol/codex-acp": "2.16.1",
           "@openai/codex": "0.178.0"}
START = "$agent-architect"
NOTICE = "[sakshi]\nYour context is"

ACTIVE, MESSAGE, USAGE, IDLE = PLAIN_TURN


def _turn(text: str, used: int) -> list[dict]:
    """The plain turn with its message and fill changed."""
    return [ACTIVE,
            {**MESSAGE, "content": {**MESSAGE["content"], "text": text}},
            {**USAGE, "used": used},
            IDLE]


@pytest.mark.parametrize("dependencies", [
    None,
    {**CURRENT, "@openai/codex": "0.177.0"},
], ids=["empty-state-directory", "older-adapter"])
def test_a_codex_head_is_not_opened_without_this_release_s_adapter(
        library: FakeLibrary, tmp_path, dependencies) -> None:
    if dependencies is not None:
        folder = tmp_path / "codex-adapter"
        folder.mkdir()
        lay(folder, dependencies)

    async def scenario() -> None:
        with pytest.raises(AgentFailure) as raised:
            await soon(AcpOpener(PAGE_BOUNDS).open(
                cwd=tmp_path, model="gpt", effort="high", session_id=None,
                environment={}, runtime=CodexRuntime(tmp_path)))

        assert raised.value.reason is HoldReason.ADAPTER_MISSING
        assert "sakshi setup" in raised.value.detail
        assert library.calls == []

    asyncio.run(scenario())


def test_a_codex_head_is_held_compacted_and_started_again(
        library: FakeLibrary, tmp_path) -> None:
    state = tmp_path / "state"
    adapter = state / "codex-adapter"
    adapter.mkdir(parents=True)
    lay(adapter, CURRENT)
    head_folder = tmp_path / "repo/.ai-factory/architects/someone/01"
    head_folder.mkdir(parents=True)
    folder = str(head_folder)
    # Newer than the floor recorded when the head is listed.
    snapshot = head_folder / "snapshot.md"
    snapshot.write_text("snapshot", encoding="utf-8")
    os.utime(snapshot, (WALL + 1, WALL + 1))
    starts: list[str] = []

    def answer(prompt: str | list[dict]) -> list[dict]:
        if prompt == RENAME:
            return [ACTIVE, IDLE]
        if prompt == START:
            starts.append(prompt)
            # half of the window on the first start, little on the second
            return _turn("started", 47500 if len(starts) == 1 else 1010)
        if prompt == "/compact":
            return COMPACTION
        assert prompt.startswith(NOTICE)
        return _turn(f"ready\nCOMPACT_READY {snapshot}", 47500)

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
            runtimes={"codex": CodexRuntime(state)},
            entries=stand.entries, bounds=PAGE_BOUNDS,
            report=stand.report,
            report_not_compacted=stand.not_compacted.append,
            write_address=stand.write_address,
            clock=stand.clock, wall_clock=stand.wall,
            sleep=stand.clock.sleep,
            stop_scripts=stop_scripts,
            parent_environment={
                **PARENT, "CODEX_PATH": "/tools/codex",
                "CODEX_THREAD_ID": "parent-thread",
                "CODEX_SESSION_ID": "parent-session",
                "CODEX_TOOL_CALL_ID": "parent-call"})

        held = await soon(heads.hold(HeadsRequest(
            "hold", folder, "codex", "gpt", "high", None, False, None)))
        assert held == HeadsAnswer(None, "s-new")

        # The agent's calls run on threads of their own and the head's clock
        # is the test's, so the clock is moved until the notice is out.
        async with asyncio.timeout(WAIT):
            while not any(prompt.startswith(NOTICE) for prompt in prompts()):
                await stand.clock.advance(PAGE_BOUNDS.idle_look)
                await asyncio.sleep(0.001)

        await until(lambda: len(prompts()) >= 6)
        await until(lambda: (entry := stand.entries.get(folder)) is not None
                    and not entry.start_owed)

        async with asyncio.timeout(WAIT):
            while len(fills) < 2:
                await stand.clock.advance(PAGE_BOUNDS.idle_look)
                await asyncio.sleep(0.001)
        assert fills == [ContextFill(47500, 95000), ContextFill(1010, 95000)]

        given = prompts()
        assert given[2].startswith(NOTICE)
        assert given[:2] + given[3:] == [
            RENAME, START, "/compact", RENAME, START]

        [start] = library.calls
        assert start.args == ("codex",)
        assert start.kwargs["command"] == [
            str(adapter / "node_modules/.bin/codex-acp")]
        environment = start.kwargs["agent_env"]
        assert environment["SAKSHI_HEAD"] == folder
        assert "CODEX_CONFIG" in environment
        assert not {"CODEX_PATH", "CODEX_THREAD_ID", "CODEX_SESSION_ID",
                    "CODEX_TOOL_CALL_ID", "DISABLE_AUTO_COMPACT"
                    } & set(environment)

        entry = stand.entries.get(folder)
        assert (entry.runtime, entry.start_owed) == ("codex", False)

        await soon(heads.stop())
        assert stand.not_compacted == []
        assert stand.report.calls == []

    asyncio.run(scenario())
