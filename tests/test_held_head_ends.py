"""A held head's agent that ends by itself: the look at an idle agent, the
lost turn and the gate about to begin an act, the one load for one end, what
waits behind that load, the giving up and its bound, a failed close after an
end, and that Sakshi's own closings are no ends."""

from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest

from sakshi.agent_session import (
    PAGE_BOUNDS,
    AgentFailure,
    HoldReason,
    TurnEnd,
    TurnFailed,
    TurnLost,
)
from sakshi.held_head import ClosedBy, GateClosed, HeldHead, NotHeld
from tests.held_fakes import (
    BOTH,
    COMPACT,
    ENTRY,
    FOLDER,
    LOAD_WAIT,
    NOTHING,
    OWING,
    RENAME,
    RETRY,
    SONNET,
    START,
    TURN,
    WALL,
    FakeSession,
    Stand,
    compacts_on,
    end_of,
    future,
    settle,
    soon,
    until,
)

IDLE_LOOK = PAGE_BOUNDS.idle_look
GIVE_UP = PAGE_BOUNDS.give_up
#: Well past a look and the wait before a load.
QUIET = 3 * (IDLE_LOOK + LOAD_WAIT)


def lost() -> TurnLost:
    return TurnLost("the agent's connection closed")


async def reloaded(stand: Stand, session: FakeSession) -> FakeSession:
    """End the agent, let the look see it and give the agent the load opens."""
    session.end()
    await stand.clock.advance(IDLE_LOOK + LOAD_WAIT)
    again = stand.opener.sessions[-1]
    assert again is not session
    return again


async def reports(stand: Stand, head: HeldHead) -> list[HoldReason]:
    """Give whatever would still follow its time, then stop the head, which
    waits for every report still being sent."""
    await stand.clock.advance(QUIET)
    await soon(head.stop())
    return stand.report.reasons


async def working(head: HeldHead, session: FakeSession) -> asyncio.Task:
    """A turn the agent holds blocked."""
    session.blocked.add("work")
    turn = asyncio.create_task(head.turn("work"))
    await settle()
    return turn


# The sights


def test_an_idle_agent_that_died_is_loaded_once(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        first = await stand.loaded(head)
        first.end()
        assert not head.held
        ended_at = stand.clock.now
        await stand.clock.advance(IDLE_LOOK)
        assert first.closed
        await stand.clock.advance(LOAD_WAIT - 1)
        assert len(stand.opener.openings) == 1
        await stand.clock.advance(1)
        assert head.held
        again = stand.opener.openings[1]
        assert again.at == ended_at + IDLE_LOOK + LOAD_WAIT
        assert (again.session_id, again.model, again.effort) == (
            "session-1", "opus", "high")
        assert await reports(stand, head) == []
        assert len(stand.opener.openings) == 2
        assert stand.opener.violations == []

    asyncio.run(main())


def test_a_lost_turn_loads_once_and_is_not_handed_over_again(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        turn = await working(head, session)
        session.end()
        with pytest.raises(TurnLost):
            await soon(turn)
        assert not head.held
        await stand.clock.advance(LOAD_WAIT)
        assert head.held
        assert await reports(stand, head) == []
        assert len(stand.opener.openings) == 2
        assert [agent.texts for agent in stand.opener.sessions] == [
            ["work"], []]
        assert stand.opener.violations == []

    asyncio.run(main())


def test_a_turn_that_failed_with_the_connection_open_loads_nothing(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.answers["work"] = TurnFailed("transient", "no")
        with pytest.raises(TurnFailed):
            await soon(head.turn("work"))
        await stand.clock.advance(QUIET)
        assert head.held
        assert not session.closed
        assert await reports(stand, head) == []
        assert len(stand.opener.openings) == 1
        assert stand.opener.violations == []

    asyncio.run(main())


def test_both_sights_of_one_end_make_one_load(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        turn = await working(head, session)
        session.end(lose_turn=False)
        await stand.clock.advance(IDLE_LOOK)
        assert not turn.done()
        session.release_turn(lost())
        with pytest.raises(TurnLost):
            await soon(turn)
        await stand.clock.advance(LOAD_WAIT)
        assert head.held
        assert await reports(stand, head) == []
        assert len(stand.opener.openings) == 2
        assert stand.opener.violations == []

    asyncio.run(main())


def test_a_load_for_an_agent_that_no_longer_stands_does_nothing(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        first = await stand.loaded(head)
        second = await reloaded(stand, first)
        await soon(head.load(ended=first, seen=stand.clock()))
        assert not second.closed
        assert head.held
        assert await reports(stand, head) == []
        assert len(stand.opener.openings) == 2
        assert stand.opener.violations == []

    asyncio.run(main())


def test_a_hold_behind_the_load_of_a_second_end_opens_after_the_giving_up(
        tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        second = await reloaded(stand, await stand.loaded(head))
        turn = await working(head, second)
        opened = future()
        hold = asyncio.create_task(head.load(NOTHING, opened))
        await settle()
        second.end()
        with pytest.raises(TurnLost):
            await soon(turn)
        await stand.clock.advance(LOAD_WAIT)
        await soon(hold)
        assert opened.result() == "session-1"
        await stand.clock.advance(QUIET)
        assert head.held
        assert not stand.opener.sessions[-1].closed
        assert await reports(stand, head) == [HoldReason.AGENT_ENDED]
        assert len(stand.opener.openings) == 3
        assert stand.opener.violations == []

    asyncio.run(main())


# What waits


def test_turns_behind_a_lost_one_run_on_the_next_agent_in_order(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        turn = await working(head, session)
        waiting = [asyncio.create_task(head.turn(text))
                   for text in ("one", "two")]
        await settle()
        session.end()
        with pytest.raises(TurnLost):
            await soon(turn)
        await stand.clock.advance(LOAD_WAIT)
        assert await soon(asyncio.gather(*waiting)) == [
            TurnEnd("answer to one", "end_turn"),
            TurnEnd("answer to two", "end_turn")]
        assert [agent.texts for agent in stand.opener.sessions] == [
            ["work"], ["one", "two"]]
        assert await reports(stand, head) == []
        assert len(stand.opener.openings) == 2
        assert stand.opener.violations == []

    asyncio.run(main())


def test_a_turn_on_an_ended_agent_before_any_look_runs_on_the_next(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        session.end()
        turn = asyncio.create_task(head.turn("one"))
        await settle()
        # No time has moved, so no look has seen the end.
        assert session.closed
        await stand.clock.advance(LOAD_WAIT)
        assert await soon(turn) == TurnEnd("answer to one", "end_turn")
        assert [agent.texts for agent in stand.opener.sessions] == [
            [], ["one"]]
        assert await reports(stand, head) == []
        assert len(stand.opener.openings) == 2
        assert stand.opener.violations == []

    asyncio.run(main())


def test_a_compaction_that_waits_at_an_end_goes_to_the_next_agent(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        turn = await working(head, session)
        waiting = asyncio.create_task(head.turn("next"))
        await settle()
        assert head.compact()
        stand.opener.prepare = lambda session: compacts_on(session, COMPACT)
        session.end()
        with pytest.raises(TurnLost):
            await soon(turn)
        await stand.clock.advance(LOAD_WAIT)
        await soon(waiting)
        assert [agent.texts for agent in stand.opener.sessions] == [
            ["work"], [COMPACT, RENAME, START, "next"]]
        assert stand.entry == replace(ENTRY, since=WALL)
        assert await reports(stand, head) == []
        assert stand.not_compacted == []
        assert len(stand.opener.openings) == 2
        assert stand.opener.violations == []

    asyncio.run(main())


def test_an_agent_given_up_leaves_the_waiting_turns_not_held(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        second = await reloaded(stand, await stand.loaded(head))
        turn = await working(head, second)
        waiting = [asyncio.create_task(head.turn(text))
                   for text in ("one", "two")]
        await settle()
        second.end()
        with pytest.raises(TurnLost):
            await soon(turn)
        for waited in waiting:
            with pytest.raises(NotHeld):
                await soon(waited)
        assert second.texts == ["work"]
        assert await reports(stand, head) == [HoldReason.AGENT_ENDED]
        assert len(stand.opener.openings) == 2
        assert stand.opener.violations == []

    asyncio.run(main())


def test_a_turn_that_sees_the_end_of_an_agent_given_up_hears_why(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        second = await reloaded(stand, await stand.loaded(head))
        second.end()
        # Asked before any look at the idle agent.
        with pytest.raises(AgentFailure) as refused:
            await soon(head.turn("hello"))
        assert refused.value.reason is HoldReason.AGENT_ENDED
        assert len(stand.opener.openings) == 2
        assert await reports(stand, head) == [HoldReason.AGENT_ENDED]

    asyncio.run(main())


def test_the_first_sight_of_an_end_decides_the_giving_up(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        second = await reloaded(stand, await stand.loaded(head))
        turn = await working(head, second)
        second.end(lose_turn=False)
        await stand.clock.advance(IDLE_LOOK)
        await stand.clock.advance(GIVE_UP)
        second.release_turn(lost())
        with pytest.raises(TurnLost):
            await soon(turn)
        assert await reports(stand, head) == [HoldReason.AGENT_ENDED]
        assert len(stand.opener.openings) == 2
        assert stand.opener.violations == []

    asyncio.run(main())


# Sakshi's own closings


@pytest.mark.parametrize("cut", [False, True])
def test_a_change_raises_no_load_of_its_own(tmp_path, cut):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        turn = await working(head, session) if cut else None
        change = asyncio.create_task(head.load(SONNET))
        if turn is not None:
            await stand.clock.advance(TURN)
            assert isinstance(turn.exception(), TurnLost)
        await stand.clock.advance(LOAD_WAIT)
        await soon(change)
        assert await reports(stand, head) == []
        assert len(stand.opener.openings) == 2
        assert stand.opener.violations == []

    asyncio.run(main())


@BOTH
@pytest.mark.parametrize("cut", [False, True])
def test_a_release_or_a_stop_raises_no_load(tmp_path, by, cut):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        turn = await working(head, session) if cut else None
        end = asyncio.create_task(end_of(head, by))
        await stand.clock.advance(TURN)
        await soon(end)
        if turn is not None:
            assert isinstance(turn.exception(), GateClosed)
        assert session.closed
        assert stand.entry == ENTRY
        assert await reports(stand, head) == []
        assert len(stand.opener.openings) == 1
        assert stand.opener.violations == []

    asyncio.run(main())


# A load after an end that fails


def test_a_load_that_fails_after_an_end_is_reported_once(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        turn = await working(head, session)
        session.end(lose_turn=False)
        await stand.clock.advance(IDLE_LOOK)
        stand.opener.failures = [HoldReason.LOAD_REFUSED]
        session.release_turn(lost())
        with pytest.raises(TurnLost):
            await soon(turn)
        await stand.clock.advance(LOAD_WAIT)
        assert not head.held
        assert await reports(stand, head) == [HoldReason.LOAD_REFUSED]
        assert len(stand.opener.openings) == 2
        assert stand.entry == ENTRY
        assert stand.opener.violations == []

    asyncio.run(main())


# The giving up


def test_an_agent_that_ends_again_soon_after_its_load_is_given_up(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        second = await reloaded(stand, await stand.loaded(head))
        second.end()
        await stand.clock.advance(IDLE_LOOK)
        assert second.closed
        assert not head.held
        assert await reports(stand, head) == [HoldReason.AGENT_ENDED]
        assert len(stand.opener.openings) == 2
        assert stand.entry == ENTRY
        assert stand.opener.violations == []

    asyncio.run(main())


@BOTH
def test_a_giving_up_a_release_or_a_stop_overtook_reports_nothing(
        tmp_path, by):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        second = await reloaded(stand, await stand.loaded(head))
        gate = second.close_gate = asyncio.Event()
        second.end()
        await stand.clock.advance(IDLE_LOOK)
        assert second.closes == 1
        assert not second.closed
        if by is ClosedBy.RELEASE:
            stand.entries.remove(FOLDER)
        end = asyncio.create_task(end_of(head, by))
        await settle()
        assert not end.done()
        gate.set()
        await soon(end)
        assert second.closed
        assert await reports(stand, head) == []
        assert len(stand.opener.openings) == 2
        assert stand.opener.violations == []

    asyncio.run(main())


@pytest.mark.parametrize(("after", "given_up"), [
    (GIVE_UP - 1, True),
    (GIVE_UP, False),
])
def test_the_bound_of_the_giving_up(tmp_path, after, given_up):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        second = await reloaded(stand, await stand.loaded(head))
        answered = stand.opener.openings[-1].at
        turn = await working(head, second)
        await stand.clock.advance(answered + after - stand.clock.now)
        second.end()
        with pytest.raises(TurnLost):
            await soon(turn)
        await stand.clock.advance(LOAD_WAIT)
        assert head.held is not given_up
        assert await reports(stand, head) == (
            [HoldReason.AGENT_ENDED] if given_up else [])
        assert len(stand.opener.openings) == (2 if given_up else 3)
        assert stand.opener.violations == []

    asyncio.run(main())


@pytest.mark.parametrize("by_a_hold", [False, True])
def test_an_agent_that_followed_no_end_is_loaded_again(tmp_path, by_a_hold):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        session = await stand.loaded(head)
        if by_a_hold:
            # Over an agent that did follow an end.
            await reloaded(stand, session)
            hold = asyncio.create_task(head.load(SONNET, future()))
            await stand.clock.advance(LOAD_WAIT)
            await soon(hold)
            session = stand.opener.sessions[-1]
        openings = len(stand.opener.openings)
        await reloaded(stand, session)
        assert head.held
        assert await reports(stand, head) == []
        assert len(stand.opener.openings) == openings + 1
        assert stand.opener.violations == []

    asyncio.run(main())


def test_the_bound_counts_from_the_load_s_answer(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        first = await stand.loaded(head)
        stand.entries.put(OWING)
        stand.opener.prepare = lambda session: session.blocked.add(RENAME)
        second = await reloaded(stand, first)
        assert second.texts == [RENAME]
        await stand.clock.advance(GIVE_UP + 1)
        stand.opener.prepare = None
        second.end()
        await stand.clock.advance(LOAD_WAIT)
        assert head.held
        assert await reports(stand, head) == []
        assert len(stand.opener.openings) == 3
        assert stand.opener.violations == []

    asyncio.run(main())


# A failed close


def test_a_load_after_a_retried_close_still_follows_the_end(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        first = await stand.loaded(head)
        first.close_failures = 1
        first.end()
        await stand.clock.advance(IDLE_LOOK)
        assert not first.closed
        await until(lambda: stand.report.calls)
        await stand.clock.advance(RETRY)
        assert first.closed
        await stand.clock.advance(LOAD_WAIT)
        assert head.held
        second = stand.opener.sessions[-1]
        second.end()
        await stand.clock.advance(IDLE_LOOK)
        assert not head.held
        assert await reports(stand, head) == [
            HoldReason.AGENT_NOT_ENDED, HoldReason.AGENT_ENDED]
        assert len(stand.opener.openings) == 2
        assert stand.opener.violations == []

    asyncio.run(main())


def test_a_giving_up_whose_close_fails_is_told_once(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        head = stand.head()
        second = await reloaded(stand, await stand.loaded(head))
        second.close_failures = 1
        second.end()
        await stand.clock.advance(IDLE_LOOK)
        assert not second.closed
        await stand.clock.advance(RETRY)
        assert second.closed
        assert await reports(stand, head) == [HoldReason.AGENT_ENDED]
        assert len(stand.opener.openings) == 2
        assert stand.opener.violations == []

    asyncio.run(main())


# The owed start


def test_a_start_lost_with_its_agent_is_not_sent_by_the_next_load(tmp_path):
    async def main():
        stand = Stand(tmp_path, OWING)
        head = stand.head()
        stand.opener.prepare = lambda session: session.blocked.add(START)
        load = asyncio.create_task(head.load())
        await stand.clock.advance(LOAD_WAIT)
        stand.opener.sessions[0].end()
        await soon(load)
        await stand.clock.advance(LOAD_WAIT)
        assert head.held
        assert await reports(stand, head) == []
        assert len(stand.opener.openings) == 2
        assert [text for session in stand.opener.sessions
                for text in session.texts] == [RENAME, START]
        assert stand.opener.violations == []

    asyncio.run(main())
