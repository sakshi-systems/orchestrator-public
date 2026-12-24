"""The adapter's values: where it lies, the service's `PATH` with its commands
first, the two calls, and the version that its folder says was installed."""

import json
from pathlib import Path

import pytest

from sakshi.adapter import (
    adapter_folder,
    check,
    install,
    installed,
    service_path,
)

FOLDER = Path("/a state/adapter")


def test_the_adapter_has_a_folder_of_its_own_in_the_state_directory() -> None:
    assert adapter_folder(Path("/a state")) == FOLDER


def test_the_adapters_commands_stand_first_on_the_path_and_once() -> None:
    expected = "/a state/adapter/node_modules/.bin:/tools:/usr/bin"

    assert service_path("/tools:/usr/bin", FOLDER) == expected
    assert service_path(expected, FOLDER) == expected
    assert service_path(
        "/tools:/a state/adapter/node_modules/.bin:/usr/bin:"
        "/a state/adapter/node_modules/.bin", FOLDER) == expected


def test_npm_is_asked_for_the_one_version_in_the_adapters_folder() -> None:
    assert install(FOLDER) == [
        "npm", "install", "--prefix", "/a state/adapter", "--save-exact",
        "--engine-strict", "@agentclientprotocol/claude-agent-acp@0.119.2"]


def test_the_check_starts_the_claude_the_adapter_carries() -> None:
    assert check(FOLDER) == [
        "/a state/adapter/node_modules/.bin/claude-agent-acp",
        "--cli", "--version"]


def test_a_folder_with_no_file_says_no_version(tmp_path) -> None:
    folder = tmp_path / "adapter"

    assert installed(folder) is None

    folder.mkdir()

    assert installed(folder) is None


@pytest.mark.parametrize("data", [
    b"{",
    b'{"name": "\xff"}',
    b"[]",
    b'{"name": "adapter"}',
    b'{"dependencies": {"another": "1.2.3"}}',
], ids=["no JSON", "no UTF-8", "no object", "no dependencies",
        "another package alone"])
def test_a_file_that_does_not_say_gives_no_version(tmp_path, data) -> None:
    (tmp_path / "package.json").write_bytes(data)

    assert installed(tmp_path) is None


def test_the_version_is_read_beside_another_package(tmp_path) -> None:
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {
        "another": "4.5.6",
        "@agentclientprotocol/claude-agent-acp": "1.2.3"}}), encoding="utf-8")

    assert installed(tmp_path) == "1.2.3"
