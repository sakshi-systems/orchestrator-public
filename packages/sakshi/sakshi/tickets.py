"""The look at one project's tickets, and the loop that looks once a minute.

A look reads the project's record, asks GitHub or the orchestrator's launcher
for what the record's state needs, lets the function of ``ticket_state``
decide, writes the record and only then does the act.  Which mentions stand is
``ticket_mentions``'s, but for the right to write, which is asked here.  The
loop around them holds no rule.  ``gh`` and the launcher are outside
commands; the call of them, the maker of a fresh start's id, the reports to
the person and the sleep between two looks are handed in.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import sys
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import NamedTuple, TypeVar

from foundation.outside_call import OutsideResult

from .sakshi_settings import PARENT_SESSION_NAMES
from .ticket_mentions import Mention, TicketTexts, standing_mentions, texts_of
from .ticket_state import (
    Act,
    MentionedTicket,
    ProjectRecord,
    ProjectState,
    SeenFree,
    SeenWaiting,
    SeenWorking,
    StartWord,
    next_step,
    read_record,
    write_record,
)

#: The seconds from the end of one look to the beginning of the next.
_BETWEEN_LOOKS = 60
#: The bound of each outside call, in seconds.
_CALL_BOUND = 30
#: How many wrong looks running are told to the person.
_TOLD_AFTER = 3
#: The launcher's status for trees that a run holds.
_TREES_HELD = 3


#: What ``gh`` prints for a login: one line of a login's characters.
_LOGIN = re.compile(rb"[A-Za-z0-9_-]+")
#: What ``gh`` prints for a permission: one word.
_ONE_WORD = re.compile(rb"\S+\n?")
#: Whether a ticket is open, asked by its number.
_STATE_QUERY = (
    "query($owner:String!,$name:String!,$number:Int!)"
    "{repository(owner:$owner,name:$name){issue(number:$number){state}}}")
#: The reaction 👀 on a ticket or a comment, by its id.
_REACTION_MUTATION = (
    "mutation($subject:ID!){addReaction(input:{subjectId:$subject,"
    "content:EYES}){reaction{content}}}")

_Answer = TypeVar("_Answer")


# The answers of the outside calls, each read strictly: the value, or a
# ``ValueError`` that says what is wrong.  Standard error is never read as
# part of an answer.


def _output_of(result: OutsideResult) -> bytes:
    """The output of a command that ended with status 0."""
    if result.status != 0:
        raise ValueError(f"ended with status {result.status}")
    return result.output


def _json_of(output: bytes) -> object:
    try:
        return json.loads(output.decode("utf-8"))
    except (ValueError, RecursionError) as error:
        raise ValueError(f"the answer is no JSON: {error}") from error


def _json_or_none(output: bytes) -> object:
    """The parsed output, or ``None`` where it is no JSON: for a call whose
    status may say more of a failure than its output does."""
    try:
        return _json_of(output)
    except ValueError:
        return None


def _login_of(result: OutsideResult) -> str:
    login = _output_of(result).removesuffix(b"\n")
    if not _LOGIN.fullmatch(login):
        raise ValueError("the answer is no login")
    return login.decode("ascii")


def _numbers_of(result: OutsideResult) -> list[int]:
    """The numbers of the listed tickets.  One bad entry fails the whole
    list."""
    entries = _json_of(_output_of(result))
    if not isinstance(entries, list):
        raise ValueError("the list is no JSON list")
    numbers = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("an entry of the list is no object")
        number = entry.get("number")
        # ``bool`` is an ``int`` too, and no ticket's number.
        if type(number) is not int:
            raise ValueError("an entry's number is no whole number")
        numbers.append(number)
    return numbers


def _ticket_texts_of(result: OutsideResult) -> TicketTexts:
    return texts_of(_output_of(result))


def _may_write_of(result: OutsideResult) -> bool:
    """Whether the permission ``gh`` printed lets its holder write.  A login
    GitHub does not know may not; ``gh`` shows one by status 1 and the
    error's own object."""
    if result.status == 1:
        answer = _json_or_none(result.output)
        if isinstance(answer, dict) and answer.get("status") == "404":
            message = answer.get("message")
            if isinstance(message, str) and message.endswith(" is not a user"):
                return False
        raise ValueError(f"ended with status {result.status}")
    output = _output_of(result)
    if not _ONE_WORD.fullmatch(output):
        raise ValueError("the permission is not one word")
    return output.removesuffix(b"\n") in (b"admin", b"write")


def _is_open_of(result: OutsideResult) -> bool:
    """Whether the ticket is open.  One that does not exist is not: ``gh``
    ends with status 1 then and prints the answer all the same."""
    if result.status not in (0, 1):
        raise ValueError(f"ended with status {result.status}")
    answer = _json_or_none(result.output)
    data = answer.get("data") if isinstance(answer, dict) else None
    repository = data.get("repository") if isinstance(data, dict) else None
    if isinstance(repository, dict) and "issue" in repository:
        issue = repository["issue"]
        if result.status == 0:
            if "errors" not in answer and isinstance(issue, dict):
                if issue.get("state") == "OPEN":
                    return True
                if issue.get("state") == "CLOSED":
                    return False
        elif issue is None and _is_no_such_issue(answer.get("errors")):
            return False
    if result.status == 1:
        raise ValueError(f"ended with status {result.status}")
    raise ValueError("the answer gives no state of the ticket")


def _is_no_such_issue(errors: object) -> bool:
    """Whether the errors say that there is no such ticket, and nothing
    else."""
    return isinstance(errors, list) and bool(errors) and all(
        isinstance(error, dict) and error.get("type") == "NOT_FOUND"
        and error.get("path") == ["repository", "issue"]
        for error in errors)


def _word_of(result: OutsideResult) -> StartWord:
    output = _output_of(result)
    for word in StartWord:
        if output == f"{word}\n".encode("ascii"):
            return word
    raise ValueError("the answer is no word on a start")


def _words_of(error: Exception) -> str:
    """What an error says, or its type's name where it says nothing."""
    return str(error) or type(error).__name__


def _with_written(words: str, written: bytes) -> str:
    """``words``, and after them what a command wrote, where it wrote any."""
    more = written.decode("utf-8", "replace").strip()
    return f"{words}: {more}" if more else words


def _say(line: str) -> None:
    """Print one line into the log.  A log that cannot be written ends
    nothing."""
    with contextlib.suppress(Exception):
        print(line, file=sys.stderr, flush=True)


class _Wrong(NamedTuple):
    """A look that did not go right: its words, and for a refused start the
    ticket's number."""

    words: str
    number: int | None = None


class _CallFailed(Exception):
    """A call that gave no answer, in words that begin with its name."""


class TicketLook:
    """The look at the tickets of one project.

    What he has given the project is in its record, read anew at every look.
    In memory stay his login and how many looks running went wrong."""

    def __init__(self, *, checkout: Path, roadmap: str, records: Path,
                 call: Callable[..., Awaitable[OutsideResult]],
                 fresh_start: Callable[[], str],
                 report_not_looked_at: Callable[[Path], None],
                 report_not_started: Callable[[Path, int], None],
                 report_stopped: Callable[[Path, int], None],
                 sleep: Callable[[float], Awaitable[None]],
                 parent_environment: Mapping[str, str]) -> None:
        self._checkout = checkout
        self._roadmap = roadmap
        self._records = records
        self._call = call
        self._fresh_start = fresh_start
        self._report_not_looked_at = report_not_looked_at
        self._report_not_started = report_not_started
        self._report_stopped = report_stopped
        self._sleep = sleep
        self._environment = {
            name: value for name, value in parent_environment.items()
            if name not in PARENT_SESSION_NAMES
        }
        self._login: str | None = None
        self._wrong_running = 0

    async def run(self) -> None:
        """Look at once and then again after each sleep, until cancelled."""
        while True:
            await self._count(await self._look())
            await self._sleep(_BETWEEN_LOOKS)

    async def _look(self) -> _Wrong | None:
        """One look: ``None`` where it went right."""
        try:
            return await self._move()
        except Exception as error:
            # His login is asked anew after a look that failed.
            self._login = None
            return _Wrong(_words_of(error))

    async def _move(self) -> _Wrong | None:
        """Make at most one move of the project: what was seen decides it,
        and the record is written before the act."""
        record = read_record(self._records, self._checkout)
        seen, mentions = await self._see(record)
        moved, act = next_step(record, seen, self._fresh_start())
        if moved != record:
            write_record(self._records, self._checkout, moved)
        wrong = None
        if act is Act.START:
            wrong = await self._start(moved)
        elif act is Act.TELL_FAILED:
            await self._tell(self._report_stopped, moved.ticket)
        if moved != record:
            # A free project holds no ticket, so the one it had is named.
            held = record if moved.state is ProjectState.FREE else moved
            _say(f"Project moved: {self._checkout} #{held.ticket}, "
                 f"start {held.start}: {record.state} -> {moved.state}")
        if act is Act.START:
            # A start made again has seen no mentions, so it sets none.
            await self._react(moved.ticket, mentions.get(moved.ticket, ()))
        return wrong

    async def _see(self, record: ProjectRecord) -> tuple[
            SeenFree | SeenWorking | SeenWaiting,
            Mapping[int, tuple[Mention, ...]]]:
        """What the record's state needs, and the standing mentions by
        ticket number."""
        match record.state:
            case ProjectState.FREE:
                return await self._see_free(record)
            case ProjectState.WORKING:
                return await self._see_working(record), {}
            case ProjectState.WAITING:
                return await self._see_waiting(record)

    async def _see_free(self, record: ProjectRecord) -> tuple[
            SeenFree, Mapping[int, tuple[Mention, ...]]]:
        login = await self._his_login()
        numbers = await self._gh(
            "gh issue list",
            ["issue", "list", "--mention", login, "--state", "open",
             "--limit", "1000", "--json", "number"], _numbers_of)
        may_write: dict[str, bool] = {}
        tickets = []
        mentions = {}
        for number in numbers:
            standing = await self._standing(record, number, login, may_write)
            if not standing:
                continue
            moments = [mention.moment for mention in standing]
            tickets.append(
                MentionedTicket(number, min(moments), max(moments)))
            mentions[number] = standing
        return SeenFree(tuple(tickets)), mentions

    async def _see_working(self, record: ProjectRecord) -> SeenWorking:
        word = await self._ask(
            "orchestrator-launch status",
            ["orchestrator-launch", "status", record.start], _word_of,
            dict(self._environment))
        if word is not StartWord.UNKNOWN:
            return SeenWorking(word)
        return SeenWorking(word, await self._is_open(record.ticket))

    async def _see_waiting(self, record: ProjectRecord) -> tuple[
            SeenWaiting, Mapping[int, tuple[Mention, ...]]]:
        number = record.ticket
        if not await self._is_open(number):
            return SeenWaiting(is_open=False), {}
        login = await self._his_login()
        standing = await self._standing(record, number, login, {})
        latest = max((mention.moment for mention in standing), default=None)
        return SeenWaiting(is_open=True, latest=latest), {number: standing}

    async def _his_login(self) -> str:
        if self._login is None:
            self._login = await self._gh(
                "gh api user", ["api", "user", "--jq", ".login"], _login_of)
        return self._login

    async def _is_open(self, number: int) -> bool:
        return await self._gh(
            f"whether #{number} is open",
            ["api", "graphql", "-F", "owner={owner}", "-F", "name={repo}",
             "-F", f"number={number}", "-f", f"query={_STATE_QUERY}"],
            _is_open_of)

    async def _standing(self, record: ProjectRecord, number: int, login: str,
                        may_write: dict[str, bool]) -> tuple[Mention, ...]:
        """The mentions that stand in a ticket, of those who may write."""
        texts = await self._gh(
            f"gh issue view {number}",
            ["issue", "view", str(number), "--json",
             "number,id,author,body,createdAt,comments"], _ticket_texts_of)
        standing = []
        for mention in standing_mentions(texts, login,
                                         record.taken.get(number)):
            if await self._may_write(mention.writer, may_write):
                standing.append(mention)
        return tuple(standing)

    async def _may_write(self, writer: str,
                         may_write: dict[str, bool]) -> bool:
        """Whether a writer may write to the repository, asked once for each
        writer of those in ``may_write``, which lives for one look."""
        # ``app/<slug>`` is a program, which may not write.  Its slash would
        # make another path, whose 404 would fail every look.
        if writer.startswith("app/"):
            return False
        if writer not in may_write:
            may_write[writer] = await self._gh(
                f"the right to write of {writer}",
                ["api",
                 f"repos/{{owner}}/{{repo}}/collaborators/{writer}/permission",
                 "--jq", ".permission"], _may_write_of)
        return may_write[writer]

    async def _gh(self, name: str, arguments: Sequence[str],
                  answer: Callable[[OutsideResult], _Answer]) -> _Answer:
        return await self._ask(
            name, ["gh", *arguments], answer,
            {**self._environment, "GH_PROMPT_DISABLED": "1"})

    async def _ask(self, name: str, argv: Sequence[str],
                   answer: Callable[[OutsideResult], _Answer],
                   environment: Mapping[str, str]) -> _Answer:
        """Make one call and read its answer.  A call that fails is raised
        under ``name``."""
        try:
            result = await self._call(
                argv, cwd=self._checkout, environment=environment,
                bound=_CALL_BOUND)
        except Exception as error:
            raise _CallFailed(f"{name}: {_words_of(error)}") from error
        try:
            return answer(result)
        except ValueError as error:
            raise _CallFailed(_with_written(
                f"{name}: {_words_of(error)}", result.errors)) from error

    async def _start(self, record: ProjectRecord) -> _Wrong | None:
        """Make the start the record tells of.  A refused one is a look that
        went wrong, and the record stays as written."""
        from_start = ["--from-start"] if record.from_start else []
        try:
            started = await self._call(
                ["orchestrator-launch", "run", "ticket", str(self._checkout),
                 "--invocation-id", record.start, *from_start,
                 "--arg", f"roadmap={self._roadmap}",
                 "--arg", f"target=issue-{record.ticket}"],
                cwd=self._checkout,
                # The run inherits this, so nothing of the look's own is in it.
                environment=dict(self._environment),
                bound=_CALL_BOUND)
        except Exception as error:
            return _Wrong(_words_of(error), record.ticket)
        if started.status == _TREES_HELD:
            # Not said: it can come every minute for as long as a run lives.
            return None
        if started.status != 0:
            return _Wrong(_with_written(
                f"orchestrator-launch ended with status {started.status}",
                started.errors), record.ticket)
        line = (f"Ticket started: {self._checkout} #{record.ticket}, "
                f"start {record.start}")
        _say(_with_written(_with_written(line, started.output), started.errors))
        return None

    async def _react(self, number: int,
                     mentions: Sequence[Mention]) -> None:
        """Set 👀 on each mention taken.  One that cannot be set is logged
        alone, and the next is tried."""
        for mention in mentions:
            try:
                await self._gh(
                    f"the reaction on #{number}",
                    ["api", "graphql", "-f", f"subject={mention.id}",
                     "-f", f"query={_REACTION_MUTATION}"], _output_of)
            except Exception as error:
                _say(f"Tickets: the reaction was not set: {self._checkout}: "
                     f"{_words_of(error)}")

    async def _count(self, wrong: _Wrong | None) -> None:
        """Count the wrong looks running.  The first of a row and the one that
        is told are said in the log, and the person is told once, until a look
        goes right again."""
        if wrong is None:
            self._wrong_running = 0
            return
        self._wrong_running += 1
        if self._wrong_running not in (1, _TOLD_AFTER):
            return
        if wrong.number is None:
            _say(f"Tickets not looked at: {self._checkout}: {wrong.words}")
        else:
            _say(f"Ticket not started: {self._checkout} #{wrong.number}: "
                 f"{wrong.words}")
        if self._wrong_running != _TOLD_AFTER:
            return
        if wrong.number is None:
            await self._tell(self._report_not_looked_at)
        else:
            await self._tell(self._report_not_started, wrong.number)

    async def _tell(self, report: Callable[..., None],
                    *arguments: object) -> None:
        """Send one report about the project.  One that cannot be sent is
        logged alone."""
        try:
            # The send blocks, and the loop's thread is the whole process's.
            await asyncio.to_thread(report, self._checkout, *arguments)
        except Exception as error:
            _say(f"Tickets: the report was not sent: {self._checkout}: "
                 f"{_words_of(error)}")
