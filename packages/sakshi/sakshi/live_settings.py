"""The settings file read anew while Sakshi lives: the last good list of hooks
is kept, and a fault of the file is told once.

A fault is told again only when its words change, or after a good reading in
between.  The report of a fault is handed in.

What a hand runs on is read at the call, and no last good one is kept: a fault
of the file is raised to the caller and not told here.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from pathlib import Path

from .failures import say, tell
from .sakshi_settings import (
    HandSettings,
    HookEntry,
    SakshiSettings,
    SettingsUnusable,
    load_sakshi_settings,
)


class LiveSettings:
    """What Sakshi takes from its settings file at the moment it needs it."""

    def __init__(self, path: Path, runtimes: Collection[str],
                 hooks: Sequence[HookEntry],
                 report: Callable[[], None]) -> None:
        self._path = path
        self._runtimes = runtimes
        self._hooks = list(hooks)
        self._report = report
        self._said: str | None = None

    async def hooks(self) -> list[HookEntry]:
        """The list the file holds now, and the last good one where the file
        cannot be used."""
        try:
            self._read()
        except SettingsUnusable as fault:
            text = " ".join(str(fault).splitlines())
            if text != self._said:
                # Kept before the first await, so a moment that meets this
                # one finds the fault already told.
                self._said = text
                say(text)
                await tell(self._report, "Settings: the report was not sent")
        # Read after the send: another moment may have read the mended file.
        return self._hooks

    def hand(self) -> HandSettings | None:
        """What a hand runs on as the file says now, or ``None`` where it
        names nothing or is absent.  Raises ``SettingsUnusable`` where the
        file cannot be used."""
        return self._read().hand

    def _read(self) -> SakshiSettings:
        """The file as it is now.  A good one gives the list of hooks and
        forgets the text last said; an unusable one changes neither and is
        raised."""
        try:
            # On the loop, with no thread: readings never cross one another.
            settings = load_sakshi_settings(self._path, self._runtimes)
        except SystemExit as refusal:
            # The loader refuses by ``SystemExit``, which in a head's act would
            # end the process: it ends here.
            raise SettingsUnusable(str(refusal)) from refusal
        self._hooks = settings.hooks
        self._said = None
        return settings
