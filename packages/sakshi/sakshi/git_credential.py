"""The answer to git's question for a credential of github.com: the App's token
of the owner in the repository's path, made at each call.

What git asks is read as its ``key=value`` lines, and only a question for
``https`` at ``github.com`` that names an owner is answered.  What makes the App
of an owner is handed in, and it is called only once the question has passed.
"""

from __future__ import annotations

from collections.abc import Callable

from .token_renewal import AppProtocol


class GitCredentialError(Exception):
    """A question of git's that no token answers, in words that say why."""


async def answer_to(asked: str,
                    app_for: Callable[[str], AppProtocol]) -> str:
    """The lines that give git a token for what ``asked`` names, made as the
    App that ``app_for`` gives of the owner in its path."""
    given: dict[str, str] = {}
    # Split at the newline alone: other line breaks, such as a form feed, may
    # stand inside an address, and splitting at them would let a foreign
    # address name github.com as its host.
    for line in asked.split("\n"):
        key, parted, value = line.partition("=")
        if parted and key in ("protocol", "host", "path"):
            given[key] = value
    protocol = given.get("protocol")
    if protocol != "https":
        raise GitCredentialError(
            f"git named the protocol {protocol!r}; a token is given for "
            "'https' alone")
    host = given.get("host")
    if host != "github.com":
        raise GitCredentialError(
            f"git named the host {host!r}; a token is given for 'github.com' "
            "alone")
    owner = given.get("path", "").partition("/")[0]
    if not owner:
        raise GitCredentialError(
            "git named no owner in the path; set "
            "credential.https://github.com.useHttpPath to true")
    app = app_for(owner)
    installation = await app.installation()
    token = await app.token(installation.id)
    return f"username=x-access-token\npassword={token}\n"
