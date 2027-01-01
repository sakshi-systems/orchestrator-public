"""The look at the letters that wait for heads with no agent: every so often the
queue of one runtime is read, and a head with no agent is loaded once for a new
letter to its session.

The queue, the heads, the report to the person and the sleep between two looks
are handed in, and no runtime is named here.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from typing import Protocol

from .failures import say, tell, words_of
from .held_runtime import LetterQueueProtocol


class IdleHeadsProtocol(Protocol):
    """The heads as the look asks them."""

    def unloaded(self, runtime: str) -> Mapping[str, str]:
        """The listed heads of the runtime that have no agent and no load under
        way: each one's session with its folder."""
        ...

    def begin_load(self, folder: str) -> None:
        """Begin a load of that head and return at once."""
        ...


class LetterLook:
    """The look at the queue of ``runtime``.

    In memory alone stay the ids the last successful read gave, so that one
    letter loads a head once, and whether a fault has been told: only the first
    since Sakshi's start is."""

    def __init__(self, *, queue: LetterQueueProtocol, runtime: str,
                 heads: IdleHeadsProtocol,
                 report: Callable[[], None],
                 interval: float,
                 sleep: Callable[[float], Awaitable[None]]) -> None:
        self._queue = queue
        self._runtime = runtime
        self._heads = heads
        self._report = report
        self._interval = interval
        self._sleep = sleep
        self._seen: set[str] = set()
        self._told = False

    async def run(self) -> None:
        """Look after each sleep, until cancelled."""
        while True:
            await self._sleep(self._interval)
            try:
                await self._look()
            except Exception as error:
                await self._fault(error)

    async def _look(self) -> None:
        """Load each head with no agent that a new letter waits for.  With no
        such head the queue is not read."""
        # Asked before the read, so a head whose load is under way now is not
        # loaded again for a letter seen by this read.
        unloaded = self._heads.unloaded(self._runtime)
        if not unloaded:
            return
        letters = await asyncio.to_thread(self._queue.read)
        new = {letter.session for letter in letters
               if letter.id not in self._seen}
        self._seen = {letter.id for letter in letters}
        for session, folder in unloaded.items():
            if session in new:
                self._heads.begin_load(folder)

    async def _fault(self, error: Exception) -> None:
        """Say and tell the first fault."""
        if self._told:
            return
        # Before the send, which can hang.
        self._told = True
        say(f"{self._queue.name} cannot be read: {self._queue.path}: "
            f"{words_of(error)}")
        await tell(self._report, f"{self._queue.name}: the report was not sent")
