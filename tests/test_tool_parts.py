"""The parts of the heads' tools: the keys that name who asks, and what an
opening of a session is handed and gives back."""

from __future__ import annotations

from sakshi.tool_parts import GivenTools, HeadKeys, ToolsGiver

FOLDER = "/work/repo/.ai-factory/architects/someone/01"
URL = "http://127.0.0.1:5000/mcp"


def test_two_keys_of_one_folder_differ_and_both_name_it() -> None:
    keys = HeadKeys()

    first, second = keys.make(FOLDER), keys.make(FOLDER)

    assert first != second
    assert keys.folder_of(first) == keys.folder_of(second) == FOLDER


def test_a_withdrawn_key_leaves_the_other() -> None:
    keys = HeadKeys()
    first, second = keys.make(FOLDER), keys.make(FOLDER)

    keys.withdraw(first)
    keys.withdraw(first)

    assert keys.folder_of(first) is None
    assert keys.folder_of(second) == FOLDER


def test_an_unknown_key_names_nobody() -> None:
    keys = HeadKeys()
    keys.make(FOLDER)

    assert keys.folder_of("no-such-key") is None


def test_the_giver_hands_the_server_with_a_key_of_the_folder() -> None:
    keys = HeadKeys()
    giver = ToolsGiver(keys, "sakshi", URL)

    given = giver.give(FOLDER)

    assert given == GivenTools("sakshi", URL, given.key)
    assert keys.folder_of(given.key) == FOLDER


def test_what_is_taken_back_withdraws_its_key_alone() -> None:
    keys = HeadKeys()
    giver = ToolsGiver(keys, "sakshi", URL)
    first, second = giver.give(FOLDER), giver.give(FOLDER)

    giver.take_back(first)

    assert keys.folder_of(first.key) is None
    assert keys.folder_of(second.key) == FOLDER
