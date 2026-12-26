"""Tests for sakshi.git_credential: which question of git's is answered, for
which owner, and with what, over a stand-in App."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

import pytest

from sakshi.git_credential import GitCredentialError, answer_to

INSTALLATION_ID = 77


@dataclass(frozen=True)
class _Installation:
    id: int
    name: str


class _App:
    """Answers both questions and records the installation its token was
    asked for."""

    def __init__(self) -> None:
        self.asked_for: list[int] = []

    async def installation(self) -> _Installation:
        return _Installation(INSTALLATION_ID, "sakshi-app")

    async def token(self, installation_id: int) -> str:
        self.asked_for.append(installation_id)
        return "ghs_token"


class _Maker:
    """Records each owner an App is made of."""

    def __init__(self) -> None:
        self.app = _App()
        self.owners: list[str] = []

    def __call__(self, owner: str) -> _App:
        self.owners.append(owner)
        return self.app


def test_a_call_of_git_s_is_answered_with_the_token_of_its_owner() -> None:
    maker = _Maker()
    asked = ("capability[]=authtype\n"
             "capability[]=state\n"
             "protocol=https\n"
             "host=github.com\n"
             "path=Own/repo.git\n"
             'wwwauth[]=Basic realm="GitHub"\n')

    answer = asyncio.run(answer_to(asked, maker))

    assert answer == "username=x-access-token\npassword=ghs_token\n"
    assert maker.owners == ["Own"]
    assert maker.app.asked_for == [INSTALLATION_ID]


def test_the_owner_is_the_first_part_of_a_longer_path() -> None:
    maker = _Maker()

    asyncio.run(answer_to(
        "protocol=https\nhost=github.com\npath=Own/repo.git/info/lfs\n",
        maker))

    assert maker.owners == ["Own"]


def test_a_form_feed_in_an_address_does_not_begin_a_line() -> None:
    maker = _Maker()

    with pytest.raises(GitCredentialError):
        asyncio.run(answer_to(
            "protocol=https\nhost=evil.example\n"
            "path=x\x0chost=github.com\x0cpath=Own/r\n",
            maker))

    assert maker.owners == []


@pytest.mark.parametrize("asked, word", [
    ("protocol=http\nhost=github.com\npath=Own/repo.git\n", "protocol"),
    ("protocol=https\nhost=evil.example\npath=Own/repo.git\n", "host"),
    ("protocol=https\nhost=github.com\n", "useHttpPath"),
    ("protocol=https\nhost=github.com\npath=/Own/repo.git\n", "useHttpPath"),
], ids=["not-https", "foreign-host", "no-path", "no-owner"])
def test_a_question_that_no_token_answers_makes_no_app(
        asked: str, word: str) -> None:
    maker = _Maker()

    with pytest.raises(GitCredentialError, match=word):
        asyncio.run(answer_to(asked, maker))

    assert maker.owners == []
