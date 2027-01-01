"""One held head's life above the port of one agent with one session: a gate,
the load, a turn, the owed start, the text a load may say, the compaction,
``release``, ``stop`` and the retry of a close that failed.

Everything that uses the head's agent, a load, a turn, a change, a text the
head is told, a compaction and the start after a compaction Sakshi did not
send, is an act of the gate. Acts run one at a time
in the order they were called, except a load the head queues by itself, after
an agent's end or a retried close, which goes in front of every waiting act,
and a compaction and that start, each of which goes in front of every other
one.
Each runs in a task the head owns, so a caller that is cancelled neither cuts
a running act nor lets the next one in beside it.  ``release`` and ``stop``
end the agent's use and do not queue.  A close that failed is tried again
outside the gate until it succeeds, and nothing is opened before that.

Before each opening of a runtime whose sessions are given Sakshi's tools, the
head asks for what that opening is handed, passes it on and reads nothing in
it.  It takes it back once no agent of the opening is left.  One value is kept,
since nothing is opened while a close that failed stands.

At each opening the head writes its session's address, before anything is said
to that session.  A write that fails is one line on standard error and ends
nothing.

A turn may carry its sender, and the sender's cancel does not queue either.  It
takes out that sender's turn that was not handed over yet, or stops the one
that runs, and reaches neither Sakshi's own turns nor another sender's.  It
also stops the running turn of a letter.

A letter, a head's or a run's, is an act too, admitted by a call that waits for
nothing.  It is handed over as one turn with no sender and is never sent again.
Where a change of the head is overdue, the change goes in front of what waits
and the letter directly behind it.  Whoever admits a letter may give it a wait
for its handing over, a future that ends well once the port is given the prompt
and otherwise with the act's failure or ``NotHeld``.

The head hears the events of the agent that stands: a completed compaction,
whoever sent it, is written to the head's entry, and one Sakshi did not send
also makes a start owed, which an act of its own sends. The listener, where
there is one, receives what the agent said at the end of a turn. The head
keeps the latest fill for the current opening and hands it to a pending Stop
act when the idle look admits it.

The head keeps one record of what its session said since its agent was opened:
the replayed history, then the live stream, and each prompt handed over, which
the head writes in itself, since the agent sends none of it back, and which
stands there with its sender.  It gives readers of that record, and a reader
asked of a head with no agent loads it.  An opening fills a record of its own,
which takes the place of the one before once its agent stands.  The head is
also asked to stand: that waits for a load under way, or begins one where there
is none, and fails with what that load failed with.

An agent can end by itself.  A look at an idle agent, a turn lost with the
connection closed, the gate about to begin an act that is no load, a turn asked
for, a reader asked for and a head asked to stand all see that, and each sight
queues a load naming the ended agent; the first such load to run closes it and
opens the session again, and any other finds it gone and does nothing.  An agent
opened after an end that ends again too soon after its load is given up:
closed, reported and not opened again.

Nothing of the client library, of Sakshi's root, of the alerts or of an engine
is imported.
"""

from __future__ import annotations

import asyncio
import sys
from collections import deque
from collections.abc import Awaitable, Callable, Coroutine, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from functools import partial
from typing import NamedTuple, NoReturn, Protocol

from foundation.locator import HeadIdentity, identity_of_folder

from .agent_opener import AgentOpenerProtocol
from .agent_session import (
    CANCELLED,
    NOT_HELD_CLAUSES,
    AgentFailure,
    AgentSessionProtocol,
    CompactionCompleted,
    ContextFill,
    HeadSaid,
    HeldBounds,
    HoldReason,
    SessionEvent,
    TurnEnd,
    TurnFailed,
    TurnLost,
)
from .head_address import HeadAddress, session_name
from .head_letter import FIXED_LINE
from .held_list import HeldEntry, HeldList
from .held_runtime import HeldRuntimeProtocol
from .sakshi_settings import PARENT_SESSION_NAMES
from .session_record import RecordReader, SessionRecord
from .team_record import head_sentence
from .tool_parts import TOOLS_HOST, GivenTools

#: The command that compacts a session's context, sent bare.
_COMPACT = "/compact"


class HeldWish(NamedTuple):
    """What a command was given and nothing else: ``None`` where it gave no
    value, and ``new`` true where a new session is asked for.

    A wish ``only_unlisted`` is laid over nothing where the folder has an entry
    by the time it is judged, and the entry then stands as it is."""

    runtime: str | None
    model: str | None
    effort: str | None
    session: str | None
    new: bool
    only_unlisted: bool = False


class WishLacks(StrEnum):
    """What a wish can lack to be laid over the head's entry, or over none."""

    RUNTIME_MODEL_AND_EFFORT = "runtime-model-and-effort"
    SESSION = "session"


class WishRefused(Exception):
    """A wish that lacks something for the entry its load found."""

    def __init__(self, lacks: WishLacks) -> None:
        self.lacks = lacks
        super().__init__(f"the wish lacks: {lacks}")


def lacking(wish: HeldWish, entry: HeldEntry | None) -> WishLacks | None:
    """The first thing the wish lacks for this entry, or none.

    With no entry the wish has to give the runtime, the model and the effort.
    Another runtime than the entry's wants a model and an effort of its own, and
    then a session or a new one, since a session belongs to its runtime."""
    if entry is not None and wish.only_unlisted:
        return None
    if entry is None:
        if None in (wish.runtime, wish.model, wish.effort):
            return WishLacks.RUNTIME_MODEL_AND_EFFORT
        return None
    if wish.runtime is None or wish.runtime == entry.runtime:
        return None
    if wish.model is None or wish.effort is None:
        return WishLacks.RUNTIME_MODEL_AND_EFFORT
    if wish.session is None and not wish.new:
        return WishLacks.SESSION
    return None


class HeadListenerProtocol(Protocol):
    """Who is told what a head says."""

    def said(self, text: str) -> None:
        """Take the text of the last message of a turn of the head's standing
        agent.  Called on the loop's thread."""


class StopScriptsProtocol(Protocol):
    """Run the Stop scripts for an opening of a held head."""

    async def __call__(self, folder: str, session_id: str,
                       fill: ContextFill | None) -> str | None:
        """Return the combined output before prefixing, or None for silence."""


class PromptScriptsProtocol(Protocol):
    """Run the scripts for a window prompt handed to a held head."""

    async def __call__(self, folder: str, session_id: str,
                       prompt: str) -> None:
        """Run the scripts for the original text of the prompt."""


class ToolsGiverProtocol(Protocol):
    """Gives each opening of a held head what reaches Sakshi's tools."""

    def give(self, folder: str) -> GivenTools:
        """What one opening of the head of this folder is handed."""

    def take_back(self, given: GivenTools) -> None:
        """Take back what was given, once no agent of its opening is left."""


class ClosedBy(StrEnum):
    """Which of the two closed a head's gate."""

    STOP = "stop"
    RELEASE = "release"


class GateClosed(Exception):
    """An act that found the gate closed, or that the closing cut."""

    def __init__(self, by: ClosedBy) -> None:
        self.by = by
        super().__init__(f"the head's gate is closed by a {by}")


class NotHeld(Exception):
    """A turn that found no agent standing."""


class _AfterClose(StrEnum):
    """What follows once a close that failed has succeeded."""

    LOAD = "load"
    LOAD_AFTER_END = "load-after-end"
    NOTHING = "nothing"


def agent_environment(parent: Mapping[str, str], address: str,
                      runtime: HeldRuntimeProtocol) -> dict[str, str]:
    """The environment a head's agent starts under: the parent's less the
    parent session's messaging and identity and less any name the client
    library refuses to pass, with the head's address set over whatever the
    parent held.  ``NO_PROXY`` and ``no_proxy`` hold one value, what either
    held with the tools' address added, so that a runtime behind a proxy finds
    the heads' tools.  What the runtime adds and drops is laid over the rest."""
    environment = {
        name: value for name, value in parent.items()
        if name not in PARENT_SESSION_NAMES and _passable(name)
    }
    environment["SAKSHI_HEAD"] = address
    environment["NO_PROXY"] = environment["no_proxy"] = _unproxied(parent)
    return runtime.environment(environment)


def _passable(name: str) -> bool:
    """Whether the client library takes a name of the agent's environment."""
    return (bool(name) and not name.startswith("-") and "=" not in name
            and not any(character.isspace() for character in name))


def _unproxied(parent: Mapping[str, str]) -> str:
    """The hosts an agent reaches past any proxy: those of the parent's
    ``NO_PROXY``, then of its ``no_proxy``, then the tools' address, each once.

    A ``*`` stands alone: it holds the address already, and some clients,
    Python's own among them, take it only where nothing stands beside it."""
    listed = ",".join((parent.get("NO_PROXY", ""), parent.get("no_proxy", ""),
                       TOOLS_HOST))
    entries = dict.fromkeys(
        entry for entry in map(str.strip, listed.split(",")) if entry)
    return "*" if "*" in entries else ",".join(entries)


class _Under(NamedTuple):
    """What an agent is opened under; a ``session`` of ``None`` is one not yet
    begun."""

    runtime: str
    model: str
    effort: str
    session: str | None


def _laid_over(wish: HeldWish | None, entry: HeldEntry | None) -> _Under:
    """A wish laid over an entry, or over none: a value not given stands as the
    entry has it."""
    runtime = model = effort = session = None
    if entry is not None:
        runtime, model = entry.runtime, entry.model
        effort, session = entry.effort, entry.session
    if wish is not None and not (entry is not None and wish.only_unlisted):
        if wish.runtime is not None:
            runtime = wish.runtime
        if wish.model is not None:
            model = wish.model
        if wish.effort is not None:
            effort = wish.effort
        if wish.new:
            session = None
        elif wish.session is not None:
            session = wish.session
    return _Under(runtime, model, effort, session)


def _changes(wish: HeldWish | None, entry: HeldEntry | None) -> bool:
    """Whether the wish differs in anything from the entry.  One that lacks
    something for this entry changes nothing, since its load is refused."""
    if entry is None:
        return True
    if wish is not None and lacking(wish, entry) is not None:
        return False
    return _laid_over(wish, entry) != (
        entry.runtime, entry.model, entry.effort, entry.session)


@dataclass(eq=False)
class _Act:
    """One act of the gate, from its call to its end."""

    body: Callable[[_Act], Awaitable[object]]
    outcome: asyncio.Future
    #: The clock at the call.
    called: float
    loads: bool = False
    #: The head queued this load by itself, after an end or a retried close.
    own: bool = False
    #: The act hands over a letter.
    letter: bool = False
    #: The wait for this letter's handing over; ``None`` where nobody waits or
    #: once the letter was put anew as another act.
    handed: asyncio.Future | None = None
    wish: HeldWish | None = None
    opened: asyncio.Future | None = None
    #: What a load tells the head: an agent it finds standing with nothing to
    #: change, where ``say_standing``, and one it opens, where no start is
    #: owed.
    say: str | None = None
    #: Whether an agent that stands and stays is told ``say`` too; ``False``
    #: means that only a load which opens an agent tells it.
    say_standing: bool = True
    #: The agent a sight saw ended, and the clock at that sight.
    ended: AgentSessionProtocol | None = None
    seen: float | None = None
    #: The load follows an end.
    after_end: bool = False
    #: The wait of a change for the running turn has passed its bound.
    overdue: bool = False
    timer: asyncio.Task | None = None
    #: Of a compaction: ``None`` until ``/compact`` is handed over, ``False``
    #: from then on, ``True`` once a completed compaction is heard.
    compacted: bool | None = None
    #: Who asked for this turn; ``None`` for every act of Sakshi's own and for
    #: a turn with no sender.
    sender: object | None = None
    #: The sender cancelled this turn after the act began and before the port
    #: had it.
    withdrawn: bool = False
    #: What this load failed with, kept for everybody who waited for it.
    failure: Exception | None = None


@dataclass(eq=False)
class _Turn:
    """A turn handed to the port and not yet ended."""

    agent: AgentSessionProtocol
    #: Sakshi ended the agent under this turn while it had not ended itself.
    cut: bool = False
    #: That cut was a ``stop``'s or a ``release``'s.
    by_gate: bool = False
    heard_text: bool = False
    marks_stop: bool = True


def _retrieve(future: asyncio.Future) -> None:
    """Mark the exception of an abandoned wait as seen."""
    if not future.cancelled():
        future.exception()


def _settle_handed(act: _Act, outcome: asyncio.Future) -> None:
    """End the wait for a letter's handing over that its act, now ended, has
    left open."""
    handed = act.handed
    if handed is None or handed.done():
        return
    if outcome.cancelled():
        handed.cancel()
    elif outcome.exception() is not None:
        handed.set_exception(outcome.exception())
    else:
        handed.set_exception(NotHeld("no agent stands"))


async def _wait_out(ending: asyncio.Task) -> None:
    """Wait for a task to end; a cancelled wait leaves it running."""
    await asyncio.shield(ending)


class HeldHead:
    """One head's life over the port, its gate found by the head's folder."""

    def __init__(self, folder: str, *, opener: AgentOpenerProtocol,
                 runtimes: Mapping[str, HeldRuntimeProtocol],
                 entries: HeldList, bounds: HeldBounds,
                 report: Callable[[str, HoldReason], None],
                 report_not_compacted: Callable[[str], None],
                 write_address: Callable[[HeadIdentity, HeadAddress], None],
                 clock: Callable[[], float],
                 wall_clock: Callable[[], float],
                 sleep: Callable[[float], Awaitable[None]],
                 parent_environment: Mapping[str, str],
                 stop_scripts: StopScriptsProtocol | None = None,
                 prompt_scripts: PromptScriptsProtocol | None = None,
                 tools: ToolsGiverProtocol | None = None) -> None:
        self._folder = folder
        self._identity = identity_of_folder(folder)
        self._opener = opener
        self._runtimes = runtimes
        self._entries = entries
        self._bounds = bounds
        self._report = report
        self._report_not_compacted = report_not_compacted
        self._write_address = write_address
        self._clock = clock
        # Seconds since 1970, comparable with a file's time; every wait and
        # bound stays on ``clock``.
        self._wall_clock = wall_clock
        self._sleep = sleep
        self._parent_environment = parent_environment
        self._stop_scripts = stop_scripts
        self._prompt_scripts = prompt_scripts
        self._tools = tools
        # What the opening whose agent may still be alive was handed.
        self._given: GivenTools | None = None
        self._prompt_jobs: set[asyncio.Task[None]] = set()
        self._listener: HeadListenerProtocol | None = None
        # The last close of an agent of this head, or its construction.
        self._closed_at = clock()

        self._stopped = False
        self._refusing_new = False
        self._releases = 0
        self._running: _Act | None = None
        self._waiting: deque[_Act] = deque()
        # The compaction under way, from its admission until the role's start
        # is handed over or its act ends without that.
        self._compacting: _Act | None = None
        # The wait or the opening that the gate's closing cancels.
        self._cut_point: asyncio.Future | None = None
        self._turning: _Turn | None = None

        self._agent: AgentSessionProtocol | None = None
        # The runtime of the agent that stands, or stood last.
        self._runtime: HeldRuntimeProtocol | None = None
        # The token of the opening whose agent stands or is about to; only
        # that agent's events are heard.
        self._opening: object | None = None
        # The last fill the standing agent told.
        self._fill: ContextFill | None = None
        self._stop_pending = False
        # What the session of the agent that stands, or stood last, said.
        self._record: SessionRecord | None = None
        # Pulsed where a caller waiting for a load has to look again.
        self._changed = asyncio.Event()
        self._session: str | None = None
        self._ending: asyncio.Task | None = None
        self._failure: AgentFailure | None = None
        # The standing failure has been told to nobody yet.
        self._untold = False
        self._retrying: asyncio.Task | None = None
        self._after_close = _AfterClose.LOAD
        # The look at the standing agent.
        self._looking: asyncio.Task | None = None
        # When the load that opened the standing agent was answered, where
        # that load followed an end.
        self._reloaded_at: float | None = None

        self._tasks: set[asyncio.Task] = set()
        self._reports: set[asyncio.Task] = set()

    @property
    def held(self) -> bool:
        """Whether an agent stands that has not ended."""
        return self._agent is not None and not self._agent.ended()

    @property
    def unloaded(self) -> bool:
        """Whether the head has no agent and nothing is bringing one: none
        stands or is being closed, no failed close is being retried, and no
        load runs or waits.  An agent that has ended unseen is still the
        head's."""
        # The session alone does not tell of a failed close: an opening of a
        # new session can leave its agent alive with no session's id.
        return (self._agent is None and self._session is None
                and self._failure is None
                and not any(act.loads for act in self._acts()))

    @property
    def admits(self) -> bool:
        """Whether the gate takes a new act now."""
        return self._closed_to_new() is None

    @property
    def session(self) -> str | None:
        """The id of the session an agent of this head has or is being opened
        with, until that agent's close has succeeded."""
        return self._session

    @property
    def compacting(self) -> bool:
        """Whether a compaction is under way."""
        return self._compacting is not None

    def listen(self, listener: HeadListenerProtocol) -> None:
        """Have the listener told what the head says from here on."""
        self._listener = listener

    # The acts

    async def load(self, wish: HeldWish | None = None,
                   opened: asyncio.Future | None = None, *,
                   say: str | None = None,
                   say_standing: bool = True,
                   ended: AgentSessionProtocol | None = None,
                   seen: float | None = None) -> None:
        """Lay the wish over the head's entry and have an agent stand under
        what results, then send the start the entry owes.  A wish that lacks
        something for the entry the load finds fails it with ``WishRefused``,
        the standing agent and the entry left as they are.

        ``opened`` is answered with the session's id once the agent stands, the
        entry is written and, where this load opened the agent, its address was
        written or that write failed; a failure up to then is set on it.  The
        address of a session is written before anything is said to it, and a
        write that fails is one line and ends nothing.  With no ``opened``
        waiting, an ``AgentFailure`` is reported.  Every failure but the closed
        gate is one line on standard error either way, a failed close only
        once, and ``GateClosed`` is the only failure raised.

        ``say`` is a text given to the head as one turn, once ``opened`` is
        answered.  A load that finds its agent standing with nothing to change
        gives it where ``say_standing``.  A load that opens an agent gives it
        where the entry owes no start, whatever ``say_standing`` says; where
        one is owed, the start alone goes.

        Only the head's own sights of an end pass ``ended``, the agent seen
        ended, and ``seen``, the clock at the sight.
        """
        act = self._admit_load(wish, opened, say=say,
                               say_standing=say_standing, ended=ended,
                               seen=seen)
        if act is not None:
            await self._awaited(act)

    async def turn(self, prompt: str | list[dict],
                   sender: object | None = None, *,
                   window_text: str | None = None) -> TurnEnd:
        """Give the head's agent one turn.  A turn of a head with no agent loads
        it first: it takes the load that runs or waits, or begins one with no
        wish, whose failure is not reported to the person, and takes its place
        in the gate behind it.

        ``prompt`` is a text or a list of the protocol's content blocks, which
        go to the port as they came.  ``sender`` is any object, compared as an
        object: it stands on the prompt's entries in the record, and by it
        ``cancel`` finds the turn.  A turn its sender cancelled returns with
        the stop reason ``cancelled``, with an empty text where it was never
        handed over.

        ``window_text`` is the typed text for prompt scripts, possibly empty.
        ``None`` means the turn has no window prompt moment.

        Raises the ``AgentFailure`` the load it took failed with, one refused at
        its admission before any turn is admitted; ``NotHeld`` with no agent to
        take it and no such failure: a load that failed otherwise, a head with
        no entry, an agent that ended later, or one being ended for a change.
        Raises ``TurnLost`` or ``TurnFailed`` as the port does, and
        ``GateClosed`` where the gate is closed, where new acts are refused or
        where a ``stop`` or a ``release`` cut the turn; a cut turn's outcome is
        unknown and it is never sent again.
        """
        by = self._closed_to_new()
        if by is not None:
            raise GateClosed(by)
        # No await from here to the turn's admission: prompts keep the order of
        # their calls, and a cancel finds one that waits.
        self._see_unseen_end()
        load = self._first_load()
        if load is None and not self.held:
            load = self._begin_awaited_load()
        act = self._act(lambda act: self._turn_body(act, prompt, window_text),
                        sender=sender)
        self._admit(act)
        try:
            return await self._awaited(act)
        except NotHeld:
            if load is None or not isinstance(load.failure, AgentFailure):
                raise
            raise load.failure from None

    def cancel(self, sender: object) -> None:
        """Cancel the turn of this sender, and return at once.

        This is no act of the gate and raises nothing.  The first of these
        that applies is done:

        - every turn of the sender not handed over yet, waiting or just begun,
          is not handed over any more and returns with an empty text and the
          stop reason ``cancelled``, and nothing of it is in the record;
        - a turn of the sender that runs is asked to stop, and it returns with
          what the port returns;
        - otherwise nothing happens: an idle head, an act of Sakshi's own,
          another sender's turn and a turn with no sender, but for a letter's,
          are not reached.

        The running turn of a letter is asked to stop as well, once the port
        has it, whether or not a turn of the sender waited.  Letters that wait,
        and one not handed over yet, stay.
        """
        if sender is None:
            return
        found = False
        for act in [act for act in self._waiting if act.sender is sender]:
            self._waiting.remove(act)
            act.outcome.set_result(TurnEnd("", CANCELLED))
            found = True
        running = self._running
        if running is None:
            return
        if running.letter:
            if self._turning is not None:
                self._turning.agent.cancel()
            return
        if running.sender is not sender:
            return
        if self._turning is None:
            # The act has begun and the port has not got its turn.  Nothing is
            # awaited from the body's first step to the port, nor from the
            # turn's end to the act's, so a running turn is seen from here with
            # no turn at the port only before that first step.
            running.withdrawn = True
        elif not found:
            # Asked only for this sender's own turn: the port stops whatever
            # turn the agent is in, one it began by itself included.
            self._turning.agent.cancel()

    async def reader(self) -> RecordReader:
        """Give a reader at the beginning of the record of the agent that
        stands, its ``held`` the length the record has at that moment.

        This is no act of the gate.  It loads the head where no agent stands and
        joins a load under way, as ``stand`` does, and does not wait for the
        start that load may owe.  Raises what ``stand`` raises and never
        ``NotHeld``.  A cancelled caller gives up its own wait alone.
        """
        await self.stand()
        # Nothing is awaited since the look that found the agent standing.
        return self._record.reader(0)

    async def stand(self) -> None:
        """Return once an agent of this head stands, beginning a load where
        none is under way.

        This is no act of the gate.  It looks again and again, in this order:
        with an agent standing it returns at once, whatever turn runs or waits;
        with no entry for the head it raises ``GateClosed`` by a release; with
        a load running or waiting it waits until an agent stands or that load,
        the first in the gate's order, has ended, and never for the start or
        the words the load sends after; otherwise it begins a load with no wish
        where new acts are taken, and raises ``GateClosed`` where they are not.
        An agent found ended that no load names yet is a sight of its end.

        What the awaited load failed with is raised, whoever began it and
        whatever the reason, and no second load is begun for it.  A load begun
        here is not reported to the person, while a joined one is told as its
        own caller has it told.  A cancelled caller ends its own wait alone and
        withdraws no load.
        """
        joined: _Act | None = None
        while True:
            self._see_unseen_end()
            if self.held:
                return
            # A load with no wish of a head released while it waited ends with
            # neither a failure nor an agent: this ends the wait for it.
            if self._entries.get(self._folder) is None:
                raise GateClosed(ClosedBy.RELEASE)
            failure = None if joined is None else joined.failure
            if failure is not None:
                raise failure
            # No await from here to the load's admission, or two callers would
            # begin two loads.
            joined = self._first_load()
            if joined is None or self._closed_by() is not None:
                by = self._closed_to_new()
                if by is not None:
                    raise GateClosed(by)
                joined = self._begin_awaited_load()
            # Not the act's outcome, which also waits for the start and the
            # words, and whose cancelled wait would withdraw the load.
            await self._changed.wait()

    def compact(self) -> bool:
        """Ask for the head to be compacted and started again, and say whether
        that was admitted.

        Admitted, the start is written as owed and the act goes in front of
        every waiting one but the load after an agent's end. A running act goes
        on to its end. Nothing is written or admitted where new acts are
        refused, where the head has no entry, where a compaction is already
        under way or where that write fails.
        """
        if self._closed_to_new() is not None or self._compacting is not None:
            return False
        if not self._write_over(start_owed=True):
            return False
        act = self._act(self._compact_body)
        self._compacting = act
        self._put_in_front(act)
        self._next()
        return True

    def tell(self, text: str) -> None:
        """Ask for the text to be given to the head as one turn under the fixed
        line, after every act already waiting, and return at once.

        Nothing is raised or sent where new acts are refused.  A turn that did
        not end is one line on standard error and is not sent again.
        """
        if self._closed_to_new() is not None:
            return
        self._admit(self._act(lambda _act: self._say(text)))

    def take_letter(self, text: str,
                    handed: asyncio.Future | None = None) -> None:
        """Admit a letter at the queue's end, and return at once.

        ``text`` is the finished text of the letter.  Raises ``GateClosed``
        where new acts are refused, and ``handed`` is then left as it is.

        ``handed`` is answered once the port is given the letter's prompt.  A
        letter never handed over fails it with what its act failed with, or
        with ``NotHeld`` where the act ended with none.  One already done, a
        cancelled one included, is left as it is.
        """
        by = self._closed_to_new()
        if by is not None:
            raise GateClosed(by)
        self._admit(self._letter_act(text, handed))

    def refuse_new(self) -> None:
        """Take no new act from now on: a ``turn`` and a ``load`` called after
        this are refused as at a ``stop``, and the head queues no load of its
        own.  The acts already waiting or running go on, and the agent stands
        until ``stop`` ends it."""
        self._refusing_new = True

    def release(self) -> Coroutine[object, object, None]:
        """End the agent's use and open the gate again.

        The gate closes and the end begins at this call.  What is given back is
        awaited for the end, and a cancelled wait does not stop it.

        That wait raises the ``agent-not-ended`` failure where the agent could
        not be ended within the bound; the retry goes on.
        """
        self._releases += 1
        deadline = self._close_gate()
        ending = self._spawn(self._released(deadline))
        # A failure counts as seen even where the wait is never begun.
        ending.add_done_callback(_retrieve)
        return _wait_out(ending)

    async def stop(self) -> None:
        """End the agent's use for good.  An agent that could not be ended
        within the bound is left, with one line on standard error."""
        self._stopped = True
        deadline = self._close_gate()
        await asyncio.shield(self._spawn(self._stopped_for_good(deadline)))

    # The gate

    def _closed_by(self) -> ClosedBy | None:
        if self._stopped:
            return ClosedBy.STOP
        if self._releases > 0:
            return ClosedBy.RELEASE
        return None

    def _closed_to_new(self) -> ClosedBy | None:
        """Why a new act is not taken, which the acts already admitted do not
        ask."""
        if self._refusing_new:
            return ClosedBy.STOP
        return self._closed_by()

    def _acts(self) -> list[_Act]:
        """The running act, where one runs, and the waiting ones."""
        running = [] if self._running is None else [self._running]
        return [*running, *self._waiting]

    def _first_load(self) -> _Act | None:
        """The first load in the gate's order that runs or waits."""
        return next((act for act in self._acts() if act.loads), None)

    def _begin_awaited_load(self) -> _Act:
        """Begin a load with no wish that somebody waits for.  Raises what one
        refused at its admission failed with."""
        # With somebody waiting for it, the load's failure is not reported to
        # the person.
        opened = asyncio.get_running_loop().create_future()
        opened.add_done_callback(_retrieve)
        act = self._admit_load(None, opened)
        if act is None:
            # Refused at its admission, its failure already told.  Looking again
            # would find the same state with nothing awaited between.
            raise opened.exception()
        return act

    def _wake(self) -> None:
        """Have every caller that waits for a load look again.  None is
        missed, since such a caller awaits nothing between its look and its
        wait."""
        self._changed.set()
        self._changed.clear()

    def _spawn(self, coroutine: Coroutine) -> asyncio.Task:
        """A task the head owns and keeps until it has ended."""
        task = asyncio.get_running_loop().create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def _act(self, body: Callable[[_Act], Awaitable[object]],
             **fields: object) -> _Act:
        outcome = asyncio.get_running_loop().create_future()
        outcome.add_done_callback(_retrieve)
        return _Act(body, outcome, self._clock(), **fields)

    def _admit(self, act: _Act) -> None:
        if act.own:
            self._put_in_front(act)
        else:
            self._waiting.append(act)
        self._next()

    def _put_in_front(self, act: _Act) -> None:
        """Place the act in front of every waiting one but the loads the head
        queued by itself, which stand first in the order they were queued.

        Two sights can each queue a load for one end, and the clock of the
        first decides whether the agent is given up, so the later load stays
        behind it.  A compaction asked for while such a load waits, or the
        start after one Sakshi did not send, must not come in ahead of it
        either.
        """
        self._waiting.insert(sum(waiting.own for waiting in self._waiting), act)

    def _admit_load(self, wish: HeldWish | None,
                    opened: asyncio.Future | None, *,
                    say: str | None = None,
                    say_standing: bool = True,
                    ended: AgentSessionProtocol | None = None,
                    seen: float | None = None,
                    after_end: bool = False,
                    own: bool = False) -> _Act | None:
        """Queue a load at this call, in front of what waits where it is the
        head's ``own``, one no caller asked for.  Return ``None`` for one
        answered refused, or for a stale one."""
        act = self._act(self._load_body, loads=True, own=own, wish=wish,
                        opened=opened, say=say, say_standing=say_standing,
                        ended=ended, seen=seen,
                        after_end=after_end or ended is not None)
        # Ahead of the refusal, so a late sight tells no failure that another
        # load will tell.
        if self._stale(act):
            return None
        refusal = (GateClosed(ClosedBy.STOP) if self._refusing_new
                   else self._load_refusal())
        if refusal is not None:
            self._tell_load_failure(act, refusal)
            return None
        self._admit(act)
        if wish is not None and act is not self._running:
            act.timer = self._spawn(self._time_out(act))
        return act

    def _next(self) -> None:
        if self._running is not None or not self._waiting:
            return
        agent = self._agent
        if (not self._waiting[0].loads and agent is not None
                and agent.ended()):
            self._see_end(agent)
            # The load admitted there has called this method again and runs
            # already, so the act stays waiting.  Where nothing was queued,
            # the act begins.
            if self._running is not None:
                return
        act = self._waiting.popleft()
        self._stop_timer(act)
        self._running = act
        self._spawn(self._run(act))

    async def _run(self, act: _Act) -> None:
        try:
            result = await act.body(act)
        except Exception as error:
            self._running = None
            self._next()
            self._wake()
            act.outcome.set_exception(error)
        except BaseException:
            act.outcome.cancel()
            raise
        else:
            self._running = None
            self._next()
            self._wake()
            act.outcome.set_result(result)

    async def _awaited(self, act: _Act):
        """Wait for an act's outcome.  A cancellation withdraws an act that
        still waits and leaves a running one to its end."""
        try:
            return await asyncio.shield(act.outcome)
        except asyncio.CancelledError:
            if act in self._waiting:
                self._waiting.remove(act)
                self._stop_timer(act)
                act.outcome.cancel()
                if act.opened is not None:
                    act.opened.cancel()
            raise

    def _load_refusal(self) -> Exception | None:
        """Why a load cannot run now."""
        by = self._closed_by()
        if by is ClosedBy.STOP:
            return GateClosed(by)
        if self._failure is not None:
            return AgentFailure(HoldReason.AGENT_NOT_ENDED, self._failure.detail)
        if by is not None:
            return GateClosed(by)
        return None

    def _stale(self, act: _Act) -> bool:
        """Whether the load names an ended agent that no longer stands."""
        return act.ended is not None and self._agent is not act.ended

    def _check_load(self) -> None:
        refusal = self._load_refusal()
        if refusal is not None:
            raise refusal

    def _tell_load_failure(self, act: _Act, error: Exception) -> None:
        """The one rule of how a load's failure is told.  Every failure but
        the closed gate is one line on standard error, whoever asked: an
        ``AgentFailure`` by its reason's clause, any other by its type.  Any
        failure is set on ``opened`` where that stands unanswered; otherwise
        the closed gate is raised and an ``AgentFailure`` is reported.  A
        failed close already told is neither printed nor reported again by a
        load that meets its retry."""
        act.failure = error
        told = False
        if (isinstance(error, AgentFailure)
                and error.reason is HoldReason.AGENT_NOT_ENDED):
            told = not self._untold
            self._untold = False
        if isinstance(error, AgentFailure):
            if not told:
                self._line(f"not held, {NOT_HELD_CLAUSES[error.reason]}")
        elif not isinstance(error, GateClosed):
            self._line(f"its load failed ({type(error).__name__})")
        if act.opened is not None and not act.opened.done():
            act.opened.add_done_callback(_retrieve)
            act.opened.set_exception(error)
        elif isinstance(error, GateClosed):
            raise error
        elif isinstance(error, AgentFailure) and not told:
            self._spawn_report(
                partial(self._report, self._folder, error.reason))

    def _close_gate(self) -> float:
        """Answer every waiting act, cut the wait or the opening under way, and
        give the deadline of what is still running."""
        by = self._closed_by()
        while self._waiting:
            act = self._waiting.popleft()
            self._stop_timer(act)
            if act is self._compacting:
                self._compacting = None
            closed = GateClosed(by)
            try:
                if not act.loads:
                    raise closed
                self._tell_load_failure(act, closed)
            except GateClosed as error:
                act.outcome.set_exception(error)
            else:
                act.outcome.set_result(None)
        if self._cut_point is not None:
            self._cut_point.cancel()
            self._cut_point = None
        # A caller waiting for a load is refused now and not at the load's end:
        # by then a release may have opened the gate again.
        self._wake()
        return self._clock() + self._bounds.turn

    async def _cuttable(self, awaitable: Awaitable):
        """Await what the gate's closing cancels, raising ``GateClosed`` for a
        cancelled one.  What ended before the cancellation reached it still
        hands back its result."""
        inner = asyncio.ensure_future(awaitable)
        self._cut_point = inner
        try:
            await asyncio.wait({inner})
        except asyncio.CancelledError:
            inner.cancel()
            raise
        finally:
            self._cut_point = None
        if inner.cancelled():
            raise GateClosed(self._closed_by())
        return inner.result()

    async def _within(self, future: asyncio.Future, deadline: float) -> bool:
        """Wait for a future until the deadline by the head's clock and say
        whether it is done."""
        if future.done():
            return True
        timer = asyncio.ensure_future(
            self._sleep(max(0.0, deadline - self._clock())))
        try:
            await asyncio.wait({future, timer},
                               return_when=asyncio.FIRST_COMPLETED)
        finally:
            timer.cancel()
        return future.done()

    # A change's bound

    async def _time_out(self, act: _Act) -> None:
        await self._sleep(self._bounds.turn)
        act.overdue = True
        if self._change_is_overdue():
            self._cut_turn(by_gate=False)

    def _stop_timer(self, act: _Act) -> None:
        if act.timer is not None:
            act.timer.cancel()
            act.timer = None

    def _change_is_overdue(self) -> bool:
        """Whether a waiting change has passed its bound, judged against the
        entry as it stands now."""
        return self._overdue_change() is not None

    def _overdue_change(self) -> _Act | None:
        """The first waiting change that has passed its bound, judged against
        the entry as it stands now."""
        entry = self._entries.get(self._folder)
        if entry is None:
            return None
        return next((act for act in self._waiting
                     if act.overdue and _changes(act.wish, entry)), None)

    # The agent's end

    def _start_ending(self, after: _AfterClose = _AfterClose.LOAD,
                      ) -> asyncio.Task | None:
        """Take the standing agent off and start its close, or give the close
        already under way.  ``after`` is kept only for an agent taken off
        here."""
        if self._agent is not None:
            agent, self._agent = self._agent, None
            self._opening = None
            self._after_close = after
            if self._looking is not None:
                self._looking.cancel()
                self._looking = None
            self._ending = self._spawn(self._close(agent))
        return self._ending

    async def _close(self, agent: AgentSessionProtocol) -> AgentFailure | None:
        try:
            await agent.close()
        except AgentFailure as failure:
            self._keep_failure(failure)
            return failure
        else:
            self._take_back_tools()
            self._session = None
            self._closed_at = self._clock()
            return None
        finally:
            self._ending = None

    async def _end_agent(self, after: _AfterClose = _AfterClose.LOAD,
                         ) -> AgentFailure | None:
        ending = self._start_ending(after)
        if ending is None:
            return None
        return await asyncio.shield(ending)

    def _keep_failure(self, failure: AgentFailure) -> None:
        self._failure = failure
        self._untold = True
        self._retrying = self._spawn(self._retry_close())

    async def _retry_close(self) -> None:
        while True:
            await self._sleep(self._bounds.close_retry)
            try:
                await self._failure.retry()
            except AgentFailure as failure:
                self._failure = failure
            else:
                break
        self._take_back_tools()
        self._failure = None
        self._untold = False
        self._session = None
        self._closed_at = self._clock()
        if (self._after_close is not _AfterClose.NOTHING
                and self._closed_to_new() is None
                and self._entries.get(self._folder) is not None):
            self._admit_load(
                None, None,
                after_end=self._after_close is _AfterClose.LOAD_AFTER_END,
                own=True)

    def _take_back_tools(self) -> None:
        """Take back what the last opening was handed, if anything; no agent of
        it may be left."""
        if self._given is not None:
            self._tools.take_back(self._given)
            self._given = None

    def _cut_turn(self, *, by_gate: bool) -> None:
        """End the agent under the running turn, where one runs."""
        turn = self._turning
        if turn is None:
            return
        if not turn.agent.ended():
            turn.cut = True
            turn.by_gate = by_gate
        self._start_ending()

    # The load

    async def _load_body(self, act: _Act) -> None:
        try:
            await self._load(act)
        except Exception as error:
            self._tell_load_failure(act, error)

    async def _load(self, act: _Act) -> None:
        if self._stale(act):
            return
        self._check_load()
        wish = act.wish
        entry = self._entries.get(self._folder)
        if wish is None and entry is None:
            return
        # Asked of the entry as it stands now, which an earlier load may have
        # changed since the wish was admitted.
        if wish is not None:
            lacks = lacking(wish, entry)
            if lacks is not None:
                raise WishRefused(lacks)
        if self._gives_up(act):
            await self._give_up()
        under = _laid_over(wish, entry)
        if self.held and not _changes(wish, entry):
            self._answer(act.opened)
            if act.say_standing:
                await self._say(act.say)
            await self._send_owed_start(source="startup")
            return

        after = (_AfterClose.LOAD_AFTER_END if act.after_end
                 else _AfterClose.LOAD)
        failure = await self._end_agent(after)
        if failure is not None:
            if self._stopped:
                raise GateClosed(ClosedBy.STOP)
            raise failure
        self._check_load()

        if under.session is not None:
            since = self._closed_at
            if wish is not None and wish.session is not None:
                since = max(since, act.called)
            left = since + self._bounds.load_wait - self._clock()
            if left > 0:
                await self._cuttable(self._sleep(left))
                self._check_load()

        agent = await self._open(under, after)
        self._check_load()
        if wish is not None:
            await self._write_entry(under, agent.session_id)
        self._publish_address(agent)
        self._answer(act.opened)
        self._reloaded_at = self._clock() if act.after_end else None
        # Read afresh: the entry's write above, or a compaction heard during
        # the load, may have just made a start owed.
        entry = self._entries.get(self._folder)
        if entry is not None and not entry.start_owed:
            await self._say(act.say)
        await self._send_owed_start(source="startup")

    def _gives_up(self, act: _Act) -> bool:
        """Whether the load finds an agent opened after an end, ended again too
        soon after its load."""
        return (act.ended is not None and self._reloaded_at is not None
                and act.seen - self._reloaded_at < self._bounds.give_up)

    async def _give_up(self) -> NoReturn:
        """Close the ended agent with no load to follow, and fail the load as
        ``agent-ended``."""
        await self._end_agent(_AfterClose.NOTHING)
        # A close that failed here is told by this failure, not beside it.
        self._untold = False
        # A release or a stop does not queue and may have come meanwhile.
        by = self._closed_by()
        if by is not None:
            raise GateClosed(by)
        raise AgentFailure(HoldReason.AGENT_ENDED)

    async def _open(self, under: _Under,
                    after: _AfterClose) -> AgentSessionProtocol:
        """Open an agent and have it stand."""
        self._session = under.session
        # For an opening that leaves its agent alive.
        self._after_close = after
        # A token and not the agent: an event can arrive between the opening's
        # return and the agent being kept.
        self._opening = opening = object()
        # Before the opening is awaited, which may itself tell a fill.
        self._fill = None
        self._stop_pending = False
        # Of this opening alone: one that fails leaves the record before it.
        record = SessionRecord()
        runtime = self._runtimes[under.runtime]
        if self._tools is not None and runtime.gets_tools:
            self._given = self._tools.give(self._folder)
        try:
            agent = await self._cuttable(self._opener.open(
                cwd=self._identity.repository, model=under.model,
                effort=under.effort, session_id=under.session,
                environment=agent_environment(
                    self._parent_environment, self._folder, runtime),
                runtime=runtime,
                tell=partial(self._hear, opening), updates=record,
                tools=self._given))
        except BaseException as error:
            reason = error.reason if isinstance(error, AgentFailure) else None
            if reason is HoldReason.AGENT_NOT_ENDED:
                self._keep_failure(error)
            else:
                self._take_back_tools()
                self._session = None
                # A missing adapter never ran an agent to be waited for.
                if reason is not HoldReason.ADAPTER_MISSING:
                    self._closed_at = self._clock()
            by = self._closed_by()
            if by is not None and isinstance(error, Exception):
                raise GateClosed(by) from error
            raise
        # It stands before the gate is looked at, so a closing gate ends it.
        self._agent = agent
        self._runtime = runtime
        if self._record is not None:
            self._record.follow_with(record)
        self._record = record
        self._session = agent.session_id
        self._looking = self._spawn(self._look(agent, opening))
        self._wake()
        return agent

    async def _write_entry(self, under: _Under, session: str) -> None:
        previous = self._entries.get(self._folder)
        if (previous is not None and previous.session == session
                and previous.runtime == under.runtime):
            since = previous.since
            start_owed = previous.start_owed
        else:
            since = self._wall_clock()
            start_owed = True
        try:
            self._entries.put(HeldEntry(
                self._folder, under.runtime, session, under.model,
                under.effort, start_owed, since))
        except OSError:
            await self._end_agent()
            raise

    def _publish_address(self, agent: AgentSessionProtocol) -> None:
        """Write the address of the session just opened.  A write that fails is
        one line and ends nothing."""
        address = self._runtime.address(agent.session_id,
                                        session_name(self._identity))
        try:
            self._write_address(self._identity, address)
        except OSError as error:
            self._line(f"its address was not written ({type(error).__name__})")

    def _answer(self, opened: asyncio.Future | None) -> None:
        if opened is not None and not opened.done():
            opened.set_result(self._agent.session_id)

    # The sights of an end

    def _see_unseen_end(self) -> None:
        """See the end of an agent that has ended and that no load names yet,
        so that repeated looks queue one load for one end."""
        agent = self._agent
        if (agent is not None and agent.ended()
                and not any(act.ended is agent for act in self._acts())):
            self._see_end(agent)

    def _idle(self, opening: object) -> bool:
        return (opening is self._opening and self._running is None
                and not self._waiting and self._closed_to_new() is None)

    async def _look(self, agent: AgentSessionProtocol, opening: object) -> None:
        """Look at the standing agent until it has ended or the gate is
        closed. Admit a pending Stop with the latest fill where nothing runs
        or waits. Taking the agent off cancels the look.

        What the look calls must not raise: an exception here ends the watch
        for the agent's end.
        """
        while True:
            await self._sleep(self._bounds.idle_look)
            if self._closed_by() is not None:
                return
            if agent.ended():
                self._see_end(agent)
                return
            if (self._stop_scripts is not None and self._stop_pending
                    and self._idle(opening)):
                self._stop_pending = False
                session_id, fill = agent.session_id, self._fill
                self._admit(self._act(partial(
                    self._stop_body, opening, session_id, fill)))

    async def _stop_body(self, opening: object, session_id: str,
                         fill: ContextFill | None, _act: _Act) -> None:
        scripts = self._stop_scripts
        if (scripts is None or opening is not self._opening
                or self._closed_by() is not None):
            return
        text = await self._cuttable(scripts(self._folder, session_id, fill))
        if opening is self._opening and self._closed_by() is None:
            await self._say(text, "the script's word", script_output=True)

    def _see_end(self, agent: AgentSessionProtocol) -> None:
        """Queue the load for an agent that ended by itself, in front of what
        waits.  One the head has taken off was closed by Sakshi and is no
        sight.  Where new acts are refused nothing is queued, and the ended
        agent is left for ``stop`` to close."""
        if self._closed_to_new() is not None or self._agent is not agent:
            return
        self._admit_load(None, None, ended=agent, seen=self._clock(),
                         own=True)

    # What the agent tells

    def _hear(self, opening: object, event: SessionEvent) -> None:
        """Take an event of the agent of one opening.  An agent that no longer
        stands changes nothing."""
        if opening is not self._opening:
            return
        if isinstance(event, ContextFill):
            # Keep the latest fill for the next eligible Stop.
            self._fill = event
        elif isinstance(event, CompactionCompleted):
            self._hear_compaction()
        elif isinstance(event, HeadSaid):
            if event.text and self._stop_scripts is not None:
                if self._turning is None:
                    self._stop_pending = True
                elif self._turning.marks_stop:
                    self._turning.heard_text = True
            if self._listener is not None:
                self._listener.said(event.text)

    def _hear_compaction(self) -> None:
        """Take a completed compaction of the standing agent.

        While a compaction of Sakshi's is under way, waiting or handed over,
        ``since`` alone is written, for that act sends the start itself, and
        one handed over is marked as seen.

        Otherwise Sakshi did not send it, and the role's start is owed from
        here: ``since`` and the start owed are one write,
        so that a Sakshi that ends at any moment leaves no compacted head with
        no start owed.  An act in front of what waits then sends that start.
        None is queued for a head with no entry or where the write fails.
        Where new acts are refused the write stands, and the start stays owed
        for the next load.
        """
        act = self._compacting
        if act is not None:
            # Seen before the write, so a write that fails is never told as a
            # compaction not seen.
            if act.compacted is False:
                act.compacted = True
            self._write_over(since=self._wall_clock())
            return
        if not self._write_over(since=self._wall_clock(), start_owed=True):
            return
        if self._closed_to_new() is not None:
            return
        self._put_in_front(self._act(
            lambda _act: self._send_owed_start(source="compact")))
        self._next()

    # The turns

    async def _turn_body(self, act: _Act,
                         prompt: str | list[dict],
                         window_text: str | None) -> TurnEnd:
        # Ahead of every refusal, so a cancelled turn is always answered as
        # cancelled.
        if act.withdrawn:
            return TurnEnd("", CANCELLED)
        by = self._closed_by()
        if by is not None:
            raise GateClosed(by)
        if not self.held:
            raise NotHeld("no agent stands")
        if self._change_is_overdue():
            self._start_ending()
            raise NotHeld("the agent is ended for a change")
        turn = _Turn(self._agent)
        try:
            return await self._hand(
                turn, prompt, act.sender, window_text=window_text)
        except TurnLost as lost:
            if turn.by_gate:
                raise GateClosed(self._closed_by()) from lost
            raise

    async def _hand(self, turn: _Turn, prompt: str | list[dict],
                    sender: object | None = None, *,
                    window_text: str | None = None,
                    handed: asyncio.Future | None = None) -> TurnEnd:
        """Write the prompt into the record, with its sender, and hand it to
        the port as the running turn.  Nothing is awaited before the port has
        it, so the prompt stands before what the agent says to it.

        ``handed`` is answered as the port is given the prompt."""
        self._turning = turn
        try:
            for update in turn.agent.prompt_updates(prompt):
                self._record.add(update, sender)
            if window_text is not None and self._prompt_scripts is not None:
                job = asyncio.get_running_loop().create_task(
                    self._prompt_scripts(
                        self._folder, turn.agent.session_id, window_text))
                self._prompt_jobs.add(job)
                job.add_done_callback(self._prompt_jobs.discard)
                job.add_done_callback(_retrieve)
            # Nothing is awaited between this and the port's call, whose first
            # step gives the session the prompt: whoever waits wakes after it.
            if handed is not None and not handed.done():
                handed.set_result(None)
            end = await turn.agent.turn(prompt)
            if turn.heard_text and not turn.cut and end.stop_reason != CANCELLED:
                self._stop_pending = True
            return end
        except TurnLost:
            # Queued before the turn's caller is answered.
            self._see_end(turn.agent)
            raise
        finally:
            self._turning = None

    # A letter

    def _letter_act(self, text: str,
                    handed: asyncio.Future | None = None) -> _Act:
        act = self._act(partial(self._letter_body, text), letter=True,
                        handed=handed)
        if handed is not None:
            # By the outcome, which an act that ran and one the closing gate
            # answered while it waited both have.
            act.outcome.add_done_callback(partial(_settle_handed, act))
        return act

    async def _letter_body(self, text: str, act: _Act) -> None:
        by = self._closed_by()
        if by is not None:
            raise GateClosed(by)
        # Asked before whether an agent stands: the turn a change cut has taken
        # the agent off already.
        change = self._overdue_change()
        if change is not None:
            # The letter as an act anew, directly behind the change, which ends
            # the agent with its own load.
            self._waiting.remove(change)
            self._put_in_front(self._letter_act(text, act.handed))
            # The wait goes with the letter, so this act's end leaves it open.
            act.handed = None
            self._put_in_front(change)
            return
        if not self.held:
            self._line("a letter was not handed over, no agent stands")
            return
        turn = _Turn(self._agent)
        try:
            await self._hand(turn, text, handed=act.handed)
        except (TurnLost, TurnFailed) as error:
            self._tell_turn("a letter", turn, error)

    # The owed start

    def _may_start(self, *, script_output: bool = False) -> bool:
        """Whether the head may hand over its own turn now.

        A queued compaction has priority except over delivery of output from
        a Stop act that already owns the gate.
        """
        return (self._closed_by() is None and not self._change_is_overdue()
                and (script_output or self._compacting not in self._waiting)
                and self.held)

    async def _say(self, text: str | None,
                   what: str = "the word to the head", *,
                   script_output: bool = False) -> None:
        """Give the standing agent the text as one turn, under the fixed line.
        Nothing here fails the act. A turn that did not end is reported as
        ``what`` on standard error and is not sent again."""
        if text is None or not self._may_start(script_output=script_output):
            return
        turn = _Turn(self._agent, marks_stop=not script_output)
        try:
            await self._hand(turn, f"{FIXED_LINE}\n{text}")
        except (TurnLost, TurnFailed) as error:
            self._tell_turn(what, turn, error)

    async def _send_owed_start(self, *, source: str) -> None:
        """Hand the session the role's start, where the entry owes one, naming
        the session first where the runtime has a command for that.  Run any
        start scripts before handing over their text with the role's start."""
        entry = self._entries.get(self._folder)
        if entry is None or not entry.start_owed or not self._may_start():
            return
        name_command = self._runtime.name_command
        if name_command is not None:
            rename = _Turn(self._agent)
            try:
                await self._hand(
                    rename, f"{name_command} {session_name(self._identity)}")
            except (TurnLost, TurnFailed) as error:
                self._tell_turn("the rename", rename, error)
                return

            if not self._may_start():
                return
        script_text = None
        start_scripts = self._runtime.start_scripts
        if start_scripts is not None:
            script_text = await self._cuttable(
                start_scripts(self._folder, self._agent.session_id, source))
            if not self._may_start():
                return
        # Written false before the start is handed over, so a start an agent
        # dies of is never sent again.
        if not self._write_over(start_owed=False):
            return
        # Asked here and not at the return of ``/compact``, which can come
        # before the compaction has run.
        self._end_compaction()
        # Made here, so that it says the team's record as it stands when sent.
        skill = "agent-hand" if self._identity.hand else "agent-architect"
        line = head_sentence(self._folder,
                             self._entries.listed_hand(self._folder))
        text = self._runtime.role_start(skill, line)
        if script_text:
            text = f"{text}\n\n{script_text}"
        start = _Turn(self._agent)
        try:
            await self._hand(start, text)
        except (TurnLost, TurnFailed) as error:
            self._tell_turn("the role's start", start, error)
            failed = isinstance(error, TurnFailed)
            cut = isinstance(error, TurnLost) and start.cut
            # A release has taken the entry off: nothing puts it back.
            if (failed or cut) and self._releases == 0:
                self._write_over(start_owed=True)

    def _write_over(self, **changes: object) -> bool:
        """Write the named fields over the entry as it stands, and say whether
        they were written."""
        entry = self._entries.get(self._folder)
        if entry is None:
            return False
        try:
            self._entries.put(replace(entry, **changes))
        except OSError as error:
            self._line(f"{', '.join(changes)} could not be written "
                       f"({type(error).__name__})")
            return False
        return True

    # The compaction

    async def _compact_body(self, act: _Act) -> None:
        """Hand the agent ``/compact``, then send the start the entry owes.
        ``/compact`` is never sent again."""
        try:
            if self._may_start():
                turn = _Turn(self._agent)
                act.compacted = False
                try:
                    await self._hand(turn, _COMPACT)
                except (TurnLost, TurnFailed) as error:
                    self._tell_turn("the compaction", turn, error)
            source = "compact" if act.compacted is True else "startup"
            await self._send_owed_start(source=source)
        finally:
            self._end_compaction()

    def _end_compaction(self) -> None:
        """End the compaction under way where the running act is it, and tell
        the person where no completed compaction was seen.

        A start another act sends, a load's or the one after a compaction
        Sakshi did not send, does nothing here, and neither does the end of an
        act whose successor was admitted during its start's turn.
        """
        act = self._running
        if self._compacting is not act:
            return
        self._compacting = None
        if act.compacted is not True and self._closed_to_new() is None:
            self._line("not compacted, no completed compaction was seen")
            self._spawn_report(
                partial(self._report_not_compacted, self._folder))

    # What is told

    def _tell_turn(self, what: str, turn: _Turn, error: Exception) -> None:
        """One line for a turn the head sends itself that did not end, never
        with the provider's text."""
        if isinstance(error, TurnFailed):
            kind = f"failed ({error.kind})"
        else:
            kind = "was cut" if turn.cut else "was lost"
        self._line(f"{what} {kind}")

    def _line(self, what: str) -> None:
        print(f"Head {self._folder}: {what}", file=sys.stderr, flush=True)

    def _spawn_report(self, send: Callable[[], None]) -> None:
        task = self._spawn(self._send_report(send))
        self._reports.add(task)
        task.add_done_callback(self._reports.discard)

    async def _send_report(self, send: Callable[[], None]) -> None:
        # Off the loop's thread: the send behind it blocks.
        try:
            await asyncio.to_thread(send)
        except Exception as error:
            self._line(f"the report failed ({type(error).__name__})")

    # release and stop

    async def _end_use(self, deadline: float) -> None:
        """Let the running act end, a turn cut past the deadline, end the
        agent, and wait out a retry of its close until the same deadline."""
        running = self._running
        if running is not None:
            if not await self._within(running.outcome, deadline):
                self._cut_turn(by_gate=True)
                await asyncio.wait({running.outcome})
        await self._end_agent()
        if self._failure is not None:
            await self._within(self._retrying, deadline)

    async def _released(self, deadline: float) -> None:
        try:
            await self._end_use(deadline)
            if self._failure is not None:
                self._untold = False
                raise self._failure
        finally:
            self._releases -= 1

    async def _stopped_for_good(self, deadline: float) -> None:
        try:
            await self._end_use(deadline)
            if self._failure is not None:
                self._retrying.cancel()
                self._untold = False
                self._line("its agent could not be ended")
            if self._reports:
                await asyncio.wait(set(self._reports))
        finally:
            if self._prompt_jobs:
                await asyncio.wait(set(self._prompt_jobs))
