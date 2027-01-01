"""What opens a session in an agent of its own, as a port over the agent
session's and the held runtime's.

Of the package it names those two, and what an opening is handed of Sakshi's
tools, for annotations alone.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from .agent_session import (
        AgentSessionProtocol,
        SessionEvent,
        SessionUpdatesProtocol,
    )
    from .held_runtime import HeldRuntimeProtocol
    from .tool_parts import GivenTools


class AgentOpenerProtocol(Protocol):
    """What opens a session in an agent of its own."""

    async def open(
            self, *, cwd: Path, model: str, effort: str,
            session_id: str | None, environment: Mapping[str, str],
            runtime: HeldRuntimeProtocol,
            tell: Callable[[SessionEvent], None] | None = None,
            updates: SessionUpdatesProtocol | None = None,
            tools: GivenTools | None = None,
    ) -> AgentSessionProtocol:
        """Start an agent under the environment and open its session in cwd,
        raising AgentFailure when it cannot.  A ``session_id`` of ``None``
        begins a new session.

        ``runtime`` gives the agent's name, its command and the reader of its
        stream.  ``environment`` is already the agent's whole environment.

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
        answer came, so a told end does not say that the opening succeeded.

        ``tools`` is the server of Sakshi's tools that the session is given,
        with the key of this opening; with ``None`` it is given none."""
        ...
