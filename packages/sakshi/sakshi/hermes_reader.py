"""What Hermes says in a session's stream, as the port's events, read one
update at a time.

An update is one ``dict`` of Hermes's stream.  Nothing in the stream marks a
turn's end, so the reader holds the message being said until the fill that
follows it or the end of a turn the session was given, whichever comes first:
with a model that does not stream, the text comes after the last fill.  It has
no thread and no clock.
"""

from __future__ import annotations

from .agent_session import (
    CompactionCompleted,
    HeadSaid,
    SessionEvent,
)
from .stream_parts import LastMessage, fill_of

# The openings of the text by which Hermes shows a compaction.  They are
# Hermes's words for people and the only sign of a compaction it gives.
_COMPACTION_OPENINGS = ("Compressed:", "Compressed with fallback:")


class HermesReader:
    """Reads the updates of one session in the order they came.

    A named field an event rests on is read plainly, so that a changed adapter
    is told by the error and not passed over in silence.
    """

    def __init__(self) -> None:
        # The message said since the last fill, tool call or end of a turn.
        self._message = LastMessage()

    def read(self, update: dict) -> list[SessionEvent]:
        """The events the update makes, none for most."""
        kind = update["sessionUpdate"]
        if kind == "usage_update":
            return self._usage(update)
        if kind == "tool_call":
            # The text held was said on the way to the tool.
            self._message.take()
        elif kind == "agent_message_chunk":
            # Hermes's own notices have no id, and a part of the head's
            # message has one.
            if update.get("messageId") is None:
                return self._notice(update)
            self._message.add(update)
        return []

    def turn_ended(self) -> list[SessionEvent]:
        """The message still held, which no fill came after."""
        said = self._message.take()
        return [] if said is None else [HeadSaid(said)]

    def _usage(self, update: dict) -> list[SessionEvent]:
        """The fill, and after it the message said before it."""
        # Taken first, so that a field that raises below leaves no message to
        # be told at a later fill.
        said = self._message.take()
        fill = fill_of(update)
        events: list[SessionEvent] = [] if fill is None else [fill]
        if said is not None:
            events.append(HeadSaid(said))
        return events

    def _notice(self, update: dict) -> list[SessionEvent]:
        """A completed compaction, where the notice shows one.  The message
        held stays."""
        content = update["content"]
        if (content["type"] == "text"
                and content["text"].startswith(_COMPACTION_OPENINGS)):
            return [CompactionCompleted()]
        return []
