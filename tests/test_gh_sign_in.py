"""Tests for sakshi.gh_sign_in: where the sign-in file of gh lies, whose it is,
and the write of the App's token, over real files."""

from __future__ import annotations

import json
import os
import stat
from collections.abc import Callable
from pathlib import Path

import pytest

from sakshi.gh_sign_in import GhSignIn, GhSignInError, hosts_file

NAME = "sakshi-app"
#: A token to be looked for in the words of an error.
SECRET = "ghs_SecretToken0123456789"
NEW_TOKEN = "ghs_NewToken9876543210"
#: The file as it is to be read back after a write of the new token.
WRITTEN = {
    "github.com": {
        "oauth_token": NEW_TOKEN,
        "user": "sakshi-app[bot]",
        "git_protocol": "https",
    },
}


def _look(sign_in: GhSignIn) -> None:
    sign_in.look(NAME)


def _write(sign_in: GhSignIn) -> None:
    sign_in.write(NAME, NEW_TOKEN)


ACTS = pytest.mark.parametrize("act", [_look, _write], ids=["look", "write"])


def _entry(**changes: object) -> dict[str, object]:
    """His own entry under the host, with ``changes`` laid over it."""
    return {"oauth_token": SECRET, "user": f"{NAME}[bot]",
            "git_protocol": "https", **changes}


def _json(value: object) -> bytes:
    return json.dumps(value).encode("utf-8")


def _refusal(act: Callable[[GhSignIn], None], path: Path) -> GhSignInError:
    with pytest.raises(GhSignInError) as caught:
        act(GhSignIn(path))
    return caught.value


# Where the file lies.


@pytest.mark.parametrize(
    ("environment", "place"),
    [
        ({"GH_CONFIG_DIR": "/gh-dir", "XDG_CONFIG_HOME": "/xdg"},
         "/gh-dir/hosts.yml"),
        ({"XDG_CONFIG_HOME": "/xdg"}, "/xdg/gh/hosts.yml"),
        ({}, "/home/someone/.config/gh/hosts.yml"),
        ({"GH_CONFIG_DIR": "", "XDG_CONFIG_HOME": "/xdg"},
         "/xdg/gh/hosts.yml"),
        ({"GH_CONFIG_DIR": "", "XDG_CONFIG_HOME": ""},
         "/home/someone/.config/gh/hosts.yml"),
    ],
    ids=["gh-config-dir", "xdg-config-home", "home",
         "gh-config-dir-empty", "both-empty"])
def test_the_place_of_the_file(
        environment: dict[str, str], place: str) -> None:
    assert hosts_file(environment, Path("/home/someone")) == Path(place)


# A free place, and his own file.


@pytest.mark.parametrize(
    "content", [None, b"", b" \n\t\n", b"{}", b"{}\n"],
    ids=["no-file", "empty", "white-space", "empty-object",
         "empty-object-and-newline"])
def test_a_file_of_nobodys_sign_in_is_free_and_written(
        tmp_path: Path, content: bytes | None) -> None:
    # Where there is no file, its folder is missing too.
    path = tmp_path / "gh" / "hosts.yml"
    if content is not None:
        path.parent.mkdir()
        path.write_bytes(content)
    sign_in = GhSignIn(path)

    sign_in.look(NAME)
    sign_in.write(NAME, NEW_TOKEN)

    assert json.loads(path.read_bytes()) == WRITTEN


def test_his_own_file_with_an_older_token_is_replaced(tmp_path: Path) -> None:
    path = tmp_path / "hosts.yml"
    path.write_text(
        '{"github.com": {"oauth_token": "ghs_OlderToken", '
        '"user": "sakshi-app[bot]", "git_protocol": "https"}}',
        encoding="utf-8")
    sign_in = GhSignIn(path)

    sign_in.look(NAME)
    sign_in.write(NAME, NEW_TOKEN)

    assert json.loads(path.read_bytes()) == WRITTEN


def test_the_written_file_is_its_owners_alone_and_his_own(
        tmp_path: Path) -> None:
    path = tmp_path / "gh" / "hosts.yml"
    sign_in = GhSignIn(path)

    sign_in.write(NAME, NEW_TOKEN)

    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert json.loads(path.read_bytes()) == WRITTEN
    sign_in.look(NAME)


# A file that is not his.


@ACTS
@pytest.mark.parametrize(
    "content",
    [
        _json({"github.com": _entry(user="someone")}),
        _json({"github.com": _entry(), "example.com": _entry()}),
        _json({"github.com": _entry(user="another-app[bot]")}),
        _json({"github.com": _entry(extra="value")}),
        _json({"github.com": {"oauth_token": SECRET,
                              "user": f"{NAME}[bot]"}}),
        _json({"github.com": _entry(git_protocol="ssh")}),
        _json({"github.com": _entry(oauth_token=[SECRET])}),
        _json({"github.com": SECRET}),
        _json([{"github.com": _entry()}]),
        (f"github.com:\n"
         f"    users:\n"
         f"        someone:\n"
         f"            oauth_token: {SECRET}\n"
         f"    git_protocol: https\n"
         f"    oauth_token: {SECRET}\n"
         f"    user: someone\n").encode("utf-8"),
        b"\xff\xfe" + SECRET.encode("utf-8"),
        b"[" * 100_000 + b"]" * 100_000,
    ],
    ids=["a-persons-sign-in", "another-host-beside-his", "another-apps-name",
         "an-extra-key", "a-missing-key", "git-over-ssh",
         "a-token-that-is-no-string", "a-host-that-is-no-object",
         "a-list-at-the-top", "a-yaml-file-of-gh", "no-utf-8",
         "nested-too-deep"])
def test_a_file_that_is_not_his_stays_as_it_was(
        tmp_path: Path, content: bytes,
        act: Callable[[GhSignIn], None]) -> None:
    path = tmp_path / "hosts.yml"
    path.write_bytes(content)

    error = _refusal(act, path)

    assert path.read_bytes() == content
    words = str(error)
    assert str(path) in words
    assert "he goes on once it is taken away" in words
    assert SECRET not in words
    assert error.__cause__ is None
    assert error.__context__ is None


# A file that cannot be read.


@ACTS
def test_a_folder_at_the_files_name_cannot_be_read(
        tmp_path: Path, act: Callable[[GhSignIn], None]) -> None:
    path = tmp_path / "hosts.yml"
    path.mkdir()

    words = str(_refusal(act, path))

    assert str(path) in words
    assert "cannot be read" in words
    assert path.is_dir()


@ACTS
def test_a_link_that_leads_nowhere_cannot_be_read(
        tmp_path: Path, act: Callable[[GhSignIn], None]) -> None:
    path = tmp_path / "hosts.yml"
    target = tmp_path / "nowhere" / "hosts.yml"
    path.symlink_to(target)

    words = str(_refusal(act, path))

    assert str(path) in words
    assert "cannot be read" in words
    assert path.is_symlink()
    assert os.readlink(path) == str(target)
    assert not target.parent.exists()
