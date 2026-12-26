"""The look at one repository's memory, and the loop that looks once an hour.

A look reads the record, asks the orchestrator what the closed phases of the
repository's roadmaps take, counts the snapshots of the heads in the repository
itself, lets the function of ``memory_word`` give the next word, writes the
record and only then speaks.  The loop around them holds no rule.  The
orchestrator is an outside command; the call of it, the way to the repository's
heads, the reports to the person and the sleep between two looks are handed in.
"""

from __future__ import annotations

import json
import os
from collections.abc import Awaitable, Callable, Mapping
from functools import partial
from pathlib import Path

from foundation.locator import snapshot_number
from foundation.outside_call import OutsideResult

from .failures import FailureCount, tell, with_written, words_of
from .memory_word import (
    HeadSnapshots,
    RoadmapLines,
    level_of,
    next_word,
    read_said,
    speaks,
    text_of,
    write_said,
)
from .sakshi_settings import PARENT_SESSION_NAMES
from .team_heads import heads_of

#: The seconds from the end of one look to the beginning of the next.
_BETWEEN_LOOKS = 3600
#: The bound of the outside call, in seconds.
_CALL_BOUND = 30
#: What the call is named in a failed look's words.
_CALL_NAME = "orchestrator closed"


def _roadmaps_of(result: OutsideResult) -> tuple[RoadmapLines, ...]:
    """The roadmaps of the answer, read strictly: the value, or a
    ``ValueError`` that says what is wrong.  Standard error is never read as
    part of an answer, and a field that is not asked for is not looked at."""
    if result.status != 0:
        raise ValueError(f"ended with status {result.status}")
    try:
        answer = json.loads(result.output.decode("utf-8"))
    except (ValueError, RecursionError) as error:
        raise ValueError(f"the answer is no JSON: {error}") from error
    if not isinstance(answer, dict):
        raise ValueError("the answer is no object")
    entries = answer.get("roadmaps")
    if not isinstance(entries, list):
        raise ValueError("the roadmaps are no list")
    roadmaps = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("an entry of the roadmaps is no object")
        roadmap = entry.get("roadmap")
        if not isinstance(roadmap, str):
            raise ValueError("an entry's roadmap is no string")
        lines = entry.get("lines")
        # ``bool`` is an ``int`` too, and no number of lines.
        if type(lines) is not int:
            raise ValueError("an entry's lines are no whole number")
        roadmaps.append(RoadmapLines(roadmap, lines))
    return tuple(roadmaps)


def _snapshots_of(repository: Path) -> tuple[HeadSnapshots, ...]:
    """The snapshots of each head of the repository, by owner and number.  A
    head's folder that stands and cannot be listed is raised."""
    counts = []
    for head in heads_of(repository).heads:
        folder = (repository / ".ai-factory" / "architects"
                  / head.owner / head.number)
        # ``Path.glob`` would give nothing for a folder that may not be read.
        try:
            names = os.listdir(folder)
        except (FileNotFoundError, NotADirectoryError):
            names = []
        counts.append(HeadSnapshots(
            head.owner, head.number,
            sum(1 for name in names if snapshot_number(name) is not None)))
    return tuple(counts)


class _CallFailed(Exception):
    """A call that gave no answer, in words that begin with its name."""


class MemoryLook:
    """The look at the memory of one repository.

    What he has said of it is in its record, read anew at every look.  In
    memory stays how many looks running went wrong."""

    def __init__(self, *, repository: Path, records: Path,
                 call: Callable[..., Awaitable[OutsideResult]],
                 tell_heads: Callable[[Path, str], bool],
                 report_time: Callable[[Path], None],
                 report_not_looked_at: Callable[[Path], None],
                 sleep: Callable[[float], Awaitable[None]],
                 parent_environment: Mapping[str, str]) -> None:
        self._repository = repository
        self._records = records
        self._call = call
        self._tell_heads = tell_heads
        self._report_time = report_time
        self._report_not_looked_at = report_not_looked_at
        self._sleep = sleep
        self._environment = {
            name: value for name, value in parent_environment.items()
            if name not in PARENT_SESSION_NAMES
        }
        self._failures = FailureCount()
        self._unsent = f"Memory: the report was not sent: {repository}"

    async def run(self) -> None:
        """Look at once and then again after each sleep, until cancelled."""
        while True:
            try:
                await self._look()
            except Exception as error:
                await self._failures.failed(
                    f"Memory not looked at: {self._repository}: "
                    f"{words_of(error)}",
                    partial(self._report_not_looked_at, self._repository),
                    self._unsent)
            else:
                self._failures.went_right()
            await self._sleep(_BETWEEN_LOOKS)

    async def _look(self) -> None:
        """One look.  The record is written before he speaks, so that a death
        in between costs a message and never sends one twice."""
        said = read_said(self._records, self._repository)
        roadmaps = await self._closed()
        heads = _snapshots_of(self._repository)
        following = next_word(said, level_of(roadmaps, heads))
        if following is not said:
            write_said(self._records, self._repository, following)
        if not speaks(said, following):
            return
        if not self._tell_heads(
                self._repository,
                text_of(self._repository, roadmaps, heads, following)):
            await tell(partial(self._report_time, self._repository),
                       self._unsent)

    async def _closed(self) -> tuple[RoadmapLines, ...]:
        """What the orchestrator says of the closed phases.  A call that
        fails is raised under its name."""
        try:
            result = await self._call(
                ["orchestrator", "closed", "--project-dir",
                 str(self._repository)],
                cwd=self._repository,
                environment=dict(self._environment),
                bound=_CALL_BOUND)
        except Exception as error:
            raise _CallFailed(f"{_CALL_NAME}: {words_of(error)}") from error
        try:
            return _roadmaps_of(result)
        except ValueError as error:
            raise _CallFailed(with_written(
                f"{_CALL_NAME}: {words_of(error)}", result.errors)) from error
