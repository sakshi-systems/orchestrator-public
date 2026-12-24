"""The record of what a session said: a reader's place in it, several readers,
the wait for what is not there yet, the record that follows another, and how
many entries a reader will have given once it has given all that stands."""

from __future__ import annotations

import asyncio

from sakshi.session_record import (
    RecordEntry,
    RecordReader,
    SessionRecord,
)
from tests.held_fakes import said, settle, soon


def record_of(*texts: str) -> SessionRecord:
    record = SessionRecord()
    for text in texts:
        record.add(said(text))
    return record


async def read(reader: RecordReader, count: int) -> list[str]:
    """The texts of the reader's next entries."""
    entries = [await soon(reader.next()) for _ in range(count)]
    return [entry.update["content"]["text"] for entry in entries]


async def waits(reader: RecordReader) -> asyncio.Task:
    """The reader's next entry, asked for and not there yet."""
    task = asyncio.create_task(reader.next())
    await settle()
    assert not task.done()
    return task


def test_a_reader_begun_in_the_middle_gets_the_rest_and_what_is_added():
    async def main():
        record = record_of("one", "two", "three")
        reader = record.reader(1)
        assert reader.held == 3
        assert await read(reader, 2) == ["two", "three"]
        record.add(said("four"))
        assert await read(reader, 1) == ["four"]
        assert reader.held == 3
        (await waits(reader)).cancel()

    asyncio.run(main())


def test_readers_at_different_places_do_not_touch_each_other():
    async def main():
        record = record_of("one", "two", "three")
        early, late = record.reader(0), record.reader(2)
        assert await read(early, 1) == ["one"]
        assert await read(late, 1) == ["three"]
        record.add(said("four"))
        assert await read(late, 1) == ["four"]
        assert await read(early, 3) == ["two", "three", "four"]

    asyncio.run(main())


def test_every_reader_that_waits_is_woken():
    async def main():
        record = record_of("one")
        first = await waits(record.reader(1))
        second = await waits(record.reader(1))
        record.add(said("two"))
        assert await soon(first) == RecordEntry(said("two"), None)
        assert await soon(second) == RecordEntry(said("two"), None)

    asyncio.run(main())


def test_a_wait_that_is_cancelled_skips_nothing():
    async def main():
        record = record_of("one")
        reader = record.reader(1)
        waiting = await waits(reader)
        waiting.cancel()
        await settle()
        assert waiting.cancelled()
        record.add(said("two"))
        record.add(said("three"))
        assert await read(reader, 2) == ["two", "three"]

    asyncio.run(main())


def test_a_reader_goes_on_past_the_history_of_the_record_that_follows():
    async def main():
        old = record_of("one", "two", "three")
        behind = old.reader(0)
        assert await read(behind, 1) == ["one"]
        waiting = await waits(old.reader(3))
        new = record_of("replayed one", "replayed two")
        new.end_history()
        old.follow_with(new)
        await settle()
        assert not waiting.done()
        new.add(said("live"))
        assert await read(behind, 3) == ["two", "three", "live"]
        assert (await soon(waiting)).update == said("live")

    asyncio.run(main())


def test_a_reader_tells_how_far_the_record_reaches_now():
    async def main():
        old = record_of("one", "two", "three")
        reader = old.reader(0)
        assert await read(reader, 1) == ["one"]
        assert reader.total() == 3
        old.add(said("four"))
        assert reader.total() == 4
        new = record_of("replayed one", "replayed two")
        new.end_history()
        new.add(said("live"))
        old.follow_with(new)
        assert reader.total() == 5
        assert await read(reader, 4) == ["two", "three", "four", "live"]
        assert reader.total() == 5
        (await waits(reader)).cancel()

    asyncio.run(main())


def test_an_entry_keeps_its_sender():
    async def main():
        record = SessionRecord()
        sender = object()
        record.add(said("from a window"), sender)
        record.add(said("from the agent"))
        reader = record.reader(0)
        assert (await soon(reader.next())).sender is sender
        assert (await soon(reader.next())).sender is None

    asyncio.run(main())
