"""The lifecycle of a held head's Stop act."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace

import pytest

from sakshi.agent_session import (
    PAGE_BOUNDS,
    CompactionCompleted,
    ContextFill,
    HeadSaid,
    TurnEnd,
    TurnFailed,
)
from sakshi.context_cycle import ContextCycle
from tests.held_fakes import (
    BOTH,
    COMPACT,
    ENTRY,
    FOLDER,
    LOAD_WAIT,
    RENAME,
    START,
    WALL,
    Stand,
    end_of,
    settle,
    soon,
)
from tests.test_context_cycle import folder_of, written

IDLE_LOOK = PAGE_BOUNDS.idle_look
TEXT = "Script output"
SCRIPT_PROMPT = f"[sakshi]\n{TEXT}"


class StopScripts:
    """Record each invocation and let the test release or observe its wait."""

    def __init__(self, text: str | None = None, *, blocked: bool = False):
        self.text = text
        self.calls: list[tuple[str, str, ContextFill | None]] = []
        self.started = asyncio.Event()
        self.finish = asyncio.Event()
        self.returned = asyncio.Event()
        self.cancelled = asyncio.Event()
        if not blocked:
            self.finish.set()

    async def __call__(self, folder: str, session_id: str,
                       fill: ContextFill | None) -> str | None:
        self.calls.append((folder, session_id, fill))
        self.started.set()
        try:
            await soon(self.finish.wait())
        except asyncio.CancelledError:
            self.cancelled.set()
            raise
        self.returned.set()
        return self.text


@asynccontextmanager
async def loaded(stand, scripts, folder=FOLDER):
    head = stand.head(folder, stop_scripts=scripts)
    try:
        yield head, await soon(stand.loaded(head))
    finally:
        await soon(head.stop())


def test_an_end_without_fill_is_consumed_once_and_silence_sends_no_prompt(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        scripts = StopScripts()
        async with loaded(stand, scripts) as (_head, session):
            session.tell(HeadSaid("A self-started turn ended."))
            assert scripts.calls == []
            await stand.clock.advance(IDLE_LOOK)
            assert scripts.calls == [(FOLDER, session.session_id, None)]
            await stand.clock.advance(3 * IDLE_LOOK)
            assert scripts.calls == [(FOLDER, session.session_id, None)]
            assert session.prompts == []

    asyncio.run(main())


def test_a_successful_handed_end_uses_the_latest_fill_at_admission(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        scripts = StopScripts()
        async with loaded(stand, scripts) as (head, session):
            started = asyncio.Event()
            session.blocked.add("work")

            def on_turn(_word):
                session.tell(HeadSaid("The head spoke."))
                started.set()

            session.on_turn = on_turn
            sender = object()
            turn = asyncio.create_task(head.turn("work", sender=sender))
            try:
                await soon(started.wait())
                latest = ContextFill(25, 100)
                session.tell(ContextFill(10, 100))
                session.tell(latest)
                await stand.clock.advance(IDLE_LOOK)
                assert scripts.calls == []
            except BaseException:
                head.cancel(sender)
                await soon(turn)
                raise
            answer = TurnEnd("", "end_turn")
            session.release_turn(answer)
            assert await soon(turn) == answer
            assert scripts.calls == []
            await stand.clock.advance(IDLE_LOOK)
            assert scripts.calls == [(FOLDER, session.session_id, latest)]

    asyncio.run(main())


def test_returned_turn_text_alone_does_not_mark_an_end(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        scripts = StopScripts()
        async with loaded(stand, scripts) as (head, session):
            answer = TurnEnd("Returned text only.", "end_turn")
            session.answers["work"] = answer
            assert await soon(head.turn("work")) == answer
            await stand.clock.advance(3 * IDLE_LOOK)
            assert scripts.calls == []
            assert session.prompts == ["work"]

    asyncio.run(main())


@pytest.mark.parametrize("outcome", ["cancelled", "failed"])
@pytest.mark.parametrize("earlier_end", [False, True], ids=["alone", "pending-end"])
def test_an_unsuccessful_handed_end_preserves_only_an_earlier_mark(
        tmp_path, outcome, earlier_end):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        scripts = StopScripts()
        async with loaded(stand, scripts) as (head, session):
            if earlier_end:
                session.tell(HeadSaid("An earlier self-started turn ended."))
            session.on_turn = lambda _word: session.tell(HeadSaid("Partial text."))
            if outcome == "failed":
                session.answers["work"] = TurnFailed("transient", "no")
                with pytest.raises(TurnFailed):
                    await soon(head.turn("work"))
            else:
                answer = TurnEnd("Returned partial text.", "cancelled")
                session.answers["work"] = answer
                assert await soon(head.turn("work")) == answer

            assert scripts.calls == []
            await stand.clock.advance(3 * IDLE_LOOK)
            expected = [(FOLDER, session.session_id, None)] if earlier_end else []
            assert scripts.calls == expected
            assert session.prompts == ["work"]

    asyncio.run(main())


def test_a_self_started_end_during_script_io_remains_pending(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        scripts = StopScripts(blocked=True)
        async with loaded(stand, scripts) as (_head, session):
            call = (FOLDER, session.session_id, None)
            session.tell(HeadSaid("First self-started end."))
            await stand.clock.advance(IDLE_LOOK)
            await soon(scripts.started.wait())
            session.tell(HeadSaid("Later self-started end."))
            await stand.clock.advance(2 * IDLE_LOOK)
            assert scripts.calls == [call]

            scripts.finish.set()
            await soon(scripts.returned.wait())
            await settle()
            assert scripts.calls == [call]
            await stand.clock.advance(IDLE_LOOK)
            assert scripts.calls == [call, call]
            await stand.clock.advance(2 * IDLE_LOOK)
            assert scripts.calls == [call, call]
            assert session.prompts == []

    asyncio.run(main())


async def queue_turn(head, prompt, tasks):
    queued = asyncio.Event()

    async def send():
        queued.set()
        # The gate admits or queues the turn before the first suspension.
        return await head.turn(prompt)

    task = tasks.create_task(send())
    await soon(queued.wait())
    return task


def test_work_already_queued_goes_before_stop(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        scripts = StopScripts(TEXT)
        async with loaded(stand, scripts) as (head, session):
            holding = "[sakshi]\nHold the gate."
            started = asyncio.Event()
            session.blocked.add(holding)

            def on_turn(word):
                if word == holding:
                    started.set()

            session.on_turn = on_turn

            session.tell(HeadSaid("A Stop mark is pending."))
            head.tell("Hold the gate.")
            await soon(started.wait())
            async with asyncio.TaskGroup() as tasks:
                turn = await queue_turn(head, "queued work", tasks)
                try:
                    await stand.clock.advance(IDLE_LOOK)
                    assert scripts.calls == []
                    assert session.prompts == [holding]
                finally:
                    session.release_turn()
                await soon(turn)
            assert scripts.calls == []
            await stand.clock.advance(IDLE_LOOK)
            assert scripts.calls == [(FOLDER, session.session_id, None)]
            assert session.prompts == [holding, "queued work", SCRIPT_PROMPT]

    asyncio.run(main())


def test_work_queued_during_stop_waits_for_the_script_prompt(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        scripts = StopScripts(TEXT, blocked=True)
        async with loaded(stand, scripts) as (head, session):
            session.tell(HeadSaid("Start the scripts."))
            await stand.clock.advance(IDLE_LOOK)
            await soon(scripts.started.wait())
            async with asyncio.TaskGroup() as tasks:
                turn = await queue_turn(head, "queued work", tasks)
                assert session.prompts == []
                assert not turn.done()
                scripts.finish.set()
                await soon(turn)
            assert session.prompts == [SCRIPT_PROMPT, "queued work"]
            assert scripts.calls == [(FOLDER, session.session_id, None)]

    asyncio.run(main())


def test_compaction_queued_during_stop_waits_for_the_script_prompt(tmp_path):
    async def main():
        folder = folder_of(tmp_path)
        snapshot = written(folder / "snapshot.md")
        address = str(folder)
        stand = Stand(tmp_path, replace(ENTRY, folder=address))
        scripts = StopScripts(TEXT, blocked=True)
        async with loaded(stand, scripts, address) as (head, session):
            head.listen(ContextCycle(address, head=head, entries=stand.entries))

            def on_turn(word):
                if word == COMPACT:
                    session.tell(CompactionCompleted())

            session.on_turn = on_turn
            session.tell(HeadSaid("Start the scripts."))
            await stand.clock.advance(IDLE_LOOK)
            await soon(scripts.started.wait())
            session.tell(HeadSaid(f"COMPACT_READY {snapshot}"))
            assert head.compacting
            assert session.prompts == []

            scripts.finish.set()
            await soon(scripts.returned.wait())
            await settle()
            assert session.prompts == [SCRIPT_PROMPT, COMPACT, RENAME, START]
            assert scripts.calls == [(address, session.session_id, None)]
        assert stand.not_compacted == []

    asyncio.run(main())


def test_high_usage_with_no_compaction_script_sends_no_notice(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        scripts = StopScripts()
        async with loaded(stand, scripts) as (head, session):
            head.listen(ContextCycle(FOLDER, head=head, entries=stand.entries))
            high = ContextFill(70, 100)
            session.tell(high)
            session.tell(HeadSaid("A Stop mark is pending."))
            await stand.clock.advance(3 * IDLE_LOOK)
            assert scripts.calls == [(FOLDER, session.session_id, high)]
            assert session.prompts == []
            assert stand.entry == ENTRY

    asyncio.run(main())


def test_a_script_reply_can_compact_without_triggering_stop_again(tmp_path):
    async def main():
        folder = folder_of(tmp_path)
        snapshot = written(folder / "snapshot.md", (ENTRY.since + WALL) / 2)
        address = str(folder)
        stand = Stand(tmp_path, replace(ENTRY, folder=address))
        notice = "Your context is 70% full. Prepare to compact."
        prompt = f"[sakshi]\n{notice}"
        scripts = StopScripts(notice)
        async with loaded(stand, scripts, address) as (head, session):
            head.listen(ContextCycle(address, head=head, entries=stand.entries))

            def on_turn(word):
                if word == prompt:
                    assert stand.entries.get(address).since == ENTRY.since
                    session.tell(HeadSaid(f"Snapshot written.\nCOMPACT_READY {snapshot}"))
                elif word == COMPACT:
                    session.tell(CompactionCompleted())

            session.on_turn = on_turn
            high = ContextFill(70, 100)
            session.tell(high)
            session.tell(HeadSaid("Start the scripts."))
            await stand.clock.advance(IDLE_LOOK)
            expected_prompts = [prompt, COMPACT, RENAME, START]
            expected_calls = [(address, session.session_id, high)]
            assert session.prompts == expected_prompts
            assert scripts.calls == expected_calls
            await stand.clock.advance(3 * IDLE_LOOK)
            assert session.prompts == expected_prompts
            assert scripts.calls == expected_calls
        assert stand.entries.get(address) == replace(ENTRY, folder=address, since=WALL)
        assert stand.not_compacted == []

    asyncio.run(main())


def test_a_reloaded_session_does_not_inherit_an_old_openings_mark_or_fill(tmp_path):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        scripts = StopScripts()
        async with loaded(stand, scripts) as (head, first):
            old_tell = first.tell
            old_tell(HeadSaid("The first opening ended a turn."))
            old_tell(ContextFill(21, 100))
            first.end()
            await stand.clock.advance(IDLE_LOOK + LOAD_WAIT)
            second = stand.opener.sessions[-1]
            assert second is not first
            assert second.session_id == first.session_id == ENTRY.session
            assert head.held

            await stand.clock.advance(2 * IDLE_LOOK)
            assert scripts.calls == []
            old_tell(HeadSaid("A late end from the first opening."))
            old_tell(ContextFill(42, 100))
            await stand.clock.advance(2 * IDLE_LOOK)
            assert scripts.calls == []
            assert second.prompts == []

            second.tell(HeadSaid("The replacement ended a turn."))
            await stand.clock.advance(2 * IDLE_LOOK)
            assert scripts.calls == [(FOLDER, second.session_id, None)]
            assert second.prompts == []

    asyncio.run(main())


@BOTH
def test_closing_the_gate_cancels_blocked_stop_io(tmp_path, by):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        scripts = StopScripts(TEXT, blocked=True)
        async with loaded(stand, scripts) as (head, session):
            session.tell(HeadSaid("Start the scripts."))
            await stand.clock.advance(IDLE_LOOK)
            await soon(scripts.started.wait())

            await soon(end_of(head, by))
            await soon(scripts.cancelled.wait())
            assert not scripts.returned.is_set()
            assert scripts.calls == [(FOLDER, session.session_id, None)]
            assert session.prompts == []

    asyncio.run(main())


@BOTH
def test_closing_the_gate_discards_a_completed_stop_result(tmp_path, by):
    async def main():
        stand = Stand(tmp_path, ENTRY)
        scripts = StopScripts(TEXT, blocked=True)
        async with loaded(stand, scripts) as (head, session):
            session.tell(HeadSaid("Start the scripts."))
            await stand.clock.advance(IDLE_LOOK)
            await soon(scripts.started.wait())

            armed = asyncio.Event()

            async def close_after_return():
                # Wait directly so the return wakes this closer before the
                # Stop act waiting for the callable's result can resume.
                armed.set()
                await scripts.returned.wait()
                await end_of(head, by)

            closer = asyncio.create_task(close_after_return())
            await soon(armed.wait())
            scripts.finish.set()
            await soon(closer)
            assert scripts.returned.is_set()
            assert not scripts.cancelled.is_set()
            assert scripts.calls == [(FOLDER, session.session_id, None)]
            assert session.prompts == []

    asyncio.run(main())
