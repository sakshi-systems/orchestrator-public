"""The keeping of the App's token: the asking that lays a new token in the
sign-in file of ``gh``, and the loop that asks when one is due.

An asking finds the App's installation, looks at the file, asks for a token and
writes it.  The loop holds the rule of when one is due, and the count of
failures decides which of the failed askings are said and told.  The App, the
file, the report to the person, the wall clock and the sleep between two passes
are handed in.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from functools import partial
from typing import Protocol

from .failures import FailureCount, words_of
from .gh_sign_in import GhSignIn

#: The seconds from the end of one pass to the beginning of the next, and so
#: from a failed asking to the one after it.
_BETWEEN_PASSES = 60
#: The seconds after which a token that was written is renewed.
_RENEWED_AFTER = 30 * 60


class InstallationProtocol(Protocol):
    """An installation of the App: its id and the App's name."""

    @property
    def id(self) -> int: ...

    @property
    def name(self) -> str: ...


class AppProtocol(Protocol):
    """The two questions asked of GitHub as the App."""

    async def installation(self) -> InstallationProtocol: ...

    async def token(self, installation_id: int) -> str: ...


class TokenRenewal:
    """The renewal of the token of the App ``app_id``.

    A token is due where none has been written, where the last is 30 minutes
    old, and where the clock stands behind the last.  The moment is read from
    the wall clock and never reckoned from how long a sleep was, because the
    loop's clock stands still while a machine sleeps.  In memory alone stay
    the moment of the last success and how many askings running failed."""

    def __init__(self, *, app: AppProtocol, sign_in: GhSignIn, app_id: int,
                 report: Callable[[int], None],
                 now: Callable[[], float],
                 sleep: Callable[[float], Awaitable[None]]) -> None:
        self._app = app
        self._sign_in = sign_in
        self._app_id = app_id
        self._report = report
        self._now = now
        self._sleep = sleep
        self._last: float | None = None
        self._failures = FailureCount()
        self._first_ended = asyncio.Event()
        self._unsent = f"GitHub token: the report was not sent: {app_id}"

    async def run(self) -> None:
        """Ask at once, and then after each sleep where a token is due, until
        cancelled."""
        while True:
            await self._pass()
            await self._sleep(_BETWEEN_PASSES)

    async def first_asking_ended(self) -> None:
        """Return once the first asking has ended, well or not."""
        await self._first_ended.wait()

    async def _pass(self) -> None:
        """Ask where a token is due, and count how the asking went."""
        # Read before the first request, so that a token's age is never taken
        # for less than it is.
        moment = self._now()
        if (self._last is not None
                and 0 <= moment - self._last < _RENEWED_AFTER):
            return
        failure: Exception | None = None
        try:
            await self._ask()
        except Exception as error:
            failure = error
        finally:
            # Before anything is counted or told, since a report can hang.
            self._first_ended.set()
        if failure is None:
            self._last = moment
            self._failures.went_right()
            return
        await self._failures.failed(
            f"GitHub token not renewed: {self._app_id}: {words_of(failure)}",
            partial(self._report, self._app_id), self._unsent)

    async def _ask(self) -> None:
        """One asking.  The file is looked at before a token is asked for, so
        that none is made for a file that is not his."""
        installation = await self._app.installation()
        # The file's calls are made on the loop's thread, so that a cancel
        # leaves no write behind it.
        self._sign_in.look(installation.name)
        token = await self._app.token(installation.id)
        self._sign_in.write(installation.name, token)
