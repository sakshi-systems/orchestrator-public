"""What a session's stream says, as the port's events, read one update at a
time.

An update is one ``dict`` of the Claude adapter's stream.  The reader holds the
message being said until its turn ends; it has no thread and no clock.
"""

from __future__ import annotations

from .agent_session import (
    CompactionCompleted,
    ContextFill,
    HeadSaid,
    SessionEvent,
)


class SessionReader:
    """Reads the updates of one session in the order they came.

    A named field an event rests on is read plainly, so that a changed adapter
    is told by the error and not passed over in silence.
    """

    def __init__(self) -> None:
        # The id and the joined text of the message said since the last end of
        # a turn.
        self._message: tuple[str, str] | None = None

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

    def _usage(self, update: dict) -> list[SessionEvent]:
        """The fill, and at a turn's end, which alone carries a cost, what was
        said last."""
        said = None
        if "cost" in update:
            # Taken first, so that a field that raises below leaves no message
            # to be told at a later turn's end.
            said, self._message = self._message, None
        used, size = update["used"], update["size"]
        events: list[SessionEvent] = []
        if _whole(used) and _whole(size) and used >= 0 and size > 0:
            events.append(ContextFill(used, size))
        if said is not None:
            events.append(HeadSaid(said[1]))
        return events

    def _part(self, update: dict) -> None:
        """Hold one part of the head's message."""
        content = update["content"]
        if content["type"] != "text":
            return
        text = content["text"]
        message_id = update.get("messageId")
        # A part with no id is a notice of the adapter's own, which can come
        # between the head's last text and the end of the turn.  A part with a
        # parent is a subagent's.
        if (not text or message_id is None
                or _claude_meta(update).get("parentToolUseId") is not None):
            return
        if self._message is not None and self._message[0] == message_id:
            text = self._message[1] + text
        self._message = (message_id, text)


def _whole(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _claude_meta(update: dict) -> dict:
    """The Claude adapter's own part of an update, empty where it has none."""
    return (update.get("_meta") or {}).get("claudeCode") or {}
