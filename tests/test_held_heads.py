"""The heads Sakshi holds: the first loads wait side by side, an empty list
waits for nothing, a head that cannot be loaded stops alone, new acts are
refused while admitted ones end, one folder has one head and a stop stops the
heads side by side.

A ``hold`` and a ``release`` are answered by their outcome: the first refusal
that applies, the session a ``hold`` was given held for its folder until its
load has ended, what a command gives laid over the head's entry, the roles a
``hold`` was given recorded before its load begins and told by a turn, to a
standing head where they differ and to a loaded one where no start is owed, and
a failure that is no refusal told once and left unanswered.

A head's word that it is ready to compact reaches its cycle: the head is
compacted and started again, or told what is missing in one turn.  A head whose
context fills half of its window is given one notice at the next look, and a
snapshot written after it, named by the word, compacts it.

A text for a repository goes to every listed head of it, one listed by another
spelling of the clone among them, and the answer says whether there was any.

An hourly look asks a head for its snapshot when 25 days have passed since its
session was last touched: once until the next touch, again after a turn that
failed, and not beside a turn at work, of a head not held or after the stop.

A window's prompt goes the whole way to the agent: behind a compaction and the
start after it, handed over though the call that sent it is cancelled, and
refused for a text that is no head's folder, for which no head is made."""

from __future__ import annotations

import asyncio
import os
from dataclasses import replace
from pathlib import Path

import pytest
from foundation.locator import identity_of_folder

from sakshi.agent_session import (
    PAGE_BOUNDS,
    CompactionCompleted,
    ContextFill,
    HeadSaid,
    HoldReason,
    TurnFailed,
    TurnLost,
)
from sakshi.heads_door import (
    HeadsAnswer,
    HeadsRefusal,
    HeadsRequest,
    HeadsUnanswered,
)
from sakshi.held_head import ClosedBy, GateClosed
from sakshi.held_heads import HeldHeads
from sakshi.held_list import HeldEntry, HeldList
from sakshi.team_record import (
    RECORD_NAME,
    TeamRecordFault,
    read_roles,
    write_roles,
)
from sakshi.window import HeadRefusal, HeadRefused
from tests.held_fakes import (
    COMPACT,
    ENTRY,
    FOLDER,
    LOAD_WAIT,
    PARENT,
    PUT,
    RENAME,
    RETRY,
    RUNTIMES,
    START,
    TURN,
    WALL,
    FakeSession,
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
                   False, PUT, None, WALL)
THIRD = HeldEntry(THIRD_FOLDER, "claude", "session-3", "sonnet", "medium",
                  False, PUT, None, WALL)


def heads_of(stand: Stand) -> HeldHeads:
    return HeldHeads(
        opener=stand.opener, runtimes=RUNTIMES, entries=stand.entries,
        bounds=PAGE_BOUNDS,
        report=stand.report, report_not_compacted=stand.not_compacted.append,
        clock=stand.clock, wall_clock=stand.wall, sleep=stand.clock.sleep,
        parent_environment=PARENT)


def test_the_first_loads_wait_side_by_side(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY, SECOND, THIRD)
        heads = heads_of(stand)
        begun = stand.clock.now
        heads.start()

        await stand.clock.advance(LOAD_WAIT - 1)
        assert stand.opener.openings == []
        await stand.clock.advance(1)

        assert sorted(o.session_id for o in stand.opener.openings) == [
            "session-1", "session-2", "session-3"]
        assert {o.at for o in stand.opener.openings} == {begun + LOAD_WAIT}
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
        heads.start()
        await stand.clock.advance(LOAD_WAIT)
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
        heads.start()
        await stand.clock.advance(LOAD_WAIT)
        session = stand.opener.sessions[-1]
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
        heads.start()
        await stand.clock.advance(LOAD_WAIT)
        session = stand.opener.sessions[-1]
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
        heads.start()
        await stand.clock.advance(LOAD_WAIT)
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

    asyncio.run(main())


def test_a_stop_during_the_first_wait_cuts_it(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY, SECOND)
        heads = heads_of(stand)
        begun = stand.clock.now
        heads.start()
        await settle()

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
             since: float = PUT, runtime: str = "claude",
             touched: float | None = WALL) -> HeldEntry:
    return HeldEntry(
        folder, runtime, session, model, effort, owed, since, None, touched)


def accepted(session: str | None = None) -> HeadsAnswer:
    return HeadsAnswer(None, session)


def refused(refusal: HeadsRefusal) -> HeadsAnswer:
    return HeadsAnswer(refusal, None)


async def first_loaded(stand: Stand, heads: HeldHeads) -> FakeSession:
    """Load the one listed head through its wait and give its agent."""
    heads.start()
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


def test_a_head_takes_another_runtime_and_keeps_it_over_a_restart(
        tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        old = await first_loaded(stand, heads)
        closed_at_opening: list[bool] = []
        stand.opener.prepare = lambda session: closed_at_opening.append(
            old.closed)

        command = asyncio.create_task(heads.hold(hold_of(
            folder, "opus", "high", new=True, runtime="other")))
        await stand.clock.advance(LOAD_WAIT)

        assert await soon(command) == accepted("new-1")
        await settle()
        assert closed_at_opening == [True]
        opening = stand.opener.openings[-1]
        assert (opening.runtime, opening.session_id) == ("other", None)
        assert stand.opener.sessions[-1].texts == [
            f"$other-architect Your folder: {folder}. "
            "Your roles: none recorded."]
        kept = entry_of(folder, "new-1", since=WALL, runtime="other")
        assert stand.entries.get(folder) == kept
        await soon(heads.stop())

        stand.entries = HeldList.read(tmp_path / "heads.json", RUNTIMES.keys())
        restarted = heads_of(stand)
        await first_loaded(stand, restarted)

        opening = stand.opener.openings[-1]
        assert (opening.runtime, opening.session_id) == ("other", "new-1")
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
        heads.start()
        await stand.clock.advance(LOAD_WAIT)
        await settle()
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
        f"{folder} and is newer than the last notice or compaction. Write "
        "your snapshot there, then say it again, on the last line of an "
        "answer and alone on it:\n"
        "COMPACT_READY <absolute path of the snapshot>")


def notice_of(folder: str, percent: int, used: int, size: int) -> str:
    """The turn a head is given when its context has filled a further tenth."""
    return (
        "[sakshi]\n"
        f"Your context is {percent}% full: {used} of {size} tokens. When your "
        "work comes to a pause, are you ready to compact? Write your snapshot "
        f"into {folder} first, after this message. Then end any answer with "
        "this as its last line, alone on it, and Sakshi compacts the session "
        "and starts you again:\n"
        "COMPACT_READY <absolute path of the snapshot>")


def test_a_fill_of_half_asks_and_the_word_after_it_compacts(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        Path(folder).mkdir(parents=True)
        stand = Stand(tmp_path, entry_of(folder))
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)

        session.tell(ContextFill(100_000, 200_000))
        await settle()
        assert session.texts == []

        await stand.clock.advance(PAGE_BOUNDS.idle_look)
        notice = notice_of(folder, 50, 100_000, 200_000)
        assert session.texts == [notice]
        entry = stand.entries.get(folder)
        assert (entry.since, entry.share) == (WALL, 0.5)

        snapshot = Path(folder) / "snapshot.md"
        snapshot.write_text("a snapshot", encoding="utf-8")
        os.utime(snapshot, (WALL + 1, WALL + 1))

        def complete(text: str) -> None:
            if text == COMPACT:
                session.tell(CompactionCompleted())

        session.on_turn = complete
        session.tell(HeadSaid(f"Done.\nCOMPACT_READY {snapshot}"))
        await settle()

        assert session.texts == [notice, COMPACT, RENAME, START]
        entry = stand.entries.get(folder)
        assert (entry.share, entry.start_owed) == (None, False)
        assert stand.not_compacted == []
        await soon(heads.stop())

    asyncio.run(main())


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
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        session.blocked.add(COMPACT)
        compacts_on(session, COMPACT)
        blocks = [{"type": "text", "text": "hello"}]
        sender = object()

        assert heads.head(FOLDER).compact()
        prompt = asyncio.create_task(heads.prompt(FOLDER, blocks, sender))
        await settle()
        assert session.texts == [COMPACT]
        assert not prompt.done()

        session.release_turn()
        assert await soon(prompt) == "end_turn"
        assert session.texts == [COMPACT, RENAME, START, "hello"]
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
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        session.blocked.add("work")
        running = asyncio.create_task(heads.head(FOLDER).turn("work"))
        prompt = asyncio.create_task(heads.prompt(
            FOLDER, [{"type": "text", "text": "hello"}], object()))
        await settle()

        prompt.cancel()
        await settle()
        assert prompt.cancelled()
        assert session.texts == ["work"]

        session.release_turn()
        await soon(running)
        await settle()
        assert session.texts == ["work", "hello"]
        await soon(heads.stop())

    asyncio.run(main())


def test_no_head_is_made_for_a_text_that_is_no_heads_folder(tmp_path: Path):
    async def main():
        heads = heads_of(Stand(tmp_path, ENTRY))
        nowhere = "no head's folder"

        with pytest.raises(HeadRefused) as refusal:
            await soon(heads.prompt(
                nowhere, [{"type": "text", "text": "hello"}], object()))
        assert refusal.value.refusal is HeadRefusal.NOT_LISTED
        heads.cancel(nowhere, object())
        await soon(heads.stop())

    asyncio.run(main())


# A text for a repository.


def test_every_listed_head_of_a_repository_is_told_and_no_other(
        tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        (tmp_path / "link").symlink_to(
            tmp_path / "repo", target_is_directory=True)
        linked = f"{tmp_path}/link/.ai-factory/architects/someone/02"
        (tmp_path / "other").mkdir()
        apart = f"{tmp_path}/other/.ai-factory/architects/someone/03"
        stand = Stand(tmp_path, entry_of(folder),
                      entry_of(linked, "session-2"),
                      entry_of(apart, "session-3"))
        heads = heads_of(stand)
        heads.start()
        await stand.clock.advance(LOAD_WAIT)

        assert heads.tell_repository(tmp_path / "repo", "the word") is True
        await settle()

        assert {session.session_id: session.texts
                for session in stand.opener.sessions} == {
            "session-1": ["[sakshi]\nthe word"],
            "session-2": ["[sakshi]\nthe word"],
            "session-3": []}
        await soon(heads.stop())

    asyncio.run(main())


def test_a_repository_with_no_listed_head_tells_nobody(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, entry_of(folder_in(tmp_path)))
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)

        assert heads.tell_repository(tmp_path / "other", "the word") is False
        await settle()

        assert session.texts == []
        await soon(heads.stop())

    asyncio.run(main())


# The hourly look.  ``stand.clock`` drives its sleeps and ``stand.wall`` the 25
# days.  A first load takes ``LOAD_WAIT`` of the first hour.

HOUR = 3600.0
UNTOUCHED = 25 * 24 * HOUR


def snapshot_asked(folder: str) -> str:
    """The whole turn a head nobody has touched is given."""
    return (
        "[sakshi]\n"
        "Nobody has touched this session for 25 days, and a session left "
        f"alone may be deleted. Write your snapshot into {folder} now.")


def test_the_first_look_comes_an_hour_after_the_start(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, replace(ENTRY, touched=WALL - UNTOUCHED))
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)

        await stand.clock.advance(HOUR - LOAD_WAIT - 1)
        assert session.texts == []
        await stand.clock.advance(1)

        assert session.texts == [snapshot_asked(FOLDER)]
        await soon(heads.stop())

    asyncio.run(main())


def test_a_head_is_asked_when_25_days_have_passed(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY, replace(SECOND, touched=WALL + 1))
        heads = heads_of(stand)
        heads.start()
        await stand.clock.advance(LOAD_WAIT)

        stand.wall.now = WALL + UNTOUCHED - 1
        await stand.clock.advance(HOUR - LOAD_WAIT)
        assert [session.texts for session in stand.opener.sessions] == [[], []]

        stand.wall.now = WALL + UNTOUCHED
        await stand.clock.advance(HOUR)

        assert {session.session_id: session.texts
                for session in stand.opener.sessions} == {
            "session-1": [snapshot_asked(FOLDER)], "session-2": []}
        await soon(heads.stop())

    asyncio.run(main())


def test_a_head_is_asked_once_until_it_is_touched_again(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        # The fake tells nothing by itself: every turn, the asking one
        # included, says something at its end.
        session.on_turn = lambda _text: session.tell(HeadSaid("said"))
        asked = snapshot_asked(FOLDER)

        stand.wall.now = WALL + UNTOUCHED
        await stand.clock.advance(HOUR - LOAD_WAIT)
        assert session.texts == [asked]
        assert stand.entry.touched is None

        stand.wall.now += UNTOUCHED
        await stand.clock.advance(2 * HOUR)
        assert session.texts == [asked]

        await soon(heads.head(FOLDER).turn("work"))
        assert stand.entry.touched == stand.wall.now
        stand.wall.now += UNTOUCHED
        await stand.clock.advance(HOUR)

        assert session.texts == [asked, "work", asked]
        await soon(heads.stop())

    asyncio.run(main())


def test_an_ask_whose_turn_failed_is_made_again(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        asked = snapshot_asked(FOLDER)
        session.answers[asked] = TurnFailed("quota", "no")

        stand.wall.now = WALL + UNTOUCHED
        await stand.clock.advance(HOUR - LOAD_WAIT)
        assert session.texts == [asked]
        assert stand.entry.touched == WALL

        await stand.clock.advance(HOUR)
        assert session.texts == [asked, asked]
        await soon(heads.stop())

    asyncio.run(main())


def test_a_head_at_work_is_not_asked(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        session.blocked.add("work")
        running = asyncio.create_task(heads.head(FOLDER).turn("work"))
        await settle()

        stand.wall.now = WALL + UNTOUCHED
        await stand.clock.advance(HOUR - LOAD_WAIT)
        await stand.clock.advance(HOUR)
        assert session.texts == ["work"]

        session.tell(HeadSaid("done"))
        session.release_turn()
        await soon(running)
        await stand.clock.advance(HOUR)

        assert session.texts == ["work"]
        await soon(heads.stop())

    asyncio.run(main())


def test_a_head_not_held_is_not_asked(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        stand.opener.failures = [HoldReason.LOAD_REFUSED]
        heads = heads_of(stand)
        heads.start()
        await stand.clock.advance(LOAD_WAIT)
        await until(lambda: stand.report.calls)

        stand.wall.now = WALL + UNTOUCHED
        await stand.clock.advance(HOUR - LOAD_WAIT)

        assert stand.entry == ENTRY
        assert stand.opener.sessions == []
        await soon(heads.stop())

    asyncio.run(main())


def test_a_head_listed_after_the_start_is_looked_at(tmp_path: Path):
    async def main():
        folder = folder_in(tmp_path)
        stand = Stand(tmp_path)
        heads = heads_of(stand)
        heads.start()
        assert await soon(heads.hold(hold_of(
            folder, "opus", "high", runtime="claude"))) == accepted("new-1")
        await settle()

        stand.wall.now = WALL + UNTOUCHED
        await stand.clock.advance(HOUR)

        assert stand.opener.sessions[-1].texts == [
            RENAME, START, snapshot_asked(folder)]
        await soon(heads.stop())

    asyncio.run(main())


def test_the_stop_ends_the_look(tmp_path: Path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        heads = heads_of(stand)
        session = await first_loaded(stand, heads)
        await soon(heads.stop())

        stand.wall.now = WALL + UNTOUCHED
        await stand.clock.advance(HOUR)

        assert session.texts == []
        await settle()
        assert asyncio.all_tasks() == {asyncio.current_task()}

    asyncio.run(main())
