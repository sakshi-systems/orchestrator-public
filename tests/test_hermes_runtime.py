"""What a Hermes head's runtime gives: its name, no command for a session's
name, the role's start with the head's line, the command of the held heads'
profile, the environment without Sakshi's head and state paths, and a reader
for each opening."""

from __future__ import annotations

from foundation.locator import HeadAddress

from sakshi.hermes_reader import HermesReader
from sakshi.hermes_runtime import HermesRuntime


def test_the_runtime_is_hermes_and_its_start_carries_the_line() -> None:
    runtime = HermesRuntime()

    assert runtime.name == "hermes"
    assert runtime.name_command is None
    assert runtime.role_start(
        "agent-architect", "Any line.") == "/agent-architect Any line."
    assert runtime.role_start(
        "agent-hand", "Any line.") == "/agent-hand Any line."


def test_the_address_carries_neither_a_name_nor_a_mode() -> None:
    assert HermesRuntime().address("session-1", "repo-01") == HeadAddress(
        "hermes", "session-1", None, None)


def test_the_command_is_hermes_under_the_heads_profile() -> None:
    assert HermesRuntime().command() == [
        "hermes", "-p", "sakshi-heads", "acp"]


def test_the_environment_loses_sakshi_s_head_and_state_paths() -> None:
    base = {"PATH": "/usr/bin", "HOME": "/home/someone",
            "SAKSHI_HEAD": "/work/head", "SAKSHI_STATE_DIR": "/state/sakshi"}
    given = dict(base)

    environment = HermesRuntime().environment(base)

    assert environment == {"PATH": "/usr/bin", "HOME": "/home/someone"}
    assert base == given


def test_an_environment_with_no_head_s_address_comes_back_equal() -> None:
    base = {"PATH": "/usr/bin", "HOME": "/home/someone"}

    assert HermesRuntime().environment(base) == base


def test_each_opening_has_a_reader_of_its_own() -> None:
    runtime = HermesRuntime()
    first, second = runtime.reader(), runtime.reader()

    assert isinstance(first, HermesReader)
    assert isinstance(second, HermesReader)
    assert first is not second
