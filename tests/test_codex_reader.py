"""The reader of Codex's stream: what the head said at a turn's end, the
completed compaction and the fill, what is told to nobody, and that the end of
a turn the session was given tells nothing."""

from __future__ import annotations

import json

from sakshi.agent_session import (
    CompactionCompleted,
    ContextFill,
    HeadSaid,
)
from sakshi.codex_reader import CodexReader


def _recorded(lines: str) -> list[dict]:
    return [json.loads(line) for line in lines.strip().splitlines()]


def _read(reader: CodexReader, updates: list[dict]) -> list:
    return [event for update in updates for event in reader.read(update)]


# The adapter's own updates, recorded on codex-acp 2.16.1.

PLAIN_TURN = _recorded(r'''
{"sessionUpdate": "session_info_update", "_meta": {"codex": {"threadStatus": {"type": "active", "activeFlags": []}}}}
{"sessionUpdate": "agent_message_chunk", "messageId": "msg_1", "content": {"type": "text", "text": "answer 1"}}
{"sessionUpdate": "usage_update", "used": 1010, "size": 95000}
{"sessionUpdate": "session_info_update", "_meta": {"codex": {"threadStatus": {"type": "idle"}}}}
''')

COMPACTION = _recorded(r'''
{"sessionUpdate": "session_info_update", "_meta": {"codex": {"threadStatus": {"type": "active", "activeFlags": []}}}}
{"sessionUpdate": "tool_call", "toolCallId": "01a2a983-a578-7233-b629-5d81741dac37", "kind": "think", "title": "Compact conversation", "status": "in_progress"}
{"sessionUpdate": "usage_update", "used": 60010, "size": 95000}
{"sessionUpdate": "usage_update", "used": 2010, "size": 95000}
{"sessionUpdate": "usage_update", "used": 12731, "size": 95000}
{"sessionUpdate": "tool_call_update", "toolCallId": "01a2a983-a578-7233-b629-5d81741dac37", "status": "completed"}
{"sessionUpdate": "session_info_update", "_meta": {"codex": {"threadStatus": {"type": "idle"}}}}
''')

CANCELLED_COMPACTION = _recorded(r'''
{"sessionUpdate": "session_info_update", "_meta": {"codex": {"threadStatus": {"type": "active", "activeFlags": []}}}}
{"sessionUpdate": "tool_call", "toolCallId": "01a2a988-26a7-7091-87cc-128d4e6eb5f5", "kind": "think", "title": "Compact conversation", "status": "in_progress"}
{"sessionUpdate": "session_info_update", "_meta": {"codex": {"threadStatus": {"type": "idle"}}}}
''')

QUOTA_CUT = _recorded(r'''
{"sessionUpdate": "session_info_update", "_meta": {"codex": {"threadStatus": {"type": "active", "activeFlags": []}}}}
{"sessionUpdate": "session_info_update", "_meta": {"codex": {"threadStatus": {"type": "systemError"}}}}
{"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "You’ve hit your usage limit. Visit https://chatgpt.com/settings/usage to purchase more credits or try again at Dec 27th, 2026 7:31 AM.\n\n"}}
''')

HOOK_ENDED = _recorded(r'''
{"sessionUpdate": "session_info_update", "_meta": {"codex": {"threadStatus": {"type": "active", "activeFlags": []}}}}
{"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "PreCompact hook stopped the turn: The context is full, and nothing compacts it but Sakshi.\n\n"}}
{"sessionUpdate": "session_info_update", "_meta": {"codex": {"threadStatus": {"type": "idle"}}}}
''')

SUBAGENT = _recorded(r'''
{"sessionUpdate": "tool_call", "toolCallId": "call_5", "kind": "other", "title": "Start subagent sub", "status": "in_progress", "rawInput": {"agentThreadId": "01a2a988-3693-75b1-9bb9-4b3b52a041b3", "agentPath": "/root/sub", "activityKind": "started"}}
{"sessionUpdate": "tool_call_update", "toolCallId": "call_5", "status": "completed"}
''')

PLAIN_EVENTS = [ContextFill(1010, 95000), HeadSaid("answer 1")]

COMPACTION_EVENTS = [
    ContextFill(60010, 95000),
    ContextFill(2010, 95000),
    ContextFill(12731, 95000),
    CompactionCompleted(),
]


def _part(text: str, message_id: str) -> dict:
    """The plain turn's part of a message, with its id and text changed."""
    update = PLAIN_TURN[1]
    return {**update, "messageId": message_id,
            "content": {**update["content"], "text": text}}


# -- over the recordings ------------------------------------------------------


def test_a_plain_turn_tells_the_fill_and_the_message() -> None:
    assert _read(CodexReader(), PLAIN_TURN) == PLAIN_EVENTS


def test_a_compaction_tells_the_fills_and_its_completion() -> None:
    assert _read(CodexReader(), COMPACTION) == COMPACTION_EVENTS


def test_a_cancelled_compaction_is_told_in_no_turn() -> None:
    reader = CodexReader()

    assert _read(reader, CANCELLED_COMPACTION) == []

    active, call, idle = CANCELLED_COMPACTION
    completed = {**COMPACTION[-2], "toolCallId": call["toolCallId"]}
    assert _read(reader, [active, completed, idle]) == []


def test_a_turn_the_quota_cut_tells_nothing() -> None:
    reader = CodexReader()

    assert _read(reader, QUOTA_CUT) == []
    assert _read(reader, PLAIN_TURN) == PLAIN_EVENTS


def test_a_turn_the_hook_ended_tells_nothing() -> None:
    assert _read(CodexReader(), HOOK_ENDED) == []


def test_a_subagents_tool_calls_tell_nothing() -> None:
    assert _read(CodexReader(), SUBAGENT) == []


# -- over updates made from them ----------------------------------------------


def test_a_message_of_a_failed_turn_is_told_at_no_later_end() -> None:
    reader = CodexReader()
    active, system_error = QUOTA_CUT[:2]

    assert _read(reader, [
        active, _part("COMPACT_READY /x", "msg_1"), system_error]) == []

    assert _read(reader, COMPACTION) == COMPACTION_EVENTS


def test_the_last_of_two_messages_is_told_joined() -> None:
    active, idle = PLAIN_TURN[0], PLAIN_TURN[-1]

    events = _read(CodexReader(), [
        active, _part("first", "msg_1"), _part("the ", "msg_2"),
        _part("last", "msg_2"), idle])

    assert events == [HeadSaid("the last")]


def test_the_end_of_a_given_turn_tells_nothing_and_keeps_the_message() -> None:
    reader = CodexReader()
    active, message, _usage, idle = PLAIN_TURN
    _read(reader, [active, message])

    assert reader.turn_ended() == []
    assert reader.read(idle) == [HeadSaid("answer 1")]


def test_a_fill_above_the_size_is_told() -> None:
    update = {**PLAIN_TURN[2], "used": 96010}

    assert CodexReader().read(update) == [ContextFill(96010, 95000)]
