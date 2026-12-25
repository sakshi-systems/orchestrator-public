"""The sign-in as a GitHub App: the installation on an owner, and the token of
an installation.

Each question signs a JWT of its own with the App's key and makes one request
to GitHub, under one bound for the whole of it.  What does not go right is
raised as ``GitHubAppError``, whose words hold neither the key's text, the JWT
nor a token.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx
import jwt

from .failures import words_of

#: The seconds for the whole of a request, to the end of its answer.
_REQUEST_BOUND = 30
#: Where GitHub is asked.
_API = "https://api.github.com"
#: The seconds before the moment of signing at which a JWT is said to be issued.
_ISSUED_BEFORE = 60
#: The seconds after the moment of signing at which a JWT ends.
_ENDS_AFTER = 540
#: An App's name as it stands in its address on GitHub.
_SLUG = re.compile(r"[A-Za-z0-9-]+")
#: One word of printable ASCII.
_ONE_WORD = re.compile(r"[!-~]+")


class GitHubAppError(Exception):
    """A question that gave no answer, in words that hold no secret."""


@dataclass(frozen=True)
class Installation:
    """An installation of the App: its id and the App's name."""

    id: int
    name: str


def _json_or_none(content: bytes) -> object:
    """The parsed body, or ``None`` where it is no JSON."""
    try:
        return json.loads(content.decode("utf-8"))
    except (ValueError, RecursionError):
        return None


def _not_in_form(name: str) -> GitHubAppError:
    """An answer that went right in status and not in form.  Nothing of it is
    quoted, since it can hold a token."""
    return GitHubAppError(f"{name}: the answer is not in the form asked for")


class GitHubApp:
    """The App ``app_id`` on ``owner``, signed in by the key at ``key``.

    The installation and its token are two questions, since the caller looks
    at a file between them, and no token is made for a file that is not his.
    ``now`` is the wall clock in seconds.  ``transport`` carries the requests,
    and ``None`` stands for the library's own, so that a caller need not import
    the library.
    """

    def __init__(self, *, app_id: int, key: Path, owner: str,
                 now: Callable[[], float],
                 transport: httpx.AsyncBaseTransport | None) -> None:
        self._app_id = app_id
        self._key = key
        self._owner = owner
        self._now = now
        self._transport = transport

    async def installation(self) -> Installation:
        """The App's installation on the owner."""
        name = f"the installation of {self._owner}"
        answer = await self._ask(
            name, "GET", f"/users/{self._owner}/installation", 200)
        number = answer.get("id")
        slug = answer.get("app_slug")
        # ``bool`` is an ``int`` too, and no installation's id.
        if type(number) is not int or number <= 0:
            raise _not_in_form(name)
        if not isinstance(slug, str) or not _SLUG.fullmatch(slug):
            raise _not_in_form(name)
        return Installation(number, slug)

    async def token(self, installation_id: int) -> str:
        """A new token of an installation."""
        name = "the token of the installation"
        answer = await self._ask(
            name, "POST",
            f"/app/installations/{installation_id}/access_tokens", 201)
        token = answer.get("token")
        if not isinstance(token, str) or not _ONE_WORD.fullmatch(token):
            raise _not_in_form(name)
        return token

    def _sign(self) -> str:
        """A JWT of this moment, by the key as it lies now."""
        # The key's faults are of several types, so every one is caught.
        try:
            key = self._key.read_bytes()
            moment = int(self._now())
            return jwt.encode(
                {"iat": moment - _ISSUED_BEFORE, "exp": moment + _ENDS_AFTER,
                 "iss": str(self._app_id)},
                key, algorithm="RS256")
        except Exception as error:
            raise GitHubAppError(
                f"the key {self._key}: {words_of(error)}") from None

    async def _ask(self, name: str, method: str, path: str,
                   right: int) -> dict[str, object]:
        """Make one request and give the JSON object of an answer that went
        right with the status ``right``.  Anything else is raised under
        ``name``."""
        headers = {
            "Authorization": f"Bearer {self._sign()}",
            "Accept": "application/vnd.github+json",
        }
        # No error is chained to what is raised here, so that none shows the
        # answer.
        try:
            # The deadline bounds the whole request.  The library's own timeout
            # bounds only each wait for a next piece, and is switched off.
            async with asyncio.timeout(_REQUEST_BOUND):
                async with httpx.AsyncClient(
                        transport=self._transport, timeout=None,
                        follow_redirects=False) as client:
                    response = await client.request(
                        method, f"{_API}{path}", headers=headers)
        except TimeoutError:
            raise GitHubAppError(
                f"{name}: no answer came within {_REQUEST_BOUND} seconds"
            ) from None
        except httpx.RemoteProtocolError:
            # The library quotes the answer's bytes in these words, and an
            # answer can hold a token.
            raise GitHubAppError(
                f"{name}: the answer came broken or cut short") from None
        except Exception as error:
            raise GitHubAppError(f"{name}: {words_of(error)}") from None
        answer = _json_or_none(response.content)
        if response.status_code != right:
            words = f"{name}: GitHub answered {response.status_code}"
            message = (answer.get("message")
                       if isinstance(answer, dict) else None)
            if isinstance(message, str):
                words = f"{words}: {message}"
            raise GitHubAppError(words)
        if not isinstance(answer, dict):
            raise _not_in_form(name)
        return answer
