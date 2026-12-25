"""The values of the held heads' Hermes profile: the keys that are off in it,
the calls that ask, make and set, what an answer says and which `HERMES_HOME`
is the profile's own."""

import pytest

from sakshi.hermes_profile import (
    KEYS,
    ask,
    is_home_of_heads,
    is_off,
    make,
    switch_off,
)


def test_the_keys_are_those_of_the_compaction_and_the_memory() -> None:
    assert KEYS == (
        "compression.enabled",
        "memory.memory_enabled",
        "memory.user_profile_enabled")


def test_the_calls_ask_make_and_switch_off() -> None:
    assert ask("compression.enabled") == [
        "hermes", "-p", "sakshi-heads", "config", "get",
        "compression.enabled"]
    assert make() == [
        "hermes", "profile", "create", "sakshi-heads", "--clone", "--no-alias"]
    assert switch_off("compression.enabled") == [
        "hermes", "-p", "sakshi-heads", "config", "set",
        "compression.enabled", "false"]


@pytest.mark.parametrize("output", [
    "false\n",
    "A newer version is there.\nfalse\n",
    "false\nA newer version is there.\n",
])
def test_a_line_that_is_false_says_the_key_is_off(output) -> None:
    assert is_off(0, output)


@pytest.mark.parametrize("status, output", [
    (0, "true\n"),
    (1, "false\n"),
    (1, "Error: Profile 'sakshi-heads' does not exist."),
    (0, "the value is not false\n"),
], ids=["true", "failed", "no profile", "inside a line"])
def test_another_answer_does_not_say_the_key_is_off(status, output) -> None:
    assert not is_off(status, output)


@pytest.mark.parametrize("home", [
    "/home/person/.hermes/profiles/sakshi-heads",
    "/home/person/.hermes/profiles/sakshi-heads/",
])
def test_the_profiles_folder_is_the_home_of_the_heads(home) -> None:
    assert is_home_of_heads(home)


@pytest.mark.parametrize("home", [
    "",
    "/home/person/.hermes",
    "/home/person/.hermes/profiles/another",
    "/home/person/sakshi-heads",
])
def test_another_folder_is_not_the_home_of_the_heads(home) -> None:
    assert not is_home_of_heads(home)
