"""The sign-in file of ``gh``: where it lies, whose it is, and the write of the
App's token into it.

``gh`` reads the file as YAML and takes JSON for it, so it is written as JSON.
A file is written only where it holds nobody's sign-in or is in the very form
written here, under the App's own name; any other is left as it stands.  What
is not his to write is raised as ``GhSignInError``, whose words quote nothing
of what the file holds.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

from foundation.whole_file import write_whole

from .failures import words_of

#: The name of the file in ``gh``'s folder.
_FILE = "hosts.yml"
#: The one host of his sign-in.
_HOST = "github.com"


class GhSignInError(Exception):
    """The file is not his to write, in words that quote nothing of it."""


def hosts_file(environment: Mapping[str, str], home: Path) -> Path:
    """The file ``gh`` reads under ``environment`` and ``home``.  A variable
    set to nothing counts as absent."""
    if folder := environment.get("GH_CONFIG_DIR"):
        return Path(folder) / _FILE
    if folder := environment.get("XDG_CONFIG_HOME"):
        return Path(folder) / "gh" / _FILE
    return home / ".config" / "gh" / _FILE


def _own_form(name: str, token: str) -> dict[str, dict[str, str]]:
    """His own sign-in under the App ``name``, as it is written and as it is
    known again."""
    return {_HOST: {"oauth_token": token, "user": f"{name}[bot]",
                    "git_protocol": "https"}}


def _held(content: bytes) -> object:
    """What a file's bytes hold: the empty object where they are white space
    alone, the parsed value where they are JSON, and ``None`` where they are
    neither."""
    # The errors of the decoding and the parsing carry the text they read, so
    # none leaves here.
    try:
        text = content.decode("utf-8")
        if not text.strip():
            return {}
        return json.loads(text)
    except (ValueError, RecursionError):
        return None


def _is_own(held: object, name: str) -> bool:
    """Whether ``held`` is his own sign-in under ``name``, with any token."""
    if not isinstance(held, dict):
        return False
    entry = held.get(_HOST)
    if not isinstance(entry, dict):
        return False
    token = entry.get("oauth_token")
    # The whole form is compared, so that nothing may stand beside it.
    return isinstance(token, str) and held == _own_form(name, token)


class GhSignIn:
    """The sign-in file of ``gh`` at ``path``."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def look(self, name: str) -> None:
        """Return where the file is free to be written or is his own under the
        App ``name``, and raise ``GhSignInError`` otherwise."""
        try:
            content = self._path.read_bytes()
        except FileNotFoundError:
            # A link that leads nowhere reads as no file, and is no free place.
            if not self._path.is_symlink():
                return
            raise self._unreadable("it is a link that leads nowhere") from None
        except OSError as error:
            raise self._unreadable(words_of(error)) from None
        held = _held(content)
        if held == {} or _is_own(held, name):
            return
        raise GhSignInError(
            f"{self._path} is not Sakshi's own sign-in; "
            "he goes on once it is taken away")

    def write(self, name: str, token: str) -> None:
        """Lay the token of the App ``name`` in the file, where it is free or
        his own at this moment.  An ``OSError`` of the write itself goes up as
        it is."""
        self.look(name)
        write_whole(self._path, json.dumps(_own_form(name, token)))

    def _unreadable(self, why: str) -> GhSignInError:
        """A file of which nobody can tell whose it is."""
        return GhSignInError(
            f"{self._path} cannot be read: {why}; "
            "he goes on once it is taken away")
