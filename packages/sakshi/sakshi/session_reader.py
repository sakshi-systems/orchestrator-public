"""What a session's stream says, as the port's events, read one update at a
time.

An update is one ``dict`` of the Claude adapter's stream.  The reader holds the
message being said until its turn ends; it has no thread and no clock.
"""

from __future__ import annotations

from .agent_session import (
    CompactionCompleted,
    HeadSaid,
    SessionEvent,
)
from .stream_parts import LastMessage, fill_of


class SessionReader:
    """Reads the updates of one session in the order they came.

    A named field an event rests on is read plainly, so that a changed adapter
    is told by the error and not passed over in silence.
    """

    def __init__(self) -> None:
        # The message said since the last end of a turn.
        self._message = LastMessage()

    def read(self, update: dict) -> list[SessionEvent]:
        """The events the update makes, none for most."""
        kind = update["sessionUpdate"]
        if kind == "usage_update":
            return self._usage(update)
        if kind == "agent_message_chunk":
            self._part(update)
        elif kind in ("tool_call", "tool_call_update"):
            if (_claude_meta(update).get("toolName") == "compact"
                    and update.get("status") == "completed"):
                return [CompactionCompleted()]
        return []

    def turn_ended(self) -> list[SessionEvent]:
        """None: the stream itself marks the turn's end."""
        return []

    def _usage(self, update: dict) -> list[SessionEvent]:
        """The fill, and at a turn's end, which alone carries a cost, what was
        said last."""
        said = None
        if "cost" in update:
            # Taken first, so that a field that raises below leaves no message
            # to be told at a later turn's end.
            said = self._message.take()
        fill = fill_of(update)
        events: list[SessionEvent] = [] if fill is None else [fill]
        if said is not None:
            events.append(HeadSaid(said))
        return events

    def _part(self, update: dict) -> None:
        """Hold one part of the head's message."""
        # A part with a parent is a subagent's.
        if _claude_meta(update).get("parentToolUseId") is None:
            self._message.add(update)


def _claude_meta(update: dict) -> dict:
    """The Claude adapter's own part of an update, empty where it has none."""
    return (update.get("_meta") or {}).get("claudeCode") or {}
