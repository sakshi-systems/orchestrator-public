"""One agent with one session as a port: opened new or by an id, given a turn,
asked to stop the one that runs, closed and asked whether it has ended, with
each failure told by its meaning.
The port also tells what its session says, as events named by their meaning,
and beside that hands on each update as it came.

Standard library only; imports nothing of the package and nothing of the
client library an adapter speaks through.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import NamedTuple, Protocol


class HoldReason(StrEnum):
    """Why a session cannot be held.

    The values are the contract the life above the port branches on and a
    command's answer carries, so they are never respelled.
    """

    #: The agent refused to open or load the session, a refused model or
    #: effort included.
    LOAD_REFUSED = "load-refused"
    #: The agent's adapter is missing or cannot be started.
    ADAPTER_MISSING = "adapter-missing"
    #: The agent's start failed, whatever the cause, the opening passed its
    #: bound, or the agent ended meanwhile.
    LOAD_UNANSWERED = "load-unanswered"
    #: The agent could not be ended.
    AGENT_NOT_ENDED = "agent-not-ended"
    #: The agent ended again soon after its load and is given up.
    AGENT_ENDED = "agent-ended"


# The clause of each reason a head is not held, fixed: no free text and nothing
# an agent wrote.  The alert and the head's own line both read it.
NOT_HELD_CLAUSES: dict[HoldReason, str] = {
    HoldReason.LOAD_REFUSED: "the agent refused the load",
    HoldReason.ADAPTER_MISSING:
        "the agent's adapter is missing or cannot be started",
    HoldReason.LOAD_UNANSWERED: "the agent did not answer the load",
    HoldReason.AGENT_NOT_ENDED: "its agent could not be ended",
    HoldReason.AGENT_ENDED: "its agent ended again within a minute of its load",
}


class AgentFailure(Exception):
    """A session that could not be opened or an agent that could not be
    ended, carried by meaning.

    The message is the reason's value, followed by ": " and the detail when
    there is one.  ``retry`` is set for ``agent-not-ended`` alone and tries
    the ending again.
    """

    def __init__(self, reason: HoldReason, detail: str | None = None,
                 retry: Callable[[], Awaitable[None]] | None = None) -> None:
        self.reason = reason
        self.detail = detail
        self.retry = retry
        if detail:
            super().__init__(f"{reason}: {detail}")
        else:
            super().__init__(f"{reason}")


class TurnEnd(NamedTuple):
    """One finished turn: the answer's text and why the agent stopped."""

    text: str
    stop_reason: str


#: The stop reason of a turn that was cancelled, as the protocol spells it.
CANCELLED = "cancelled"


@dataclass(frozen=True)
class ContextFill:
    """How full the session's context is, in tokens."""

    used: int
    size: int


@dataclass(frozen=True)
class HeadSaid:
    """The text of the last message of a turn, told at that turn's end."""

    text: str


@dataclass(frozen=True)
class CompactionCompleted:
    """A compaction of the session's context has completed."""


#: What a session tells of itself.
SessionEvent = ContextFill | HeadSaid | CompactionCompleted


class TurnLost(Exception):
    """The turn's outcome is lost with the connection closed.  The turn may
    have run and is never sent again."""


class TurnFailed(Exception):
    """A turn that failed with the connection open.

    ``kind`` is ``quota``, ``transient`` or ``other``.
    """

    def __init__(self, kind: str, detail: str) -> None:
        self.kind = kind
        self.detail = detail
        super().__init__(f"{kind}: {detail}")


class SessionUpdatesProtocol(Protocol):
    """What takes a session's updates as they came."""

    def add(self, update: dict) -> None:
        """Take one update.  Called on the loop's thread for each update in
        the order the session gave them, the replayed history's included."""
        ...

    def end_history(self) -> None:
        """Take the end of the history.  Called once, on the loop's thread,
        after the last update of the history and before the first live one, for
        a new session too, whose history is empty."""
        ...


class AgentSessionProtocol(Protocol):
    """An agent holding one open session."""

    #: The id the session is loaded by.
    session_id: str

    async def turn(self, prompt: str | list[dict]) -> TurnEnd:
        """Give the session one turn and wait for it to end, raising TurnLost
        or TurnFailed when it does not.

        A list holds the protocol's content blocks and is given to the session
        as it came.  A cancelled turn returns, with the stop reason
        ``cancelled``, and does not raise."""
        ...

    def cancel(self) -> None:
        """Ask the agent to stop the turn that runs, and return at once without
        waiting for it.  Called on the loop's thread.

        It stops whatever turn the agent is in, one the agent began by itself
        included, so the caller asks first whose turn runs.  Where the
        connection has closed nothing is sent and nothing is raised, since the
        connection's end tells the turn by itself."""
        ...

    def prompt_updates(self, prompt: str | list[dict]) -> list[dict]:
        """The updates by which a prompt is shown, since the agent sends none
        for a prompt it was given.  This sends nothing.

        There is one ``user_message_chunk`` for each block, its ``content`` the
        block as it stands, all with one ``messageId`` made fresh for this
        call.  A text is one block of type ``text``."""
        ...

    async def close(self) -> None:
        """End the agent, raising AgentFailure with ``agent-not-ended`` where
        it cannot be ended.  A later call tries again, and after a success
        does nothing."""
        ...

    def ended(self) -> bool:
        """Whether the agent's connection has closed."""
        ...


class AgentOpenerProtocol(Protocol):
    """What opens a session in an agent of its own."""

    async def open(
            self, *, cwd: Path, model: str, effort: str,
            session_id: str | None, environment: Mapping[str, str],
            tell: Callable[[SessionEvent], None] | None = None,
            updates: SessionUpdatesProtocol | None = None,
    ) -> AgentSessionProtocol:
        """Start an agent under the environment and open its session in cwd,
        raising AgentFailure when it cannot.  A ``session_id`` of ``None``
        begins a new session.

        Cancelling the call cuts the opening: it ends only once no agent of
        it is left, and where that agent could not be ended it raises
        ``agent-not-ended`` in place of the cancellation.

        ``tell`` is called with each event of the session on the loop's
        thread, in the order the session gave them.  Nothing is told before
        the opening has returned, so nothing of a replayed history is.

        ``updates`` is given every update of the session as it came, the
        replayed history's included, and is told where the history ends before
        the opening returns.  An opening that fails may have given it some of
        the history, and told it the end as well where it was cut as the
        answer came, so a told end does not say that the opening succeeded."""
        ...


class HeldBounds(NamedTuple):
    """The bounds and intervals of holding a session, in seconds."""

    #: The wait before a load of a session that exists.
    load_wait: float
    #: A start of an agent, to its first answer.
    start: float
    #: The whole opening of a session, the start included.
    opening: float
    #: The interval of the look at an idle agent.
    idle_look: float
    #: The interval of the retry of a close that failed.
    close_retry: float
    #: An agent that ends again within this of its load is given up.
    give_up: float
    #: The stop's bound for a running turn.
    turn: float


#: The values docs/sakshi/reference.md states under "Holding heads".
PAGE_BOUNDS = HeldBounds(10, 30, 120, 5, 5, 60, 30)
