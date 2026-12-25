"""Tests for sakshi.token_renewal: the loop that keeps the App's token fresh,
over a stand-in App, a clock that the stand-in sleep moves and a real sign-in
file."""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

from sakshi import failures as failures_module
from sakshi import gh_sign_in as gh_sign_in_module
from sakshi.gh_sign_in import GhSignIn
from sakshi.token_renewal import TokenRenewal

APP_ID = 4242
INSTALLATION_ID = 77
NAME = "sakshi-app"
#: The bound of a wait that a defect could leave hanging.
WAIT = 5
#: A person's own sign-in, as it lies in the file.
PERSONS = json.dumps({"github.com": {
    "oauth_token": "gho_PersonsToken", "user": "alice",
    "git_protocol": "https"}}).encode("utf-8")


def _not_renewed(words: str) -> str:
    return f"GitHub token not renewed: {APP_ID}: {words}"


def _own(token: str) -> dict[str, dict[str, str]]:
    """His own sign-in with ``token``, as it is to be read back."""
    return {"github.com": {
        "oauth_token": token, "user": f"{NAME}[bot]",
        "git_protocol": "https"}}


def _held(path: Path) -> object:
    return json.loads(path.read_bytes())


# ---------------------------------------------------------------------------
# Stand-ins
# ---------------------------------------------------------------------------


class _Ended(Exception):
    """Raised by the stand-in sleep to end the loop."""


class _AppFailed(Exception):
    """A question of the App that gave no answer."""


@dataclass(frozen=True)
class _Installation:
    id: int
    name: str


class _Clock:
    def __init__(self) -> None:
        self.seconds: float = 0


class _Sleep:
    """Moves the clock by what it is asked to sleep, and by the jump scripted
    in ``jumps`` under the sleep's number, the first being 1.  The loop is
    ended after ``left`` passes.  With ``hangs`` it never returns."""

    def __init__(self, clock: _Clock) -> None:
        self._clock = clock
        self.slept: list[float] = []
        self.jumps: dict[int, float] = {}
        self.left = 0
        self.hangs = False
        self.hanging = asyncio.Event()

    async def __call__(self, seconds: float) -> None:
        self.slept.append(seconds)
        if self.hangs:
            self.hanging.set()
            await asyncio.Event().wait()
        self._clock.seconds += seconds + self.jumps.get(len(self.slept), 0)
        self.left -= 1
        if not self.left:
            raise _Ended


class _App:
    """The App: it remembers the moment of each asking, answers with a new
    token each time and raises the errors queued in ``errors``.  Each request
    takes ``takes`` seconds of the clock.  With ``hangs`` the first request
    never returns."""

    def __init__(self, clock: _Clock) -> None:
        self._clock = clock
        self.asked: list[float] = []
        self.token_for: list[int] = []
        self.errors: list[Exception] = []
        self.takes: float = 0
        self.hangs = False
        self.hanging = asyncio.Event()

    async def installation(self) -> _Installation:
        self.asked.append(self._clock.seconds)
        if self.hangs:
            self.hanging.set()
            await asyncio.Event().wait()
        self._clock.seconds += self.takes
        if self.errors:
            raise self.errors.pop(0)
        return _Installation(INSTALLATION_ID, NAME)

    async def token(self, installation_id: int) -> str:
        self.token_for.append(installation_id)
        self._clock.seconds += self.takes
        return f"ghs_Token{len(self.token_for)}"


class _Rig:
    """One renewal over the stand-ins and the file at ``path``.  Each ``run``
    makes so many passes of the same ``TokenRenewal``."""

    def __init__(self, path: Path,
                 report: Callable[[int], None] | None = None) -> None:
        self.path = path
        self.clock = _Clock()
        self.app = _App(self.clock)
        self.sleep = _Sleep(self.clock)
        self.told: list[int] = []
        self.renewal = TokenRenewal(
            app=self.app,
            sign_in=GhSignIn(path),
            app_id=APP_ID,
            report=report or self.told.append,
            now=lambda: self.clock.seconds,
            sleep=self.sleep,
        )

    def run(self, passes: int = 1) -> None:
        self.sleep.left = passes
        with pytest.raises(_Ended):
            asyncio.run(self.renewal.run())


async def _cancel(task: asyncio.Task) -> None:
    """Cancel the loop and see it end by the cancel."""
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, WAIT)


@pytest.fixture
def path(tmp_path: Path) -> Path:
    # The folder is left absent, so that the first write makes it.
    return tmp_path / "gh" / "hosts.yml"


@pytest.fixture
def rig(path: Path) -> _Rig:
    return _Rig(path)


# ---------------------------------------------------------------------------
# When a token is asked for
# ---------------------------------------------------------------------------


def test_the_first_asking_comes_at_once_and_the_next_after_30_minutes(rig):
    rig.run()
    assert rig.app.asked == [0]
    assert _held(rig.path) == _own("ghs_Token1")

    rig.run(30)
    assert rig.app.asked == [0, 1800]
    assert rig.app.token_for == [INSTALLATION_ID, INSTALLATION_ID]
    assert rig.sleep.slept == [60] * 31
    assert _held(rig.path) == _own("ghs_Token2")


def test_a_token_s_age_counts_from_before_the_first_request(rig):
    rig.app.takes = 30
    rig.run(32)
    assert rig.app.asked == [0, 1800]


@pytest.mark.parametrize("earlier", [
    pytest.param(False, id="at-the-start"),
    pytest.param(True, id="after-a-success"),
])
def test_after_a_failure_he_asks_each_minute_until_one_goes_right(
        rig, earlier):
    if earlier:
        rig.run(30)
    before = list(rig.app.asked)
    start = rig.clock.seconds
    rig.app.errors = [_AppFailed("no network")] * 3
    askings = before + [start, start + 60, start + 120, start + 180]

    rig.run(33)
    assert rig.app.asked == askings

    rig.run()
    assert rig.app.asked == askings + [start + 180 + 1800]


@pytest.mark.parametrize("jump", [
    pytest.param(5 * 3600, id="ahead-by-hours"),
    pytest.param(-3600, id="back-behind-the-last-success"),
])
def test_a_clock_that_jumps_brings_one_asking(rig, jump):
    rig.sleep.jumps = {2: jump}
    rig.run(10)
    assert rig.app.asked == [0, 120 + jump]


# ---------------------------------------------------------------------------
# What fails, and what is said and told of it
# ---------------------------------------------------------------------------


def test_a_persons_sign_in_is_left_and_told_at_the_third_failure(rig):
    rig.path.parent.mkdir(parents=True, exist_ok=True)
    rig.path.write_bytes(PERSONS)

    rig.run(2)
    assert rig.told == []

    rig.run()
    assert rig.told == [APP_ID]
    assert rig.app.token_for == []
    assert rig.path.read_bytes() == PERSONS

    rig.path.unlink()
    rig.run()
    assert _held(rig.path) == _own("ghs_Token1")


def test_the_log_has_the_first_and_the_third_failure_of_a_row(rig, capsys):
    rig.app.errors = [_AppFailed(f"fault {number}") for number in range(1, 5)]
    rig.run(4)
    assert capsys.readouterr().err.splitlines() == [
        _not_renewed("fault 1"), _not_renewed("fault 3")]
    assert rig.told == [APP_ID]


def test_the_person_is_told_once_for_each_row(rig):
    rig.app.errors = [_AppFailed("down")] * 5
    rig.run(6)
    assert rig.told == [APP_ID]

    # The token written at the sixth pass is old by now.
    rig.clock.seconds += 3600
    rig.app.errors = [_AppFailed("down")] * 3
    rig.run(2)
    assert rig.told == [APP_ID]

    rig.run()
    assert rig.told == [APP_ID, APP_ID]


def test_a_write_that_fails_is_a_failure_like_the_others(
        rig, monkeypatch, capsys):
    def refused(path: Path, text: str) -> None:
        raise OSError("no space left")

    monkeypatch.setattr(gh_sign_in_module, "write_whole", refused)
    rig.run(3)
    assert rig.app.asked == [0, 60, 120]
    assert rig.told == [APP_ID]
    assert capsys.readouterr().err.splitlines() == [
        _not_renewed("no space left")] * 2


# ---------------------------------------------------------------------------
# The end of the first asking
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("error", [
    pytest.param(None, id="success"),
    pytest.param(_AppFailed("no network"), id="failure-of-the-app"),
    pytest.param(RuntimeError("unforeseen"), id="unforeseen-error"),
])
def test_the_first_asking_ends_well_or_not(rig, error):
    rig.app.errors = [error] if error else []
    rig.sleep.hangs = True

    async def scenario() -> None:
        loop = asyncio.create_task(rig.renewal.run())
        await asyncio.wait_for(rig.renewal.first_asking_ended(), WAIT)
        await _cancel(loop)

    asyncio.run(scenario())


def test_the_first_asking_has_not_ended_while_its_request_hangs(rig):
    rig.app.hangs = True

    async def scenario() -> None:
        loop = asyncio.create_task(rig.renewal.run())
        ended = asyncio.create_task(rig.renewal.first_asking_ended())
        await asyncio.wait_for(rig.app.hanging.wait(), WAIT)
        done, _ = await asyncio.wait({ended}, timeout=0.05)
        assert not done
        await _cancel(loop)
        await asyncio.wait_for(ended, WAIT)

    asyncio.run(scenario())


def test_the_first_asking_ends_while_the_report_hangs(path, monkeypatch):
    # The first failure is told at once, so that the order is really tried.
    monkeypatch.setattr(failures_module, "_TOLD_AFTER", 1)
    telling = threading.Event()
    release = threading.Event()

    def report(app_id: int) -> None:
        telling.set()
        release.wait()

    rig = _Rig(path, report=report)
    rig.app.errors = [_AppFailed("no network")]
    rig.sleep.hangs = True

    async def scenario() -> None:
        loop = asyncio.create_task(rig.renewal.run())
        try:
            assert await asyncio.to_thread(telling.wait, WAIT)
            await asyncio.wait_for(rig.renewal.first_asking_ended(), WAIT)
        finally:
            release.set()
            await _cancel(loop)

    asyncio.run(scenario())


# ---------------------------------------------------------------------------
# A cancel is no failure
# ---------------------------------------------------------------------------


def test_a_cancel_while_a_request_hangs_is_not_counted(rig, capsys):
    rig.app.hangs = True

    async def scenario() -> None:
        loop = asyncio.create_task(rig.renewal.run())
        await asyncio.wait_for(rig.app.hanging.wait(), WAIT)
        await _cancel(loop)
        await asyncio.wait_for(rig.renewal.first_asking_ended(), WAIT)

    asyncio.run(scenario())
    assert rig.told == []
    assert capsys.readouterr().err == ""


def test_a_cancel_while_the_sleep_hangs_ends_the_loop(rig, capsys):
    rig.sleep.hangs = True

    async def scenario() -> None:
        loop = asyncio.create_task(rig.renewal.run())
        await asyncio.wait_for(rig.sleep.hanging.wait(), WAIT)
        assert _held(rig.path) == _own("ghs_Token1")
        await _cancel(loop)

    asyncio.run(scenario())
    assert rig.told == []
    assert capsys.readouterr().err == ""
