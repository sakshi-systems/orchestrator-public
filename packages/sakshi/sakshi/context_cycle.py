"""One held head's context cycle: the notice that asks the head whether it is
ready to compact, the head's word that it is, the look for the snapshot the
word names, and what follows from it, the compaction or the one turn that says
what is missing.

A notice is due when the context has filled half of its window, and again at
each further tenth; below a half the notices begin anew.

The word is the last line of what the head said.  The snapshot is good where it
is a file in the head's folder itself, links resolved, newer than the time the
head's entry keeps.

Nothing of the client library, of Sakshi's root, of the alerts or of an engine
is imported.
"""

from __future__ import annotations

import os
import stat

from .agent_session import ContextFill
from .held_head import HeldHead
from .held_list import HeldEntry, HeldList

#: The token of the head's word.
_WORD = "COMPACT_READY"
#: What a head is told where its word names no good snapshot.
_REFUSAL = (
    "Not compacted: the path you named is no file of yours that lies in "
    "{folder} and is newer than the last notice or compaction. Write your "
    "snapshot there, then say it again, on the last line of an answer and "
    "alone on it:\n"
    f"{_WORD} <absolute path of the snapshot>"
)
#: What a head is asked when its context has filled a further tenth.
_NOTICE = (
    "Your context is {percent}% full: {used} of {size} tokens. When your work "
    "comes to a pause, are you ready to compact? Write your snapshot into "
    "{folder} first, after this message. Then end any answer with this as its "
    "last line, alone on it, and Sakshi compacts the session and starts you "
    "again:\n"
    f"{_WORD} <absolute path of the snapshot>"
)


def _named_path(text: str) -> str | None:
    """The path the head's word names, empty where the token stands alone, or
    ``None`` where the text ends in no word."""
    last = text.rstrip().rpartition("\n")[2]
    if last == _WORD:
        return ""
    if last.startswith(f"{_WORD} "):
        return last.removeprefix(f"{_WORD} ").strip()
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

    def filled(self, fill: ContextFill) -> None:
        """Ask the head whether it is ready to compact where its context has
        filled a half of the window or a further tenth since the last notice,
        and begin the notices anew where it fills less than a half.

        Nothing follows for a head with no entry.
        """
        entry = self._entries.get(self._folder)
        if entry is None:
            return
        tenth = fill.used * 10 // fill.size
        if tenth < 5:
            if entry.share is not None:
                self._head.begin_notices_anew()
            return
        # One division of whole numbers, so that it equals the share read back
        # from the list; a sum or a product of floats would not.
        share = tenth / 10
        if entry.share is None or entry.share < share:
            self._head.ask(
                _NOTICE.format(
                    percent=fill.used * 100 // fill.size, used=fill.used,
                    size=fill.size, folder=entry.folder),
                share)

    def said(self, text: str) -> None:
        """Compact the head on a word that names a good snapshot, and tell it
        what is missing on any other word.

        A word is passed over while a compaction is under way, and so is one of
        a head with no entry.
        """
        # Synchronous, so nothing comes between the look at the snapshot and the
        # compaction: a notice in between would make a judged snapshot stale.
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
