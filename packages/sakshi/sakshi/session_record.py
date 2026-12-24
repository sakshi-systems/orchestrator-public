"""One record of what a head's session said, for one opening of its agent.

The record is only added to, and nothing is ever taken from its front.  A
reader is a place in it, so any number of readers follow one record without
touching each other.  Where another opening's record has taken its place, a
reader goes on in that one.

It is used on the loop's thread alone and has no lock.  Standard library only;
imports nothing of the package.
"""

from __future__ import annotations

import asyncio
from typing import NamedTuple


class RecordEntry(NamedTuple):
    """One update and who sent it: ``sender`` is ``None`` for what the agent
    said and for what Sakshi sent."""

    update: dict
    sender: object | None


class SessionRecord:
    """What one session said since its agent was opened, the replayed history
    first."""

    def __init__(self) -> None:
        self._entries: list[RecordEntry] = []
        # The length at which the history ended, once that is told.
        self._history_end: int | None = None
        # The record that has taken this one's place.
        self._following: SessionRecord | None = None
        self._changed = asyncio.Event()

    def add(self, update: dict, sender: object | None = None) -> None:
        """Append an update and wake the readers that wait."""
        self._entries.append(RecordEntry(update, sender))
        self._wake()

    def end_history(self) -> None:
        """Keep the present length as the place where the history ends.  Told
        once."""
        self._history_end = len(self._entries)

    def follow_with(self, record: SessionRecord) -> None:
        """Say which record has taken this one's place and wake the readers
        that wait.  The record given has had its history's end told."""
        self._following = record
        self._wake()

    def reader(self, place: int) -> RecordReader:
        """A reader whose next entry is the one at ``place``."""
        return RecordReader(self, place)

    def _wake(self) -> None:
        # Set and cleared at once, this wakes everyone who waits now and nobody
        # later.  No wake is lost: a reader awaits nothing between its look at
        # the record and its wait.
        self._changed.set()
        self._changed.clear()


class RecordReader:
    """A place in a record, moved on by each entry it gives."""

    def __init__(self, record: SessionRecord, place: int) -> None:
        self._record = record
        self._place = place
        # How many entries this reader has given.
        self._given = 0
        #: The length the record had when this reader was made.
        self.held: int = len(record._entries)

    async def next(self) -> RecordEntry:
        """Give the entry at this place and move on, waiting where there is
        none yet.

        At the end of a record that another has followed, the reader goes on in
        that one from the end of its history, whose replay it leaves out.  A
        cancelled call skips nothing.
        """
        while True:
            record = self._record
            if self._place < len(record._entries):
                entry = record._entries[self._place]
                self._place += 1
                self._given += 1
                return entry
            if record._following is not None:
                self._record = record._following
                self._place = self._record._history_end
                continue
            await record._changed.wait()

    def total(self) -> int:
        """How many entries this reader will have given once it has given all
        that stands now, those already given included.

        It is for a caller that has to know when what stood at one moment is
        behind it: once it has passed on that many entries, it has passed on
        everything that stood at this call.  A record that has followed counts
        from the end of its history, as ``next`` reads it.  This moves nothing.
        """
        total = self._given + len(self._record._entries) - self._place
        record = self._record._following
        while record is not None:
            total += len(record._entries) - record._history_end
            record = record._following
        return total
