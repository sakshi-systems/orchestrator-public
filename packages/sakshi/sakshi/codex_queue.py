"""Codex's queue, where a letter that `codex queue` sends waits for its
session: a table of a SQLite file in Codex's home, read only, its letters' ids
and sessions and never their text.  The file's form is Codex's and may change
with it.

Standard library only at run time.
"""

from __future__ import annotations

import contextlib
import sqlite3
from collections.abc import Mapping
from pathlib import Path

from .held_runtime import WaitingLetter

#: The queue's file in Codex's home.
_FILE = "queue_1.sqlite"
#: The two columns that are asked for; a letter's text is never read.
_WAITING = "SELECT id, thread_id FROM queued_items"


def codex_home(environment: Mapping[str, str], home: Path) -> Path:
    """Codex's home under ``environment`` and ``home``, as an absolute path.
    A variable set to nothing counts as absent."""
    if folder := environment.get("CODEX_HOME"):
        return Path(folder).absolute()
    return (home / ".codex").absolute()


class CodexQueue:
    """The letters that wait in the queue of the Codex whose home is
    ``home``.  Satisfies ``LetterQueueProtocol``."""

    name = "Codex's queue"
    sent_by = "codex queue"

    def __init__(self, home: Path) -> None:
        # Nothing is opened here: it is made on machines without Codex too.
        self.path = home / _FILE

    def read(self) -> list[WaitingLetter]:
        # Opened anew at each read, so a file Codex has replaced is the one
        # read.  The path is made a URI by ``as_uri``, which escapes what a URI
        # would take for its own.  A connection's own ``with`` does not close
        # it.
        with contextlib.closing(sqlite3.connect(
                f"{self.path.as_uri()}?mode=ro", uri=True)) as connection:
            return [WaitingLetter(letter, session)
                    for letter, session in connection.execute(_WAITING)]
