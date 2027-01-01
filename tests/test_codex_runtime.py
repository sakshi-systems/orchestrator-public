"""What a Codex head's runtime gives: its name and the role's start, the
command of the adapter laid at this release's versions and the refusal of any
other, the environment with Sakshi's two hooks, and a reader for each
opening."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sakshi.codex_reader import CodexReader
from sakshi.codex_runtime import CodexRuntime
from sakshi.head_address import HeadAddress
from tests.test_adapter import lay

ADAPTER = "@agentclientprotocol/codex-acp"
CODEX = "@openai/codex"
CURRENT = {ADAPTER: "2.16.1", CODEX: "0.178.0"}

#: Everything the agent's `CODEX_CONFIG` holds.
CONFIG = {
    "hooks": {
        "SessionStart": [
            {"hooks": [
                {"type": "command",
                 "command": "sakshi hook session-start --held || true"},
            ]},
        ],
        "PreCompact": [
            {"matcher": "auto",
             "hooks": [
                 {"type": "command",
                  "command": """echo '{"continue": false, "stopReason": "The context is full, and Sakshi compacts a head only after its snapshot. To compact it now, send /compact."}'"""},
             ]},
        ],
        "state": {
            "/<session-flags>/config.toml:pre_compact:0:0": {
                "trusted_hash": "sha256:2a32cc4fbfba2b8ec09808125cea3e5922afa3950514ee5458031cb2155a31cd",
            },
            "/<session-flags>/config.toml:session_start:0:0": {
                "trusted_hash": "sha256:e174f5d1ea6a5a37dc4e77a19892f5d37fb81dd5edcba3e5d9ba9c598bc55318",
            },
        },
    },
}


def _laid(state: Path, dependencies: dict) -> None:
    folder = state / "codex-adapter"
    folder.mkdir()
    lay(folder, dependencies)


def test_the_runtime_is_codex_and_starts_the_role_as_codex_spells_it(
        tmp_path) -> None:
    runtime = CodexRuntime(tmp_path)

    assert runtime.name == "codex"
    assert runtime.role_start(
        "agent-architect", "Any line.") == "$agent-architect"
    assert runtime.role_start("agent-hand", "Any line.") == "$agent-hand"
    assert runtime.name_command == "/rename"


def test_the_address_carries_neither_a_name_nor_a_mode(tmp_path) -> None:
    assert CodexRuntime(tmp_path).address(
        "session-1", "repo-01") == HeadAddress(
            "codex", "session-1", None, None)


def test_the_command_is_the_adapter_laid_in_the_state_directory(
        tmp_path) -> None:
    _laid(tmp_path, CURRENT)

    assert CodexRuntime(tmp_path).command() == [
        str(tmp_path / "codex-adapter/node_modules/.bin/codex-acp")]


@pytest.mark.parametrize("dependencies", [
    None,
    {**CURRENT, ADAPTER: "2.16.0"},
    {**CURRENT, CODEX: "0.177.0"},
    {CODEX: CURRENT[CODEX]},
    {ADAPTER: CURRENT[ADAPTER]},
], ids=["no-folder", "older-adapter", "older-codex", "no-adapter", "no-codex"])
def test_no_command_without_the_adapter_of_this_release(
        tmp_path, dependencies) -> None:
    if dependencies is not None:
        _laid(tmp_path, dependencies)

    with pytest.raises(FileNotFoundError, match="sakshi setup"):
        CodexRuntime(tmp_path).command()


def test_the_environment_gets_the_hooks_and_loses_another_codex(
        tmp_path) -> None:
    base = {"PATH": "/usr/bin", "CODEX_PATH": "/tools/codex",
            "CODEX_CONFIG": "{}", "SAKSHI_STATE_DIR": str(tmp_path)}
    given = dict(base)

    environment = CodexRuntime(tmp_path).environment(base)

    assert set(environment) == {"PATH", "CODEX_CONFIG", "SAKSHI_STATE_DIR"}
    assert environment["PATH"] == "/usr/bin"
    assert environment["SAKSHI_STATE_DIR"] == str(tmp_path)
    assert json.loads(environment["CODEX_CONFIG"]) == CONFIG
    assert base == given


def test_each_opening_has_a_reader_of_its_own(tmp_path) -> None:
    runtime = CodexRuntime(tmp_path)
    first, second = runtime.reader(), runtime.reader()

    assert isinstance(first, CodexReader)
    assert isinstance(second, CodexReader)
    assert first is not second
