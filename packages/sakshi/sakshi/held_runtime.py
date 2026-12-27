"""What differs between the runtimes of a held head, as a port: the agent the
client library starts and its command, what the agent's environment gets and
loses, the reader of its stream, the command that names its session, where
there is one, the text of the role's start, and the optional start scripts.

Standard library only at run time; of the package it names, for annotations
alone, the events a session tells.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from .agent_session import SessionEvent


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


class HeldRuntimeProtocol(Protocol):
    """One runtime of a held head."""

    #: The library's name of the agent.
    name: str
    #: The command that names a session, sent with the name after it, or
    #: ``None`` where the runtime gives a session no name.
    name_command: str | None
    #: Scripts run by the held-head gate where the runtime needs them.
    start_scripts: StartScriptsProtocol | None

    def role_start(self, line: str) -> str:
        """The text that starts the role, made from the head's line, the
        sentence that tells the head its folder and its roles.  A runtime
        whose own hook says that line may leave it out."""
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
