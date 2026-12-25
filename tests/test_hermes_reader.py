"""The reader of Hermes's stream: what the head said before a fill or at the end
of a turn, the completed compaction and the fill, and what is told to
nobody."""

from __future__ import annotations

import json

from sakshi.agent_session import (
    CompactionCompleted,
    ContextFill,
    HeadSaid,
)
from sakshi.hermes_reader import HermesReader


def _recorded(lines: str) -> list[dict]:
    return [json.loads(line) for line in lines.strip().splitlines()]


def _read(reader: HermesReader, updates: list[dict]) -> list:
    return [event for update in updates for event in reader.read(update)]


# Hermes's own updates, recorded on Hermes 1.1.1.

PLAIN_TURN = _recorded(r'''
{"content": {"text": "answer 2", "type": "text"}, "messageId": "4a8dd6a5-da03-4f81-987b-db2f246fcc5a", "sessionUpdate": "agent_message_chunk"}
{"size": 600000, "used": 1010, "sessionUpdate": "usage_update"}
''')

# With a model that does not stream, the text comes after the last fill.
UNSTREAMED_TURN = _recorded(r'''
{"size": 600000, "used": 1010, "sessionUpdate": "usage_update"}
{"content": {"text": "answer 2", "type": "text"}, "messageId": "20a5050d-fae5-4589-97a9-961b6e8ea613", "sessionUpdate": "agent_message_chunk"}
''')

TOOL_TURN = _recorded(r'''
{"content": {"text": "calling", "type": "text"}, "messageId": "ea78637c-c28b-4a1a-b4f1-c5aeb7bc68cd", "sessionUpdate": "agent_message_chunk"}
{"content": [{"content": {"text": "$ env | grep -c SAKSHI", "type": "text"}, "type": "content"}], "kind": "execute", "locations": [], "title": "terminal: env | grep -c SAKSHI", "toolCallId": "c16", "sessionUpdate": "tool_call"}
{"content": [{"content": {"text": "terminal result\n- **output:** 1\n- **exit_code:** 0", "type": "text"}, "type": "content"}], "kind": "execute", "status": "completed", "toolCallId": "c16", "sessionUpdate": "tool_call_update"}
{"size": 600000, "used": 5052, "sessionUpdate": "usage_update"}
{"content": {"text": "\n\nanswer 17", "type": "text"}, "messageId": "42a63e8e-b57c-4b94-a015-15b347bebe9c", "sessionUpdate": "agent_message_chunk"}
{"size": 600000, "used": 5080, "sessionUpdate": "usage_update"}
''')

COMPACTION = _recorded(r'''
{"content": {"text": "Compressed: 8 → 4 messages\nApprox request size: ~1,448 → ~1,327 tokens\n", "type": "text"}, "sessionUpdate": "agent_message_chunk"}
''')

NOTHING_COMPACTED = _recorded(r'''
{"content": {"text": "No changes from compression: 2 messages\nApprox request size: ~12,144 tokens (unchanged)\n", "type": "text"}, "sessionUpdate": "agent_message_chunk"}
''')

CANCELLED_TURN = _recorded(r'''
{"size": 600000, "used": 1079, "sessionUpdate": "usage_update"}
''')

QUOTA_REFUSED = _recorded(r'''
{"size": 600000, "used": 0, "sessionUpdate": "usage_update"}
{"content": {"text": "Billing or credits exhausted: HTTP 429: You exceeded your current quota, please check your plan and billing details.", "type": "text"}, "messageId": "6120d761-402d-46bd-ab3b-a31aa8189c5f", "sessionUpdate": "agent_message_chunk"}
''')

TITLE = _recorded(r'''
{"title": "one", "updatedAt": "2026-12-24T21:37:57.047439+00:00", "sessionUpdate": "session_info_update"}
''')

PLAIN_EVENTS = [ContextFill(1010, 600000), HeadSaid("answer 2")]


def _with_text(update: dict, text: str) -> dict:
    """A recorded part of a message, with its text changed."""
    return {**update, "content": {**update["content"], "text": text}}


def _reopened(opening: str) -> list[dict]:
    """The compaction, its text opening in another way."""
    update = COMPACTION[0]
    text = update["content"]["text"].replace("Compressed:", opening, 1)
    return [_with_text(update, text)]


# -- over the recordings ------------------------------------------------------


def test_a_plain_turn_tells_the_fill_and_the_message() -> None:
    assert _read(HermesReader(), PLAIN_TURN) == PLAIN_EVENTS


def test_a_turn_with_a_tool_drops_the_text_said_on_the_way() -> None:
    assert _read(HermesReader(), TOOL_TURN) == [
        ContextFill(5052, 600000),
        ContextFill(5080, 600000),
        HeadSaid("\n\nanswer 17"),
    ]


def test_a_compaction_tells_its_completion() -> None:
    assert _read(HermesReader(), COMPACTION) == [CompactionCompleted()]


def test_a_compact_that_compacted_nothing_tells_nothing() -> None:
    assert _read(HermesReader(), NOTHING_COMPACTED) == []


def test_a_cancelled_turn_tells_the_fill_alone() -> None:
    assert _read(HermesReader(), CANCELLED_TURN) == [
        ContextFill(1079, 600000)]


def test_a_turn_the_quota_refused_tells_the_fill_and_no_message() -> None:
    assert _read(HermesReader(), QUOTA_REFUSED) == [ContextFill(0, 600000)]


def test_a_title_tells_nothing() -> None:
    assert _read(HermesReader(), TITLE) == []


# -- over updates made from them ----------------------------------------------


def test_a_compaction_with_a_fallback_tells_its_completion() -> None:
    updates = _reopened("Compressed with fallback:")

    assert _read(HermesReader(), updates) == [CompactionCompleted()]


def test_another_opening_of_a_notice_tells_nothing() -> None:
    updates = _reopened("Compressed and saved")

    assert _read(HermesReader(), updates) == []


def test_a_message_that_opens_as_a_compaction_is_told_as_a_message() -> None:
    message, usage = PLAIN_TURN
    text = "Compressed: answer 2"

    events = _read(HermesReader(), [_with_text(message, text), usage])

    assert events == [ContextFill(1010, 600000), HeadSaid(text)]


# -- the end of a turn --------------------------------------------------------


def test_a_message_after_the_last_fill_is_told_at_the_turns_end() -> None:
    reader = HermesReader()
    fill, _message = UNSTREAMED_TURN

    assert _read(reader, UNSTREAMED_TURN) == [ContextFill(1010, 600000)]
    assert reader.turn_ended() == [HeadSaid("answer 2")]
    assert reader.read(fill) == [ContextFill(1010, 600000)]
    assert reader.turn_ended() == []


def test_a_streamed_message_is_told_once() -> None:
    reader = HermesReader()

    assert _read(reader, PLAIN_TURN) == PLAIN_EVENTS
    assert reader.turn_ended() == []
