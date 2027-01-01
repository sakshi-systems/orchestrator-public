"""A held head's life: no load beside a living agent, the queue of its acts,
the wait before a load, ``release`` and ``stop``, a wish laid over the entry,
a change's bound, the entry's writes, the owed start, what a load says, a
compaction, the start after a compaction Sakshi did not send, a failed close,
a prompt of blocks and its sender's cancel, a letter with its place behind an
overdue change, the cancel that stops its turn and a cancelled wait for its
handing over, which is left as it is, what each opening is handed of Sakshi's
tools and when it is taken back, the record of what
the session said with the readers of it, and the load a reader or a turn of a
head with no agent takes."""

from __future__ import annotations

import asyncio
import threading
from dataclasses import replace
from pathlib import Path

import pytest
from foundation.locator import identity_of_folder

from sakshi.agent_session import (
    NOT_HELD_CLAUSES,
    PAGE_BOUNDS,
    AgentFailure,
    CompactionCompleted,
    HeadSaid,
    HoldReason,
    TurnEnd,
    TurnFailed,
    TurnLost,
)
from sakshi.claude_runtime import ClaudeRuntime
from sakshi.head_address import HeadAddress
from sakshi.held_head import (
    ClosedBy,
    GateClosed,
    HeldHead,
    HeldWish,
    NotHeld,
    agent_environment,
)
from sakshi.held_list import HeldEntry
from sakshi.session_record import RecordEntry, SessionRecord
from sakshi.tool_parts import GivenTools
from tests.held_fakes import (
    BOTH,
    COMPACT,
    ENTRY,
    FOLDER,
    LOAD_WAIT,
    NOTHING,
    OWING,
    PARENT,
    PUT,
    RENAME,
    RETRY,
    SONNET,
    START,
    TURN,
    WALL,
    FakeSession,
    OtherRuntime,
    PromptCalls,
    Stand,
    compacts_on,
    end_of,
    future,
    said,
    settle,
    shown,
    soon,
    until,
)

OTHER_FOLDER = "/work/repo/.ai-factory/architects/someone/02"
IDLE_LOOK = PAGE_BOUNDS.idle_look

NEW = HeldWish(None, None, None, None, True)


def lines(capsys: pytest.CaptureFixture[str]) -> list[str]:
    return capsys.readouterr().err.splitlines()


def not_held(reason: HoldReason) -> str:
    return f"Head {FOLDER}: not held, {NOT_HELD_CLAUSES[reason]}"


def closed_by(answer: asyncio.Future) -> ClosedBy:
    error = answer.exception()
    assert isinstance(error, GateClosed)
    return error.by


def failed_with(answer: asyncio.Future) -> HoldReason:
    error = answer.exception()
    assert isinstance(error, AgentFailure)
    return error.reason


# No load beside a living agent


def test_no_load_stands_beside_a_living_agent_after_its_end(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        first = await stand.loaded(head)
        first.end()
        assert not head.held
        load = asyncio.create_task(head.load())
        await stand.clock.advance(LOAD_WAIT)
        await soon(load)
        assert first.closed
        assert head.held
        assert len(stand.opener.openings) == 2
        assert stand.opener.violations == []

    asyncio.run(main())


def test_no_load_stands_beside_a_living_agent_after_a_change(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        first = await stand.loaded(head)
        load = asyncio.create_task(head.load(SONNET))
        await stand.clock.advance(LOAD_WAIT)
        await soon(load)
        assert first.closed
        assert stand.opener.openings[-1].model == "sonnet"
        assert stand.opener.violations == []

    asyncio.run(main())


def test_no_load_stands_beside_a_living_agent_after_a_release(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        first = await stand.loaded(head)
        stand.entries.remove(FOLDER)
        await soon(head.release())
        assert first.closed
        opened = future()
        wish = HeldWish("claude", "opus", "high", "session-1", False)
        load = asyncio.create_task(head.load(wish, opened))
        await stand.clock.advance(LOAD_WAIT)
        await soon(load)
        assert opened.result() == "session-1"
        assert stand.opener.violations == []

    asyncio.run(main())


# The queue


def test_the_acts_run_in_the_order_they_came(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.blocked.add("one")
        turns = [asyncio.create_task(head.turn(text))
                 for text in ("one", "two", "three")]
        await settle()
        assert session.texts == ["one"]
        session.release_turn()
        await soon(asyncio.gather(*turns))
        assert session.texts == ["one", "two", "three"]

    asyncio.run(main())


def test_a_hold_during_a_load_waits_for_it_and_is_not_refused(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        stand.opener.gate = asyncio.Event()
        first = asyncio.create_task(head.load())
        await stand.clock.advance(LOAD_WAIT)
        opened = future()
        second = asyncio.create_task(head.load(NOTHING, opened))
        await settle()
        assert not opened.done()
        stand.opener.gate.set()
        await soon(asyncio.gather(first, second))
        assert opened.result() == "session-1"
        assert len(stand.opener.openings) == 1

    asyncio.run(main())


def test_a_turn_sent_during_an_owed_start_runs_after_both_its_turns(tmp_path):
    async def main():
        stand = Stand(tmp_path, OWING)
        head = stand.head()
        stand.opener.prepare = lambda session: session.blocked.add(RENAME)
        load = asyncio.create_task(head.load())
        await stand.clock.advance(LOAD_WAIT)
        session = stand.opener.sessions[0]
        turn = asyncio.create_task(head.turn("hello"))
        await settle()
        assert session.texts == [RENAME]
        session.release_turn()
        await soon(asyncio.gather(load, turn))
        assert session.texts == [RENAME, START, "hello"]

    asyncio.run(main())


def test_a_cancelled_caller_lets_no_act_in_beside_its_running_turn(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.blocked.add("one")
        first = asyncio.create_task(head.turn("one"))
        await settle()
        first.cancel()
        second = asyncio.create_task(head.turn("two"))
        await settle()
        assert first.cancelled()
        assert session.texts == ["one"]
        session.release_turn()
        await soon(second)
        assert session.texts == ["one", "two"]

    asyncio.run(main())


# The wait


def test_the_wait_counts_from_the_construction(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        await stand.clock.advance(4)
        load = asyncio.create_task(head.load())
        await stand.clock.advance(LOAD_WAIT - 5)
        assert stand.opener.openings == []
        await stand.clock.advance(1)
        await soon(load)
        assert len(stand.opener.openings) == 1

    asyncio.run(main())


def test_the_wait_counts_from_the_close_of_the_agent_before(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        await stand.clock.advance(100)
        load = asyncio.create_task(head.load(SONNET))
        await settle()
        assert session.closed
        await stand.clock.advance(LOAD_WAIT - 1)
        assert len(stand.opener.openings) == 1
        await stand.clock.advance(1)
        await soon(load)
        assert len(stand.opener.openings) == 2

    asyncio.run(main())


def test_the_wait_counts_from_the_call_where_the_wish_names_a_session(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        await stand.clock.advance(100)
        wish = HeldWish(None, None, None, "session-2", False)
        load = asyncio.create_task(head.load(wish))
        await stand.clock.advance(LOAD_WAIT - 1)
        assert stand.opener.openings == []
        await stand.clock.advance(1)
        await soon(load)
        assert stand.opener.openings[0].session_id == "session-2"

    asyncio.run(main())


def test_a_new_session_waits_for_nothing(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        await soon(head.load(NEW))
        assert stand.opener.openings[0].session_id is None
        assert stand.opener.openings[0].at == 1000.0

    asyncio.run(main())


def test_heads_loaded_together_wait_side_by_side(tmp_path):
    async def main():
        other = HeldEntry(OTHER_FOLDER, "claude", "session-2", "opus", "high",
                          False, PUT)
        stand = Stand(tmp_path, ENTRY, other)
        heads = [stand.head(FOLDER), stand.head(OTHER_FOLDER)]
        loads = [asyncio.create_task(head.load()) for head in heads]
        await stand.clock.advance(LOAD_WAIT)
        await soon(asyncio.gather(*loads))
        assert [opening.at for opening in stand.opener.openings] == [
            1000.0 + LOAD_WAIT] * 2
        assert stand.opener.violations == []

    asyncio.run(main())


# What is opened


def test_the_opening_carries_the_repository_and_what_the_entry_holds(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        await stand.loaded(stand.head())
        opening = stand.opener.openings[0]
        assert opening.cwd == Path("/work/repo")
        assert (opening.model, opening.effort) == ("opus", "high")
        assert opening.session_id == "session-1"
        assert opening.environment == agent_environment(
            PARENT, FOLDER, ClaudeRuntime())

    asyncio.run(main())


# release and stop


@BOTH
def test_a_turn_that_ends_within_the_bound_returns(tmp_path, by):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.blocked.add("work")
        turn = asyncio.create_task(head.turn("work"))
        await settle()
        end = asyncio.create_task(end_of(head, by))
        await stand.clock.advance(TURN - 1)
        assert not end.done()
        session.release_turn()
        assert await soon(turn) == TurnEnd("answer to work", "end_turn")
        await soon(end)
        assert session.closed

    asyncio.run(main())


@BOTH
def test_a_turn_past_the_bound_is_cut_with_its_agent(tmp_path, by):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.blocked.add("work")
        turn = asyncio.create_task(head.turn("work"))
        await settle()
        end = asyncio.create_task(end_of(head, by))
        await stand.clock.advance(TURN - 1)
        assert not turn.done()
        assert not session.closed
        await stand.clock.advance(1)
        await soon(end)
        assert closed_by(turn) is by
        assert session.closed
        assert session.texts == ["work"]

    asyncio.run(main())


@BOTH
def test_the_waiting_acts_are_answered_refused(tmp_path, by):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.blocked.add("work")
        running = asyncio.create_task(head.turn("work"))
        waiting = asyncio.create_task(head.turn("next"))
        opened = future()
        command = asyncio.create_task(head.load(SONNET, opened))
        bare = asyncio.create_task(head.load())
        await settle()
        end = asyncio.create_task(end_of(head, by))
        await settle()
        assert closed_by(waiting) is by
        assert closed_by(opened) is by
        assert command.result() is None
        assert closed_by(bare) is by
        session.release_turn()
        await soon(asyncio.gather(running, end))
        assert session.texts == ["work"]
        assert session.closed

    asyncio.run(main())


@BOTH
def test_a_wait_is_cut_at_once(tmp_path, by):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        opened = future()
        load = asyncio.create_task(head.load(NOTHING, opened))
        await settle()
        await soon(end_of(head, by))
        await soon(load)
        assert closed_by(opened) is by
        assert stand.opener.openings == []

    asyncio.run(main())


@BOTH
def test_an_opening_is_cut_at_once(tmp_path, by):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        stand.opener.gate = asyncio.Event()
        opened = future()
        load = asyncio.create_task(head.load(NOTHING, opened))
        await stand.clock.advance(LOAD_WAIT)
        await soon(end_of(head, by))
        await soon(load)
        assert closed_by(opened) is by
        assert stand.opener.cuts == 1
        assert head.session is None
        assert not head.held

    asyncio.run(main())


@BOTH
def test_a_cut_opening_that_leaves_its_agent_is_waited_out(
        tmp_path, capsys, by):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        stand.opener.gate = asyncio.Event()
        stand.opener.cut_leaves_agent = True
        opened = future()
        load = asyncio.create_task(head.load(NOTHING, opened))
        await stand.clock.advance(LOAD_WAIT)
        end = asyncio.create_task(end_of(head, by))
        await settle()
        await soon(load)
        assert closed_by(opened) is by
        assert head.session == "session-1"
        assert not end.done()
        await stand.clock.advance(RETRY)
        await soon(end)
        assert stand.opener.sessions[0].closed
        assert head.session is None
        assert stand.report.calls == []

    asyncio.run(main())
    assert lines(capsys) == []


@BOTH
def test_a_cut_opening_whose_agent_will_not_end_outlasts_the_bound(
        tmp_path, capsys, by):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        stand.opener.gate = asyncio.Event()
        stand.opener.cut_leaves_agent = True
        stand.opener.left_close_failures = 100
        opened = future()
        load = asyncio.create_task(head.load(NOTHING, opened))
        await stand.clock.advance(LOAD_WAIT)
        end = asyncio.create_task(end_of(head, by))
        await settle()
        await soon(load)
        assert closed_by(opened) is by
        left = stand.opener.sessions[0]
        await stand.clock.advance(TURN - 1)
        assert not end.done()
        assert head.session == "session-1"
        await stand.clock.advance(1)
        if by is ClosedBy.RELEASE:
            with pytest.raises(AgentFailure):
                await soon(end)
            assert lines(capsys) == []
        else:
            await soon(end)
            [line] = lines(capsys)
            assert FOLDER in line
        assert head.session == "session-1"
        closes = left.closes
        await stand.clock.advance(RETRY)
        # A release leaves the retry running; a stop gives it up.
        assert (left.closes > closes) is (by is ClosedBy.RELEASE)
        assert stand.report.calls == []

    asyncio.run(main())


def test_the_same_head_takes_a_hold_again_after_a_release(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        await stand.loaded(head)
        await soon(head.release())
        opened = future()
        load = asyncio.create_task(head.load(NOTHING, opened))
        await stand.clock.advance(LOAD_WAIT)
        await soon(load)
        assert opened.result() == "session-1"
        assert head.held

    asyncio.run(main())


def test_a_stop_during_a_release_keeps_the_gate_closed(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.blocked.add("work")
        turn = asyncio.create_task(head.turn("work"))
        await settle()
        release = asyncio.create_task(head.release())
        await settle()
        stop = asyncio.create_task(head.stop())
        await settle()
        session.release_turn()
        await soon(asyncio.gather(turn, release, stop))
        opened = future()
        await soon(head.load(NOTHING, opened))
        assert closed_by(opened) is ClosedBy.STOP
        with pytest.raises(GateClosed):
            await head.turn("after")

    asyncio.run(main())


# The wish


def test_a_wish_that_differs_in_nothing_sends_only_the_start_still_owed(tmp_path):
    async def main():
        stand = Stand(tmp_path, OWING)
        head = stand.head()
        stand.opener.prepare = lambda session: session.answers.update(
            {RENAME: TurnFailed("other", "no")})
        session = await stand.loaded(head)
        assert stand.entry == OWING
        session.answers.clear()
        opened = future()
        await soon(head.load(HeldWish(None, "opus", "high", None, False), opened))
        assert opened.result() == "session-1"
        assert len(stand.opener.openings) == 1
        assert not session.closed
        assert session.texts == [RENAME, RENAME, START]
        assert stand.entry == ENTRY

    asyncio.run(main())


def test_queued_wishes_are_each_laid_over_what_the_one_before_left(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        first = asyncio.create_task(head.load(NEW))
        second = asyncio.create_task(head.load(SONNET))
        await stand.clock.advance(LOAD_WAIT)
        await soon(asyncio.gather(first, second))
        last = stand.opener.openings[-1]
        assert (last.session_id, last.model) == ("new-1", "sonnet")
        assert stand.entry == HeldEntry(
            FOLDER, "claude", "new-1", "sonnet", "high", False, WALL)
        assert stand.opener.violations == []

    asyncio.run(main())


def test_another_session_owes_a_start_and_a_changed_model_does_not(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        await stand.loaded(head)
        for wish, texts in (
            (SONNET, []),
            (HeldWish(None, None, None, "session-2", False), [RENAME, START]),
            (NEW, [RENAME, START]),
        ):
            load = asyncio.create_task(head.load(wish))
            await stand.clock.advance(LOAD_WAIT)
            await soon(load)
            assert stand.opener.sessions[-1].texts == texts
            assert stand.entry.start_owed is False
        assert stand.opener.violations == []

    asyncio.run(main())


# A changing load


def test_a_change_cuts_the_running_turn_at_its_bound(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.blocked.add("work")
        turn = asyncio.create_task(head.turn("work"))
        await stand.clock.advance(30)
        load = asyncio.create_task(head.load(SONNET))
        await stand.clock.advance(TURN - 1)
        assert not turn.done()
        await stand.clock.advance(1)
        assert isinstance(turn.exception(), TurnLost)
        await stand.clock.advance(LOAD_WAIT)
        await soon(load)
        assert stand.opener.openings[-1].model == "sonnet"
        assert stand.opener.violations == []

    asyncio.run(main())


def test_a_turn_queued_before_an_overdue_change_is_not_handed_over(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        calls = PromptCalls()
        head = stand.head(prompt_scripts=calls.record)
        gate = stand.opener.gate = asyncio.Event()
        first = asyncio.create_task(head.load())
        await stand.clock.advance(LOAD_WAIT)
        turn = asyncio.create_task(head.turn("queued", window_text="queued"))
        opened = future()
        change = asyncio.create_task(head.load(SONNET, opened))
        await stand.clock.advance(TURN)
        gate.set()
        with pytest.raises(NotHeld):
            await soon(turn)
        assert not head.held
        await stand.clock.advance(LOAD_WAIT)
        await soon(asyncio.gather(first, change))
        session = stand.opener.sessions[0]
        assert session.texts == []
        assert calls == []
        assert session.closed
        assert stand.opener.openings[-1].model == "sonnet"
        assert opened.result() == "session-1"

    asyncio.run(main())


def test_an_overdue_change_leaves_the_owed_start_to_its_own_load(tmp_path):
    async def main():
        stand = Stand(tmp_path, OWING)
        head = stand.head()
        gate = stand.opener.gate = asyncio.Event()
        opened = future()
        first = asyncio.create_task(head.load(None, opened))
        await stand.clock.advance(LOAD_WAIT)
        change = asyncio.create_task(head.load(SONNET))
        await stand.clock.advance(TURN)
        gate.set()
        await soon(first)
        assert opened.result() == "session-1"
        assert stand.opener.sessions[0].texts == []
        assert stand.entry.start_owed is True
        await stand.clock.advance(LOAD_WAIT)
        await soon(change)
        assert stand.opener.sessions[0].texts == []
        assert stand.opener.sessions[1].texts == [RENAME, START]
        assert stand.entry.start_owed is False

    asyncio.run(main())


def test_an_overdue_load_that_changes_nothing_holds_no_turn_back(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.blocked.add("work")
        running = asyncio.create_task(head.turn("work"))
        queued = asyncio.create_task(head.turn("next"))
        load = asyncio.create_task(head.load(NOTHING))
        await stand.clock.advance(TURN + 1)
        assert not running.done()
        assert not session.closed
        session.release_turn()
        await soon(asyncio.gather(running, queued, load))
        assert session.texts == ["work", "next"]
        assert len(stand.opener.openings) == 1

    asyncio.run(main())


# The entry


def test_the_entry_is_written_once_after_the_opening(tmp_path):
    async def main():
        stand = Stand(tmp_path)
        head = stand.head()
        stand.opener.gate = asyncio.Event()
        stand.opener.prepare = lambda session: session.blocked.add(RENAME)
        opened = future()
        wish = HeldWish("claude", "opus", "high", None, True)
        load = asyncio.create_task(head.load(wish, opened))
        await settle()
        assert stand.entry is None
        assert stand.entries.writes == 0
        stand.opener.gate.set()
        assert await soon(opened) == "new-1"
        assert stand.entries.writes == 1
        assert stand.entry == HeldEntry(
            FOLDER, "claude", "new-1", "opus", "high", True, WALL)
        stand.opener.sessions[0].release_turn()
        await soon(load)

    asyncio.run(main())


def test_a_newly_listed_head_takes_its_since_at_the_write(tmp_path):
    async def main():
        stand = Stand(tmp_path)
        head = stand.head()
        stand.opener.gate = asyncio.Event()
        wish = HeldWish("claude", "opus", "high", None, True)
        load = asyncio.create_task(head.load(wish))
        await settle()
        stand.wall.now = WALL + 60.0
        stand.opener.gate.set()
        await soon(load)
        assert stand.entry.since == WALL + 60.0

    asyncio.run(main())


@pytest.mark.parametrize("wish", [
    HeldWish(None, None, None, "session-2", False),
    NEW,
])
def test_another_session_begins_since_anew(tmp_path, wish):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        load = asyncio.create_task(head.load(wish))
        await stand.clock.advance(LOAD_WAIT)
        await soon(load)
        assert stand.entry.since == WALL

    asyncio.run(main())


@pytest.mark.parametrize("wish, model, effort", [
    (SONNET, "sonnet", "high"),
    (HeldWish(None, None, "medium", None, False), "opus", "medium"),
])
def test_a_changed_model_or_effort_keeps_since(
        tmp_path, wish, model, effort):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        load = asyncio.create_task(head.load(wish))
        await stand.clock.advance(LOAD_WAIT)
        await soon(load)
        assert (stand.entry.model, stand.entry.effort) == (model, effort)
        assert stand.entry.since == PUT

    asyncio.run(main())


def test_head_said_reaches_the_listener_without_writing_the_entry(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        listener = Listener()
        head.listen(listener)
        session = await stand.loaded(head)
        writes = stand.entries.writes

        session.tell(HeadSaid("done"))

        assert listener.texts == ["done"]
        assert stand.entries.writes == writes
        await soon(head.stop())

    asyncio.run(main())


@pytest.mark.parametrize("reason", [
    HoldReason.LOAD_REFUSED,
    HoldReason.ADAPTER_MISSING,
    HoldReason.LOAD_UNANSWERED,
    HoldReason.AGENT_NOT_ENDED,
])
def test_a_failed_load_leaves_the_entry_as_it_was(tmp_path, capsys, reason):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        stand.opener.failures = [reason]
        opened = future()
        load = asyncio.create_task(head.load(SONNET, opened))
        await stand.clock.advance(LOAD_WAIT)
        await soon(load)
        assert failed_with(opened) is reason
        assert stand.entry == ENTRY
        assert stand.entries.writes == 0
        assert not head.held
        assert stand.report.calls == []

    asyncio.run(main())
    assert lines(capsys) == [not_held(reason)]


def test_a_failed_write_closes_the_agent_and_is_the_load_s_failure(
        tmp_path, capsys):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        stand.entries.failing = {1, 2}
        opened = future()
        load = asyncio.create_task(head.load(SONNET, opened))
        await stand.clock.advance(LOAD_WAIT)
        await soon(load)
        assert isinstance(opened.exception(), OSError)
        assert stand.opener.sessions[0].closed
        assert not head.held
        bare = asyncio.create_task(head.load(SONNET))
        await stand.clock.advance(LOAD_WAIT)
        await soon(bare)
        assert stand.opener.sessions[1].closed
        assert stand.entry == ENTRY
        assert stand.report.calls == []

    asyncio.run(main())
    assert lines(capsys) == [f"Head {FOLDER}: its load failed (OSError)"] * 2


def test_a_load_with_no_wish_writes_nothing(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        await stand.loaded(stand.head())
        assert stand.entries.writes == 0

    asyncio.run(main())


# The address


#: What is written for the listed head on its own session.
ENTRY_ADDRESS = (identity_of_folder(FOLDER), HeadAddress(
    "claude", "session-1", "repo-01", "bypassPermissions"))


def test_claudes_address_carries_the_sessions_name_and_its_mode():
    assert ClaudeRuntime().address("session-1", "repo-01") == HeadAddress(
        "claude", "session-1", "repo-01", "bypassPermissions")


def test_an_opening_writes_the_address_before_anything_is_said(tmp_path):
    async def main():
        stand = Stand(tmp_path)
        head = stand.head()
        opened = future()
        at_write: list[tuple[bool, bool, list[str]]] = []
        stand.on_address = lambda: at_write.append((
            stand.entry is not None, opened.done(),
            list(stand.opener.sessions[-1].texts)))
        wish = HeldWish("claude", "opus", "high", None, True)
        load = asyncio.create_task(head.load(wish, opened))

        assert await soon(opened) == "new-1"
        await soon(load)

        assert at_write == [(True, False, [])]
        assert stand.addresses == [(identity_of_folder(FOLDER), HeadAddress(
            "claude", "new-1", "repo-01", "bypassPermissions"))]
        await soon(head.stop())

    asyncio.run(main())


def test_a_move_to_another_runtime_writes_that_runtimes_address(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        await stand.loaded(head)
        wish = HeldWish("other", "opus", "high", None, True)

        load = asyncio.create_task(head.load(wish))
        await stand.clock.advance(LOAD_WAIT)
        await soon(load)

        assert stand.addresses == [ENTRY_ADDRESS, (
            identity_of_folder(FOLDER),
            HeadAddress("other", "new-1", None, None))]
        await soon(head.stop())

    asyncio.run(main())


def test_a_load_with_no_wish_writes_the_address(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()

        await stand.loaded(head)

        assert stand.addresses == [ENTRY_ADDRESS]
        assert stand.entries.writes == 0
        await soon(head.stop())

    asyncio.run(main())


def test_the_heads_own_load_after_an_end_writes_the_address_again(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)

        session.end()
        await stand.clock.advance(IDLE_LOOK + LOAD_WAIT)

        assert len(stand.opener.openings) == 2
        assert stand.addresses == [ENTRY_ADDRESS, ENTRY_ADDRESS]
        await soon(head.stop())

    asyncio.run(main())


def test_an_agent_that_stands_and_stays_writes_no_address(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        await stand.loaded(head)

        await soon(head.load())

        assert stand.addresses == [ENTRY_ADDRESS]
        await soon(head.stop())

    asyncio.run(main())


@pytest.mark.parametrize("failing", ["opening", "entry"])
def test_a_load_that_fails_writes_no_address(tmp_path, failing):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        if failing == "opening":
            stand.opener.failures = [HoldReason.LOAD_REFUSED]
        else:
            stand.entries.failing = {1}
        opened = future()

        load = asyncio.create_task(head.load(SONNET, opened))
        await stand.clock.advance(LOAD_WAIT)
        await soon(load)

        assert opened.exception() is not None
        assert stand.addresses == []
        await soon(head.stop())

    asyncio.run(main())


@BOTH
def test_a_load_cut_during_its_opening_writes_no_address(tmp_path, by):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        stand.opener.gate = asyncio.Event()
        opened = future()
        load = asyncio.create_task(head.load(NOTHING, opened))
        await stand.clock.advance(LOAD_WAIT)

        await soon(end_of(head, by))
        await soon(load)

        assert closed_by(opened) is by
        assert stand.addresses == []

    asyncio.run(main())


def test_an_address_that_cannot_be_written_is_one_line_and_ends_nothing(
        tmp_path, capsys):
    async def main():
        stand = Stand(tmp_path, OWING)
        head = stand.head()
        writes: list[None] = []

        def refusing() -> None:
            writes.append(None)
            raise OSError("the write failed")

        stand.on_address = refusing
        opened = future()

        load = asyncio.create_task(head.load(NOTHING, opened))
        await stand.clock.advance(LOAD_WAIT)
        await soon(load)

        assert opened.result() == "session-1"
        assert head.held
        assert stand.opener.sessions[-1].texts == [RENAME, START]
        assert len(writes) == 1
        await soon(head.stop())

    asyncio.run(main())
    assert lines(capsys) == [
        f"Head {FOLDER}: its address was not written (OSError)"]


# A released head stays off the list


def test_a_release_during_the_opening_leaves_no_entry(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        stand.opener.gate = asyncio.Event()
        load = asyncio.create_task(head.load(SONNET, future()))
        await stand.clock.advance(LOAD_WAIT)
        stand.entries.remove(FOLDER)
        await soon(head.release())
        await soon(load)
        assert stand.entry is None

    asyncio.run(main())


@pytest.mark.parametrize(("blocked", "answer"), [
    (RENAME, None),
    (START, TurnFailed("quota", "limit")),
])
def test_a_release_during_the_owed_start_leaves_no_entry(
        tmp_path, blocked, answer):
    async def main():
        stand = Stand(tmp_path, OWING)
        head = stand.head()
        stand.opener.prepare = lambda session: session.blocked.add(blocked)
        load = asyncio.create_task(head.load())
        await stand.clock.advance(LOAD_WAIT)
        session = stand.opener.sessions[0]
        stand.entries.remove(FOLDER)
        release = asyncio.create_task(head.release())
        await settle()
        session.release_turn(answer)
        await soon(asyncio.gather(load, release))
        assert stand.entry is None
        assert session.texts[-1] == blocked
        assert session.closed

    asyncio.run(main())


# The session


def test_the_session_is_named_from_the_opening_to_the_close(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        assert head.session is None
        stand.opener.gate = asyncio.Event()
        load = asyncio.create_task(head.load())
        await stand.clock.advance(LOAD_WAIT)
        assert head.session == "session-1"
        stand.opener.gate.set()
        await soon(load)
        assert head.session == "session-1"
        stand.opener.sessions[0].close_failures = 2
        release = asyncio.create_task(head.release())
        await settle()
        assert head.session == "session-1"
        await stand.clock.advance(RETRY)
        assert head.session == "session-1"
        await stand.clock.advance(RETRY)
        await soon(release)
        assert head.session is None

    asyncio.run(main())


def test_a_new_session_has_no_id_until_it_is_open(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        stand.opener.gate = asyncio.Event()
        load = asyncio.create_task(head.load(NEW))
        await settle()
        assert head.session is None
        stand.opener.gate.set()
        await soon(load)
        assert head.session == "new-1"

    asyncio.run(main())


# The owed start


def test_the_start_is_no_longer_owed_when_it_is_handed_over(tmp_path):
    async def main():
        stand = Stand(tmp_path, OWING)
        seen: list[tuple[str, bool]] = []

        def prepare(session: FakeSession) -> None:
            session.on_turn = lambda text: seen.append(
                (text, stand.entry.start_owed))

        stand.opener.prepare = prepare
        await stand.loaded(stand.head())
        assert seen == [(RENAME, True), (START, False)]
        assert stand.entry == ENTRY

    asyncio.run(main())


def test_a_hands_owed_start_names_its_session_and_calls_the_hands_skill(
        tmp_path):
    async def main():
        folder = f"{FOLDER}/editor"
        stand = Stand(tmp_path, replace(OWING, folder=folder))

        session = await stand.loaded(stand.head(folder))

        assert session.texts == ["/rename repo-01-hand", "/agent-hand"]

    asyncio.run(main())


#: The head's line of a folder with no record on disk.
UNRECORDED = f"Your folder: {FOLDER}. Your roles: none recorded."


@pytest.mark.parametrize("act,source,script_text", [
    ("owed load", "startup", "start notice"),
    ("settled load", None, None),
    ("completed compact", "compact", "reload skills"),
    ("external compact", "compact", "reload skills"),
    ("unconfirmed compact", "startup", None),
])
def test_start_scripts_run_only_for_an_owed_start(
        tmp_path, act, source, script_text):
    async def main():
        calls = []
        handed = []

        async def scripts(folder, session_id, source):
            calls.append((folder, session_id, source, stand.entry.start_owed))
            return script_text

        entry = OWING if act == "owed load" else ENTRY
        stand = Stand(tmp_path, replace(entry, runtime="other"),
                      runtimes={"other": OtherRuntime(scripts)})

        def prepare(session):
            def on_turn(text):
                handed.append((text, stand.entry.start_owed))
                if text == COMPACT and act == "completed compact":
                    session.tell(CompactionCompleted())
            session.on_turn = on_turn

        stand.opener.prepare = prepare
        head = stand.head()
        session = await stand.loaded(head)
        expected = []
        if act in {"completed compact", "unconfirmed compact"}:
            assert head.compact()
            expected.append((COMPACT, True))
        elif act == "external compact":
            session.tell(CompactionCompleted())
        await settle()
        if source is not None:
            assert calls == [(FOLDER, session.session_id, source, True)]
            prompt = f"$agent-architect {UNRECORDED}"
            if script_text is not None:
                prompt += f"\n\n{script_text}"
            expected.append((prompt, False))
        else:
            assert calls == []
        assert handed == expected
        assert stand.entry.start_owed is False
        await soon(head.stop())
        assert stand.not_compacted == (
            [FOLDER] if act == "unconfirmed compact" else [])

    asyncio.run(main())


@pytest.mark.parametrize("returns_text_on_cancel", [False, True])
def test_stop_cuts_start_scripts_and_leaves_the_start_owed(
        tmp_path, returns_text_on_cancel):
    async def main():
        entered = asyncio.Event()
        cancelled = asyncio.Event()
        finish = asyncio.Event()

        async def scripts(folder, session_id, source):
            entered.set()
            try:
                await finish.wait()
            except asyncio.CancelledError:
                cancelled.set()
                if returns_text_on_cancel:
                    return "start notice"
                raise

        stand = Stand(tmp_path, replace(OWING, runtime="other"),
                      runtimes={"other": OtherRuntime(scripts)})
        head = stand.head()
        load = asyncio.create_task(head.load())
        await stand.clock.advance(LOAD_WAIT)
        await soon(entered.wait())
        assert stand.entry.start_owed is True
        await soon(head.stop())
        if returns_text_on_cancel:
            await soon(load)
        else:
            with pytest.raises(GateClosed) as closed:
                await soon(load)
            assert closed.value.by is ClosedBy.STOP
        assert cancelled.is_set()
        assert stand.opener.sessions[0].prompts == []
        assert stand.entry.start_owed is True

    asyncio.run(main())


@pytest.mark.parametrize("sent_compact", [False, True])
def test_compaction_during_start_scripts_keeps_the_original_source(
        tmp_path, sent_compact):
    async def main():
        entered = asyncio.Event()
        finish = asyncio.Event()
        calls = []

        async def scripts(folder, session_id, source):
            calls.append((folder, session_id, source))
            entered.set()
            await finish.wait()
            return "start notice"

        entry = replace(ENTRY if sent_compact else OWING, runtime="other")
        stand = Stand(tmp_path, entry, runtimes={"other": OtherRuntime(scripts)})
        head = stand.head()
        load = asyncio.create_task(head.load())
        await stand.clock.advance(LOAD_WAIT)
        before = []
        if sent_compact:
            await soon(load)
            assert head.compact()
            before.append(COMPACT)
        await soon(entered.wait())
        session = stand.opener.sessions[0]
        assert session.prompts == before
        assert stand.entry.start_owed is True
        await stand.wall.advance(100)
        session.tell(CompactionCompleted())
        finish.set()
        await soon(load)
        await settle()
        assert calls == [(FOLDER, session.session_id, "startup")]
        assert session.prompts == [
            *before, f"$agent-architect {UNRECORDED}\n\nstart notice"]
        assert stand.entry.since == WALL + 100
        assert stand.entry.start_owed is False
        await soon(head.stop())
        assert stand.not_compacted == []

    asyncio.run(main())


def test_an_owed_start_names_the_hand_that_is_listed(tmp_path):
    async def main():
        hand = replace(ENTRY, folder=f"{FOLDER}/editor",
                       session="session-hand", runtime="other")
        stand = Stand(tmp_path, replace(OWING, runtime="other"), hand,
                      runtimes={"other": OtherRuntime()})
        # The head alone is loaded: its hand is listed and not held.
        session = await stand.loaded(stand.head())
        await settle()
        assert session.texts == [
            f"$agent-architect {UNRECORDED} Your hand: {FOLDER}/editor."]

    asyncio.run(main())


def test_a_runtime_that_names_no_session_is_handed_the_start_alone(tmp_path):
    async def main():
        stand = Stand(tmp_path, replace(OWING, runtime="other"))
        await stand.loaded(stand.head())
        [start] = stand.opener.sessions[0].texts
        assert start.endswith(UNRECORDED)
        assert stand.entry == replace(ENTRY, runtime="other")

    asyncio.run(main())


def test_such_a_runtime_is_handed_the_start_alone_after_a_compaction(
        tmp_path, capsys):
    async def main():
        stand = Stand(tmp_path, replace(ENTRY, runtime="other"))
        head = stand.head()
        session = await stand.loaded(head)
        compacts_on(session, COMPACT)
        assert head.compact()
        await settle()
        compaction, start = session.texts
        assert compaction == COMPACT
        assert start.endswith(UNRECORDED)
        assert stand.entry.start_owed is False
        await soon(head.stop())
        assert stand.not_compacted == []

    asyncio.run(main())
    assert lines(capsys) == []


def test_a_start_lost_with_an_agent_that_died_is_not_sent_again(
        tmp_path, capsys):
    async def main():
        stand = Stand(tmp_path, OWING)
        head = stand.head()
        stand.opener.prepare = lambda session: session.blocked.add(START)
        load = asyncio.create_task(head.load())
        await stand.clock.advance(LOAD_WAIT)
        stand.opener.sessions[0].end()
        await soon(load)
        assert stand.entry.start_owed is False
        stand.opener.prepare = None
        again = asyncio.create_task(head.load())
        await stand.clock.advance(LOAD_WAIT)
        await soon(again)
        assert stand.opener.sessions[1].texts == []

    asyncio.run(main())
    [line] = lines(capsys)
    assert FOLDER in line


@pytest.mark.parametrize("kind", ["quota", "transient", "other"])
def test_a_start_that_failed_is_owed_and_goes_with_the_next_load(
        tmp_path, capsys, kind):
    async def main():
        stand = Stand(tmp_path, OWING)
        head = stand.head()
        stand.opener.prepare = lambda session: session.answers.update(
            {START: TurnFailed(kind, "the provider's words")})
        await stand.loaded(head)
        session = stand.opener.sessions[0]
        assert session.texts == [RENAME, START]
        assert stand.entry.start_owed is True

        await stand.clock.advance(IDLE_LOOK)
        assert session.texts == [RENAME, START]

        stand.opener.prepare = None
        change = asyncio.create_task(head.load(SONNET))
        await stand.clock.advance(LOAD_WAIT)
        await soon(change)
        assert stand.opener.sessions[1].texts == [RENAME, START]
        assert stand.entry.start_owed is False
        assert stand.opener.violations == []

    asyncio.run(main())
    [line] = lines(capsys)
    assert FOLDER in line
    assert kind in line
    assert "the provider's words" not in line


def test_a_start_a_stop_cut_is_owed_again(tmp_path, capsys):
    async def main():
        stand = Stand(tmp_path, OWING)
        head = stand.head()
        stand.opener.prepare = lambda session: session.blocked.add(START)
        load = asyncio.create_task(head.load())
        await stand.clock.advance(LOAD_WAIT)
        stop = asyncio.create_task(head.stop())
        await stand.clock.advance(TURN)
        await soon(asyncio.gather(load, stop))
        assert stand.entry.start_owed is True

    asyncio.run(main())
    [line] = lines(capsys)
    assert FOLDER in line


def test_a_start_a_change_cut_is_sent_again_by_that_load(tmp_path, capsys):
    async def main():
        stand = Stand(tmp_path, OWING)
        head = stand.head()
        stand.opener.prepare = lambda session: session.blocked.add(START)
        first = asyncio.create_task(head.load())
        await stand.clock.advance(LOAD_WAIT)
        stand.opener.prepare = None
        change = asyncio.create_task(head.load(SONNET))
        await stand.clock.advance(TURN)
        await soon(first)
        await stand.clock.advance(LOAD_WAIT)
        await soon(change)
        assert stand.opener.sessions[1].texts == [RENAME, START]
        assert stand.entry.start_owed is False

    asyncio.run(main())
    [line] = lines(capsys)
    assert FOLDER in line


def test_a_gate_closed_during_the_rename_leaves_the_start_owed(tmp_path):
    async def main():
        stand = Stand(tmp_path, OWING)
        head = stand.head()
        stand.opener.prepare = lambda session: session.blocked.add(RENAME)
        load = asyncio.create_task(head.load())
        await stand.clock.advance(LOAD_WAIT)
        session = stand.opener.sessions[0]
        stop = asyncio.create_task(head.stop())
        await settle()
        session.release_turn()
        await soon(asyncio.gather(load, stop))
        assert session.texts == [RENAME]
        assert stand.entry.start_owed is True

    asyncio.run(main())


def test_a_failed_rename_leaves_the_start_owed(tmp_path, capsys):
    async def main():
        stand = Stand(tmp_path, OWING)
        stand.opener.prepare = lambda session: session.answers.update(
            {RENAME: TurnFailed("transient", "no")})
        session = await stand.loaded(stand.head())
        assert session.texts == [RENAME]
        assert stand.entry.start_owed is True

    asyncio.run(main())
    [line] = lines(capsys)
    assert FOLDER in line


def test_a_start_that_cannot_be_recorded_is_not_handed_over(tmp_path, capsys):
    async def main():
        stand = Stand(tmp_path, OWING)
        stand.entries.failing = {1}
        session = await stand.loaded(stand.head())
        assert session.texts == [RENAME]
        assert stand.entry.start_owed is True

    asyncio.run(main())
    [line] = lines(capsys)
    assert FOLDER in line


# A head's letter


def test_a_letter_to_a_head_at_work_is_read_after_the_turn(tmp_path, capsys):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        calls = PromptCalls()
        head = stand.head(prompt_scripts=calls.record)
        session = await stand.loaded(head)
        session.blocked.add("work")
        work = asyncio.create_task(head.turn("work", object()))
        await settle()
        head.take_letter("a letter")
        await settle()
        assert session.texts == ["work"]
        session.release_turn()
        await soon(work)
        await settle()
        assert session.texts == ["work", "a letter"]
        last = (await shown(head))[-1]
        assert last.update["content"]["text"] == "a letter"
        assert last.sender is None
        assert calls == []

    asyncio.run(main())
    assert lines(capsys) == []


def test_a_cancelled_wait_for_a_letter_is_left_and_the_letter_read(
        tmp_path, capsys):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.blocked.add("work")
        work = asyncio.create_task(head.turn("work"))
        await settle()
        handed = future()
        head.take_letter("a letter", handed)
        handed.cancel()
        session.release_turn()
        await soon(work)
        await settle()
        assert handed.cancelled()
        assert session.texts == ["work", "a letter"]

    asyncio.run(main())
    assert lines(capsys) == []


@pytest.mark.parametrize("between", [False, True],
                         ids=["both-before-the-change", "one-on-each-side"])
def test_letters_behind_an_overdue_change_are_read_by_the_new_agent_in_order(
        tmp_path, capsys, between):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        old = await stand.loaded(head)
        old.blocked.add("work")
        work = asyncio.create_task(head.turn("work"))
        await settle()
        head.take_letter("first")
        if not between:
            head.take_letter("second")
        change = asyncio.create_task(head.load(SONNET))
        await settle()
        if between:
            head.take_letter("second")
        await stand.clock.advance(TURN)
        assert isinstance(work.exception(), TurnLost)
        await stand.clock.advance(LOAD_WAIT)
        await soon(change)
        await settle()
        assert old.texts == ["work"]
        [_old, new] = stand.opener.sessions
        assert new.texts == ["first", "second"]
        assert stand.opener.openings[-1].model == "sonnet"
        assert stand.opener.violations == []

    asyncio.run(main())
    assert lines(capsys) == []


@BOTH
def test_the_wait_for_a_letter_put_behind_a_change_ends_with_the_gate(
        tmp_path, by):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        old = await stand.loaded(head)
        old.blocked.add("work")
        work = asyncio.create_task(head.turn("work"))
        await settle()
        handed = future()
        head.take_letter("a letter", handed)
        change = asyncio.create_task(head.load(SONNET))
        await settle()
        await stand.clock.advance(TURN)
        # The letter stands anew behind the change, whose load still waits.
        assert not handed.done()
        end = asyncio.create_task(end_of(head, by))
        with pytest.raises(GateClosed) as refused:
            await soon(handed)
        assert refused.value.by is by
        await soon(asyncio.gather(work, change, end, return_exceptions=True))
        assert old.texts == ["work"]

    asyncio.run(main())


def test_a_letter_before_a_change_within_its_bound_is_read_first(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        old = await stand.loaded(head)
        old.blocked.add("work")
        work = asyncio.create_task(head.turn("work"))
        await settle()
        head.take_letter("a letter")
        change = asyncio.create_task(head.load(SONNET))
        await settle()
        old.release_turn()
        await soon(work)
        await settle()
        assert old.texts == ["work", "a letter"]
        await stand.clock.advance(LOAD_WAIT)
        await soon(change)
        [_old, new] = stand.opener.sessions
        assert new.texts == []

    asyncio.run(main())


@pytest.mark.parametrize("waits", [True, False],
                         ids=["his-prompt-waiting", "no-prompt-waiting"])
def test_a_cancel_stops_the_running_letter_and_the_next_goes_on(
        tmp_path, waits):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.blocked.add("first")
        his = object()
        head.take_letter("first")
        await settle()
        prompt = (asyncio.create_task(head.turn("prompt", his))
                  if waits else None)
        head.take_letter("second")
        await settle()
        assert session.texts == ["first"]
        head.cancel(None)
        assert session.cancels == 0
        head.cancel(his)
        assert session.cancels == 1
        if prompt is not None:
            assert await soon(prompt) == CANCELLED_TURN
        await settle()
        assert session.texts == ["first", "second"]
        assert session.cancels == 1
        assert head.held

    asyncio.run(main())


def test_a_cancel_leaves_a_letter_not_handed_over(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        his = object()
        # Its act has begun and has not taken its first step.
        head.take_letter("begun")
        head.cancel(his)
        await settle()
        assert session.texts == ["begun"]

        session.blocked.add("work")
        work = asyncio.create_task(head.turn("work", object()))
        await settle()
        head.take_letter("waits")
        head.cancel(his)
        session.release_turn()
        await soon(work)
        await settle()
        assert session.texts == ["begun", "work", "waits"]
        assert session.cancels == 0

    asyncio.run(main())


@pytest.mark.parametrize("outcome, what", [
    ("no-agent", "a letter was not handed over, no agent stands"),
    ("failed", "a letter failed (quota)"),
    ("lost", "a letter was lost"),
])
def test_a_letter_that_is_not_read_is_one_line(tmp_path, capsys, outcome,
                                               what):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        text = "the letter's words"
        if outcome != "no-agent":
            session = await stand.loaded(head)
            if outcome == "failed":
                session.answers[text] = TurnFailed(
                    "quota", "the provider's words")
            else:
                session.blocked.add(text)
        head.take_letter(text)
        await settle()
        if outcome == "lost":
            session.end()
        await stand.clock.advance(LOAD_WAIT)
        assert [each.texts for each in stand.opener.sessions] == {
            "no-agent": [], "failed": [[text]], "lost": [[text], []]}[outcome]
        await soon(head.stop())

    asyncio.run(main())
    assert lines(capsys) == [f"Head {FOLDER}: {what}"]


@BOTH
def test_a_letter_that_waits_when_the_gate_closes_is_never_handed_over(
        tmp_path, capsys, by):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.blocked.add("work")
        work = asyncio.create_task(head.turn("work"))
        await settle()
        head.take_letter("a letter")
        end = asyncio.create_task(end_of(head, by))
        await settle()
        session.release_turn()
        await soon(asyncio.gather(work, end))
        assert session.texts == ["work"]

    asyncio.run(main())
    assert lines(capsys) == []


def test_a_letter_is_refused_once_new_acts_are(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        head.refuse_new()
        with pytest.raises(GateClosed) as refused:
            head.take_letter("a letter")
        assert refused.value.by is ClosedBy.STOP
        await settle()
        assert session.texts == []

    asyncio.run(main())


# What a load says

SAID = "Your folder and your roles."
TOLD = "[sakshi]\nYour folder and your roles."


async def standing_and_owing(stand: Stand, head: HeldHead) -> FakeSession:
    """Load a head whose rename fails, so that its agent stands and its start
    is still owed, and let the agent's later turns end."""
    stand.opener.prepare = lambda session: session.answers.update(
        {RENAME: TurnFailed("other", "no")})
    session = await stand.loaded(head)
    assert stand.entry == OWING
    session.answers.clear()
    stand.opener.prepare = None
    return session


def test_a_standing_head_is_told_once_after_the_answer_and_before_the_start(
        tmp_path):
    async def main():
        stand = Stand(tmp_path, OWING)
        head = stand.head()
        session = await standing_and_owing(stand, head)
        opened = future()
        handed: list[tuple[str, bool]] = []
        session.on_turn = lambda text: handed.append((text, opened.done()))
        await soon(head.load(NOTHING, opened, say=SAID))
        assert handed == [(TOLD, True), (RENAME, True), (START, True)]
        assert opened.result() == "session-1"
        assert len(stand.opener.openings) == 1
        assert stand.entry == ENTRY

    asyncio.run(main())


@pytest.mark.parametrize("held, wish", [(True, SONNET), (False, NOTHING)],
                         ids=["a-changed-model", "a-head-not-held"])
def test_a_load_that_opens_an_agent_tells_the_word_once_with_no_start_owed(
        tmp_path, held, wish):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        if held:
            await stand.loaded(head)
        load = asyncio.create_task(head.load(wish, say=SAID))
        await stand.clock.advance(LOAD_WAIT)
        await soon(load)
        assert [session.texts for session in stand.opener.sessions] == (
            [[], [TOLD]] if held else [[TOLD]])
        assert stand.opener.violations == []

    asyncio.run(main())


def test_a_word_whose_turn_failed_is_not_sent_again(tmp_path, capsys):
    async def main():
        stand = Stand(tmp_path, OWING)
        head = stand.head()
        session = await standing_and_owing(stand, head)
        session.answers[TOLD] = TurnFailed("quota", "the provider's words")
        opened = future()
        await soon(head.load(NOTHING, opened, say=SAID))
        assert opened.result() == "session-1"
        assert session.texts == [RENAME, TOLD, RENAME, START]
        assert stand.entry == ENTRY

    asyncio.run(main())
    [_rename, line] = lines(capsys)
    assert FOLDER in line
    assert "quota" in line
    assert "the provider's words" not in line


def test_a_word_lost_with_its_agent_leaves_the_start_to_the_next_load(
        tmp_path, capsys):
    async def main():
        stand = Stand(tmp_path, OWING)
        head = stand.head()
        session = await standing_and_owing(stand, head)
        session.blocked.add(TOLD)
        load = asyncio.create_task(head.load(NOTHING, say=SAID))
        await settle()
        session.end()
        await soon(load)
        assert session.texts == [RENAME, TOLD]
        assert stand.entry == OWING

        await stand.clock.advance(LOAD_WAIT)
        assert stand.opener.sessions[1].texts == [RENAME, START]
        assert stand.entry == ENTRY
        assert stand.opener.violations == []

    asyncio.run(main())
    [_rename, line] = lines(capsys)
    assert FOLDER in line
    assert "was lost" in line


# A compaction

NOT_COMPACTED = (
    f"Head {FOLDER}: not compacted, no completed compaction was seen")


def test_a_compaction_goes_in_front_of_every_waiting_act(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.blocked.add("work")
        running = asyncio.create_task(head.turn("work"))
        await settle()
        load = asyncio.create_task(head.load())
        waiting = asyncio.create_task(head.turn("next"))
        await settle()
        assert head.compact()
        assert head.compacting
        await settle()
        assert session.texts == ["work"]
        session.release_turn()
        await soon(asyncio.gather(running, load, waiting))
        assert session.texts == ["work", COMPACT, RENAME, START, "next"]
        assert not head.compacting
        await soon(head.stop())

    asyncio.run(main())


def test_a_compaction_asked_during_a_load_s_word_takes_the_start(tmp_path):
    async def main():
        stand = Stand(tmp_path, OWING)
        head = stand.head()
        session = await standing_and_owing(stand, head)
        session.blocked.add(TOLD)
        load = asyncio.create_task(head.load(NOTHING, say=SAID))
        await settle()
        assert head.compact()
        session.release_turn()
        await soon(load)
        await settle()
        assert session.texts == [RENAME, TOLD, COMPACT, RENAME, START]
        assert stand.entry.start_owed is False
        await soon(head.stop())

    asyncio.run(main())


def test_a_compaction_asked_during_a_load_s_rename_takes_the_start(tmp_path):
    async def main():
        stand = Stand(tmp_path, OWING)
        head = stand.head()
        session = await standing_and_owing(stand, head)
        session.blocked.add(RENAME)
        load = asyncio.create_task(head.load(NOTHING, say=SAID))
        await settle()
        assert head.compact()
        session.blocked.clear()
        session.release_turn()
        await soon(load)
        await settle()
        assert session.texts == [
            RENAME, TOLD, RENAME, COMPACT, RENAME, START]
        assert stand.entry.start_owed is False
        await soon(head.stop())

    asyncio.run(main())


def test_the_list_holds_the_start_owed_from_the_compaction_to_the_start(
        tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        handed: list[tuple[str, bool]] = []
        session.on_turn = lambda text: handed.append(
            (text, stand.entry.start_owed))
        assert head.compact()
        await settle()
        assert handed == [
            (COMPACT, True),
            (RENAME, True),
            (START, False),
        ]
        await soon(head.stop())

    asyncio.run(main())


@pytest.mark.parametrize("told_during", [COMPACT, RENAME])
def test_a_completed_compaction_is_seen_and_writes_since(
        tmp_path, capsys, told_during):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        await stand.wall.advance(100)
        compacts_on(session, told_during)
        assert head.compact()
        await settle()
        assert session.texts == [COMPACT, RENAME, START]
        assert stand.entry.since == WALL + 100
        await soon(head.stop())
        assert stand.not_compacted == []

    asyncio.run(main())
    assert lines(capsys) == []


@pytest.mark.parametrize("answer", [None, TurnFailed("other", "no")],
                         ids=["answered", "failed"])
def test_a_compaction_not_seen_is_told_once(tmp_path, capsys, answer):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        if answer is not None:
            session.answers[COMPACT] = answer
        assert head.compact()
        await settle()
        assert session.texts == [COMPACT, RENAME, START]
        assert stand.entry == ENTRY
        await soon(head.stop())
        assert stand.not_compacted == [FOLDER]

    asyncio.run(main())
    told = lines(capsys)
    assert told.count(NOT_COMPACTED) == 1
    assert len(told) == (1 if answer is None else 2)


def test_an_agent_lost_under_a_compaction_leaves_the_start_to_the_next_load(
        tmp_path, capsys):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.blocked.add(COMPACT)
        assert head.compact()
        await settle()
        session.end()
        await stand.clock.advance(LOAD_WAIT)
        assert session.texts == [COMPACT]
        assert stand.opener.sessions[1].texts == [RENAME, START]
        assert stand.entry == ENTRY
        assert stand.opener.violations == []
        await soon(head.stop())
        assert stand.not_compacted == [FOLDER]

    asyncio.run(main())
    assert lines(capsys).count(NOT_COMPACTED) == 1


@BOTH
def test_a_compaction_the_gate_cut_tells_nothing_of_not_seen(
        tmp_path, capsys, by):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.blocked.add(COMPACT)
        assert head.compact()
        await settle()
        if by is ClosedBy.RELEASE:
            stand.entries.remove(FOLDER)
        end = asyncio.create_task(end_of(head, by))
        await stand.clock.advance(TURN)
        await soon(end)
        assert session.texts == [COMPACT]
        assert not head.compacting
        if by is ClosedBy.RELEASE:
            assert stand.entry is None
        else:
            assert stand.entry.start_owed is True
        await soon(head.stop())
        assert stand.not_compacted == []

    asyncio.run(main())
    assert NOT_COMPACTED not in lines(capsys)


def test_a_second_compaction_waits_for_the_first_one_s_start(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.blocked.update({"work", COMPACT, START})
        running = asyncio.create_task(head.turn("work"))
        await settle()
        assert head.compact()
        assert not head.compact()
        session.release_turn()
        await soon(running)
        await settle()
        assert session.texts == ["work", COMPACT]
        assert not head.compact()
        session.release_turn()
        await settle()
        assert session.texts == ["work", COMPACT, RENAME, START]
        assert not head.compacting
        assert head.compact()
        session.blocked.clear()
        session.release_turn()
        await settle()
        assert session.texts == [
            "work", COMPACT, RENAME, START, COMPACT, RENAME, START]
        await soon(head.stop())

    asyncio.run(main())


def test_an_event_of_a_replaced_agent_writes_nothing(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        first = await stand.loaded(head)
        change = asyncio.create_task(head.load(SONNET))
        await stand.clock.advance(LOAD_WAIT)
        await soon(change)
        await stand.wall.advance(100)
        entry, writes = stand.entry, stand.entries.writes
        first.tell(CompactionCompleted())
        assert stand.entry == entry
        assert stand.entries.writes == writes

    asyncio.run(main())


def test_an_event_after_a_release_writes_nothing(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        stand.entries.remove(FOLDER)
        await soon(head.release())
        writes = stand.entries.writes
        session.tell(CompactionCompleted())
        assert stand.entry is None
        assert stand.entries.writes == writes

    asyncio.run(main())


# A compaction Sakshi did not send


def test_a_compaction_during_a_turn_is_followed_by_the_start_before_what_waits(
        tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.blocked.add(COMPACT)
        running = asyncio.create_task(head.turn(COMPACT))
        waiting = asyncio.create_task(head.turn("next"))
        await settle()
        session.tell(CompactionCompleted())
        await settle()
        assert session.texts == [COMPACT]
        assert not head.compacting
        session.release_turn()
        await soon(asyncio.gather(running, waiting))
        assert session.texts == [COMPACT, RENAME, START, "next"]
        assert stand.entry == replace(ENTRY, since=WALL)
        await soon(head.stop())
        assert stand.not_compacted == []

    asyncio.run(main())


def test_a_compaction_of_an_idle_head_is_followed_by_the_start_at_once(
        tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        await stand.wall.advance(100)
        handed: list[tuple[str, HeldEntry | None]] = []
        session.on_turn = lambda text: handed.append((text, stand.entry))
        writes = stand.entries.writes
        session.tell(CompactionCompleted())
        owing = replace(ENTRY, since=WALL + 100, start_owed=True)
        assert stand.entry == owing
        assert stand.entries.writes == writes + 1
        assert session.texts == []
        await settle()
        assert handed == [
            (RENAME, owing),
            (START, replace(ENTRY, since=WALL + 100)),
        ]
        await soon(head.stop())

    asyncio.run(main())


def test_a_compaction_heard_while_sakshi_s_own_waits_gives_one_start(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.blocked.add("work")
        running = asyncio.create_task(head.turn("work"))
        await settle()
        compacts_on(session, COMPACT)
        assert head.compact()
        await stand.wall.advance(100)
        session.tell(CompactionCompleted())
        assert stand.entry == replace(
            ENTRY, since=WALL + 100, start_owed=True)
        assert head.compacting
        session.release_turn()
        await soon(running)
        await settle()
        assert session.texts == ["work", COMPACT, RENAME, START]
        assert stand.entry == replace(ENTRY, since=WALL + 100)
        await soon(head.stop())
        assert stand.not_compacted == []

    asyncio.run(main())


def test_a_compaction_heard_during_a_load_s_rename_gives_one_start(tmp_path):
    async def main():
        stand = Stand(tmp_path, OWING)
        head = stand.head()
        stand.opener.prepare = lambda session: session.blocked.add(RENAME)
        load = asyncio.create_task(head.load())
        await stand.clock.advance(LOAD_WAIT)
        session = stand.opener.sessions[0]
        session.tell(CompactionCompleted())
        session.release_turn()
        await soon(load)
        await settle()
        assert session.texts == [RENAME, START]
        assert stand.entry == replace(ENTRY, since=WALL)
        await soon(head.stop())

    asyncio.run(main())


def test_a_compaction_of_a_head_taken_off_the_list_does_nothing(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.blocked.add("work")
        running = asyncio.create_task(head.turn("work"))
        await settle()
        stand.entries.remove(FOLDER)
        release = asyncio.create_task(head.release())
        await settle()
        writes = stand.entries.writes
        session.tell(CompactionCompleted())
        await settle()
        assert stand.entry is None
        assert stand.entries.writes == writes
        session.release_turn()
        await soon(asyncio.gather(running, release))
        assert session.texts == ["work"]
        assert stand.entry is None
        await soon(head.stop())

    asyncio.run(main())


def test_a_compaction_heard_once_new_acts_are_refused_leaves_the_start_owed(
        tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        head.refuse_new()
        session.tell(CompactionCompleted())
        await settle()
        owing = replace(ENTRY, since=WALL, start_owed=True)
        assert session.texts == []
        assert stand.entry == owing
        await soon(head.stop())
        assert stand.entry == owing

    asyncio.run(main())


class Listener:
    """Records what a head gives its listener."""

    def __init__(self) -> None:
        self.texts: list[str] = []

    def said(self, text: str) -> None:
        self.texts.append(text)

# A failed close


@pytest.mark.parametrize("command", [True, False])
def test_a_failed_close_is_told_once(tmp_path, capsys, command):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.close_failures = 100
        opened = future() if command else None
        await soon(head.load(SONNET, opened))
        assert not head.held
        assert len(stand.opener.openings) == 1
        if command:
            assert failed_with(opened) is HoldReason.AGENT_NOT_ENDED
            await settle()
            assert stand.report.calls == []
        else:
            await until(lambda: stand.report.calls)
            assert stand.report.reasons == [HoldReason.AGENT_NOT_ENDED]

        # Later loads meet the retry, a command's among them.
        await soon(head.load())
        again = future()
        await soon(head.load(NOTHING, again))
        assert failed_with(again) is HoldReason.AGENT_NOT_ENDED
        await stand.clock.advance(RETRY)
        await soon(head.load())

    asyncio.run(main())
    assert lines(capsys) == [not_held(HoldReason.AGENT_NOT_ENDED)]


async def told_once_and_no_more(stand: Stand, head: HeldHead) -> None:
    """A later load that meets the retry adds no report.  The stop waits for
    every report still being sent, so none is missed."""
    await soon(head.load())
    stop = asyncio.create_task(head.stop())
    await stand.clock.advance(TURN)
    await soon(stop)
    assert stand.report.reasons == [HoldReason.AGENT_NOT_ENDED]


def test_a_failed_close_of_a_cut_turn_is_reported_once(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.blocked.add("work")
        session.close_failures = 100
        turn = asyncio.create_task(head.turn("work"))
        await settle()
        change = asyncio.create_task(head.load(SONNET))
        await stand.clock.advance(TURN)
        assert isinstance(turn.exception(), TurnLost)
        await soon(change)
        await until(lambda: stand.report.calls)
        await told_once_and_no_more(stand, head)

    asyncio.run(main())


def test_a_failed_close_after_a_refused_turn_is_reported_once(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        gate = stand.opener.gate = asyncio.Event()
        stand.opener.prepare = lambda session: setattr(
            session, "close_failures", 100)
        first = asyncio.create_task(head.load())
        await stand.clock.advance(LOAD_WAIT)
        turn = asyncio.create_task(head.turn("queued"))
        change = asyncio.create_task(head.load(SONNET))
        await stand.clock.advance(TURN)
        gate.set()
        with pytest.raises(NotHeld):
            await soon(turn)
        await soon(asyncio.gather(first, change))
        await until(lambda: stand.report.calls)
        await told_once_and_no_more(stand, head)

    asyncio.run(main())


@pytest.mark.parametrize("listed", [True, False])
def test_a_load_follows_the_retry_where_the_head_is_listed(tmp_path, listed):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.close_failures = 3
        await soon(head.load(SONNET, future()))
        for closes in (2, 3):
            await stand.clock.advance(RETRY)
            assert session.closes == closes
        if not listed:
            stand.entries.remove(FOLDER)
        await stand.clock.advance(RETRY)
        assert session.closed
        await stand.clock.advance(LOAD_WAIT)
        assert len(stand.opener.openings) == (2 if listed else 1)
        assert head.held is listed
        assert stand.opener.violations == []

    asyncio.run(main())


def test_a_hold_during_the_retries_is_refused_at_once(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.close_failures = 100

        async def refused() -> None:
            opened = future()
            await soon(head.load(NOTHING, opened))
            assert failed_with(opened) is HoldReason.AGENT_NOT_ENDED

        await soon(head.load(SONNET, future()))
        await refused()
        release = asyncio.create_task(head.release())
        await settle()
        await refused()
        await stand.clock.advance(TURN)
        with pytest.raises(AgentFailure):
            await soon(release)
        await refused()

    asyncio.run(main())


def test_release_raises_past_the_bound_and_stop_gives_up(tmp_path, capsys):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.close_failures = 100
        release = asyncio.create_task(head.release())
        await stand.clock.advance(TURN)
        with pytest.raises(AgentFailure):
            await soon(release)
        closes = session.closes
        await stand.clock.advance(RETRY)
        assert session.closes > closes
        assert lines(capsys) == []

        stop = asyncio.create_task(head.stop())
        await stand.clock.advance(TURN)
        await soon(stop)
        [line] = lines(capsys)
        assert FOLDER in line
        closes = session.closes
        await stand.clock.advance(RETRY * 4)
        assert session.closes == closes

    asyncio.run(main())


def test_an_opening_that_cannot_end_its_agent_is_retried(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        stand.opener.failures = [HoldReason.AGENT_NOT_ENDED]
        stand.opener.left_close_failures = 1
        load = asyncio.create_task(head.load())
        await stand.clock.advance(LOAD_WAIT)
        await soon(load)
        await until(lambda: stand.report.calls)
        assert stand.report.reasons == [HoldReason.AGENT_NOT_ENDED]
        assert not head.held
        assert head.session == "session-1"
        opened = future()
        await soon(head.load(NOTHING, opened))
        assert failed_with(opened) is HoldReason.AGENT_NOT_ENDED
        await stand.clock.advance(RETRY)
        assert head.session == "session-1"
        await stand.clock.advance(RETRY)
        await stand.clock.advance(LOAD_WAIT)
        assert len(stand.opener.openings) == 2
        assert head.held
        assert stand.opener.violations == []

    asyncio.run(main())


# The report


@pytest.mark.parametrize("reason", [
    HoldReason.LOAD_REFUSED,
    HoldReason.ADAPTER_MISSING,
    HoldReason.LOAD_UNANSWERED,
    HoldReason.AGENT_NOT_ENDED,
])
def test_a_load_no_command_stands_at_is_reported_off_the_loop(
        tmp_path, capsys, reason):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        stand.opener.failures = [reason]
        load = asyncio.create_task(head.load())
        await stand.clock.advance(LOAD_WAIT)
        await soon(load)
        await until(lambda: stand.report.calls)
        [(folder, reported, thread)] = stand.report.calls
        assert (folder, reported) == (FOLDER, reason)
        assert thread is not threading.current_thread()

    asyncio.run(main())
    assert lines(capsys) == [not_held(reason)]


def test_an_agent_given_up_is_one_line(tmp_path, capsys):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.end()
        await stand.clock.advance(IDLE_LOOK + LOAD_WAIT)
        stand.opener.sessions[-1].end()
        await stand.clock.advance(IDLE_LOOK)
        assert not head.held
        assert len(stand.opener.openings) == 2
        # The stop waits for every report still being sent.
        await soon(head.stop())
        assert stand.report.reasons == [HoldReason.AGENT_ENDED]

    asyncio.run(main())
    assert lines(capsys) == [not_held(HoldReason.AGENT_ENDED)]


@pytest.mark.parametrize("origin", ["after-an-end", "after-a-retried-close"])
def test_a_load_the_head_queued_tells_an_unexpected_failure(
        tmp_path, capsys, origin):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        if origin == "after-an-end":
            session.end()
            await stand.clock.advance(IDLE_LOOK)
        else:
            session.close_failures = 1
            # The command takes the failed close, so nothing is reported.
            await soon(head.load(SONNET, future()))
            await stand.clock.advance(RETRY)
        capsys.readouterr()
        stand.opener.failures = [ValueError("the fake's failure")]
        await stand.clock.advance(LOAD_WAIT)
        assert len(stand.opener.openings) == 2
        assert not head.held
        # The stop waits for every report still being sent.
        await soon(head.stop())
        assert stand.report.calls == []

    asyncio.run(main())
    assert lines(capsys) == [f"Head {FOLDER}: its load failed (ValueError)"]


@BOTH
@pytest.mark.parametrize("cut_in", ["wait", "opening"])
def test_a_load_the_head_queued_and_the_gate_cut_tells_nothing(
        tmp_path, capsys, by, cut_in):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        if cut_in == "opening":
            stand.opener.gate = asyncio.Event()
        session.end()
        await stand.clock.advance(IDLE_LOOK)
        if cut_in == "opening":
            await stand.clock.advance(LOAD_WAIT)
        await soon(end_of(head, by))
        assert len(stand.opener.openings) == (2 if cut_in == "opening" else 1)
        assert stand.opener.cuts == (1 if cut_in == "opening" else 0)
        assert not head.held
        assert stand.report.calls == []

    asyncio.run(main())
    assert lines(capsys) == []


# A turn


def test_a_turn_of_a_head_with_no_entry_is_not_held(tmp_path):
    async def main():
        stand = Stand(tmp_path)
        calls = PromptCalls()
        head = stand.head(prompt_scripts=calls.record)
        with pytest.raises(NotHeld):
            await soon(head.turn("hello", window_text="hello"))
        assert stand.opener.openings == []
        assert calls == []

    asyncio.run(main())


def test_a_turn_s_outcomes_reach_its_caller(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        calls = PromptCalls()
        head = stand.head(prompt_scripts=calls.record)
        session = await stand.loaded(head)
        session.answers = {"failed": TurnFailed("transient", "no"),
                           "lost": TurnLost("gone")}
        with pytest.raises(TurnFailed):
            await soon(head.turn("failed", window_text="failed"))
        assert head.held
        with pytest.raises(TurnLost):
            await soon(head.turn("lost"))
        assert session.texts == ["failed", "lost"]
        assert calls == [(FOLDER, session.session_id, "failed")]

    asyncio.run(main())


# A prompt of blocks and its cancel


CANCELLED_TURN = TurnEnd("", "cancelled")


def usual(word: str) -> TurnEnd:
    return TurnEnd(f"answer to {word}", "end_turn")


def test_blocks_reach_the_port_as_given_and_stand_with_their_sender(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        his = object()
        blocks = [
            {"type": "text", "text": "look"},
            {"type": "image", "mimeType": "image/png", "data": "AAAA"},
            {"type": "resource_link", "name": "notes.md",
             "uri": "file:///work/repo/notes.md"},
        ]
        assert await soon(head.turn(blocks, his)) == usual("look")
        assert session.prompts[-1] is blocks
        assert [(entry.update["content"], entry.sender)
                for entry in await shown(head)] == [
            (block, his) for block in blocks]

        await soon(head.turn("hello"))
        last = (await shown(head))[-1]
        assert last.update["content"]["text"] == "hello"
        assert last.sender is None

    asyncio.run(main())


def test_a_cancel_takes_a_waiting_turn_out(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        calls = PromptCalls()
        head = stand.head(prompt_scripts=calls.record)
        session = await stand.loaded(head)
        session.blocked.add("one")
        his = object()
        one = asyncio.create_task(head.turn("one", his))
        two = asyncio.create_task(head.turn("two", his, window_text="two"))
        three = asyncio.create_task(head.turn("three", object()))
        await settle()
        head.cancel(his)
        assert await soon(two) == CANCELLED_TURN
        # The waiting turn went out, and the running one was left alone.
        assert not one.done()
        assert session.cancels == 0
        session.release_turn()
        assert await soon(one) == usual("one")
        assert await soon(three) == usual("three")
        assert session.texts == ["one", "three"]
        assert calls == []
        assert [entry.update["content"]["text"]
                for entry in await shown(head)] == ["one", "three"]

    asyncio.run(main())


def test_a_cancel_before_the_hand_over_takes_a_begun_turn_out(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        calls = PromptCalls()
        head = stand.head(prompt_scripts=calls.record)
        session = await stand.loaded(head)
        his = object()
        turn = asyncio.create_task(head.turn("hello", his, window_text="hello"))
        # One step of the loop: the caller has queued its act and the act has
        # begun, and the act's own task has not taken its first step.
        await asyncio.sleep(0)
        assert session.texts == []
        head.cancel(his)
        assert await soon(turn) == CANCELLED_TURN
        assert session.texts == []
        assert session.cancels == 0
        assert await shown(head) == []
        assert calls == []
        assert await soon(head.turn("again", his)) == usual("again")

    asyncio.run(main())


def test_a_cancel_of_the_running_turn_asks_the_port_once(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        calls = PromptCalls()
        head = stand.head(prompt_scripts=calls.record)
        session = await stand.loaded(head)
        session.blocked.add("work")
        his = object()
        work = asyncio.create_task(head.turn("work", his, window_text="work"))
        following = asyncio.create_task(head.turn("next", object()))
        await settle()
        head.cancel(his)
        assert session.cancels == 1
        assert await soon(work) == CANCELLED_TURN
        assert head.held
        assert await soon(following) == usual("next")
        assert session.cancels == 1
        assert session.texts == ["work", "next"]
        assert calls == [(FOLDER, session.session_id, "work")]

    asyncio.run(main())


def test_another_sender_s_cancel_reaches_nothing(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.blocked.add("one")
        # Equal, and not the same.
        his, other = ["window"], ["window"]
        one = asyncio.create_task(head.turn("one", his))
        two = asyncio.create_task(head.turn("two", his))
        await settle()
        head.cancel(other)
        await settle()
        assert not one.done()
        assert not two.done()
        assert session.cancels == 0
        session.release_turn()
        assert await soon(one) == usual("one")
        assert await soon(two) == usual("two")

    asyncio.run(main())


def test_a_turn_with_no_sender_is_reached_by_no_cancel(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.blocked.add("work")
        work = asyncio.create_task(head.turn("work"))
        await settle()
        head.cancel(None)
        head.cancel(object())
        await settle()
        assert not work.done()
        assert session.cancels == 0
        session.release_turn()
        assert await soon(work) == usual("work")

    asyncio.run(main())


def test_a_cancel_while_sakshi_s_own_turns_run_reaches_nothing(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        his = object()
        await soon(head.turn("hello", his))
        own = [COMPACT, RENAME, START, "[sakshi]\nthe message"]
        compacts_on(session, COMPACT)
        session.blocked.update(own)
        assert head.compact()
        head.tell("the message")
        for word in own:
            await settle()
            assert session.texts[-1] == word
            head.cancel(his)
            await settle()
            assert session.texts[-1] == word
            assert session.cancels == 0
            session.release_turn()
        await soon(head.stop())

    asyncio.run(main())


def test_a_cancel_on_an_idle_head_reaches_nothing(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        his = object()
        head.cancel(his)
        session = await stand.loaded(head)
        await soon(head.turn("hello", his))
        head.cancel(his)
        assert session.cancels == 0
        assert await soon(head.turn("again", his)) == usual("again")

    asyncio.run(main())


# The record


def test_a_prompt_whose_record_write_fails_is_not_handed_over(
        tmp_path, monkeypatch):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        calls = PromptCalls()
        head = stand.head(prompt_scripts=calls.record)
        session = await stand.loaded(head)
        add = SessionRecord.add
        error = RuntimeError("second block could not be recorded")

        def fail_second(record, update, sender=None):
            if update["content"]["text"] == "second":
                raise error
            return add(record, update, sender)

        monkeypatch.setattr(SessionRecord, "add", fail_second)
        blocks = [{"type": "text", "text": text} for text in ("first", "second")]
        with pytest.raises(RuntimeError) as caught:
            await soon(head.turn(blocks, window_text="first\n\nsecond"))
        assert caught.value is error
        assert session.prompts == []
        assert calls == []
        await soon(head.stop())

    asyncio.run(main())


def test_every_prompt_stands_in_the_record_before_what_is_said_to_it(tmp_path):
    async def main():
        stand = Stand(tmp_path, OWING)
        head = stand.head()

        def prepare(session: FakeSession) -> None:
            session.on_turn = lambda text: session.updates.add(
                said(f"to {text}"))

        stand.opener.prepare = prepare
        await stand.loaded(head)
        head.tell("the message")
        await settle()
        await soon(head.turn("hello"))

        entries = await shown(head)
        prompts = [RENAME, START, "[sakshi]\nthe message", "hello"]
        assert [entry.update["content"]["text"] for entry in entries] == [
            text for prompt in prompts for text in (prompt, f"to {prompt}")]
        handed = [entry.update for entry in entries[::2]]
        assert {update["sessionUpdate"] for update in handed} == {
            "user_message_chunk"}
        assert len({update["messageId"] for update in handed}) == 4
        assert {entry.sender for entry in entries} == {None}

    asyncio.run(main())


def test_a_reader_asked_during_a_load_comes_before_the_start_has_ended(
        tmp_path):
    async def main():
        stand = Stand(tmp_path, OWING)
        head = stand.head()
        stand.opener.history = [said("before")]
        stand.opener.prepare = lambda session: session.blocked.add(START)
        load = asyncio.create_task(head.load())
        await settle()
        call = asyncio.create_task(head.reader())
        await settle()
        assert not call.done()
        await stand.clock.advance(LOAD_WAIT)
        assert call.done()
        assert not load.done()
        assert await soon(call.result().next()) == RecordEntry(
            said("before"), None)
        stand.opener.sessions[0].release_turn()
        await soon(load)

    asyncio.run(main())


def test_a_reader_asked_during_a_load_that_fails_is_refused(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        stand.opener.failures = [HoldReason.LOAD_REFUSED]
        load = asyncio.create_task(head.load(NOTHING, future()))
        await settle()
        call = asyncio.create_task(head.reader())
        await settle()
        assert not call.done()
        await stand.clock.advance(LOAD_WAIT)
        with pytest.raises(AgentFailure) as refused:
            await soon(call)
        assert refused.value.reason is HoldReason.LOAD_REFUSED
        await soon(load)
        assert len(stand.opener.openings) == 1

    asyncio.run(main())


def test_a_failed_load_leaves_the_record_before_it(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        first = await stand.loaded(head)
        first.updates.add(said("first"))
        stand.opener.history = [said("before")]
        reader = await soon(head.reader())
        assert reader.held == 1
        assert (await soon(reader.next())).update == said("first")
        waiting = asyncio.create_task(reader.next())

        opened = future()
        stand.opener.failures = [HoldReason.LOAD_REFUSED]
        load = asyncio.create_task(head.load(SONNET, opened))
        await stand.clock.advance(LOAD_WAIT)
        await soon(load)
        assert failed_with(opened) is HoldReason.LOAD_REFUSED
        assert not waiting.done()

        second = await stand.loaded(head)
        await settle()
        assert not waiting.done()
        second.updates.add(said("after"))
        assert (await soon(waiting)).update == said("after")

    asyncio.run(main())


def test_a_reader_asked_of_an_ended_agent_is_a_sight_of_its_end(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.end()
        first = asyncio.create_task(head.reader())
        await settle()
        # No time has passed, so no look has seen the end.
        assert session.closed
        second = asyncio.create_task(head.reader())
        await settle()
        assert not first.done()
        assert not second.done()
        await stand.clock.advance(LOAD_WAIT)
        await soon(asyncio.gather(first, second))
        assert len(stand.opener.openings) == 2
        assert stand.opener.violations == []

    asyncio.run(main())


@BOTH
def test_a_closing_gate_refuses_a_reader_that_waits(tmp_path, by):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        load = asyncio.create_task(head.load())
        await settle()
        call = asyncio.create_task(head.reader())
        await settle()
        assert not call.done()
        await soon(end_of(head, by))
        assert closed_by(call) is by
        await soon(asyncio.gather(load, return_exceptions=True))
        assert closed_by(load) is by
        later = asyncio.create_task(head.reader())
        if by is ClosedBy.STOP:
            with pytest.raises(GateClosed):
                await soon(later)
        else:
            # The head is still listed, so the gate open again lets it load.
            await stand.clock.advance(LOAD_WAIT)
            await soon(later)

    asyncio.run(main())


def test_a_reader_asked_during_the_retries_of_a_close_is_refused_at_once(
        tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.close_failures = 1
        opened = future()
        await soon(head.load(SONNET, opened))
        assert failed_with(opened) is HoldReason.AGENT_NOT_ENDED
        for asked in (head.reader(), head.turn("hello")):
            with pytest.raises(AgentFailure) as refused:
                await soon(asked)
            assert refused.value.reason is HoldReason.AGENT_NOT_ENDED
        assert session.texts == []
        await stand.clock.advance(RETRY)
        await stand.clock.advance(LOAD_WAIT)
        await soon(head.reader())
        assert len(stand.opener.openings) == 2

    asyncio.run(main())


# A head with no agent


def test_a_reader_of_a_head_with_no_agent_loads_it_before_its_start_ends(
        tmp_path):
    async def main():
        stand = Stand(tmp_path, OWING)
        head = stand.head()
        stand.opener.prepare = lambda session: session.blocked.add(START)
        call = asyncio.create_task(head.reader())
        await stand.clock.advance(LOAD_WAIT)
        assert call.done()
        call.result()
        session = stand.opener.sessions[0]
        assert session.texts == [RENAME, START]
        session.release_turn()
        await soon(head.stop())

    asyncio.run(main())


def test_two_readers_asked_at_once_open_one_agent(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        calls = [asyncio.create_task(head.reader()) for _ in range(2)]
        await stand.clock.advance(LOAD_WAIT)
        await soon(asyncio.gather(*calls))
        assert len(stand.opener.openings) == 1
        assert stand.opener.violations == []

    asyncio.run(main())


def test_turns_of_a_head_with_no_agent_run_in_order_after_its_load(tmp_path):
    async def main():
        stand = Stand(tmp_path, OWING)
        head = stand.head()
        stand.opener.prepare = lambda session: session.blocked.add(START)
        turns = [asyncio.create_task(head.turn(text))
                 for text in ("one", "two")]
        await stand.clock.advance(LOAD_WAIT)
        session = stand.opener.sessions[0]
        assert session.texts == [RENAME, START]
        session.release_turn()
        assert await soon(asyncio.gather(*turns)) == [
            usual("one"), usual("two")]
        assert session.texts == [RENAME, START, "one", "two"]
        assert len(stand.opener.openings) == 1
        assert stand.opener.violations == []

    asyncio.run(main())


def test_two_turns_on_one_load_that_fails_both_hear_why(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        stand.opener.failures = [HoldReason.LOAD_REFUSED]
        head = stand.head()
        turns = [asyncio.create_task(head.turn(text))
                 for text in ("one", "two")]
        await stand.clock.advance(LOAD_WAIT)
        for turn in turns:
            with pytest.raises(AgentFailure) as refused:
                await soon(turn)
            assert refused.value.reason is HoldReason.LOAD_REFUSED
        assert len(stand.opener.openings) == 1

    asyncio.run(main())


def test_a_turn_cancelled_while_its_load_runs_is_never_handed_over(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        his = object()
        one = asyncio.create_task(head.turn("one", his))
        two = asyncio.create_task(head.turn("two", object()))
        await settle()
        head.cancel(his)
        assert await soon(one) == CANCELLED_TURN
        assert stand.opener.openings == []
        await stand.clock.advance(LOAD_WAIT)
        assert await soon(two) == usual("two")
        assert stand.opener.sessions[0].texts == ["two"]

    asyncio.run(main())


# The agent's environment


def test_the_agent_s_environment_is_the_parent_s_made_the_head_s():
    parent = {
        "PATH": "/usr/bin",
        "HOME": "/home/someone",
        "CLAUDE_CODE_MESSAGING_SOCKET": "socket",
        "CLAUDE_CODE_MESSAGING_TOKEN": "token",
        "CLAUDE_CODE_SESSION_ID": "parent-session",
        "CODEX_THREAD_ID": "parent-thread",
        "CODEX_SESSION_ID": "parent-session",
        "CODEX_TOOL_CALL_ID": "parent-call",
        "SAKSHI_HEAD": "another-head",
        "SAKSHI_STATE_DIR": "/state/sakshi",
        "DISABLE_AUTO_COMPACT": "0",
        "": "empty",
        "A=B": "equals",
        "A B": "space",
        "A\tB": "tab",
        "A\nB": "newline",
        "-flag": "hyphen",
    }
    assert agent_environment(parent, FOLDER, ClaudeRuntime()) == {
        "PATH": "/usr/bin",
        "HOME": "/home/someone",
        "SAKSHI_HEAD": FOLDER,
        "SAKSHI_STATE_DIR": "/state/sakshi",
        "DISABLE_AUTO_COMPACT": "1",
        "NO_PROXY": "127.0.0.1",
        "no_proxy": "127.0.0.1",
    }


@pytest.mark.parametrize(("held", "value"), [
    ({}, "127.0.0.1"),
    ({"NO_PROXY": "example.org, .internal,"},
     "example.org,.internal,127.0.0.1"),
    ({"no_proxy": "example.org"}, "example.org,127.0.0.1"),
    ({"NO_PROXY": "a.example,common.example",
      "no_proxy": "common.example,b.example"},
     "a.example,common.example,b.example,127.0.0.1"),
    ({"NO_PROXY": "127.0.0.1,example.org"}, "127.0.0.1,example.org"),
    ({"NO_PROXY": "example.org", "no_proxy": "b.example,*"}, "*"),
])
def test_both_names_keep_the_same_hosts_off_the_proxy(held, value):
    environment = agent_environment({**PARENT, **held}, FOLDER,
                                    ClaudeRuntime())

    assert (environment["NO_PROXY"], environment["no_proxy"]) == (value, value)


# What an opening is handed of Sakshi's tools


class RecordingGiver:
    """Gives each opening a key of its own and keeps what was given and what
    was taken back."""

    def __init__(self) -> None:
        self.given: list[tuple[str, GivenTools]] = []
        self.taken: list[GivenTools] = []

    def give(self, folder: str) -> GivenTools:
        tools = GivenTools("sakshi", "http://127.0.0.1:5000/mcp",
                           f"key-{len(self.given) + 1}")
        self.given.append((folder, tools))
        return tools

    def take_back(self, given: GivenTools) -> None:
        self.taken.append(given)


@pytest.mark.parametrize(("runtime", "gets"), [("claude", True),
                                               ("other", False)])
def test_an_opening_is_handed_the_tools_where_its_runtime_gets_them(
        tmp_path, runtime, gets):
    async def main():
        giver = RecordingGiver()
        stand = Stand(tmp_path, replace(ENTRY, runtime=runtime), tools=giver)
        head = stand.head()
        await stand.loaded(head)

        [opening] = stand.opener.openings
        if gets:
            [(folder, tools)] = giver.given
            assert folder == FOLDER
            assert opening.tools == tools
        else:
            assert giver.given == []
            assert opening.tools is None
        await soon(head.release())
        assert giver.taken == [tools for _folder, tools in giver.given]

    asyncio.run(main())


def test_a_second_opening_gets_a_new_value_after_the_first_was_taken_back(
        tmp_path):
    async def main():
        giver = RecordingGiver()
        stand = Stand(tmp_path, ENTRY, tools=giver)
        head = stand.head()
        await stand.loaded(head)
        assert giver.taken == []
        await soon(head.release())
        await stand.loaded(head)

        first, second = [opening.tools for opening in stand.opener.openings]
        assert first != second
        assert giver.taken == [first]
        await soon(head.stop())
        assert giver.taken == [first, second]

    asyncio.run(main())


def test_an_opening_that_failed_is_taken_back(tmp_path):
    async def main():
        giver = RecordingGiver()
        stand = Stand(tmp_path, ENTRY, tools=giver)
        head = stand.head()
        stand.opener.failures = [HoldReason.LOAD_REFUSED]
        load = asyncio.create_task(head.load())
        await stand.clock.advance(LOAD_WAIT)
        await soon(load)

        [opening] = stand.opener.openings
        assert giver.taken == [opening.tools]
        await soon(head.stop())

    asyncio.run(main())


@BOTH
def test_an_opening_that_was_cut_is_taken_back(tmp_path, by):
    async def main():
        giver = RecordingGiver()
        stand = Stand(tmp_path, ENTRY, tools=giver)
        head = stand.head()
        stand.opener.gate = asyncio.Event()
        load = asyncio.create_task(head.load(NOTHING, future()))
        await stand.clock.advance(LOAD_WAIT)
        assert giver.taken == []
        await soon(end_of(head, by))
        await soon(load)

        [opening] = stand.opener.openings
        assert giver.taken == [opening.tools]

    asyncio.run(main())


def test_an_opening_that_left_its_agent_is_taken_back_by_the_retry(tmp_path):
    async def main():
        giver = RecordingGiver()
        stand = Stand(tmp_path, ENTRY, tools=giver)
        head = stand.head()
        stand.opener.failures = [HoldReason.AGENT_NOT_ENDED]
        stand.opener.left_close_failures = 1
        load = asyncio.create_task(head.load())
        await stand.clock.advance(LOAD_WAIT)
        await soon(load)

        [opening] = stand.opener.openings
        assert giver.taken == []
        await stand.clock.advance(RETRY)
        assert giver.taken == []
        await stand.clock.advance(RETRY)
        assert giver.taken == [opening.tools]
        await stand.clock.advance(LOAD_WAIT)
        await soon(head.stop())

    asyncio.run(main())


def test_a_close_that_failed_is_taken_back_by_the_retry(tmp_path):
    async def main():
        giver = RecordingGiver()
        stand = Stand(tmp_path, ENTRY, tools=giver)
        head = stand.head()
        session = await stand.loaded(head)
        session.close_failures = 2
        release = asyncio.create_task(head.release())
        await stand.clock.advance(0)
        assert giver.taken == []
        await stand.clock.advance(RETRY)
        assert giver.taken == []
        await stand.clock.advance(RETRY)
        await soon(release)

        [opening] = stand.opener.openings
        assert giver.taken == [opening.tools]

    asyncio.run(main())
