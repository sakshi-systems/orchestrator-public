"""Check the snapshot a held head names before admitting compaction.

The word is the last line of what the head said. The snapshot must be a file
in the head's folder itself, links resolved, newer than the stored floor.
"""

from __future__ import annotations

import os
import stat

from .head_words import COMPACT_READY
from .held_head import HeldHead
from .held_list import HeldEntry, HeldList

#: What a head is told where its word names no good snapshot.
_REFUSAL = (
    "Not compacted: the path you named is no file of yours that lies in "
    "{folder} and is newer than the last compaction. Write your "
    "snapshot there, then say it again, on the last line of an answer and "
    "alone on it:\n"
    f"{COMPACT_READY} <absolute path of the snapshot>"
)


def _named_path(text: str) -> str | None:
    """The path the head's word names, empty where the token stands alone, or
    ``None`` where the text ends in no word."""
    last = text.rstrip().rpartition("\n")[2]
    if last == COMPACT_READY:
        return ""
    if last.startswith(f"{COMPACT_READY} "):
        return last.removeprefix(f"{COMPACT_READY} ").strip()
    return None


def _is_good(path: str, entry: HeldEntry) -> bool:
    """Whether the path is absolute and names a regular file of the head's
    folder that is newer than the entry's ``since``.  Whatever the file system
    refuses makes it not good."""
    if not os.path.isabs(path):
        return False
    try:
        status = os.stat(path)
        # The directories are compared as directories and never by their text:
        # a folder may be reached through a link.
        return (stat.S_ISREG(status.st_mode)
                and status.st_mtime > entry.since
                and os.path.samefile(
                    os.path.dirname(os.path.realpath(path, strict=True)),
                    entry.folder))
    except (OSError, ValueError):
        return False


class ContextCycle:
    """What one head's context, and its words about it, lead to.  Satisfies
    ``HeadListenerProtocol``."""

    def __init__(self, folder: str, *, head: HeldHead,
                 entries: HeldList) -> None:
        self._folder = folder
        self._head = head
        self._entries = entries

    def said(self, text: str) -> None:
        """Compact the head on a word that names a good snapshot, and tell it
        what is missing on any other word.

        A word is passed over while a compaction is under way, and so is one of
        a head with no entry.
        """
        # Snapshot validation and compaction admission happen synchronously.
        path = _named_path(text)
        if path is None or self._head.compacting:
            return
        entry = self._entries.get(self._folder)
        if entry is None:
            return
        if _is_good(path, entry):
            self._head.compact()
        else:
            self._head.tell(_REFUSAL.format(folder=entry.folder))
