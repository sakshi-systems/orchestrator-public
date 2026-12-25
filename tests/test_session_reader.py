"""The reader of a session's updates: what the head said at a turn's end, the
completed compaction and the fill, what raises or is passed over, and that the
end of a turn the session was given tells nothing."""

from __future__ import annotations

import pytest

from sakshi.agent_session import (
    CompactionCompleted,
    ContextFill,
    HeadSaid,
)
from sakshi.session_reader import SessionReader


def _usage(used: int = 100, size: int = 1000, *, cost: bool = True) -> dict:
    """A usage update, which ends a turn where it carries a cost."""
    update = {"sessionUpdate": "usage_update", "used": used, "size": size}
    if cost:
        update["cost"] = {"amount": 0.5, "currency": "USD"}
    return update


def _part(text: str, message_id: str | None = "m1",
          parent: str | None = None) -> dict:
    update = {"sessionUpdate": "agent_message_chunk",
              "content": {"type": "text", "text": text}}
    if message_id is not None:
        update["messageId"] = message_id
    if parent is not None:
        update["_meta"] = {"claudeCode": {"parentToolUseId": parent}}
    return update


def _tool(kind: str = "tool_call_update", status: str | None = "completed",
          tool: str = "compact") -> dict:
    update = {"sessionUpdate": kind, "toolCallId": "t1",
              "_meta": {"claudeCode": {"toolName": tool}}}
    if status is not None:
        update["status"] = status
    return update


def _read(reader: SessionReader, *updates: dict) -> list:
    return [event for update in updates for event in reader.read(update)]


FILL = ContextFill(100, 1000)


# -- what the head said -------------------------------------------------------


def test_the_last_message_of_a_turn_is_told_at_its_end_joined() -> None:
    events = _read(
        SessionReader(), _part("first", "m1"), _part("the ", "m2"),
        _part("last", "m2"), _usage())

    assert events == [FILL, HeadSaid("the last")]


def test_a_subagents_part_leaves_the_heads_message_whole() -> None:
    events = _read(
        SessionReader(), _part("the ", "m1"),
        _part("a subagent's", "m2", parent="t1"), _part("head", "m1"),
        _usage())

    assert events == [FILL, HeadSaid("the head")]


def test_a_part_with_no_id_leaves_the_last_message_the_one_told() -> None:
    events = _read(
        SessionReader(), _part("said"), _part("a notice", None), _usage())

    assert events == [FILL, HeadSaid("said")]


def test_two_ends_after_one_message_tell_it_once() -> None:
    events = _read(SessionReader(), _part("said"), _usage(), _usage())

    assert events == [FILL, HeadSaid("said"), FILL]


def test_an_end_with_no_message_tells_only_the_fill() -> None:
    assert _read(SessionReader(), _usage()) == [FILL]


# -- a compaction -------------------------------------------------------------


@pytest.mark.parametrize("kind", ["tool_call", "tool_call_update"])
def test_a_completed_compaction_is_told_once(kind) -> None:
    events = _read(
        SessionReader(), _tool("tool_call", "in_progress"), _tool(kind))

    assert events == [CompactionCompleted()]


@pytest.mark.parametrize(("status", "tool"), [
    ("in_progress", "compact"),
    ("failed", "compact"),
    (None, "compact"),
    ("completed", "Bash"),
], ids=["in-progress", "failed", "no-status", "another-tool"])
def test_no_other_tool_update_is_a_compaction(status, tool) -> None:
    update = _tool(status=status, tool=tool)

    assert SessionReader().read(update) == []


# -- the fill -----------------------------------------------------------------


def test_a_fill_is_given_with_a_cost() -> None:
    assert SessionReader().read(_usage()) == [FILL]


def test_a_fill_without_a_cost_keeps_the_message_for_the_end() -> None:
    reader = SessionReader()

    assert _read(reader, _part("said"), _usage(cost=False)) == [FILL]
    assert reader.read(_usage()) == [FILL, HeadSaid("said")]


def test_the_end_of_a_given_turn_tells_nothing_and_keeps_the_message() -> None:
    reader = SessionReader()
    reader.read(_part("said"))

    assert reader.turn_ended() == []
    assert reader.read(_usage()) == [FILL, HeadSaid("said")]


def test_a_size_of_zero_is_no_fill_and_still_ends_the_turn() -> None:
    events = _read(SessionReader(), _part("said"), _usage(size=0))

    assert events == [HeadSaid("said")]


def test_an_end_that_cannot_be_read_still_lets_the_message_go() -> None:
    reader = SessionReader()
    reader.read(_part("said"))
    broken = _usage()
    del broken["used"]

    with pytest.raises(KeyError):
        reader.read(broken)

    assert reader.read(_usage()) == [FILL]
