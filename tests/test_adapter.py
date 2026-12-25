"""The adapters' values: where each lies, the service's `PATH` with the commands
of the one handed to it first, the two calls, and what its folder says was
installed."""

import json
from pathlib import Path

import pytest

from sakshi.adapter import (
    CLAUDE,
    CODEX,
    adapter_folder,
    check,
    install,
    installed,
    named,
    service_path,
)

STATE = Path("/a state")
FOLDER = STATE / "adapter"

BOTH = pytest.mark.parametrize(
    "adapter", [CLAUDE, CODEX], ids=["Claude's", "Codex's"])


def lay(folder: Path, dependencies: dict) -> None:
    (folder / "package.json").write_text(
        json.dumps({"dependencies": dependencies}), encoding="utf-8")


@pytest.mark.parametrize("adapter, folder", [
    (CLAUDE, "/a state/adapter"),
    (CODEX, "/a state/codex-adapter"),
], ids=["Claude's", "Codex's"])
def test_an_adapter_has_a_folder_of_its_own_in_the_state_directory(
        adapter, folder) -> None:
    assert adapter_folder(adapter, STATE) == Path(folder)


def test_the_adapters_commands_stand_first_on_the_path_and_once() -> None:
    expected = "/a state/adapter/node_modules/.bin:/tools:/usr/bin"

    assert service_path("/tools:/usr/bin", FOLDER) == expected
    assert service_path(expected, FOLDER) == expected
    assert service_path(
        "/tools:/a state/adapter/node_modules/.bin:/usr/bin:"
        "/a state/adapter/node_modules/.bin", FOLDER) == expected


@pytest.mark.parametrize("adapter, folder, packages", [
    (CLAUDE, "/a state/adapter",
     ["@agentclientprotocol/claude-agent-acp@0.119.2"]),
    (CODEX, "/a state/codex-adapter",
     ["@agentclientprotocol/codex-acp@2.16.1", "@openai/codex@0.178.0"]),
], ids=["Claude's", "Codex's"])
def test_npm_is_asked_for_the_versions_in_the_adapters_folder_at_once(
        adapter, folder, packages) -> None:
    assert install(adapter, Path(folder)) == [
        "npm", "install", "--prefix", folder, "--save-exact",
        "--engine-strict", *packages]


@pytest.mark.parametrize("adapter, folder, call", [
    (CLAUDE, "/a state/adapter",
     ["/a state/adapter/node_modules/.bin/claude-agent-acp",
      "--cli", "--version"]),
    (CODEX, "/a state/codex-adapter",
     ["/a state/codex-adapter/node_modules/.bin/codex", "--version"]),
], ids=["Claude's", "Codex's"])
def test_the_check_starts_the_harness_the_adapter_carries(
        adapter, folder, call) -> None:
    assert check(adapter, Path(folder)) == call


@BOTH
def test_a_folder_with_no_file_names_nothing(tmp_path, adapter) -> None:
    folder = tmp_path / adapter.folder

    assert not installed(adapter, folder)
    assert not named(adapter, folder)

    folder.mkdir()

    assert not installed(adapter, folder)
    assert not named(adapter, folder)


@BOTH
@pytest.mark.parametrize("data", [
    b"{",
    b'{"name": "\xff"}',
    b"[]",
    b'{"name": "adapter"}',
    b'{"dependencies": {"another": "1.2.3"}}',
], ids=["no JSON", "no UTF-8", "no object", "no dependencies",
        "another package alone"])
def test_a_file_that_does_not_say_names_nothing(
        tmp_path, adapter, data) -> None:
    (tmp_path / "package.json").write_bytes(data)

    assert not installed(adapter, tmp_path)
    assert not named(adapter, tmp_path)


def test_an_older_version_is_named_beside_another_package_and_does_not_stand(
        tmp_path) -> None:
    lay(tmp_path, {
        "another": "4.5.6",
        "@agentclientprotocol/claude-agent-acp": "1.2.3"})

    assert not installed(CLAUDE, tmp_path)
    assert named(CLAUDE, tmp_path)


@pytest.mark.parametrize("dependencies, stands", [
    ({"another": "4.5.6", "@agentclientprotocol/codex-acp": "2.16.1",
      "@openai/codex": "0.178.0"}, True),
    ({"@agentclientprotocol/codex-acp": "1.2.3",
      "@openai/codex": "0.178.0"}, False),
    ({"@agentclientprotocol/codex-acp": "2.16.1",
      "@openai/codex": "0.179.0"}, False),
    ({"@agentclientprotocol/codex-acp": "2.16.1"}, False),
    ({"@openai/codex": "0.178.0"}, False),
], ids=["both at their versions", "the adapter at another",
        "Codex at another", "the adapter alone", "Codex alone"])
def test_codexs_adapter_stands_where_both_packages_are_at_their_versions(
        tmp_path, dependencies, stands) -> None:
    lay(tmp_path, dependencies)

    assert installed(CODEX, tmp_path) is stands
    assert named(CODEX, tmp_path)
