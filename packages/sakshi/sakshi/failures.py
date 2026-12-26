"""The count of failures running: which of them are said in the log, and when
the person is told.

The first of a row and the third are said, the third is told to the person as
well, and nothing more is said or told until something goes right.  What
failed and how it is told are the caller's: the line of the log and the report
are handed in.
"""

from __future__ import annotations

import asyncio
import contextlib
import sys
from collections.abc import Callable

#: How many failures running are told to the person.
_TOLD_AFTER = 3


def words_of(error: Exception) -> str:
    """What an error says, or its type's name where it says nothing."""
    return str(error) or type(error).__name__


def with_written(words: str, written: bytes) -> str:
    """``words``, and after them what a command wrote, where it wrote any."""
    more = written.decode("utf-8", "replace").strip()
    return f"{words}: {more}" if more else words


def say(line: str) -> None:
    """Print one line into the log.  A log that cannot be written ends
    nothing."""
    with contextlib.suppress(Exception):
        print(line, file=sys.stderr, flush=True)


async def tell(report: Callable[[], None], unsent: str) -> None:
    """Send one report.  One that cannot be sent is logged alone, under the
    words of ``unsent``."""
    try:
        # The send blocks, and the loop's thread is the whole process's.
        await asyncio.to_thread(report)
    except Exception as error:
        say(f"{unsent}: {words_of(error)}")


class FailureCount:
    """How many times running something has failed."""

    def __init__(self) -> None:
        self._running = 0

    def went_right(self) -> None:
        """End the row of failures."""
        self._running = 0

    async def failed(self, line: str, report: Callable[[], None],
                     unsent: str) -> None:
        """Count one more failure.  The first of a row and the one that is
        told are said in the log by ``line``, and the person is told once by
        ``report``."""
        self._running += 1
        if self._running not in (1, _TOLD_AFTER):
            return
        say(line)
        if self._running == _TOLD_AFTER:
            await tell(report, unsent)
