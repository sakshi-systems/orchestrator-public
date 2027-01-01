"""The heads Sakshi holds: the start loads the owed heads and those of a
runtime loaded at the start, side by side, and no other, an empty list waits
for nothing, a head that cannot be loaded stops alone, new acts are
refused while admitted ones end, one folder has one head and a stop stops the
heads side by side.

A ``hold`` and a ``release`` are answered by their outcome: the first refusal
that applies, the session a ``hold`` was given held for its folder until its
load has ended, what a command gives laid over the head's entry, the roles a
``hold`` was given recorded before its load begins and told by a turn, to a
standing head where they differ and to a loaded one where no start is owed, and
a failure that is no refusal told once and left unanswered.  A ``release`` of a
head takes its listed hand with it, in one write, and answers once both agents
have ended.

A ``stand`` is answered once every listed head of the name has its agent: it
joins a load under way or begins one, waits for no turn, and answers with what
that load failed with, or with the stop or the release that met the wait.

A ``tell`` is accepted once the listed head of the folder, also one reached
through a link, has its agent and the letter its place in the queue: it waits
for no turn and for no owed start, and the head reads the letter behind both.
What keeps the head from standing is the answer, with nothing queued.  A
``tell`` with no writer is a run's letter, given a first line of its own and
answered only once its prompt has been handed to the agent: behind a running
turn and an overdue change, refused where a stop or a release meets it while it
waits, left unanswered where no agent stands at its turn, and handed over though
its command is cancelled.

A ``held`` is answered from the list with the listed head's runtime, also one
reached through a link, and loads nobody.

A head's word that it is ready to compact reaches its cycle: the head is
compacted and started again, or told what is missing in one turn.

A window's prompt goes the whole way to the agent: behind a compaction and the
start after it, handed over though the call that sent it is cancelled, and
refused for a text that is no head's folder, for which no head is made.

Where the settings name what a hand runs on, a ``hold`` of a head with no
listed hand opens the hand first and then loads the head, which is told of it.
The order holds through a failure of either, a release, a stop, a cancelled
command and ``hold``s that meet.  What a hand runs on is what the settings say
at that ``hold``; a settings file that cannot be used refuses it with no role
written and nothing opened, and a ``hold`` that is to give no hand reads
nothing.

A reader and a prompt of a listed head with no agent load it: the prompt is
handed over after the load, and both are refused with the clause of a load that
fails, which is reported to nobody.

The listed heads with no agent and no load under way are given by their
runtime, and a load of one begun with nobody waiting for it is reported where it
fails and ended by a stop."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

import pytest
from foundation.locator import identity_of_folder

from sakshi.agent_session import (
    NOT_HELD_CLAUSES,
    PAGE_BOUNDS,
    CompactionCompleted,
    ContextFill,
    HeadSaid,
    HoldReason,
    TurnFailed,
    TurnLost,
)
from sakshi.head_address import HeadAddress
from sakshi.heads_door import (
    HeadsAnswer,
    HeadsRefusal,
    HeadsRequest,
    HeadsUnanswered,
    HeldRequest,
    StandRequest,
    TellRequest,
)
from sakshi.head_letter import letter_text
from sakshi.held_head import (
    ClosedBy, GateClosed, HeldWish, PromptScriptsProtocol, StopScriptsProtocol,
)
from sakshi.held_heads import HeldHeads
from sakshi.held_list import HeldEntry, HeldList
from sakshi.sakshi_settings import HandSettings, SettingsUnusable
from sakshi.tool_parts import HeadKeys, ToolsGiver
from sakshi.team_record import (
    RECORD_NAME,
    TeamRecordFault,
    read_roles,
    write_roles,
)
from sakshi.window import HeadRefusal, HeadRefused
from tests.held_fakes import (
    BOTH,
    COMPACT,
    ENTRY,
    FOLDER,
    LOAD_WAIT,
    OWING,
    PARENT,
    PUT,
    RENAME,
    RETRY,
    RUNTIMES,
    START,
    TURN,
    WALL,
    FakeSession,
    OtherRuntime,
    PromptCalls,
    Stand,
    compacts_on,
    settle,
    soon,
    until,
)

SECOND_FOLDER = "/work/repo/.ai-factory/architects/someone/02"
THIRD_FOLDER = "/work/repo/.ai-factory/architects/someone/03"
UNLISTED_FOLDER = "/work/repo/.ai-factory/architects/someone/09"

SECOND = HeldEntry(SECOND_FOLDER, "claude", "session-2", "opus", "high",
                   False, PUT)
THIRD = HeldEntry(THIRD_FOLDER, "claude", "session-3", "sonnet", "medium",
                  False, PUT)


def heads_of(stand: Stand, *,
             stop_scripts: StopScriptsProtocol | None = None,
             prompt_scripts: PromptScriptsProtocol | None = None,
             hand: (HandSettings | Callable[[], HandSettings | None]
                    | None) = None) -> HeldHeads:
    if isinstance(hand, HandSettings):
        setting = hand

        def hand() -> HandSettings:
            return setting

    return HeldHeads(
        opener=stand.opener, runtimes=stand.runtimes, entries=stand.entries,
        bounds=PAGE_BOUNDS,
        report=stand.report, report_not_compacted=stand.not_compacted.append,
        write_address=stand.write_address,
        clock=stand.clock, wall_clock=stand.wall, sleep=stand.clock.sleep,
        parent_environment=PARENT, stop_scripts=stop_scripts,
        prompt_scripts=prompt_scripts, hand=hand, tools=stand.tools)


def test_the_giver_of_the_tools_reaches_the_heads(tmp_path: Path):
    async def main():
        keys = HeadKeys()
        stand = Stand(tmp_path, ENTRY, tools=ToolsGiver(
            keys, "sakshi", "http://127.0.0.1:5000/mcp"))
        heads = heads_of(stand)
        try:
            await first_loaded(stand, heads)
            [opening] = stand.opener.openings
            assert keys.folder_of(opening.tools.key) == FOLDER
        finally:
            await soon(heads.stop())

    asyncio.run(main())


def test_loaded_heads_receive_the_stop_scripts(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        calls = []

        async def scripts(folder, session_id, fill):
            calls.append((folder, session_id, fill))
            return "Script output"

        heads = heads_of(stand, stop_scripts=scripts)
        try:
            session = await first_loaded(stand, heads)
            fill = ContextFill(10, 100)
            session.tell(fill)
            session.tell(HeadSaid("The head finished."))
            await stand.clock.advance(2 * PAGE_BOUNDS.idle_look)
            assert calls == [(FOLDER, session.session_id, fill)]
            assert session.prompts == ["[sakshi]\nScript output"]
        finally:
            await soon(heads.stop())

    asyncio.run(main())


def test_the_start_loads_the_owed_and_those_of_a_runtime_loaded_at_it(
        tmp_path: Path):
    async def main():
        other = OtherRuntime()
        other.loaded_at_start = True
        stand = Stand(
            tmp_path, OWING,
            entry_of(SECOND_FOLDER, "session-2", runtime="other"), THIRD,
            runtimes={**RUNTIMES, "other": other})
        heads = heads_of(stand)
        begun = stand.clock.now
        heads.start()

        await stand.clock.advance(LOAD_WAIT - 1)
        assert stand.opener.openings == []
        await stand.clock.advance(1)

        assert sorted(o.session_id for o in stand.opener.openings) == [
            "session-1", "session-2"]
        assert {o.at for o in stand.opener.openings} == {begun + LOAD_WAIT}
        assert not heads.head(THIRD_FOLDER).held

        # The head left alone was made at the start, so it has no wait left.
        assert await soon(heads.stand(StandRequest("repo-03"))) == accepted()
        assert [(o.session_id, o.at) for o in stand.opener.openings[2:]] == [
            ("session-3", begun + LOAD_WAIT)]
        assert stand.opener.violations == []
        await soon(heads.stop())

    asyncio.run(main())


def test_an_empty_list_waits_for_nothing(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    async def main():
        stand = Stand(tmp_path)
        heads = heads_of(stand)
        begun = stand.clock.now

        heads.start()
        await settle()
        await soon(heads.stop())

        assert stand.opener.openings == []
        assert stand.entries.writes == 0
        assert not (tmp_path / "heads.json").exists()
        assert stand.clock.now == begun

    asyncio.run(main())
    assert capsys.readouterr() == ("", "")


def test_a_head_that_cannot_be_loaded_stops_alone(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY, SECOND)
        stand.opener.failures = [HoldReason.LOAD_REFUSED]
        heads = heads_of(stand)
        await first_loaded(stand, heads)
        await until(lambda: stand.report.calls)
        await settle()

        assert [(folder, reason)
                for folder, reason, _thread in stand.report.calls] == [
            (FOLDER, HoldReason.LOAD_REFUSED)]
        assert stand.entries.get(FOLDER) == ENTRY
        assert not heads.head(FOLDER).held
        assert heads.head(SECOND_FOLDER).held
        await soon(heads.stop())

    asyncio.run(main())


def test_new_acts_are_refused_while_the_admitted_ones_end(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        session.blocked.add("work")
        running = asyncio.create_task(heads.head(FOLDER).turn("work"))
        waiting = asyncio.create_task(heads.head(FOLDER).turn("queued"))
        await settle()

        heads.close_to_new()
        heads.close_to_new()
        with pytest.raises(GateClosed) as refused:
            await soon(heads.head(FOLDER).turn("more"))
        assert refused.value.by is ClosedBy.STOP

        session.release_turn()
        assert (await soon(running)).text == "answer to work"
        assert (await soon(waiting)).text == "answer to queued"
        assert session.closes == 0

        with pytest.raises(GateClosed) as late:
            await soon(heads.head(SECOND_FOLDER).load())
        assert late.value.by is ClosedBy.STOP
        assert len(stand.opener.openings) == 1
        await soon(heads.stop())

    asyncio.run(main())


def test_an_end_after_the_refusal_is_not_loaded_again(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        session.blocked.add("work")
        running = asyncio.create_task(heads.head(FOLDER).turn("work"))
        await settle()

        heads.close_to_new()
        session.end()
        with pytest.raises(TurnLost):
            await soon(running)
        await stand.clock.advance(PAGE_BOUNDS.idle_look + LOAD_WAIT)

        assert len(stand.opener.openings) == 1
        assert not session.closed
        await soon(heads.stop())
        assert session.closed

    asyncio.run(main())


def test_one_folder_has_one_head(tmp_path: Path):
    heads = heads_of(Stand(tmp_path, ENTRY))

    assert heads.head(FOLDER) is heads.head(FOLDER)
    assert heads.head(UNLISTED_FOLDER) is heads.head(UNLISTED_FOLDER)
    assert heads.head(FOLDER) is not heads.head(UNLISTED_FOLDER)


def test_a_stop_stops_the_heads_side_by_side(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY, SECOND)
        heads = heads_of(stand)
        await first_loaded(stand, heads)
        for session in stand.opener.sessions:
            session.blocked.add("work")
        turns = [asyncio.create_task(heads.head(folder).turn("work"))
                 for folder in (FOLDER, SECOND_FOLDER)]
        await settle()

        stopping = asyncio.create_task(heads.stop())
        await settle()
        assert not stopping.done()
        await stand.clock.advance(TURN)
        await soon(stopping)

        assert [session.closed for session in stand.opener.sessions] == [
            True, True]
        for turn in turns:
            with pytest.raises(GateClosed) as cut:
                await soon(turn)
            assert cut.value.by is ClosedBy.STOP
        await settle()
        assert asyncio.all_tasks() == {asyncio.current_task()}

    asyncio.run(main())


def test_a_stop_during_the_first_wait_cuts_it(tmp_path: Path):
    async def main():
        stand = Stand(
            tmp_path, entry_of(FOLDER, owed=True),
            entry_of(SECOND_FOLDER, "session-2", owed=True))
        heads = heads_of(stand)
        begun = stand.clock.now
        heads.start()
        await settle()
        assert not heads.head(FOLDER).unloaded
        assert not heads.head(SECOND_FOLDER).unloaded

        await soon(heads.stop())

        assert stand.clock.now == begun
        assert stand.opener.openings == []

    asyncio.run(main())


# The requests.  A ``hold`` is refused for a repository that is not there, so
# these heads' folders lie in a repository of the test's own, with the name the
# fakes' rename expects.


def folder_in(tmp_path: Path, number: str = "01") -> str:
    repository = tmp_path / "repo"
    repository.mkdir(exist_ok=True)
    return f"{repository}/.ai-factory/architects/someone/{number}"


def hold_of(folder: str, model: str | None = None, effort: str | None = None,
            session: str | None = None, new: bool = False,
            roles: tuple[str, ...] | None = None, *,
            runtime: str | None = None) -> HeadsRequest:
    return HeadsRequest(
        "hold", folder, runtime, model, effort, session, new, roles)


def release_of(folder: str) -> HeadsRequest:
    return HeadsRequest("release", folder, None, None, None, None, False)


def entry_of(folder: str, session: str = "session-1", model: str = "opus",
             effort: str = "high", owed: bool = False,
             since: float = PUT, runtime: str = "claude") -> HeldEntry:
    return HeldEntry(
        folder, runtime, session, model, effort, owed, since)


def accepted(session: str | None = None) -> HeadsAnswer:
    return HeadsAnswer(None, session)


def refused(refusal: HeadsRefusal) -> HeadsAnswer:
    return HeadsAnswer(refusal, None)


async def first_loaded(stand: Stand, heads: HeldHeads) -> FakeSession:
    """Load every listed head through its wait and give the last agent."""
    for entry in stand.entries.entries():
        heads.begin_load(entry.folder)
    await stand.clock.advance(LOAD_WAIT)
    return stand.opener.sessions[-1]


async def stopped(stand: Stand, heads: HeldHeads,
                  seconds: float = RETRY) -> None:
    """Stop the heads, moving the time on for a close that is being retried."""
    stopping = asyncio.create_task(heads.stop())
    await stand.clock.advance(seconds)
    await soon(stopping)


def test_the_first_refusal_that_applies_answers(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        other = folder_in(tmp_path, "02")
        stand = Stand(tmp_path, entry_of(other, "session-2"))
        heads = heads_of(stand)
        (tmp_path / "file").write_text("")
        nowhere = f"{tmp_path}/gone/.ai-factory/architects/someone/01"
        a_file = f"{tmp_path}/file/.ai-factory/architects/someone/01"

        for unfit in ("relative", nowhere, a_file):
            assert await soon(heads.hold(
                hold_of(unfit, session="session-2"))) == refused(
                    HeadsRefusal.INVALID_FOLDER)
        assert await soon(heads.release(release_of("relative"))) == refused(
            HeadsRefusal.INVALID_FOLDER)
        for unlisted in (nowhere, a_file, folder):
            assert await soon(heads.release(release_of(unlisted))) == refused(
                HeadsRefusal.HEAD_NOT_LISTED)
        for request in (
                hold_of(folder, session="session-2"),
                hold_of(folder, "opus", "high", "session-2"),
                hold_of(folder, effort="high", session="session-2",
                        runtime="claude"),
                hold_of(folder, "opus", session="session-2",
                        runtime="claude")):
            assert await soon(heads.hold(request)) == refused(
                HeadsRefusal.RUNTIME_MODEL_AND_EFFORT_REQUIRED)
        assert await soon(heads.hold(hold_of(
            folder, "opus", "high", "session-2",
            runtime="claude"))) == refused(
                HeadsRefusal.SESSION_ALREADY_LISTED)

        heads.close_to_new()
        for request in (hold_of("relative"),
                        hold_of(folder, session="session-2")):
            assert await soon(heads.hold(request)) == refused(
                HeadsRefusal.STOPPING)
        assert await soon(heads.release(release_of(folder))) == refused(
            HeadsRefusal.STOPPING)

        assert stand.opener.openings == []
        assert stand.entries.writes == 0
        await soon(heads.stop())

    asyncio.run(main())


def test_a_new_head_is_answered_before_its_name_and_start(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path)
        heads = heads_of(stand)
        gate = asyncio.Event()
        stand.opener.gate = gate
        stand.opener.prepare = lambda session: session.blocked.add(RENAME)

        command = asyncio.create_task(
            heads.hold(hold_of(folder, "opus", "high", runtime="claude")))
        await settle()
        assert [o.session_id for o in stand.opener.openings] == [None]
        assert stand.entries.writes == 0
        assert not command.done()

        gate.set()
        assert await soon(command) == accepted("new-1")
        session = stand.opener.sessions[-1]
        assert session.texts == [RENAME]
        assert stand.entries.get(folder) == entry_of(
            folder, "new-1", owed=True, since=WALL)

        session.release_turn()
        await settle()
        assert session.texts == [RENAME, START]
        assert stand.entries.get(folder) == entry_of(
            folder, "new-1", since=WALL)
        await soon(heads.stop())

    asyncio.run(main())


def test_two_holds_of_one_new_head_run_one_after_the_other(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path)
        heads = heads_of(stand)
        gate = asyncio.Event()
        stand.opener.gate = gate

        request = hold_of(folder, "opus", "high", runtime="claude")
        commands = [asyncio.create_task(heads.hold(request))
                    for _ in range(2)]
        await settle()
        assert len(stand.opener.openings) == 1

        gate.set()
        for command in commands:
            assert await soon(command) == accepted("new-1")
        assert len(stand.opener.openings) == 1
        assert stand.opener.violations == []
        await soon(heads.stop())

    asyncio.run(main())


@pytest.mark.parametrize("cancelled", [False, True],
                         ids=["waiting", "cancelled"])
def test_a_session_under_way_is_its_folders(tmp_path: Path, cancelled: bool):
    async def main():
        folder = folder_in(tmp_path)
        other = folder_in(tmp_path, "02")
        stand = Stand(tmp_path)
        heads = heads_of(stand)
        gate = asyncio.Event()
        stand.opener.gate = gate
        stand.opener.failures = [HoldReason.LOAD_REFUSED]
        given = hold_of(
            other, "opus", "high", "session-1", runtime="claude")

        first = asyncio.create_task(heads.hold(hold_of(
            folder, "opus", "high", "session-1", runtime="claude")))
        await settle()
        if cancelled:
            first.cancel()
            await settle()
            assert first.cancelled()
        # Before any opening, the admitted hold alone has the session.
        assert await soon(heads.hold(given)) == refused(
            HeadsRefusal.SESSION_ALREADY_LISTED)
        await stand.clock.advance(LOAD_WAIT)
        assert len(stand.opener.openings) == 1
        assert await soon(heads.hold(given)) == refused(
            HeadsRefusal.SESSION_ALREADY_LISTED)

        gate.set()
        await settle()
        if not cancelled:
            assert await soon(first) == refused(HeadsRefusal.LOAD_REFUSED)
        second = asyncio.create_task(heads.hold(given))
        await stand.clock.advance(LOAD_WAIT)
        assert await soon(second) == accepted("session-1")
        assert stand.entries.get(folder) is None
        await soon(heads.stop())

    asyncio.run(main())


def test_a_released_heads_session_is_taken_until_its_agent_ends(
        tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        other = folder_in(tmp_path, "02")
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        session.close_failures = 1
        given = hold_of(
            other, "opus", "high", "session-1", runtime="claude")

        released = asyncio.create_task(heads.release(release_of(folder)))
        await settle()
        assert await soon(heads.hold(given)) == refused(
            HeadsRefusal.SESSION_ALREADY_LISTED)

        await stand.clock.advance(RETRY)
        assert await soon(released) == accepted()
        command = asyncio.create_task(heads.hold(given))
        await stand.clock.advance(LOAD_WAIT)
        assert await soon(command) == accepted("session-1")
        assert stand.opener.violations == []
        await soon(heads.stop())

    asyncio.run(main())


@pytest.mark.parametrize("given, model, effort, session, since", [
    ({"model": "sonnet"}, "sonnet", "high", "session-1", PUT),
    ({"effort": "low"}, "opus", "low", "session-1", PUT),
    ({"session": "session-7"}, "opus", "high", "session-7", WALL),
], ids=["model", "effort", "session"])
def test_a_given_value_is_laid_over_the_entry(
        tmp_path: Path, given: dict[str, str], model: str, effort: str,
        session: str, since: float):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        await first_loaded(stand, heads)

        command = asyncio.create_task(heads.hold(hold_of(folder, **given)))
        await stand.clock.advance(LOAD_WAIT)

        assert await soon(command) == accepted(session)
        opening = stand.opener.openings[-1]
        assert (opening.model, opening.effort, opening.session_id) == (
            model, effort, session)
        assert stand.entries.get(folder) == entry_of(
            folder, session, model, effort, since=since)
        assert stand.opener.violations == []
        await soon(heads.stop())

    asyncio.run(main())


@pytest.mark.parametrize("given", [
    {},
    {"runtime": "claude"},
    {"session": "session-1"},
    {"model": "opus", "effort": "high", "session": "session-1"},
], ids=["nothing", "its-own-runtime", "its-own-session",
        "every-value-as-listed"])
def test_a_held_head_given_nothing_that_differs_opens_nothing(
        tmp_path: Path, given: dict[str, str]):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)

        assert await soon(heads.hold(hold_of(folder, **given))) == accepted(
            "session-1")
        assert len(stand.opener.openings) == 1
        assert session.closes == 0
        assert stand.entries.get(folder) == entry_of(folder)
        await soon(heads.stop())

    asyncio.run(main())


def test_a_later_hold_keeps_what_an_earlier_one_changed(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        await first_loaded(stand, heads)

        first = asyncio.create_task(heads.hold(hold_of(folder, new=True)))
        second = asyncio.create_task(
            heads.hold(hold_of(folder, model="sonnet")))
        await stand.clock.advance(LOAD_WAIT)

        assert await soon(first) == accepted("new-1")
        assert await soon(second) == accepted("new-1")
        assert stand.entries.get(folder) == entry_of(
            folder, "new-1", "sonnet", since=WALL)
        assert [(o.model, o.session_id) for o in stand.opener.openings] == [
            ("opus", "session-1"), ("opus", None), ("sonnet", "new-1")]
        assert stand.opener.violations == []
        await soon(heads.stop())

    asyncio.run(main())


def test_a_listed_head_not_held_is_loaded_before_the_answer(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        gate = asyncio.Event()
        stand.opener.gate = gate

        command = asyncio.create_task(
            heads.hold(hold_of(folder, "opus", "high", "session-1")))
        await stand.clock.advance(LOAD_WAIT)
        assert len(stand.opener.openings) == 1
        assert not command.done()

        gate.set()
        assert await soon(command) == accepted("session-1")
        assert stand.entries.get(folder) == entry_of(folder)
        await soon(heads.stop())

    asyncio.run(main())


def test_a_changed_model_cuts_a_turn_past_the_bound_and_loads_once(
        tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        session.blocked.add("work")
        running = asyncio.create_task(heads.head(folder).turn("work"))
        await settle()

        command = asyncio.create_task(
            heads.hold(hold_of(folder, model="sonnet")))
        await stand.clock.advance(TURN - 1)
        assert session.closes == 0
        assert not running.done()

        await stand.clock.advance(1)
        with pytest.raises(TurnLost):
            await soon(running)
        await stand.clock.advance(LOAD_WAIT - 1)
        assert len(stand.opener.openings) == 1
        await stand.clock.advance(1)
        assert len(stand.opener.openings) == 2
        assert await soon(command) == accepted("session-1")

        await stand.clock.advance(PAGE_BOUNDS.idle_look + LOAD_WAIT)
        assert len(stand.opener.openings) == 2
        assert stand.opener.violations == []
        await soon(heads.stop())

    asyncio.run(main())


@pytest.mark.parametrize("given, refusal", [
    ({}, HeadsRefusal.RUNTIME_MODEL_AND_EFFORT_REQUIRED),
    ({"effort": "high", "new": True},
     HeadsRefusal.RUNTIME_MODEL_AND_EFFORT_REQUIRED),
    ({"model": "opus", "session": "session-7"},
     HeadsRefusal.RUNTIME_MODEL_AND_EFFORT_REQUIRED),
    ({"model": "opus", "effort": "high"},
     HeadsRefusal.ANOTHER_RUNTIME_NEEDS_A_SESSION),
], ids=["nothing", "no-model", "no-effort", "no-session"])
def test_another_runtime_without_what_it_wants_changes_nothing(
        tmp_path: Path, given: dict[str, object], refusal: HeadsRefusal):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)

        assert await soon(heads.hold(
            hold_of(folder, runtime="other", **given))) == refused(refusal)

        assert len(stand.opener.openings) == 1
        assert stand.entries.writes == 0
        assert session.closes == 0
        assert heads.head(folder).held
        await soon(heads.stop())

    asyncio.run(main())


def test_startup_preserves_legacy_list_bytes_until_an_ordinary_write(tmp_path):
    async def main():
        folder = folder_in(tmp_path)
        first = entry_of(folder)
        second = entry_of(str(Path(folder).with_name("02")), "session-2")
        legacy = {**asdict(first), "touched": None, "share": 0.7}
        del legacy["runtime"]
        path = tmp_path / "heads.json"
        path.write_text(json.dumps({"heads": [legacy, asdict(second)]}), encoding="utf-8")
        standing = path.read_bytes()
        stand = Stand(tmp_path)
        stand.entries = HeldList.read(path, RUNTIMES.keys())
        heads = heads_of(stand)
        heads.start()
        await first_loaded(stand, heads)
        await until(lambda: all(
            heads.head(entry.folder).held for entry in (first, second)))
        assert stand.entries.entries() == (first, second)
        assert path.read_bytes() == standing

        command = asyncio.create_task(heads.hold(hold_of(folder, model="sonnet")))
        await stand.clock.advance(LOAD_WAIT)
        assert await soon(command) == accepted(first.session)
        assert json.loads(path.read_bytes()) == {
            "heads": [asdict(entry_of(folder, model="sonnet")), asdict(second)],
        }
        await soon(heads.stop())

    asyncio.run(main())


@pytest.mark.parametrize("session", [None, "session-1"], ids=["new", "same-id"])
def test_a_head_takes_another_runtime_and_keeps_it_over_a_restart(
        tmp_path: Path, session):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        old = await first_loaded(stand, heads)
        closed_at_opening: list[bool] = []
        stand.opener.prepare = lambda session: closed_at_opening.append(
            old.closed)

        command = asyncio.create_task(heads.hold(hold_of(
            folder, "opus", "high", session=session, new=session is None,
            runtime="other")))
        await stand.clock.advance(LOAD_WAIT)

        session_id = session or "new-1"
        assert await soon(command) == accepted(session_id)
        await settle()
        assert closed_at_opening == [True]
        opening = stand.opener.openings[-1]
        assert (opening.runtime, opening.session_id) == ("other", session)
        assert stand.opener.sessions[-1].texts == [
            f"$agent-architect Your folder: {folder}. "
            "Your roles: none recorded."]
        kept = entry_of(folder, session_id, since=WALL, runtime="other")
        assert stand.entries.get(folder) == kept
        await soon(heads.stop())

        stand.entries = HeldList.read(tmp_path / "heads.json", RUNTIMES.keys())
        restarted = heads_of(stand)
        await first_loaded(stand, restarted)

        opening = stand.opener.openings[-1]
        assert (opening.runtime, opening.session_id) == ("other", session_id)
        assert stand.entries.get(folder) == kept
        assert stand.opener.violations == []
        await soon(restarted.stop())

    asyncio.run(main())


def test_a_hold_is_judged_again_where_the_runtime_changed_while_it_waited(
        tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        await first_loaded(stand, heads)
        gate = asyncio.Event()
        stand.opener.gate = gate

        first = asyncio.create_task(heads.hold(hold_of(
            folder, "opus", "high", new=True, runtime="other")))
        await settle()
        # Admitted while the entry still names the runtime it gives.
        second = asyncio.create_task(
            heads.hold(hold_of(folder, runtime="claude")))
        await settle()
        assert not second.done()

        gate.set()
        assert await soon(first) == accepted("new-1")
        assert await soon(second) == refused(
            HeadsRefusal.RUNTIME_MODEL_AND_EFFORT_REQUIRED)

        assert stand.entries.get(folder).runtime == "other"
        assert heads.head(folder).held
        assert stand.opener.sessions[-1].closes == 0
        assert len(stand.opener.openings) == 2
        await soon(heads.stop())

    asyncio.run(main())


@pytest.mark.parametrize("given, session_id", [
    ({"session": "session-7"}, "session-7"),
    ({"new": True}, "new-1"),
], ids=["another", "new"])
def test_a_session_put_in_the_listed_ones_place_is_named_and_started(
        tmp_path: Path, given: dict[str, object], session_id: str):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        old = await first_loaded(stand, heads)
        closed_at_opening: list[bool] = []
        handed: list[tuple[str, bool]] = []

        def prepare(session: FakeSession) -> None:
            closed_at_opening.append(old.closed)
            session.blocked.add(RENAME)
            session.on_turn = lambda text: handed.append(
                (text, stand.entries.get(folder).start_owed))

        stand.opener.prepare = prepare
        command = asyncio.create_task(heads.hold(hold_of(folder, **given)))
        await stand.clock.advance(LOAD_WAIT)

        assert await soon(command) == accepted(session_id)
        assert closed_at_opening == [True]
        assert stand.entries.get(folder) == entry_of(
            folder, session_id, owed=True, since=WALL)

        stand.opener.sessions[-1].release_turn()
        await settle()
        assert handed == [(RENAME, True), (START, False)]
        assert stand.entries.get(folder) == entry_of(
            folder, session_id, since=WALL)
        assert stand.opener.violations == []
        await soon(heads.stop())

    asyncio.run(main())


@pytest.mark.parametrize("reason", [
    HoldReason.LOAD_REFUSED,
    HoldReason.ADAPTER_MISSING,
    HoldReason.LOAD_UNANSWERED,
    HoldReason.AGENT_NOT_ENDED,
])
def test_a_failed_load_of_a_listed_head_is_the_commands_refusal(
        tmp_path: Path, reason: HoldReason):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder))
        stand.opener.failures = [reason]
        heads = heads_of(stand)

        command = asyncio.create_task(
            heads.hold(hold_of(folder, model="sonnet")))
        await stand.clock.advance(LOAD_WAIT)

        assert await soon(command) == refused(HeadsRefusal(reason.value))
        await settle()
        assert stand.entries.get(folder) == entry_of(folder)
        assert stand.entries.writes == 0
        assert stand.report.calls == []
        await stopped(stand, heads)

    asyncio.run(main())


def test_a_load_that_fails_after_its_hold_is_cancelled_is_one_line(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    folder = folder_in(tmp_path)

    async def main():
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        stand.opener.failures = [HoldReason.LOAD_REFUSED]

        command = asyncio.create_task(
            heads.hold(hold_of(folder, model="sonnet")))
        await settle()
        assert session.closed
        assert len(stand.opener.openings) == 1

        command.cancel()
        await settle()
        assert command.cancelled()

        await stand.clock.advance(LOAD_WAIT)
        assert len(stand.opener.openings) == 2
        assert not heads.head(folder).held
        assert stand.entries.get(folder) == entry_of(folder)
        # The stop waits for every report still being sent.
        await soon(heads.stop())
        assert stand.report.calls == []

    asyncio.run(main())
    assert capsys.readouterr() == (
        "", f"Head {folder}: not held, the agent refused the load\n")


@pytest.mark.parametrize("cancelled", [False, True],
                         ids=["waiting", "cancelled"])
def test_a_failed_write_is_told_once_and_not_answered(
        tmp_path: Path, capsys: pytest.CaptureFixture[str], cancelled: bool):
    folder = folder_in(tmp_path)

    async def main():
        stand = Stand(tmp_path)
        stand.entries.failing = {1}
        heads = heads_of(stand)
        gate = asyncio.Event()
        stand.opener.gate = gate

        command = asyncio.create_task(
            heads.hold(hold_of(folder, "opus", "high", runtime="claude")))
        await settle()
        if cancelled:
            command.cancel()
            await settle()
        gate.set()
        await settle()

        if cancelled:
            assert command.cancelled()
        else:
            with pytest.raises(HeadsUnanswered):
                await soon(command)
        assert stand.entries.get(folder) is None
        await soon(heads.stop())

    asyncio.run(main())
    assert capsys.readouterr() == (
        "", f"Head {folder}: its load failed (OSError)\n")


def test_a_hold_cut_by_a_stop_answers_stopping(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path)
        heads = heads_of(stand)
        stand.opener.gate = asyncio.Event()
        command = asyncio.create_task(
            heads.hold(hold_of(folder, "opus", "high", runtime="claude")))
        await settle()

        await soon(heads.stop())

        assert await soon(command) == refused(HeadsRefusal.STOPPING)
        assert stand.opener.cuts == 1
        assert stand.entries.get(folder) is None

    asyncio.run(main())


def test_a_release_takes_the_entry_off_before_the_agent_has_ended(
        tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        session.close_gate = asyncio.Event()

        released = asyncio.create_task(heads.release(release_of(folder)))
        await settle()
        assert stand.entries.get(folder) is None
        assert session.closes == 1
        assert not released.done()

        session.close_gate.set()
        assert await soon(released) == accepted()
        assert session.closed
        await soon(heads.stop())

    asyncio.run(main())


def test_a_release_of_a_head_not_listed_is_refused(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path)
        heads = heads_of(stand)

        assert await soon(heads.release(
            release_of(folder_in(tmp_path)))) == refused(
                HeadsRefusal.HEAD_NOT_LISTED)
        assert stand.entries.writes == 0

    asyncio.run(main())


def test_a_listed_head_whose_repository_is_gone_is_released(tmp_path: Path):
    async def main():
        folder = f"{tmp_path}/gone/.ai-factory/architects/someone/01"
        stand = Stand(tmp_path, entry_of(folder))
        stand.opener.failures = [HoldReason.LOAD_REFUSED]
        heads = heads_of(stand)
        heads.begin_load(folder)
        await stand.clock.advance(LOAD_WAIT)
        await until(lambda: stand.report.calls)
        assert stand.report.reasons == [HoldReason.LOAD_REFUSED]
        assert not heads.head(folder).held
        assert stand.entries.get(folder) == entry_of(folder)

        assert await soon(heads.release(release_of(folder))) == accepted()

        assert stand.entries.get(folder) is None
        await soon(heads.stop())

    asyncio.run(main())


def test_an_agent_that_cannot_be_ended_refuses_release_and_hold(
        tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        session.close_failures = 100

        released = asyncio.create_task(heads.release(release_of(folder)))
        await stand.clock.advance(TURN)
        assert await soon(released) == refused(HeadsRefusal.AGENT_NOT_ENDED)
        assert stand.entries.get(folder) is None

        assert await soon(heads.hold(
            hold_of(folder, "opus", "high", runtime="claude"))) == refused(
                HeadsRefusal.AGENT_NOT_ENDED)
        assert len(stand.opener.openings) == 1
        await stopped(stand, heads, TURN)

    asyncio.run(main())


def test_a_release_that_cannot_write_leaves_the_head_held(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    folder = folder_in(tmp_path)

    async def main():
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        stand.entries.failing = {stand.entries.writes + 1}

        with pytest.raises(HeadsUnanswered):
            await soon(heads.release(release_of(folder)))

        assert stand.entries.get(folder) == entry_of(folder)
        assert heads.head(folder).held
        assert session.closes == 0
        assert (await soon(heads.head(folder).turn("work"))).text == (
            "answer to work")
        await soon(heads.stop())

    asyncio.run(main())
    assert capsys.readouterr() == (
        "", f"Head {folder}: its release failed (OSError)\n")


def test_a_hold_that_waits_while_its_head_is_released_is_refused(
        tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        session.blocked.add("work")
        running = asyncio.create_task(heads.head(folder).turn("work"))
        command = asyncio.create_task(
            heads.hold(hold_of(folder, model="sonnet")))
        await settle()

        released = asyncio.create_task(heads.release(release_of(folder)))
        await settle()
        assert await soon(command) == refused(HeadsRefusal.HEAD_NOT_LISTED)
        # One called while the release is still ending is refused alike.
        assert await soon(heads.hold(
            hold_of(folder, "opus", "high", runtime="claude"))) == refused(
                HeadsRefusal.HEAD_NOT_LISTED)

        session.release_turn()
        assert (await soon(running)).text == "answer to work"
        assert await soon(released) == accepted()
        assert len(stand.opener.openings) == 1
        assert stand.entries.get(folder) is None
        await soon(heads.stop())

    asyncio.run(main())


def test_a_hold_after_a_release_is_opened_by_the_same_head(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        await first_loaded(stand, heads)
        head = heads.head(folder)
        assert await soon(heads.release(release_of(folder))) == accepted()

        command = asyncio.create_task(heads.hold(hold_of(
            folder, "opus", "high", "session-1", runtime="claude")))
        await stand.clock.advance(LOAD_WAIT)

        assert await soon(command) == accepted("session-1")
        assert heads.head(folder) is head
        assert head.held
        assert len(stand.opener.openings) == 2
        assert stand.opener.violations == []
        await soon(heads.stop())

    asyncio.run(main())


# A head and its hand.


def listed_with_hand(tmp_path: Path, folder: str) -> tuple[Stand, str]:
    """A stand that lists a head and its hand, and the hand's folder."""
    hand = f"{folder}/editor"
    stand = Stand(tmp_path, entry_of(folder), entry_of(hand, "session-hand"))
    return stand, hand


async def both_loaded(stand: Stand, heads: HeldHeads, folder: str,
                      hand: str) -> tuple[FakeSession, FakeSession]:
    """Load the listed head and hand and give their agents."""
    await first_loaded(stand, heads)
    agents = {session.head: session for session in stand.opener.sessions}
    return agents[folder], agents[hand]


@pytest.mark.parametrize("last", ["head", "hand"])
def test_a_release_of_a_head_ends_its_hand_with_it(tmp_path: Path, last: str):
    async def main():
        folder = folder_in(tmp_path)
        stand, hand = listed_with_hand(tmp_path, folder)
        heads = heads_of(stand)
        head_agent, hand_agent = await both_loaded(stand, heads, folder, hand)
        head_agent.close_gate = asyncio.Event()
        hand_agent.close_gate = asyncio.Event()
        writes = stand.entries.writes

        released = asyncio.create_task(heads.release(release_of(folder)))
        await settle()
        assert stand.entries.writes == writes + 1
        assert stand.entries.get(folder) is None
        assert stand.entries.get(hand) is None
        assert (head_agent.closes, hand_agent.closes) == (1, 1)
        assert not released.done()

        sooner, later = ((hand_agent, head_agent) if last == "head"
                         else (head_agent, hand_agent))
        sooner.close_gate.set()
        await settle()
        assert not released.done()

        later.close_gate.set()
        assert await soon(released) == accepted()
        assert head_agent.closed
        assert hand_agent.closed
        await soon(heads.stop())

    asyncio.run(main())


def test_a_release_that_cannot_write_leaves_the_head_and_its_hand(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    folder = folder_in(tmp_path)

    async def main():
        stand, hand = listed_with_hand(tmp_path, folder)
        heads = heads_of(stand)
        head_agent, hand_agent = await both_loaded(stand, heads, folder, hand)
        stand.entries.failing = {stand.entries.writes + 1}

        with pytest.raises(HeadsUnanswered):
            await soon(heads.release(release_of(folder)))

        assert stand.entries.get(folder) == entry_of(folder)
        assert stand.entries.get(hand) == entry_of(hand, "session-hand")
        assert heads.head(folder).held
        assert heads.head(hand).held
        assert (head_agent.closes, hand_agent.closes) == (0, 0)
        await soon(heads.stop())

    asyncio.run(main())
    assert capsys.readouterr() == (
        "", f"Head {folder}: its release failed (OSError)\n")


def test_a_release_of_a_hand_leaves_its_head(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand, hand = listed_with_hand(tmp_path, folder)
        heads = heads_of(stand)
        head_agent, hand_agent = await both_loaded(stand, heads, folder, hand)

        assert await soon(heads.release(release_of(hand))) == accepted()

        assert stand.entries.get(hand) is None
        assert hand_agent.closed
        assert stand.entries.get(folder) == entry_of(folder)
        assert heads.head(folder).held
        assert head_agent.closes == 0
        await soon(heads.stop())

    asyncio.run(main())


@pytest.mark.parametrize("head_fails", [False, True],
                         ids=["head-ends", "head-fails"])
def test_a_hand_that_cannot_be_ended_answers_the_heads_release(
        tmp_path: Path, capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch, head_fails: bool):
    folder = folder_in(tmp_path)

    async def main():
        stand, hand = listed_with_hand(tmp_path, folder)
        heads = heads_of(stand)
        head_agent, hand_agent = await both_loaded(stand, heads, folder, hand)
        hand_agent.close_failures = 100

        async def close():
            raise RuntimeError("the close failed")

        if head_fails:
            monkeypatch.setattr(head_agent, "close", close)

        released = asyncio.create_task(heads.release(release_of(folder)))
        await stand.clock.advance(TURN)

        assert await soon(released) == refused(HeadsRefusal.AGENT_NOT_ENDED)
        assert stand.entries.get(folder) is None
        assert stand.entries.get(hand) is None
        # Read before the stop, which has a line of its own for the hand.
        told = (f"Head {folder}: its release failed (RuntimeError)\n"
                if head_fails else "")
        assert capsys.readouterr() == ("", told)
        await stopped(stand, heads, TURN)

    asyncio.run(main())


def test_a_hands_end_that_fails_otherwise_leaves_the_release_unanswered(
        tmp_path: Path, capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch):
    folder = folder_in(tmp_path)

    async def main():
        stand, hand = listed_with_hand(tmp_path, folder)
        heads = heads_of(stand)
        head_agent, hand_agent = await both_loaded(stand, heads, folder, hand)

        async def close():
            raise RuntimeError("the close failed")

        monkeypatch.setattr(hand_agent, "close", close)

        with pytest.raises(HeadsUnanswered):
            await soon(heads.release(release_of(folder)))

        assert stand.entries.get(folder) is None
        assert stand.entries.get(hand) is None
        assert head_agent.closed
        await soon(heads.stop())

    asyncio.run(main())
    assert capsys.readouterr() == (
        "", f"Head {folder}/editor: its release failed (RuntimeError)\n")


# The release lands on each step of the loop around the opening's return.
@pytest.mark.parametrize("turns", range(4))
def test_a_change_of_a_hand_under_way_writes_no_entry_back(
        tmp_path: Path, turns: int):
    async def main():
        folder = folder_in(tmp_path)
        stand, hand = listed_with_hand(tmp_path, folder)
        heads = heads_of(stand)
        await first_loaded(stand, heads)
        releases: list[asyncio.Task[HeadsAnswer]] = []

        async def release_later() -> HeadsAnswer:
            for _ in range(turns):
                await asyncio.sleep(0)
            return await heads.release(release_of(folder))

        stand.opener.prepare = lambda _session: releases.append(
            asyncio.create_task(release_later()))
        command = asyncio.create_task(
            heads.hold(hold_of(hand, model="sonnet")))
        await stand.clock.advance(LOAD_WAIT)

        [released] = releases
        assert await soon(released) == accepted()
        # Its answer depends on whether the load ended before the release.
        await soon(command)
        assert stand.entries.get(folder) is None
        assert stand.entries.get(hand) is None
        assert all(session.closed for session in stand.opener.sessions)
        assert stand.opener.violations == []
        await soon(heads.stop())

    asyncio.run(main())


# A hand given at a hold.

#: What the hands of these tests run on, unlike any head here.
HAND = HandSettings("claude", "sonnet", "low")


def openings_of(stand: Stand, folder: str) -> int:
    """How many openings were asked for one head."""
    return sum(opening.environment["SAKSHI_HEAD"] == folder
               for opening in stand.opener.openings)


def test_a_new_heads_hand_opens_first_and_is_named_in_its_start(
        tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        hand = f"{folder}/editor"
        stand = Stand(tmp_path)
        heads = heads_of(stand, hand=HAND)
        gate = asyncio.Event()
        stand.opener.gate = gate
        listed_at_opening: list[bool] = []
        open_session = stand.opener.open

        async def reading(**kwargs):
            listed_at_opening.append(stand.entries.get(hand) is not None)
            return await open_session(**kwargs)

        stand.opener.open = reading

        command = asyncio.create_task(
            heads.hold(hold_of(folder, "opus", "high", runtime="other")))
        await settle()
        [opening] = stand.opener.openings
        assert opening.environment["SAKSHI_HEAD"] == hand
        assert (opening.runtime, opening.model, opening.effort,
                opening.session_id) == ("claude", "sonnet", "low", None)

        gate.set()
        assert await soon(command) == accepted("new-2")
        await settle()

        assert listed_at_opening == [False, True]
        assert stand.opener.sessions[-1].texts == [
            f"$agent-architect Your folder: {folder}. "
            f"Your roles: none recorded. Your hand: {hand}."]
        assert stand.entries.get(hand) == entry_of(
            hand, "new-1", "sonnet", "low", since=WALL)
        assert stand.opener.violations == []
        await soon(heads.stop())

    asyncio.run(main())


def test_a_hold_writes_its_hands_address_before_its_heads(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path)
        heads = heads_of(stand, hand=HAND)

        assert await soon(heads.hold(hold_of(
            folder, "opus", "high", runtime="claude"))) == accepted("new-2")
        await settle()

        assert stand.addresses == [
            (identity_of_folder(f"{folder}/editor"), HeadAddress(
                "claude", "new-1", "repo-01-hand", "bypassPermissions")),
            (identity_of_folder(folder), HeadAddress(
                "claude", "new-2", "repo-01", "bypassPermissions")),
        ]
        await soon(heads.stop())

    asyncio.run(main())


def test_a_hand_that_fails_to_open_leaves_its_head_as_it_was(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    folder = folder_in(tmp_path)
    hand = f"{folder}/editor"

    async def main():
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand, hand=HAND)
        session = await first_loaded(stand, heads)
        stand.opener.failures = [HoldReason.LOAD_REFUSED]

        assert await soon(heads.hold(
            hold_of(folder, "sonnet", roles=ROLES))) == refused(
                HeadsRefusal.LOAD_REFUSED)
        await settle()

        assert heads.head(folder).held
        assert session.closes == 0
        assert session.texts == []
        assert stand.entries.entries() == (entry_of(folder),)
        assert len(stand.opener.openings) == 2
        assert read_roles(Path(folder).parent) == {"01": ROLES}
        assert stand.report.calls == []
        # Read before the stop, which has nothing of its own to say.
        assert capsys.readouterr() == (
            "", f"Head {hand}: not held, "
                f"{NOT_HELD_CLAUSES[HoldReason.LOAD_REFUSED]}\n")
        await soon(heads.stop())

    asyncio.run(main())


def test_a_release_during_the_hands_opening_cuts_the_hold(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand, hand=HAND)
        await first_loaded(stand, heads)
        stand.opener.gate = asyncio.Event()
        command = asyncio.create_task(
            heads.hold(hold_of(folder, model="sonnet")))
        await settle()
        assert len(stand.opener.openings) == 2

        assert await soon(heads.release(release_of(folder))) == accepted()

        assert await soon(command) == refused(HeadsRefusal.HEAD_NOT_LISTED)
        await stand.clock.advance(LOAD_WAIT)
        assert stand.opener.cuts == 1
        assert len(stand.opener.openings) == 2
        assert stand.entries.entries() == ()
        await soon(heads.stop())

    asyncio.run(main())


def test_a_release_after_the_hand_stands_cuts_the_hold(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        hand = f"{folder}/editor"
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand, hand=HAND)
        await first_loaded(stand, heads)
        releases: list[asyncio.Task[HeadsAnswer]] = []
        put = stand.entries.put

        def putting(entry: HeldEntry) -> None:
            put(entry)
            # Begun here, it runs before the waiting hold wakes.
            if entry.folder == hand and not releases:
                releases.append(asyncio.create_task(
                    heads.release(release_of(folder))))

        stand.entries.put = putting

        command = asyncio.create_task(
            heads.hold(hold_of(folder, model="sonnet")))

        assert await soon(command) == refused(HeadsRefusal.HEAD_NOT_LISTED)
        [released] = releases
        assert await soon(released) == accepted()
        await stand.clock.advance(LOAD_WAIT)
        assert len(stand.opener.openings) == 2
        assert stand.entries.entries() == ()
        assert all(session.closed for session in stand.opener.sessions)
        await soon(heads.stop())

    asyncio.run(main())


def test_a_hold_while_its_heads_release_is_ending_opens_no_hand(
        tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand, hand=HAND)
        session = await first_loaded(stand, heads)
        session.close_gate = asyncio.Event()
        released = asyncio.create_task(heads.release(release_of(folder)))
        await settle()

        assert await soon(heads.hold(
            hold_of(folder, "opus", "high", runtime="claude"))) == refused(
                HeadsRefusal.HEAD_NOT_LISTED)
        assert len(stand.opener.openings) == 1

        session.close_gate.set()
        assert await soon(released) == accepted()
        await soon(heads.stop())

    asyncio.run(main())


@pytest.mark.parametrize("by", ["stop", "refusal-of-new-acts"])
def test_a_stop_during_the_hands_opening_opens_no_head(
        tmp_path: Path, by: str):
    async def main():
        folder = folder_in(tmp_path)
        hand = f"{folder}/editor"
        stand = Stand(tmp_path)
        heads = heads_of(stand, hand=HAND)
        gate = asyncio.Event()
        stand.opener.gate = gate
        command = asyncio.create_task(
            heads.hold(hold_of(folder, "opus", "high", runtime="claude")))
        await settle()

        if by == "stop":
            await soon(heads.stop())
        else:
            heads.close_to_new()
            gate.set()

        assert await soon(command) == refused(HeadsRefusal.STOPPING)
        await settle()
        assert openings_of(stand, hand) == 1
        assert openings_of(stand, folder) == 0
        assert stand.entries.get(folder) is None
        assert (stand.entries.get(hand) is None) is (by == "stop")
        await soon(heads.stop())

    asyncio.run(main())


def test_two_holds_of_one_new_head_open_one_hand(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        hand = f"{folder}/editor"
        stand = Stand(tmp_path)
        heads = heads_of(stand, hand=HAND)
        gate = asyncio.Event()
        stand.opener.gate = gate

        request = hold_of(folder, "opus", "high", runtime="claude")
        commands = [asyncio.create_task(heads.hold(request))
                    for _ in range(2)]
        await settle()
        assert len(stand.opener.openings) == 1

        gate.set()
        for command in commands:
            assert await soon(command) == accepted("new-2")
        assert openings_of(stand, hand) == 1
        assert openings_of(stand, folder) == 1
        assert stand.opener.violations == []
        await soon(heads.stop())

    asyncio.run(main())


def test_a_cancelled_command_leaves_the_hand_and_the_head_loading(
        tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        hand = f"{folder}/editor"
        stand = Stand(tmp_path)
        heads = heads_of(stand, hand=HAND)
        gate = asyncio.Event()
        stand.opener.gate = gate
        command = asyncio.create_task(
            heads.hold(hold_of(folder, "opus", "high", runtime="claude")))
        await settle()

        command.cancel()
        await settle()
        assert command.cancelled()
        gate.set()
        await settle()

        assert stand.entries.get(hand) is not None
        assert stand.entries.get(folder) is not None
        assert len(stand.opener.openings) == 2
        await soon(heads.stop())

    asyncio.run(main())


def test_a_head_that_fails_after_its_hand_leaves_the_hand_listed(
        tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        hand = f"{folder}/editor"
        stand = Stand(tmp_path)
        heads = heads_of(stand, hand=HAND)

        def prepare(_session: FakeSession) -> None:
            # The hand's session comes first: the next opening is the head's.
            stand.opener.prepare = None
            stand.opener.failures = [HoldReason.LOAD_REFUSED]

        stand.opener.prepare = prepare
        request = hold_of(folder, "opus", "high", runtime="claude")

        assert await soon(heads.hold(request)) == refused(
            HeadsRefusal.LOAD_REFUSED)
        assert stand.entries.get(hand) is not None
        assert stand.entries.get(folder) is None

        assert await soon(heads.hold(request)) == accepted("new-2")
        assert openings_of(stand, hand) == 1
        assert openings_of(stand, folder) == 2
        assert stand.opener.violations == []
        await soon(heads.stop())

    asyncio.run(main())


def test_a_standing_head_is_told_of_the_hand_it_is_given_once(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        hand = f"{folder}/editor"
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand, hand=HAND)
        session = await first_loaded(stand, heads)
        told = [f"[sakshi]\nYour folder: {folder}. "
                f"Your roles: none recorded. Your hand: {hand}."]

        for _ in range(2):
            assert await soon(heads.hold(hold_of(folder))) == accepted(
                "session-1")
            await settle()
            assert session.texts == told

        assert openings_of(stand, hand) == 1
        assert openings_of(stand, folder) == 1
        assert session.closes == 0
        await soon(heads.stop())

    asyncio.run(main())


def test_a_hand_listed_before_its_load_runs_keeps_what_it_has(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        hand = f"{folder}/editor"
        stand = Stand(tmp_path)
        heads = heads_of(stand, hand=HAND)
        gate = asyncio.Event()
        stand.opener.gate = gate
        of_the_hand = asyncio.create_task(
            heads.hold(hold_of(hand, "opus", "high", runtime="claude")))
        await settle()
        of_the_head = asyncio.create_task(
            heads.hold(hold_of(folder, "opus", "high", runtime="claude")))
        await settle()

        gate.set()
        assert await soon(of_the_hand) == accepted("new-1")
        assert await soon(of_the_head) == accepted("new-2")

        assert stand.entries.get(hand).model == "opus"
        assert openings_of(stand, hand) == 1
        assert stand.opener.violations == []
        await soon(heads.stop())

    asyncio.run(main())


def test_a_session_given_is_its_folders_while_the_hand_opens(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        other = folder_in(tmp_path, "02")
        stand = Stand(tmp_path)
        heads = heads_of(stand, hand=HAND)
        gate = asyncio.Event()
        stand.opener.gate = gate
        first = asyncio.create_task(heads.hold(hold_of(
            folder, "opus", "high", "session-1", runtime="claude")))
        await settle()
        assert openings_of(stand, folder) == 0

        assert await soon(heads.hold(hold_of(
            other, "opus", "high", "session-1", runtime="claude"))) == refused(
                HeadsRefusal.SESSION_ALREADY_LISTED)

        gate.set()
        await stand.clock.advance(LOAD_WAIT)
        assert await soon(first) == accepted("session-1")
        await soon(heads.stop())

    asyncio.run(main())


def test_a_hands_own_folder_is_given_no_hand(tmp_path: Path):
    async def main():
        hand = f"{folder_in(tmp_path)}/editor"
        stand = Stand(tmp_path)
        heads = heads_of(stand, hand=HAND)

        assert await soon(heads.hold(hold_of(
            hand, "opus", "high", runtime="claude"))) == accepted("new-1")
        await settle()
        assert [entry.folder for entry in stand.entries.entries()] == [hand]
        assert await soon(heads.release(release_of(hand))) == accepted()

        assert [opening.environment["SAKSHI_HEAD"]
                for opening in stand.opener.openings] == [hand]
        [session] = stand.opener.sessions
        assert session.closed
        assert stand.entries.entries() == ()
        await soon(heads.stop())

    asyncio.run(main())


def test_a_hand_is_given_on_what_is_said_at_its_hold(tmp_path: Path):
    async def main():
        first = folder_in(tmp_path)
        second = folder_in(tmp_path, "02")
        stand = Stand(tmp_path)
        said = [HAND]
        calls: list[HandSettings] = []

        def hand() -> HandSettings:
            calls.append(said[0])
            return said[0]

        heads = heads_of(stand, hand=hand)

        await soon(heads.hold(
            hold_of(first, "opus", "high", runtime="claude")))
        said[0] = HandSettings("claude", "opus", "medium")
        await soon(heads.hold(
            hold_of(second, "opus", "high", runtime="claude")))

        assert calls == [HAND, said[0]]
        assert [(opening.model, opening.effort)
                for opening in stand.opener.openings
                if opening.environment["SAKSHI_HEAD"].endswith("/editor")] == [
            ("sonnet", "low"), ("opus", "medium")]
        await soon(heads.stop())

    asyncio.run(main())


@pytest.mark.parametrize("faulty_record", [False, True],
                         ids=["no-record", "faulty-record"])
def test_an_unusable_settings_file_refuses_a_hold(
        tmp_path: Path, capsys: pytest.CaptureFixture[str],
        faulty_record: bool):
    async def main():
        folder = folder_in(tmp_path)
        record = Path(folder).parent / RECORD_NAME
        if faulty_record:
            record.parent.mkdir(parents=True)
            record.write_text("{", encoding="utf-8")
        stand = Stand(tmp_path)

        def hand() -> HandSettings:
            raise SettingsUnusable("the file cannot be used")

        heads = heads_of(stand, hand=hand)

        assert await soon(heads.hold(hold_of(
            folder, "opus", "high", roles=ROLES,
            runtime="claude"))) == refused(HeadsRefusal.SETTINGS_UNUSABLE)
        await settle()

        assert stand.opener.openings == []
        assert stand.entries.writes == 0
        if faulty_record:
            assert record.read_text(encoding="utf-8") == "{"
        else:
            assert not record.exists()
        await soon(heads.stop())

    asyncio.run(main())
    assert capsys.readouterr() == ("", "")


def test_a_hold_that_is_to_give_no_hand_reads_no_setting(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand, hand_folder = listed_with_hand(tmp_path, folder)
        calls: list[None] = []

        def hand() -> HandSettings:
            calls.append(None)
            raise SettingsUnusable("the file cannot be used")

        heads = heads_of(stand, hand=hand)
        await both_loaded(stand, heads, folder, hand_folder)

        assert await soon(heads.hold(hold_of(hand_folder))) == accepted(
            "session-hand")
        assert await soon(heads.hold(hold_of(folder))) == accepted(
            "session-1")

        assert calls == []
        await soon(heads.stop())

    asyncio.run(main())


# The team's record, in the folder that holds the owner's heads.

ROLES = ("razor", "navigator")


def test_the_roles_stand_when_the_opening_begins(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        owner = Path(folder).parent
        stand = Stand(tmp_path)
        heads = heads_of(stand)
        read_at_opening: list[dict[str, tuple[str, ...]]] = []
        open_session = stand.opener.open

        async def reading(*args, **kwargs):
            read_at_opening.append(read_roles(owner))
            return await open_session(*args, **kwargs)

        stand.opener.open = reading
        assert not owner.exists()

        assert await soon(heads.hold(hold_of(
            folder, "opus", "high", roles=ROLES,
            runtime="claude"))) == accepted("new-1")

        assert read_at_opening == [{"01": ROLES}]
        await soon(heads.stop())

    asyncio.run(main())


def test_a_failed_load_leaves_the_roles_recorded(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path)
        stand.opener.failures = [HoldReason.LOAD_REFUSED]
        heads = heads_of(stand)

        assert await soon(heads.hold(hold_of(
            folder, "opus", "high", roles=ROLES,
            runtime="claude"))) == refused(HeadsRefusal.LOAD_REFUSED)

        assert stand.entries.get(folder) is None
        assert read_roles(Path(folder).parent) == {"01": ROLES}
        await stopped(stand, heads)

    asyncio.run(main())


def test_a_standing_head_is_told_other_roles_and_not_the_same_ones(
        tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        both = f"[sakshi]\nYour folder: {folder}. Your roles: razor, navigator."
        one = f"[sakshi]\nYour folder: {folder}. Your roles: razor."

        for roles, told in ((ROLES, [both]),
                            (ROLES, [both]),
                            (("razor",), [both, one])):
            assert await soon(heads.hold(
                hold_of(folder, roles=roles))) == accepted("session-1")
            await settle()
            assert session.texts == told
            assert len(stand.opener.openings) == 1
            assert session.closes == 0
        await soon(heads.stop())

    asyncio.run(main())


@pytest.mark.parametrize("held", [True, False],
                         ids=["hand-held", "hand-listed"])
def test_a_standing_head_is_told_the_hand_that_is_listed(
        tmp_path: Path, held: bool):
    async def main():
        folder = folder_in(tmp_path)
        hand = f"{folder}/editor"
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        if held:
            command = asyncio.create_task(heads.hold(
                hold_of(hand, "opus", "high", runtime="claude")))
            await stand.clock.advance(LOAD_WAIT)
            assert await soon(command) == accepted("new-1")
        else:
            stand.entries.put(entry_of(hand, "session-hand"))

        assert await soon(heads.hold(
            hold_of(folder, roles=ROLES))) == accepted("session-1")
        await settle()

        assert session.texts == [
            f"[sakshi]\nYour folder: {folder}. "
            f"Your roles: razor, navigator. Your hand: {hand}."]
        await soon(heads.stop())

    asyncio.run(main())


@pytest.mark.parametrize("runtime", ["claude", "other"])
def test_a_load_that_owes_no_start_tells_the_new_roles_once(
        tmp_path: Path, runtime: str):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder, runtime=runtime))
        heads = heads_of(stand)
        await first_loaded(stand, heads)

        command = asyncio.create_task(heads.hold(
            hold_of(folder, "sonnet", roles=ROLES)))
        await stand.clock.advance(LOAD_WAIT)

        assert await soon(command) == accepted("session-1")
        await settle()
        assert len(stand.opener.openings) == 2
        assert stand.opener.sessions[-1].texts == [
            f"[sakshi]\nYour folder: {folder}. Your roles: razor, navigator."]
        await soon(heads.stop())

    asyncio.run(main())


def test_a_new_sessions_start_brings_the_roles_and_nothing_beside_it(
        tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder, runtime="other"))
        heads = heads_of(stand)
        await first_loaded(stand, heads)

        assert await soon(heads.hold(hold_of(
            folder, new=True, roles=ROLES))) == accepted("new-1")
        await settle()

        [start] = stand.opener.sessions[-1].texts
        assert start.endswith(
            f"Your folder: {folder}. Your roles: razor, navigator.")
        await soon(heads.stop())

    asyncio.run(main())


def test_roles_recorded_by_a_refused_hold_are_told_by_the_same_one_again(
        tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder, runtime="other"))
        heads = heads_of(stand)
        await first_loaded(stand, heads)
        stand.opener.failures = [HoldReason.LOAD_REFUSED]
        request = hold_of(folder, "sonnet", roles=ROLES)

        first = asyncio.create_task(heads.hold(request))
        await stand.clock.advance(LOAD_WAIT)
        assert await soon(first) == refused(HeadsRefusal.LOAD_REFUSED)

        second = asyncio.create_task(heads.hold(request))
        await stand.clock.advance(LOAD_WAIT)
        assert await soon(second) == accepted("session-1")
        await settle()

        assert stand.opener.sessions[-1].texts == [
            f"[sakshi]\nYour folder: {folder}. Your roles: razor, navigator."]
        await soon(heads.stop())

    asyncio.run(main())


def test_the_start_says_the_record_as_it_stands_when_it_is_sent(
        tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder, owed=True, runtime="other"))
        heads = heads_of(stand)
        write_roles(identity_of_folder(folder), ("razor",))
        stand.opener.gate = asyncio.Event()
        heads.start()
        await stand.clock.advance(LOAD_WAIT)
        assert len(stand.opener.openings) == 1

        write_roles(identity_of_folder(folder), ROLES)
        stand.opener.gate.set()
        await settle()

        [start] = stand.opener.sessions[-1].texts
        assert start.endswith(
            f"Your folder: {folder}. Your roles: razor, navigator.")
        await soon(heads.stop())

    asyncio.run(main())


def test_a_request_refused_for_another_reason_records_no_role(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        other = folder_in(tmp_path, "02")
        nowhere = f"{tmp_path}/gone/.ai-factory/architects/someone/01"
        stand = Stand(tmp_path, entry_of(other, "session-2"))
        heads = heads_of(stand)

        for request, refusal in (
                (hold_of(nowhere, "opus", "high", roles=ROLES,
                         runtime="claude"),
                 HeadsRefusal.INVALID_FOLDER),
                (hold_of(folder, roles=ROLES),
                 HeadsRefusal.RUNTIME_MODEL_AND_EFFORT_REQUIRED),
                (hold_of(folder, "opus", "high", "session-2", roles=ROLES,
                         runtime="claude"),
                 HeadsRefusal.SESSION_ALREADY_LISTED)):
            assert await soon(heads.hold(request)) == refused(refusal)
        heads.close_to_new()
        assert await soon(heads.hold(hold_of(
            folder, "opus", "high", roles=ROLES,
            runtime="claude"))) == refused(HeadsRefusal.STOPPING)

        assert not (Path(folder).parent / RECORD_NAME).exists()
        assert not (tmp_path / "gone").exists()
        assert stand.opener.openings == []
        await soon(heads.stop())

    asyncio.run(main())


def test_a_hand_is_refused_roles_before_any_later_refusal(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        hand = f"{folder}/editor"
        stand = Stand(tmp_path)
        heads = heads_of(stand)

        for request in (
                hold_of(hand, "opus", "high", "session-2", roles=ROLES,
                        runtime="claude"),
                # Would also lack a runtime, a model and an effort.
                hold_of(hand, roles=ROLES)):
            assert await soon(heads.hold(request)) == refused(
                HeadsRefusal.HAND_HAS_ITS_HEADS_ROLES)

        assert not (Path(folder).parent / RECORD_NAME).exists()
        assert stand.entries.writes == 0
        assert stand.opener.openings == []
        await soon(heads.stop())

    asyncio.run(main())


def test_a_hand_is_held_by_a_session_and_no_roles(tmp_path: Path):
    async def main():
        hand = f"{folder_in(tmp_path)}/editor"
        stand = Stand(tmp_path)
        heads = heads_of(stand)

        command = asyncio.create_task(heads.hold(hold_of(
            hand, "opus", "high", "session-2", runtime="claude")))
        await stand.clock.advance(LOAD_WAIT)

        assert await soon(command) == accepted("session-2")
        assert stand.opener.openings[-1].cwd == tmp_path / "repo"
        assert stand.entries.get(hand).session == "session-2"
        await soon(heads.stop())

    asyncio.run(main())


def test_a_faulty_record_refuses_a_hold_with_roles(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    folder = folder_in(tmp_path)
    owner = Path(folder).parent

    async def main() -> str:
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        owner.mkdir(parents=True, exist_ok=True)
        (owner / RECORD_NAME).write_text("{", encoding="utf-8")
        with pytest.raises(TeamRecordFault) as fault:
            read_roles(owner)

        assert await soon(heads.hold(
            hold_of(folder, model="sonnet", roles=ROLES))) == refused(
                HeadsRefusal.TEAM_RECORD_FAILED)

        assert heads.head(folder).held
        assert session.closes == 0
        assert len(stand.opener.openings) == 1
        assert stand.entries.get(folder) == entry_of(folder)
        assert (owner / RECORD_NAME).read_text(encoding="utf-8") == "{"
        await soon(heads.stop())
        return str(fault.value)

    text = asyncio.run(main())
    said = " ".join(text.splitlines())
    assert capsys.readouterr() == (
        "", f"Head {folder}: its roles were not recorded: {said}\n")


def test_a_hold_without_roles_passes_over_a_faulty_record(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    async def main():
        folder = folder_in(tmp_path)
        record = Path(folder).parent / RECORD_NAME
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        await first_loaded(stand, heads)
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text("{", encoding="utf-8")

        assert await soon(heads.hold(hold_of(folder))) == accepted("session-1")

        assert record.read_text(encoding="utf-8") == "{"
        await soon(heads.stop())

    asyncio.run(main())
    assert capsys.readouterr() == ("", "")


def test_a_release_leaves_the_record_as_it_is(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        record = Path(folder).parent / RECORD_NAME
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        await first_loaded(stand, heads)
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(
            '{"heads": [{"folder": "01", "roles": ["razor"]}]}\n',
            encoding="utf-8")
        laid = record.read_bytes()

        assert await soon(heads.release(release_of(folder))) == accepted()

        assert record.read_bytes() == laid
        await soon(heads.stop())

    asyncio.run(main())


# The head's word.  The word's file is looked for on disk, so these heads'
# folders are made there.


def refusal_of(folder: str) -> str:
    """The turn a head is given for a word that names no good snapshot."""
    return (
        "[sakshi]\n"
        "Not compacted: the path you named is no file of yours that lies in "
        f"{folder} and is newer than the last compaction. Write "
        "your snapshot there, then say it again, on the last line of an "
        "answer and alone on it:\n"
        "COMPACT_READY <absolute path of the snapshot>")


def test_a_word_in_a_turn_the_head_began_compacts_and_starts_it(
        tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        Path(folder).mkdir(parents=True)
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        snapshot = Path(folder) / "snapshot.md"
        snapshot.write_text("a snapshot", encoding="utf-8")
        os.utime(snapshot, (PUT + 1, PUT + 1))

        def complete(text: str) -> None:
            if text == COMPACT:
                session.tell(CompactionCompleted())

        session.on_turn = complete
        session.tell(HeadSaid(f"Done.\nCOMPACT_READY {snapshot}"))
        await settle()

        assert session.texts == [COMPACT, RENAME, START]
        assert stand.entries.get(folder) == entry_of(folder, since=WALL)
        assert stand.not_compacted == []
        await soon(heads.stop())

    asyncio.run(main())


def test_a_refusal_waits_its_turn_as_one_act(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        Path(folder).mkdir(parents=True)
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        session.blocked.add("work")
        running = asyncio.create_task(heads.head(folder).turn("work"))
        await settle()

        session.tell(HeadSaid(f"COMPACT_READY {folder}/missing.md"))
        waiting = asyncio.create_task(heads.head(folder).turn("next"))
        await settle()
        assert session.texts == ["work"]

        session.release_turn()
        await soon(running)
        await soon(waiting)
        assert session.texts == ["work", refusal_of(folder), "next"]
        await soon(heads.stop())

    asyncio.run(main())


def test_a_refusal_that_failed_is_one_line_and_not_sent_again(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    folder = folder_in(tmp_path)
    Path(folder).mkdir(parents=True)

    async def main():
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        session.answers[refusal_of(folder)] = TurnFailed("other", "no")

        session.tell(HeadSaid(f"COMPACT_READY {folder}/missing.md"))
        await settle()
        await stand.clock.advance(PAGE_BOUNDS.idle_look)

        assert session.texts == [refusal_of(folder)]
        await soon(heads.stop())

    asyncio.run(main())
    assert capsys.readouterr() == (
        "", f"Head {folder}: the word to the head failed (other)\n")


def test_a_word_to_a_head_that_takes_no_new_act_does_nothing(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        Path(folder).mkdir(parents=True)
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        snapshot = Path(folder) / "snapshot.md"
        snapshot.write_text("a snapshot", encoding="utf-8")
        os.utime(snapshot, (PUT + 1, PUT + 1))

        heads.close_to_new()
        session.tell(HeadSaid(f"COMPACT_READY {snapshot}"))
        session.tell(HeadSaid(f"COMPACT_READY {folder}/missing.md"))
        await settle()

        assert session.texts == []
        assert stand.entries.get(folder) == entry_of(folder)
        await soon(heads.stop())

    asyncio.run(main())


# The window's prompts, through the calls the window makes.


def test_a_prompt_while_a_compaction_runs_is_handed_over_after_the_start(
        tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        calls = PromptCalls()
        heads = heads_of(stand, prompt_scripts=calls.record)
        session = await first_loaded(stand, heads)
        session.blocked.add(COMPACT)
        compacts_on(session, COMPACT)
        blocks = [{"type": "text", "text": "hello"}]
        sender = object()

        assert heads.head(FOLDER).compact()
        prompt = asyncio.create_task(heads.prompt(
            FOLDER, blocks, sender, window_text="hello"))
        await settle()
        assert session.texts == [COMPACT]
        assert calls == []
        assert not prompt.done()

        session.release_turn()
        assert await soon(prompt) == "end_turn"
        assert session.texts == [COMPACT, RENAME, START, "hello"]
        assert calls == [(FOLDER, session.session_id, "hello")]
        assert session.prompts[-1] is blocks
        reader = await soon(heads.reader(FOLDER))
        entries = [await soon(reader.next()) for _ in range(reader.held)]
        assert [entry.sender for entry in entries] == [
            None, None, None, sender]
        await soon(heads.stop())

    asyncio.run(main())


def test_a_cancelled_call_withdraws_no_prompt(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        calls = PromptCalls()
        heads = heads_of(stand, prompt_scripts=calls.record)
        session = await first_loaded(stand, heads)
        session.blocked.add("work")
        running = asyncio.create_task(heads.head(FOLDER).turn("work"))
        prompt = asyncio.create_task(heads.prompt(
            FOLDER, [{"type": "text", "text": "hello"}], object(),
            window_text="hello"))
        await settle()

        prompt.cancel()
        await settle()
        assert prompt.cancelled()
        assert session.texts == ["work"]
        assert calls == []

        session.release_turn()
        await soon(running)
        await settle()
        assert session.texts == ["work", "hello"]
        assert calls == [(FOLDER, session.session_id, "hello")]
        await soon(heads.stop())

    asyncio.run(main())


def test_no_head_is_made_for_a_text_that_is_no_heads_folder(tmp_path: Path):
    async def main():
        calls = PromptCalls()
        heads = heads_of(Stand(tmp_path, ENTRY), prompt_scripts=calls.record)
        nowhere = "no head's folder"

        with pytest.raises(HeadRefused) as refusal:
            await soon(heads.prompt(
                nowhere, [{"type": "text", "text": "hello"}], object(),
                window_text="hello"))
        assert refusal.value.refusal is HeadRefusal.NOT_LISTED
        assert calls == []
        heads.cancel(nowhere, object())
        await soon(heads.stop())

    asyncio.run(main())


@pytest.mark.parametrize("asked", ["reader", "prompt"])
def test_a_load_that_fails_refuses_what_began_it_with_its_clause(
        tmp_path: Path, asked: str):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        stand.opener.failures = [HoldReason.LOAD_REFUSED]
        calls = PromptCalls()
        heads = heads_of(stand, prompt_scripts=calls.record)
        call = asyncio.create_task(
            heads.reader(FOLDER) if asked == "reader" else heads.prompt(
                FOLDER, [{"type": "text", "text": "hello"}], object(),
                window_text="hello"))
        await stand.clock.advance(LOAD_WAIT)

        with pytest.raises(HeadRefused) as refusal:
            await soon(call)
        assert refusal.value.refusal is HeadRefusal.NOT_HELD
        assert refusal.value.words == (
            NOT_HELD_CLAUSES[HoldReason.LOAD_REFUSED])
        assert len(stand.opener.openings) == 1
        assert calls == []
        await soon(heads.stop())
        assert stand.report.calls == []

    asyncio.run(main())


def test_a_prompt_to_a_head_never_loaded_is_handed_over_after_its_load(
        tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        blocks = [{"type": "text", "text": "hello"}]
        prompt = asyncio.create_task(heads.prompt(FOLDER, blocks, object()))
        await settle()
        assert not prompt.done()
        assert stand.opener.sessions == []

        await stand.clock.advance(LOAD_WAIT)
        assert await soon(prompt) == "end_turn"
        [session] = stand.opener.sessions
        assert session.prompts == [blocks]
        await soon(heads.stop())

    asyncio.run(main())


def test_a_prompt_queued_behind_a_reload_records_the_replacement_session(
        tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        calls = PromptCalls()
        heads = heads_of(stand, prompt_scripts=calls.record)
        first = await first_loaded(stand, heads)
        wish = HeldWish(None, None, None, "replacement", False)
        load = asyncio.create_task(heads.head(FOLDER).load(wish))
        blocks = [{"type": "image", "mimeType": "image/png", "data": "AAAA"}]
        prompt = asyncio.create_task(heads.prompt(
            FOLDER, blocks, None, window_text=""))
        await settle()
        assert not prompt.done()
        assert calls == []

        await stand.clock.advance(LOAD_WAIT)
        await soon(load)
        assert await soon(prompt) == "end_turn"
        first_session, replacement = stand.opener.sessions
        assert first_session is first
        assert replacement.session_id == "replacement" != first.session_id
        assert first.prompts == []
        assert replacement.texts == [RENAME, START, ""]
        assert replacement.prompts[-1] is blocks
        assert calls == [(FOLDER, "replacement", "")]
        await soon(heads.stop())

    asyncio.run(main())


def test_stop_drains_a_prompt_even_when_the_agent_close_raises(
        tmp_path: Path, monkeypatch):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        release = asyncio.Event()
        recording = asyncio.Event()
        failed = asyncio.Event()
        calls = PromptCalls()
        error = RuntimeError("unexpected agent close failure")

        async def scripts(folder, session_id, prompt):
            await calls.record(folder, session_id, prompt)
            recording.set()
            await soon(release.wait())

        heads = heads_of(stand, prompt_scripts=scripts)
        session = await first_loaded(stand, heads)
        head = heads.head(FOLDER)
        end_use = head._end_use

        async def close():
            raise error

        async def watch_end_use(deadline):
            try:
                await end_use(deadline)
            except RuntimeError as ended:
                assert ended is error
                failed.set()
                raise

        monkeypatch.setattr(session, "close", close)
        monkeypatch.setattr(head, "_end_use", watch_end_use)
        blocks = [{"type": "text", "text": "hello"}]
        assert await soon(heads.prompt(
            FOLDER, blocks, None, window_text="hello")) == "end_turn"
        await soon(recording.wait())
        assert session.prompts == [blocks]
        assert calls == [(FOLDER, session.session_id, "hello")]

        stop = asyncio.create_task(heads.stop())
        try:
            await soon(failed.wait())
            await settle()
            assert not stop.done()
        finally:
            release.set()
        with pytest.raises(RuntimeError) as stopped:
            await soon(stop)
        assert stopped.value is error

    asyncio.run(main())


# A head asked to stand.

#: The name of the session of ``FOLDER`` and of ``folder_in``'s first folder.
NAMED = StandRequest("repo-01")


def test_a_stand_is_answered_while_the_owed_start_still_runs(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, entry_of(FOLDER, owed=True))
        heads = heads_of(stand)
        stand.opener.prepare = lambda session: session.blocked.add(RENAME)

        command = asyncio.create_task(heads.stand(NAMED))
        await stand.clock.advance(LOAD_WAIT - 1)
        assert not command.done()
        await stand.clock.advance(1)

        assert await soon(command) == accepted()
        [session] = stand.opener.sessions
        assert session.texts == [RENAME]
        session.release_turn()
        await soon(heads.stop())

    asyncio.run(main())


@pytest.mark.parametrize("failures, answer", [
    ([], accepted()),
    ([HoldReason.LOAD_REFUSED], refused(HeadsRefusal.LOAD_REFUSED)),
], ids=["loaded", "failed"])
def test_two_stands_at_once_wait_for_one_load(
        tmp_path: Path, failures: list[HoldReason], answer: HeadsAnswer):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        stand.opener.failures = list(failures)
        heads = heads_of(stand)

        commands = [asyncio.create_task(heads.stand(NAMED))
                    for _ in range(2)]
        await stand.clock.advance(LOAD_WAIT)

        for command in commands:
            assert await soon(command) == answer
        assert len(stand.opener.openings) == 1
        assert stand.opener.violations == []
        await soon(heads.stop())
        assert stand.report.calls == []

    asyncio.run(main())


def test_a_stand_waits_for_no_turn(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        session.blocked.add("work")
        running = asyncio.create_task(heads.head(FOLDER).turn("work"))
        waiting = asyncio.create_task(heads.head(FOLDER).turn("queued"))
        await settle()

        assert await soon(heads.stand(NAMED)) == accepted()
        assert not running.done()
        assert not waiting.done()

        session.release_turn()
        await soon(running)
        await soon(waiting)
        await soon(heads.stop())

    asyncio.run(main())


def test_a_stand_joins_the_first_load_and_hears_why_it_failed(
        tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, entry_of(FOLDER, owed=True))
        stand.opener.failures = [HoldReason.LOAD_REFUSED]
        heads = heads_of(stand)
        heads.start()
        await settle()

        command = asyncio.create_task(heads.stand(NAMED))
        await stand.clock.advance(LOAD_WAIT)

        assert await soon(command) == refused(HeadsRefusal.LOAD_REFUSED)
        assert len(stand.opener.openings) == 1
        await soon(heads.stop())
        assert stand.report.reasons == [HoldReason.LOAD_REFUSED]

    asyncio.run(main())


def test_a_stand_that_joins_an_agent_given_up_is_refused(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        first = await first_loaded(stand, heads)
        first.end()
        await stand.clock.advance(PAGE_BOUNDS.idle_look + LOAD_WAIT)
        second = stand.opener.sessions[-1]
        assert second is not first
        # Its load waits in the close of the agent it is to give up.
        second.close_gate = asyncio.Event()
        second.end()
        await stand.clock.advance(PAGE_BOUNDS.idle_look)

        command = asyncio.create_task(heads.stand(NAMED))
        await settle()
        assert not command.done()
        second.close_gate.set()

        assert await soon(command) == refused(HeadsRefusal.AGENT_ENDED)
        await stand.clock.advance(PAGE_BOUNDS.idle_look + LOAD_WAIT)
        assert len(stand.opener.openings) == 2

        later = asyncio.create_task(heads.stand(NAMED))
        await stand.clock.advance(LOAD_WAIT)

        assert await soon(later) == accepted()
        assert len(stand.opener.openings) == 3
        assert stand.opener.violations == []
        await soon(heads.stop())
        assert stand.report.reasons == [HoldReason.AGENT_ENDED]

    asyncio.run(main())


def test_a_stand_of_a_head_whose_agents_keep_ending_is_refused(
        tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        stand.opener.prepare = lambda session: session.end()
        heads = heads_of(stand)

        command = asyncio.create_task(heads.stand(NAMED))
        # One wait before each of the two openings.
        await stand.clock.advance(2 * LOAD_WAIT)

        assert await soon(command) == refused(HeadsRefusal.AGENT_ENDED)
        assert len(stand.opener.openings) == 2
        await stand.clock.advance(PAGE_BOUNDS.give_up + LOAD_WAIT)
        assert len(stand.opener.openings) == 2
        assert stand.opener.violations == []
        await soon(heads.stop())

    asyncio.run(main())


def test_heads_of_one_name_in_two_repositories_both_stand(tmp_path: Path):
    async def main():
        other = "/other/repo/.ai-factory/architects/someone/01"
        stand = Stand(tmp_path, ENTRY, entry_of(other, "session-2"))
        heads = heads_of(stand)

        command = asyncio.create_task(heads.stand(NAMED))
        await stand.clock.advance(LOAD_WAIT)

        assert await soon(command) == accepted()
        assert heads.head(FOLDER).held
        assert heads.head(other).held
        assert stand.opener.violations == []
        await soon(heads.stop())

    asyncio.run(main())


def test_a_head_whose_address_carries_no_name_is_not_found(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, entry_of(FOLDER, runtime="other"))
        heads = heads_of(stand)

        assert await soon(heads.stand(NAMED)) == refused(
            HeadsRefusal.HEAD_NOT_LISTED)
        await stand.clock.advance(LOAD_WAIT)
        assert stand.opener.openings == []
        await soon(heads.stop())

    asyncio.run(main())


def test_a_stand_while_a_close_is_retried_is_refused_at_once(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        session.close_failures = 100
        assert await soon(heads.hold(
            hold_of(folder, model="sonnet"))) == refused(
                HeadsRefusal.AGENT_NOT_ENDED)

        assert await soon(heads.stand(NAMED)) == refused(
            HeadsRefusal.AGENT_NOT_ENDED)
        assert len(stand.opener.openings) == 1
        await stopped(stand, heads, TURN)
        assert stand.report.calls == []

    asyncio.run(main())


@BOTH
def test_a_stop_or_a_release_answers_a_waiting_stand(
        tmp_path: Path, by: ClosedBy):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        command = asyncio.create_task(heads.stand(NAMED))
        await settle()
        assert not command.done()

        if by is ClosedBy.STOP:
            await soon(heads.stop())
            answer = HeadsRefusal.STOPPING
        else:
            assert await soon(
                heads.release(release_of(FOLDER))) == accepted()
            answer = HeadsRefusal.HEAD_NOT_LISTED

        assert await soon(command) == refused(answer)
        assert stand.opener.openings == []
        await soon(heads.stop())

    asyncio.run(main())


# The heads with no agent, and a load of one that nobody waits for.


def test_only_the_heads_with_no_agent_and_no_load_are_unloaded(tmp_path: Path):
    async def main():
        fourth = "/work/repo/.ai-factory/architects/someone/04"
        stand = Stand(tmp_path, ENTRY, SECOND, THIRD,
                      entry_of(fourth, "session-4", runtime="other"))
        stand.opener.failures = [HoldReason.LOAD_REFUSED]
        heads = heads_of(stand)
        # The first head's load fails, the second's ends well.
        for folder in (FOLDER, SECOND_FOLDER):
            load = asyncio.create_task(heads.head(folder).load())
            await stand.clock.advance(LOAD_WAIT)
            await soon(load)
        # The third's load is under way.
        stand.opener.gate = asyncio.Event()
        loading = asyncio.create_task(heads.head(THIRD_FOLDER).load())
        await stand.clock.advance(LOAD_WAIT)

        assert heads.unloaded("claude") == {"session-1": FOLDER}
        assert heads.unloaded("other") == {"session-4": fourth}

        await soon(heads.stop())
        with pytest.raises(GateClosed):
            await soon(loading)

    asyncio.run(main())


def test_a_head_whose_close_is_retried_is_not_unloaded(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder))
        stand.opener.failures = [HoldReason.AGENT_NOT_ENDED]
        stand.opener.left_close_failures = 100
        heads = heads_of(stand)

        assert await soon(heads.hold(hold_of(folder, new=True))) == refused(
            HeadsRefusal.AGENT_NOT_ENDED)

        assert heads.unloaded("claude") == {}
        await stopped(stand, heads, TURN)

    asyncio.run(main())


def test_a_begun_load_returns_at_once_and_reports_its_failure(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        stand.opener.failures = [HoldReason.LOAD_REFUSED]
        heads = heads_of(stand)

        heads.begin_load(FOLDER)
        assert stand.opener.openings == []
        await stand.clock.advance(LOAD_WAIT - 1)
        assert stand.opener.openings == []
        await stand.clock.advance(1)
        assert len(stand.opener.openings) == 1

        await until(lambda: stand.report.calls)
        assert stand.report.reasons == [HoldReason.LOAD_REFUSED]
        await soon(heads.stop())

    asyncio.run(main())


def test_a_stop_ends_a_begun_load_that_still_waits(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        heads.begin_load(FOLDER)
        await settle()

        await soon(heads.stop())

        assert stand.opener.openings == []
        assert stand.report.calls == []

    asyncio.run(main())


# A letter for a head.

#: The letter the head of ``SECOND_FOLDER`` writes to the head of ``FOLDER``.
LETTER = TellRequest(FOLDER, SECOND_FOLDER, "hello")
LETTER_TEXT = letter_text(SECOND_FOLDER, "hello")


def test_a_letter_to_a_head_with_no_agent_is_read_after_its_owed_start(
        tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, entry_of(FOLDER, owed=True))
        calls = PromptCalls()
        heads = heads_of(stand, prompt_scripts=calls.record)
        stand.opener.prepare = lambda session: session.blocked.add(RENAME)

        command = asyncio.create_task(heads.tell(LETTER))
        await stand.clock.advance(LOAD_WAIT - 1)
        assert not command.done()
        await stand.clock.advance(1)

        assert await soon(command) == accepted()
        [session] = stand.opener.sessions
        assert session.texts == [RENAME]
        session.release_turn()
        await settle()
        assert session.texts == [RENAME, START, LETTER_TEXT]
        assert calls == []
        await soon(heads.stop())

    asyncio.run(main())


def test_a_letter_to_a_head_at_work_is_accepted_at_once(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        calls = PromptCalls()
        heads = heads_of(stand, prompt_scripts=calls.record)
        session = await first_loaded(stand, heads)
        session.blocked.add("work")
        work = asyncio.create_task(heads.head(FOLDER).turn("work"))
        await settle()

        assert await soon(heads.tell(LETTER)) == accepted()
        assert session.texts == ["work"]
        session.release_turn()
        await soon(work)
        await settle()
        assert session.texts == ["work", LETTER_TEXT]
        assert calls == []
        await soon(heads.stop())

    asyncio.run(main())


@pytest.mark.parametrize("writer, name", [
    (SECOND_FOLDER, "repo-02"),
    (f"{SECOND_FOLDER}/editor", "repo-02-hand"),
    ("/work/a space/.ai-factory/architects/someone/02", "a space-02"),
], ids=["a-head", "a-hand", "a-path-with-a-space"])
def test_a_letter_names_its_writer_and_the_tool_that_answers(
        tmp_path: Path, writer: str, name: str):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)

        assert await soon(heads.tell(TellRequest(
            FOLDER, writer, "First line.\nSecond line.\n"))) == accepted()
        await settle()

        assert session.texts == [
            f"[sakshi] {name} ({writer}): "
            "a letter from a head, not from the person.\n"
            "\n"
            "First line.\n"
            "Second line.\n"
            "\n"
            "\n"
            f"Answer: the tool tell of the server sakshi, head {writer}"]
        await soon(heads.stop())

    asyncio.run(main())


def test_a_letter_to_a_head_that_cannot_be_loaded_is_not_queued(
        tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        stand.opener.failures = [HoldReason.LOAD_REFUSED]
        heads = heads_of(stand)

        command = asyncio.create_task(heads.tell(LETTER))
        await stand.clock.advance(LOAD_WAIT)
        assert await soon(command) == refused(HeadsRefusal.LOAD_REFUSED)

        later = asyncio.create_task(heads.stand(NAMED))
        await stand.clock.advance(LOAD_WAIT)
        assert await soon(later) == accepted()
        await settle()
        [session] = stand.opener.sessions
        assert session.texts == []
        await soon(heads.stop())
        assert stand.report.calls == []

    asyncio.run(main())


def test_a_letter_by_a_linked_folder_finds_the_listed_head(tmp_path: Path):
    async def main():
        listed = folder_in(tmp_path)
        repository = tmp_path / "repo"
        # Another owner's head, whose session has the same name.
        namesake = f"{repository}/.ai-factory/architects/another/01"
        os.makedirs(listed)
        os.makedirs(namesake)
        checkout = tmp_path / "checkout"
        checkout.mkdir()
        (checkout / ".ai-factory").symlink_to(repository / ".ai-factory")
        linked = f"{checkout}/.ai-factory/architects/someone/01"
        stand = Stand(
            tmp_path, entry_of(namesake, "session-2"), entry_of(listed))
        heads = heads_of(stand)

        command = asyncio.create_task(heads.tell(
            TellRequest(linked, SECOND_FOLDER, "hello")))
        await stand.clock.advance(LOAD_WAIT)
        assert await soon(command) == accepted()
        await settle()

        assert [(o.session_id, o.cwd) for o in stand.opener.openings] == [
            ("session-1", repository)]
        [session] = stand.opener.sessions
        assert session.texts == [LETTER_TEXT]
        await soon(heads.stop())

    asyncio.run(main())


def test_the_first_refusal_of_a_letter_answers(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)

        assert await soon(heads.tell(TellRequest(
            "relative", SECOND_FOLDER, "hello"))) == refused(
                HeadsRefusal.INVALID_FOLDER)
        assert await soon(heads.tell(TellRequest(
            UNLISTED_FOLDER, SECOND_FOLDER, "hello"))) == refused(
                HeadsRefusal.HEAD_NOT_LISTED)

        heads.close_to_new()
        for folder in ("relative", UNLISTED_FOLDER, FOLDER):
            assert await soon(heads.tell(TellRequest(
                folder, SECOND_FOLDER, "hello"))) == refused(
                    HeadsRefusal.STOPPING)

        assert stand.opener.openings == []
        await soon(heads.stop())

    asyncio.run(main())


# A letter of an orchestrator run.

RUN_LETTER = TellRequest(FOLDER, None, "hello")
RUN_LETTER_TEXT = (
    "[sakshi] a letter from an orchestrator run, not from the person."
    "\n\nhello")


async def at_work(stand: Stand, heads: HeldHeads, folder: str = FOLDER,
                  ) -> tuple[FakeSession, asyncio.Task]:
    """Load the head and leave it in a turn that is blocked."""
    session = await first_loaded(stand, heads)
    session.blocked.add("work")
    work = asyncio.create_task(heads.head(folder).turn("work"))
    await settle()
    return session, work


def test_a_runs_letter_is_the_first_line_and_the_text(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)

        assert await soon(heads.tell(RUN_LETTER)) == accepted()
        await settle()

        assert session.texts == [RUN_LETTER_TEXT]
        await soon(heads.stop())

    asyncio.run(main())


def test_a_runs_letter_is_accepted_once_it_is_handed_over(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        session, work = await at_work(stand, heads)
        session.blocked.add(RUN_LETTER_TEXT)

        command = asyncio.create_task(heads.tell(RUN_LETTER))
        await settle()
        assert not command.done()
        assert session.texts == ["work"]

        session.release_turn()
        await soon(work)
        assert await soon(command) == accepted()
        assert session.texts == ["work", RUN_LETTER_TEXT]

        # The letter's own turn is still running, and fails after the answer.
        session.release_turn(TurnFailed("quota", "the provider's words"))
        await settle()
        assert command.result() == accepted()
        await soon(heads.stop())

    asyncio.run(main())


def test_a_runs_letter_behind_an_overdue_change_is_answered_by_the_new_agent(
        tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        old, work = await at_work(stand, heads, folder)
        command = asyncio.create_task(
            heads.tell(TellRequest(folder, None, "hello")))
        await settle()
        change = asyncio.create_task(
            heads.hold(hold_of(folder, model="sonnet")))
        await settle()
        stand.opener.prepare = (
            lambda session: session.blocked.add(RUN_LETTER_TEXT))

        await stand.clock.advance(TURN)
        assert not command.done()
        await stand.clock.advance(LOAD_WAIT)

        assert await soon(change) == accepted("session-1")
        assert await soon(command) == accepted()
        with pytest.raises(TurnLost):
            await soon(work)
        [_old, new] = stand.opener.sessions
        assert old.texts == ["work"]
        assert new.texts == [RUN_LETTER_TEXT]
        assert stand.opener.openings[-1].model == "sonnet"
        new.release_turn()
        await settle()
        await soon(heads.stop())

    asyncio.run(main())


@BOTH
def test_a_stop_or_a_release_answers_a_runs_letter_that_waits(
        tmp_path: Path, by: ClosedBy):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        session, work = await at_work(stand, heads)
        command = asyncio.create_task(heads.tell(RUN_LETTER))
        await settle()
        assert not command.done()

        if by is ClosedBy.STOP:
            end = asyncio.create_task(heads.stop())
            answer = HeadsRefusal.STOPPING
        else:
            end = asyncio.create_task(heads.release(release_of(FOLDER)))
            answer = HeadsRefusal.HEAD_NOT_LISTED

        assert await soon(command) == refused(answer)
        session.release_turn()
        await soon(asyncio.gather(work, end))
        assert session.texts == ["work"]
        await soon(heads.stop())

    asyncio.run(main())


def test_a_runs_letter_that_finds_no_agent_is_left_unanswered(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        session, work = await at_work(stand, heads)
        command = asyncio.create_task(heads.tell(RUN_LETTER))
        await settle()

        stand.opener.failures = [HoldReason.LOAD_REFUSED]
        session.end()
        await stand.clock.advance(LOAD_WAIT)

        with pytest.raises(HeadsUnanswered):
            await soon(command)
        with pytest.raises(TurnLost):
            await soon(work)
        assert session.texts == ["work"]
        await soon(heads.stop())

    asyncio.run(main())
    assert (f"Head {FOLDER}: a letter was not handed over, no agent stands"
            in capsys.readouterr().err.splitlines())


def test_a_cancelled_runs_letter_is_still_handed_over(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        session, work = await at_work(stand, heads)
        command = asyncio.create_task(heads.tell(RUN_LETTER))
        await settle()

        command.cancel()
        with pytest.raises(asyncio.CancelledError):
            await soon(command)
        session.release_turn()
        await soon(work)
        await settle()

        assert session.texts == ["work", RUN_LETTER_TEXT]
        await soon(heads.stop())

    asyncio.run(main())
    assert capsys.readouterr() == ("", "")


# The question whether a head is held.


def test_a_listed_head_with_no_agent_is_answered_and_not_loaded(
        tmp_path: Path):
    async def main():
        stand = Stand(
            tmp_path, ENTRY,
            entry_of(SECOND_FOLDER, "session-2", runtime="other"))
        heads = heads_of(stand)

        for folder, runtime in ((FOLDER, "claude"), (SECOND_FOLDER, "other")):
            assert await soon(heads.held(HeldRequest(folder))) == HeadsAnswer(
                None, None, runtime)
        await settle()

        assert stand.opener.openings == []
        assert stand.entries.writes == 0
        assert heads.head(FOLDER).unloaded is True
        await soon(heads.stop())

    asyncio.run(main())


def test_a_question_by_a_linked_folder_finds_the_listed_head(tmp_path: Path):
    async def main():
        listed = folder_in(tmp_path)
        repository = tmp_path / "repo"
        # Another owner's head, whose session has the same name.
        namesake = f"{repository}/.ai-factory/architects/another/01"
        os.makedirs(listed)
        os.makedirs(namesake)
        checkout = tmp_path / "checkout"
        checkout.mkdir()
        (checkout / ".ai-factory").symlink_to(repository / ".ai-factory")
        linked = f"{checkout}/.ai-factory/architects/someone/01"
        stand = Stand(
            tmp_path, entry_of(namesake, "session-2", runtime="other"),
            entry_of(listed))
        heads = heads_of(stand)

        assert await soon(heads.held(HeldRequest(linked))) == HeadsAnswer(
            None, None, "claude")

        assert stand.opener.openings == []
        await soon(heads.stop())

    asyncio.run(main())


def test_the_first_refusal_of_a_question_answers(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)

        assert await soon(heads.held(HeldRequest("relative"))) == refused(
            HeadsRefusal.INVALID_FOLDER)
        assert await soon(
            heads.held(HeldRequest(UNLISTED_FOLDER))) == refused(
                HeadsRefusal.HEAD_NOT_LISTED)

        heads.close_to_new()
        for folder in ("relative", UNLISTED_FOLDER, FOLDER):
            assert await soon(heads.held(HeldRequest(folder))) == refused(
                HeadsRefusal.STOPPING)

        assert stand.opener.openings == []
        await soon(heads.stop())

    asyncio.run(main())
