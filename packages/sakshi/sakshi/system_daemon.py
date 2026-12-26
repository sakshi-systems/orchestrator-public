"""The launchd service for a Mac account without a login domain."""

from __future__ import annotations

import plistlib
import shlex
import signal
from collections.abc import Callable
from pathlib import Path
from pwd import struct_passwd

from .launchd import observe_job
from .launchd_definition import LABEL, job_policy
from .service import (
    CommandRunnerProtocol,
    KeeperAct,
    ObservationFailure,
    RestartInitiated,
    ServiceObservation,
)


def daemon_file(directory: Path, user: str) -> Path:
    return directory / f"{LABEL}.{user}.plist"


def _same_plist(current: object, expected: object) -> bool:
    # Python's numeric equality also equates booleans with integers.
    if type(current) is not type(expected):
        return False
    if isinstance(current, dict) and isinstance(expected, dict):
        return current.keys() == expected.keys() and all(
            _same_plist(current[key], value) for key, value in expected.items()
        )
    if isinstance(current, list) and isinstance(expected, list):
        return len(current) == len(expected) and all(
            _same_plist(left, right) for left, right in zip(current, expected)
        )
    return current == expected


class SystemDaemon:
    def __init__(
        self, account: struct_passwd, log: Path, run: CommandRunnerProtocol,
        living: Callable[[], bool], without_login: bool, directory: Path,
        send_signal: Callable[[int, int], None],
    ) -> None:
        self.path = daemon_file(directory, account.pw_name)
        self._target = f"system/{self.path.stem}"
        self._account = account
        self._log = log
        self._run = run
        self._living = living
        self._without_login = without_login
        self._send_signal = send_signal

    def prepare(self, command: str, path: str) -> str:
        account = self._account
        return plistlib.dumps({
            **job_policy(self.path.stem),
            "UserName": account.pw_name,
            "WorkingDirectory": account.pw_dir,
            "ProgramArguments": [
                "/bin/sh", "-c", 'exec "$0" --service >> "$1" 2>&1',
                command, str(self._log),
            ],
            "EnvironmentVariables": {
                "PATH": path,
                "HOME": account.pw_dir,
                "USER": account.pw_name,
                "LOGNAME": account.pw_name,
                "SHELL": account.pw_shell,
            },
        }).decode("utf-8")

    def _bootout_commands(self) -> tuple[str, ...]:
        target = shlex.quote(self._target)
        return (
            f"sudo launchctl bootout {target}",
            f"while launchctl print {target} >/dev/null 2>&1; do sleep 1; done",
        )

    def _start_commands(self) -> tuple[str, ...]:
        return (*self._bootout_commands(),
                f"sudo launchctl bootstrap system {shlex.quote(str(self.path))}")

    def _install_commands(self, definition: str) -> tuple[str, ...]:
        file = shlex.quote(str(self.path))
        delimiter = "SAKSHI_PLIST"
        lines = set(definition.split("\n"))
        while delimiter in lines:
            delimiter += "_"
        return (
            f"{{\n    sudo tee {file} >/dev/null <<'{delimiter}'\n"
            f"{definition}{delimiter}\n}} &&",
            f"sudo chown root:wheel {file} &&",
            f"sudo chmod 644 {file} && {{",
            *(f"    {command}" for command in self._start_commands()),
            "}",
        )

    def _matches(self, definition: str) -> bool:
        try:
            standing = self.path.read_bytes()
        except FileNotFoundError:
            return False
        except OSError as error:
            raise SystemExit(f"Cannot read {self.path}: {error}") from None
        try:
            current = plistlib.loads(standing)
        except Exception:
            # Malformed XML and binary plists can raise different errors.
            return False
        expected = plistlib.loads(definition.encode("utf-8"))
        if not self._without_login:
            for plist in (current, expected):
                if isinstance(plist, dict):
                    environment = plist.get("EnvironmentVariables")
                    if isinstance(environment, dict):
                        environment.pop("PATH", None)
        return _same_plist(current, expected)

    def lay(self, definition: str) -> str | KeeperAct:
        matches = self._matches(definition)
        living = self._living()
        if matches and living:
            return "stood"

        observation = self.observe()
        if isinstance(observation, ObservationFailure):
            raise SystemExit(f"Cannot observe the service: {observation.diagnostic}\n"
                             f"Sakshi's log is {self._log}")
        if living and observation.pid is None:
            raise SystemExit("A Sakshi is still running and was started by hand. "
                             "End him where he was started, then call setup again")
        act = self._start_act() if matches else KeeperAct(
            self.path, ("(", *self._install_commands(definition), ")"),
            "The keeper must install and start the system daemon.",
        )
        if observation.pid is not None:
            return KeeperAct(
                act.path, act.commands,
                f"{act.reason} Applying these commands ends the running Sakshi "
                "and cuts any turn that runs past the stop bound.",
            )
        return act

    def observe(
        self, *, timeout: float | None = None
    ) -> ServiceObservation | ObservationFailure:
        return observe_job(self._run, self._target, timeout=timeout)

    def start(self, *, living: bool) -> None:
        pass

    def _start_act(self) -> KeeperAct:
        return KeeperAct(self.path, ("(", *self._start_commands(), ")"),
                         "The keeper must start the system daemon.")

    def restart(
        self, prior_pid: int | None, require_free_lock: Callable[[], None]
    ) -> RestartInitiated | KeeperAct:
        if prior_pid is None:
            return self._start_act()
        try:
            self._send_signal(prior_pid, signal.SIGTERM)
        except OSError as error:
            raise SystemExit(f"Cannot signal Sakshi at PID {prior_pid}: {error}\n"
                             f"Sakshi's log is {self._log}") from None
        return RestartInitiated(prior_pid)

    def remove(self) -> KeeperAct:
        return KeeperAct(
            self.path,
            ("(", *self._bootout_commands(), f"sudo rm {shlex.quote(str(self.path))}", ")"),
            "The keeper must remove the system daemon. Then call sakshi setup "
            "--remove again to take away the rest.",
        )
