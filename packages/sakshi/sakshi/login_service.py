"""The launchd login agent that starts Sakshi on a person's Mac."""

from __future__ import annotations

import plistlib
from collections.abc import Callable
from pathlib import Path

from foundation.whole_file import write_whole

from .launchd import observe_job
from .launchd_definition import LABEL, job_policy
from .service import (
    CommandRunnerProtocol,
    ObservationFailure,
    RestartInitiated,
    ServiceObservation,
)

# What launchctl bootout reports while a job ends or when it is gone.
IN_PROGRESS = 36
NOT_THERE = 3
NO_LOGIN_DOMAIN = 125


def service_file(home: Path) -> Path:
    """Where the service's file lies in a home, no link resolved."""
    return home / "Library/LaunchAgents" / f"{LABEL}.plist"


def service_text(command: str, path: str, log: Path) -> str:
    """The service's file: Sakshi started at login and again after a fault, with
    `path` as his `PATH`, the one variable the file sets, writing what he
    prints into `log`."""
    return plistlib.dumps({
        **job_policy(LABEL),
        "ProgramArguments": [command, "--service"],
        "EnvironmentVariables": {"PATH": path},
        "StandardOutPath": str(log),
        "StandardErrorPath": str(log),
    }).decode("utf-8")


def bootout(user: int) -> list[str]:
    """The call that ends the service and unloads it."""
    return ["launchctl", "bootout", _target(user)]


def bootstrap(user: int, file: Path) -> list[str]:
    """The call that loads the service, which starts it."""
    return ["launchctl", "bootstrap", f"gui/{user}", str(file)]


def _target(user: int) -> str:
    return f"gui/{user}/{LABEL}"


class LoginService:
    def __init__(
        self, home: Path, user: int, log: Path, run: CommandRunnerProtocol,
        sleep: Callable[[float], None],
    ) -> None:
        self.path = service_file(home)
        self._user = user
        self._log = log
        self._run = run
        self._sleep = sleep

    def prepare(self, command: str, path: str) -> str:
        return service_text(command, path, self._log)

    def lay(self, definition: str) -> str:
        try:
            standing = self.path.read_bytes()
        except FileNotFoundError:
            standing = None
        except OSError as error:
            raise SystemExit(f"Cannot read {self.path}: {error}") from None
        if standing == definition.encode("utf-8"):
            return "stood"
        try:
            write_whole(self.path, definition)
        except OSError as error:
            raise SystemExit(f"Cannot write {self.path}: {error}") from None
        return "laid" if standing is None else "corrected"

    def observe(
        self, *, timeout: float | None = None
    ) -> ServiceObservation | ObservationFailure:
        return observe_job(self._run, _target(self._user), timeout=timeout)

    def _unload(self) -> tuple[int, str]:
        while True:
            status, output = self._run(bootout(self._user))
            if status not in (0, IN_PROGRESS):
                return status, output
            self._sleep(1)

    def _end(self) -> None:
        status, output = self._unload()
        if status not in (NOT_THERE, NO_LOGIN_DOMAIN):
            raise SystemExit((
                f"Cannot unload the service {self.path}, which may still be "
                f"loaded: launchctl ended with {status}\n{output}"
            ).rstrip())

    def _load(self) -> None:
        status, output = self._run(bootstrap(self._user, self.path))
        if status != 0:
            raise SystemExit((
                f"Cannot load the service: launchctl ended with {status}\n{output}"
            ).rstrip())

    def start(self, *, living: bool) -> None:
        if not living:
            # Bootstrap diagnoses a job that remains loaded.
            self._unload()
            self._load()

    def restart(
        self, prior_pid: int | None, require_free_lock: Callable[[], None]
    ) -> RestartInitiated:
        self._end()
        require_free_lock()
        self._load()
        return RestartInitiated(prior_pid)

    def remove(self) -> str:
        self._end()
        try:
            self.path.unlink()
        except FileNotFoundError:
            return "not there"
        except OSError as error:
            raise SystemExit(f"Cannot remove {self.path}: {error}") from None
        return "taken away"
