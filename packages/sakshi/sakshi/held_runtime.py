"""What differs between the runtimes of a held head, as a port: the agent the
client library starts and its command, what the agent's environment gets and
loses, the reader of its stream, the command that names its session, where
there is one, the text of the role's start, what its address carries, the
optional start scripts, the queue where letters wait for its sessions, where
it has one, whether its heads are loaded at Sakshi's start, and whether its
sessions are given Sakshi's tools.

Standard library only at run time; for annotations alone it names the events a
session of the package tells and the package's own form of an address.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, NamedTuple, Protocol

if TYPE_CHECKING:
    from pathlib import Path

    from .agent_session import SessionEvent
    from .head_address import HeadAddress


class StreamReaderProtocol(Protocol):
    """What reads one session's stream for the port's events."""

    def read(self, update: dict) -> list[SessionEvent]:
        """The events the update makes, none for most.  Called with each
        update in the order they came."""
        ...

    def turn_ended(self) -> list[SessionEvent]:
        """The events made by the end of a turn the session was given, none for
        most.  Called once such a turn is over, after all its updates, and also
        where the turn failed or was cancelled, in which case the caller tells
        the events to nobody."""
        ...


class StartScriptsProtocol(Protocol):
    """Run the scripts for an owed start and return what the head is told."""

    async def __call__(self, folder: str, session_id: str,
                       source: str) -> str | None:
        ...


class WaitingLetter(NamedTuple):
    """One letter that waits in a runtime's queue."""

    id: str
    #: The session it waits for.
    session: str


class LetterQueueProtocol(Protocol):
    """The queue where letters wait for the sessions of one runtime."""

    #: The queue's name, as a fault of it is told.
    name: str
    #: How its letters are sent.
    sent_by: str
    #: What it reads.
    path: Path

    def read(self) -> list[WaitingLetter]:
        """The letters that wait now.  It blocks, so it is called off the
        loop's thread, and raises whatever the read fails with."""
        ...


class HeldRuntimeProtocol(Protocol):
    """One runtime of a held head."""

    #: The library's name of the agent.
    name: str
    #: The command that names a session, sent with the name after it, or
    #: ``None`` where the runtime gives a session no name.
    name_command: str | None
    #: Scripts run by the held-head gate where the runtime needs them.
    start_scripts: StartScriptsProtocol | None
    #: The queue where letters wait for its sessions, or ``None`` where it
    #: keeps none that Sakshi looks at.
    letters: LetterQueueProtocol | None
    #: Whether its listed heads are loaded at Sakshi's start, and not at the
    #: first need of them.
    loaded_at_start: bool
    #: Whether a session of its is given Sakshi's tools when it is opened.
    gets_tools: bool

    def role_start(self, skill: str, line: str) -> str:
        """The text that starts the role, made from the skill of the start and
        from the head's line, the sentence that tells the head its folder and
        its roles.  ``skill`` is the skill's bare name, and the runtime gives
        it its own spelling.  A runtime whose own hook says that line may
        leave it out."""
        ...

    def address(self, session_id: str, name: str) -> HeadAddress:
        """The address of a session opened under this runtime.  ``name`` is
        the name Sakshi gives the session; a runtime whose address carries no
        name leaves it out."""
        ...

    def command(self) -> Sequence[str] | None:
        """The command the library starts in place of the agent's own, or
        ``None`` for the agent's own.  It may raise an ``OSError``, which means
        the adapter is missing."""
        ...

    def environment(self, base: Mapping[str, str]) -> dict[str, str]:
        """The agent's environment made from the one given, with what the
        runtime adds and drops."""
        ...

    def reader(self) -> StreamReaderProtocol:
        """A new reader for the stream of one opening."""
        ...
