"""What a session's stream holds alike whichever adapter speaks it: the check
of a fill and the joining of one message's parts.

It has no thread and no clock.
"""

from __future__ import annotations

from .agent_session import ContextFill


def fill_of(update: dict) -> ContextFill | None:
    """The fill a usage update carries, or ``None`` where its numbers make
    none."""
    used, size = update["used"], update["size"]
    if _whole(used) and _whole(size) and used >= 0 and size > 0:
        return ContextFill(used, size)
    return None


class LastMessage:
    """The message being said: the parts of one id joined, until a part of
    another id replaces it or it is taken."""

    def __init__(self) -> None:
        # The id and the joined text.
        self._message: tuple[str, str] | None = None

    def add(self, update: dict) -> None:
        """Hold one part of a message."""
        content = update["content"]
        if content["type"] != "text":
            return
        text = content["text"]
        message_id = update.get("messageId")
        # A part with no id is a notice of the adapter's own, which can come
        # between the head's last text and the end of the turn.
        if not text or message_id is None:
            return
        if self._message is not None and self._message[0] == message_id:
            text = self._message[1] + text
        self._message = (message_id, text)

    def take(self) -> str | None:
        """The text held, letting the message go."""
        message, self._message = self._message, None
        return None if message is None else message[1]


def _whole(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)
