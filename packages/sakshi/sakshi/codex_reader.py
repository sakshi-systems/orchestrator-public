"""What Codex's adapter says in a session's stream, as the port's events, read
one update at a time.

An update is one ``dict`` of the Codex adapter's stream.  A turn ends where the
thread's status says it is no longer active.  The reader holds the message
being said and the compactions seen until then; it has no thread and no clock.
"""

from __future__ import annotations

from .agent_session import (
    CompactionCompleted,
    HeadSaid,
    SessionEvent,
)
from .stream_parts import LastMessage, fill_of

# The title of the tool call by which the adapter shows a compaction.  It is the
# adapter's text for people and the only sign of a compaction it gives, so it is
# looked at when the adapter's version changes.
_COMPACTION_TITLE = "Compact conversation"


class CodexReader:
    """Reads the updates of one session in the order they came.

    A named field an event rests on is read plainly, so that a changed adapter
    is told by the error and not passed over in silence.
    """

    def __init__(self) -> None:
        # The message said since the last end of a turn.
        self._message = LastMessage()
        # The ids of the compaction calls seen in the current turn.
        self._compactions: set[str] = set()

    def read(self, update: dict) -> list[SessionEvent]:
        """The events the update makes, none for most."""
        kind = update["sessionUpdate"]
        if kind == "usage_update":
            fill = fill_of(update)
            return [] if fill is None else [fill]
        if kind == "agent_message_chunk":
            self._message.add(update)
        elif kind == "tool_call":
            if update["title"] == _COMPACTION_TITLE:
                self._compactions.add(update["toolCallId"])
        elif kind == "tool_call_update":
            if (update.get("status") == "completed"
                    and update["toolCallId"] in self._compactions):
                return [CompactionCompleted()]
        elif kind == "session_info_update":
            return self._info(update)
        return []

    def turn_ended(self) -> list[SessionEvent]:
        """None: the stream itself marks the turn's end."""
        return []

    def _info(self, update: dict) -> list[SessionEvent]:
        """What was said last, where the update ends a turn at rest.  A turn
        that ends any other way tells its message to nobody, then or later."""
        codex = (update.get("_meta") or {}).get("codex") or {}
        status = codex.get("threadStatus")
        # An update with no status, as a title's, says nothing of the turn, and
        # an active one can come in the middle of it.
        if status is None or (
                isinstance(status, dict) and status.get("type") == "active"):
            return []
        # Taken and forgotten first, so that a status that raises below leaves
        # nothing for a later turn.
        said = self._message.take()
        self._compactions.clear()
        if status["type"] == "idle" and said is not None:
            return [HeadSaid(said)]
        return []
