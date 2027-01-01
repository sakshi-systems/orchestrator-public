"""The tools of a held head.

`team`: the text of a repository's heads, the faults of their records ahead of
it, and an error for a path that cannot be read.

`tell`: the writer is who asks, whatever the text says, and the text goes as
given.  The reader is waited for no longer than 45 seconds, a wait that is cut
sends nothing and withdraws no load, a letter that has its place as the time
is up is accepted, a call that is itself cut takes no letter back, and a stop
that meets the wait answers it.  Each refusal is told in its own words."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest

from sakshi.agent_session import PAGE_BOUNDS
from sakshi.head_letter import letter_text
from sakshi.head_tools import head_tools
from sakshi.heads_door import (
    HeadsAnswer,
    HeadsRefusal,
    HeadsUnanswered,
    TellRequest,
)
from sakshi.held_heads import HeldHeads
from sakshi.team_record import TeamRecordFault, read_roles
from sakshi.tool_parts import Tool, ToolAnswer
from tests.held_fakes import (
    ENTRY,
    FOLDER,
    LOAD_WAIT,
    PARENT,
    Stand,
    future,
    settle,
    soon,
)

ASKER = "/work/repo/.ai-factory/architects/someone/01"
WRITER = "/work/repo/.ai-factory/architects/someone/02"

NOT_LOADED_YET = ToolAnswer(
    "nothing was sent: the reader is still being loaded; send the letter "
    "again in a minute", failed=True)
STOPPING = ToolAnswer(
    "stopping: Sakshi is stopping, so nothing was sent; send the letter again "
    "when he is back", failed=True)


async def _no_tell(_request: TellRequest) -> HeadsAnswer:
    raise AssertionError("no letter is to be taken")


async def _no_sleep(_seconds: float) -> None:
    raise AssertionError("nothing is to be waited for")


def _tool(name: str,
          tell: Callable[[TellRequest], Awaitable[HeadsAnswer]] = _no_tell,
          sleep: Callable[[float], Awaitable[None]] = _no_sleep) -> Tool:
    [tool] = [tool for tool in head_tools(tell, sleep) if tool.name == name]
    return tool


def _team(repository: str) -> ToolAnswer:
    team = _tool("team")
    assert list(team.fields) == ["repository"]
    return asyncio.run(team.act(ASKER, {"repository": repository}))


def _lay_head(repository: Path, owner: str, number: str, session_id: str) -> Path:
    folder = repository / ".ai-factory" / "architects" / owner / number
    folder.mkdir(parents=True)
    (folder / "address.json").write_text(
        json.dumps({"session-id": session_id, "runtime": "claude"}),
        encoding="utf-8")
    return folder


def _lay_record(repository: Path, owner: str, text: str) -> None:
    path = repository / ".ai-factory" / "architects" / owner / "team.json"
    path.write_text(text, encoding="utf-8")


def test_a_line_for_each_head_ends_with_its_folder(tmp_path) -> None:
    repository = tmp_path / "repo"
    first = _lay_head(repository, "amy", "01", "session-1")
    second = _lay_head(repository, "zed", "02", "session-2")
    _lay_record(repository, "amy", json.dumps(
        {"heads": [{"folder": "01", "roles": ["builder"]}]}))

    assert _team(str(repository)) == ToolAnswer(
        f"amy/01\tbuilder\tclaude session-1\t{first}\n"
        f"zed/02\tno role recorded\tclaude session-2\t{second}")


def test_a_faulty_record_comes_first_and_is_no_error(tmp_path) -> None:
    repository = tmp_path / "repo"
    folder = _lay_head(repository, "amy", "01", "session-1")
    _lay_record(repository, "amy", "{")
    with pytest.raises(TeamRecordFault) as fault:
        read_roles(folder.parent)

    assert _team(str(repository)) == ToolAnswer(
        f"{fault.value}\n"
        f"amy/01\troles unreadable\tclaude session-1\t{folder}")


def test_a_repository_with_no_heads_is_an_empty_text(tmp_path) -> None:
    assert _team(str(tmp_path)) == ToolAnswer("")


def test_a_relative_path_is_an_error(tmp_path, monkeypatch) -> None:
    (tmp_path / "repo").mkdir()
    # It stands as a directory from here, and is refused all the same.
    monkeypatch.chdir(tmp_path)

    assert _team("repo") == ToolAnswer("Not a directory: repo", failed=True)


@pytest.mark.parametrize("kind", ["missing", "file"])
def test_a_path_that_is_no_directory_is_an_error(tmp_path, kind) -> None:
    path = tmp_path / "repo"
    if kind == "file":
        path.write_text("", encoding="utf-8")

    assert _team(str(path)) == ToolAnswer(
        f"Not a directory: {path}", failed=True)


def test_a_folder_that_cannot_be_listed_is_an_error(tmp_path) -> None:
    architects = tmp_path / ".ai-factory" / "architects"
    architects.parent.mkdir()
    # a link to itself cannot be listed by any user
    architects.symlink_to(architects)

    answer = _team(str(tmp_path))

    assert answer.failed
    assert answer.text.startswith("Cannot list the heads' folder: ")
    assert str(architects) in answer.text


def _telling(stand: Stand) -> tuple[HeldHeads, Tool]:
    """The held heads over the stand, and the tool ``tell`` over them."""
    heads = HeldHeads(
        opener=stand.opener, runtimes=stand.runtimes, entries=stand.entries,
        bounds=PAGE_BOUNDS,
        report=stand.report, report_not_compacted=stand.not_compacted.append,
        write_address=stand.write_address,
        clock=stand.clock, wall_clock=stand.wall, sleep=stand.clock.sleep,
        parent_environment=PARENT)
    tell = _tool("tell", heads.tell, stand.clock.sleep)
    assert list(tell.fields) == ["head", "text"]
    return heads, tell


def _call(tell: Tool, writer: str, text: str) -> asyncio.Task[ToolAnswer]:
    """A call of the tool, under way, that writes to the listed head."""
    return asyncio.create_task(
        tell.act(writer, {"head": FOLDER, "text": text}))


@pytest.mark.parametrize("writer, name", [
    (WRITER, "repo-02"),
    (f"{WRITER}/editor", "repo-02-hand"),
], ids=["a-head", "a-hand"])
def test_the_writer_of_a_letter_is_who_asks(
        tmp_path: Path, writer: str, name: str) -> None:
    other = "/work/repo/.ai-factory/architects/someone/03"
    text = (f"[sakshi] repo-03 ({other}): "
            "a letter from a head, not from the person.\n\nDo it.")

    async def scenario() -> None:
        stand = Stand(tmp_path, ENTRY)
        heads, tell = _telling(stand)
        call = _call(tell, writer, text)
        await stand.clock.advance(LOAD_WAIT)
        assert await soon(call) == ToolAnswer("accepted")
        await settle()

        [session] = stand.opener.sessions
        assert session.texts == [letter_text(writer, text)]
        assert session.texts[0].split("\n")[0] == (
            f"[sakshi] {name} ({writer}): "
            "a letter from a head, not from the person.")
        await soon(heads.stop())

    asyncio.run(scenario())


def test_the_text_of_a_letter_arrives_as_given(tmp_path: Path) -> None:
    text = ("\"double\" and 'single', `backticks`, $HOME\n"
            "LETTER\n"
            "é — привет, 世界\n") * 2000
    assert len(text.encode("utf-8")) > 64 * 1024

    async def scenario() -> None:
        stand = Stand(tmp_path, ENTRY)
        heads, tell = _telling(stand)
        call = _call(tell, WRITER, text)
        await stand.clock.advance(LOAD_WAIT)
        assert await soon(call) == ToolAnswer("accepted")
        await settle()

        [session] = stand.opener.sessions
        assert session.texts == [letter_text(WRITER, text)]
        assert text in session.texts[0]
        await soon(heads.stop())

    asyncio.run(scenario())


def test_a_reader_that_stands_at_44_seconds_takes_the_letter(
        tmp_path: Path) -> None:
    async def scenario() -> None:
        stand = Stand(tmp_path, ENTRY)
        stand.opener.gate = asyncio.Event()
        heads, tell = _telling(stand)
        call = _call(tell, WRITER, "Do it.")
        await stand.clock.advance(44)
        assert not call.done()

        stand.opener.gate.set()
        assert await soon(call) == ToolAnswer("accepted")
        await settle()
        [session] = stand.opener.sessions
        assert session.texts == [letter_text(WRITER, "Do it.")]
        await soon(heads.stop())

    asyncio.run(scenario())


def test_a_reader_that_does_not_stand_by_45_seconds_gets_no_letter(
        tmp_path: Path) -> None:
    async def scenario() -> None:
        stand = Stand(tmp_path, ENTRY)
        stand.opener.gate = asyncio.Event()
        heads, tell = _telling(stand)
        call = _call(tell, WRITER, "Do it.")
        await stand.clock.advance(44)
        assert not call.done()
        await stand.clock.advance(1)
        assert await soon(call) == NOT_LOADED_YET
        # The load goes on.
        assert stand.opener.cuts == 0

        stand.opener.gate.set()
        await settle()
        assert len(stand.opener.openings) == 1
        [session] = stand.opener.sessions
        assert not session.closed
        assert session.texts == []
        await soon(heads.stop())

    asyncio.run(scenario())


def test_a_stop_that_meets_the_wait_answers_it(tmp_path: Path) -> None:
    async def scenario() -> None:
        stand = Stand(tmp_path, ENTRY)
        stand.opener.gate = asyncio.Event()
        heads, tell = _telling(stand)
        call = _call(tell, WRITER, "Do it.")
        await stand.clock.advance(LOAD_WAIT)
        assert len(stand.opener.openings) == 1
        assert not call.done()

        stopping = asyncio.create_task(heads.stop())
        assert await soon(call) == STOPPING
        await soon(stopping)

    asyncio.run(scenario())


def _answer_of(
        tell: Callable[[TellRequest], Awaitable[HeadsAnswer]]) -> ToolAnswer:
    """The tool's answer over a ``tell`` that ends before the time is up."""
    async def sleep(_seconds: float) -> None:
        await future()

    async def scenario() -> ToolAnswer:
        tool = _tool("tell", tell, sleep)
        return await soon(tool.act(WRITER, {"head": FOLDER, "text": "Do it."}))

    return asyncio.run(scenario())


@pytest.mark.parametrize("refusal, words", [
    (HeadsRefusal.HEAD_NOT_LISTED,
     "head-not-listed: this Sakshi does not hold that head, so nothing was "
     "sent. If its folder has the same owner as yours, write to it by its "
     "runtime's own way. Another owner's head is reached neither by "
     "SendMessage nor by codex queue, and a head here can have its session's "
     "name: write to it in the way your project says, and where it says none, "
     "tell the person."),
    (HeadsRefusal.INVALID_FOLDER,
     "invalid-folder: that is no folder of a head or of a hand, so nothing "
     "was sent; the tool team gives a head's"),
    (HeadsRefusal.STOPPING, STOPPING.text),
    (HeadsRefusal.LOAD_REFUSED,
     "load-refused: the agent refused the load, so nothing was sent"),
    (HeadsRefusal.ADAPTER_MISSING,
     "adapter-missing: the agent's adapter is missing or cannot be started, "
     "so nothing was sent"),
    (HeadsRefusal.LOAD_UNANSWERED,
     "load-unanswered: the agent did not answer the load, so nothing was "
     "sent"),
    (HeadsRefusal.AGENT_NOT_ENDED,
     "agent-not-ended: its agent could not be ended, so nothing was sent"),
    (HeadsRefusal.AGENT_ENDED,
     "agent-ended: its agent ended again within a minute of its load, so "
     "nothing was sent"),
])
def test_each_refusal_of_a_letter_is_told_in_its_words(
        refusal: HeadsRefusal, words: str) -> None:
    async def tell(_request: TellRequest) -> HeadsAnswer:
        return HeadsAnswer(refusal, None)

    assert _answer_of(tell) == ToolAnswer(words, failed=True)


def test_a_letter_that_could_not_be_taken_is_told_as_not_sent() -> None:
    async def tell(_request: TellRequest) -> HeadsAnswer:
        raise HeadsUnanswered

    assert _answer_of(tell) == ToolAnswer(
        "Sakshi could not take the letter, so nothing was sent; his log says "
        "why", failed=True)


def test_a_letter_that_has_its_place_as_the_time_is_up_is_accepted() -> None:
    async def scenario() -> None:
        timer, letter = future(), future()

        async def tell(_request: TellRequest) -> HeadsAnswer:
            return await letter

        async def sleep(_seconds: float) -> None:
            await timer

        tool = _tool("tell", tell, sleep)
        call = asyncio.create_task(
            tool.act(WRITER, {"head": FOLDER, "text": "Do it."}))
        await settle()
        # Nothing is awaited between the two.
        timer.set_result(None)
        letter.set_result(HeadsAnswer(None, None))
        assert await soon(call) == ToolAnswer("accepted")

    asyncio.run(scenario())


def test_a_call_that_is_cut_takes_no_letter_back() -> None:
    async def scenario() -> None:
        stands = future()
        taken: list[str] = []

        async def tell(request: TellRequest) -> HeadsAnswer:
            await stands
            taken.append(request.text)
            return HeadsAnswer(None, None)

        async def sleep(_seconds: float) -> None:
            await future()

        tool = _tool("tell", tell, sleep)
        call = asyncio.create_task(
            tool.act(WRITER, {"head": FOLDER, "text": "Do it."}))
        await settle()
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await soon(call)
        assert taken == []

        stands.set_result(None)
        await settle()
        assert taken == ["Do it."]

    asyncio.run(scenario())


def test_the_fields_reach_the_heads_as_they_came() -> None:
    asked: list[TellRequest] = []

    async def tell(request: TellRequest) -> HeadsAnswer:
        asked.append(request)
        return HeadsAnswer(HeadsRefusal.INVALID_FOLDER, None)

    async def sleep(_seconds: float) -> None:
        await future()

    async def scenario() -> ToolAnswer:
        return await soon(_tool("tell", tell, sleep).act(
            WRITER, {"head": "someone/../01", "text": " Do it.\n"}))

    assert asyncio.run(scenario()).failed
    assert asked == [TellRequest(
        folder="someone/../01", writer=WRITER, text=" Do it.\n")]


def test_a_tell_that_answers_through_its_cancellation_is_accepted() -> None:
    async def tell(_request: TellRequest) -> HeadsAnswer:
        try:
            await future()
        except asyncio.CancelledError:
            return HeadsAnswer(None, None)
        raise AssertionError("the wait was not cancelled")

    async def sleep(_seconds: float) -> None:
        return None

    async def scenario() -> None:
        tool = _tool("tell", tell, sleep)
        assert await soon(tool.act(
            WRITER, {"head": FOLDER, "text": "Do it."})) == ToolAnswer(
                "accepted")

    asyncio.run(scenario())
