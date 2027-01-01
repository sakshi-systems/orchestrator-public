"""What the heads' tools are made of: a tool and its answer, the keys by which
Sakshi knows who asks, what one opening of a session is handed, and the socket
the tools are served at.

Standard library only, so that what makes a tool and what hands one out import
nothing of the door that serves them.
"""

from __future__ import annotations

import secrets
import socket
from collections.abc import Awaitable, Callable, Mapping
from typing import NamedTuple

#: The name of Sakshi's server among the servers of a session.
SERVER_NAME = "sakshi"

#: The address the tools are served at, which the bind, the tools' URL and the
#: agents' ``NO_PROXY`` all read.
TOOLS_HOST = "127.0.0.1"


class ToolAnswer(NamedTuple):
    """What a tool answers a call with."""

    text: str
    failed: bool = False


class Tool(NamedTuple):
    """One tool.  Every field of it is a string a call has to give."""

    name: str
    description: str
    #: Each field's name with its description.
    fields: Mapping[str, str]
    #: Called with the folder of who asks and the fields.
    act: Callable[[str, Mapping[str, str]], Awaitable[ToolAnswer]]


class HeadKeys:
    """The keys of the sessions that are open, each naming its head's folder.
    They are held in memory alone."""

    def __init__(self) -> None:
        self._folders: dict[str, str] = {}

    def make(self, folder: str) -> str:
        """A new key that names the folder."""
        key = secrets.token_urlsafe(32)
        self._folders[key] = folder
        return key

    def folder_of(self, key: str) -> str | None:
        """The folder the key names, or ``None`` for a key that is not known."""
        return self._folders.get(key)

    def withdraw(self, key: str) -> None:
        """Forget the key.  No other key is touched, and one already gone is no
        fault."""
        self._folders.pop(key, None)


class GivenTools(NamedTuple):
    """What one opening of a session is handed to reach the tools."""

    name: str
    url: str
    key: str


class ToolsGiver:
    """Hands each opening the server's name and address with a key of its
    own."""

    def __init__(self, keys: HeadKeys, name: str, url: str) -> None:
        self._keys = keys
        self._name = name
        self._url = url

    def give(self, folder: str) -> GivenTools:
        """What one opening for this folder is handed, its key new at every
        call."""
        return GivenTools(self._name, self._url, self._keys.make(folder))

    def take_back(self, given: GivenTools) -> None:
        """Withdraw the key of what was given."""
        self._keys.withdraw(given.key)


def bind_tools_socket() -> socket.socket:
    """Bind a listening socket on the loopback address, at a port the system
    picks, and return it.  One that cannot be bound is a refused start."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listener.bind((TOOLS_HOST, 0))
        listener.listen()
    except OSError as e:
        listener.close()
        raise SystemExit(f"Cannot bind the tools' socket: {e}")
    return listener


def tools_url(listener: socket.socket) -> str:
    """The address of the server that listens at this socket."""
    return f"http://{TOOLS_HOST}:{listener.getsockname()[1]}/mcp"
