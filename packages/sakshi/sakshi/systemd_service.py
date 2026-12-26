"""The systemd user service for a Linux account."""

from __future__ import annotations

import os
import re
import shlex
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from pwd import struct_passwd

from foundation.whole_file import write_whole

from .service import (
    CommandRunnerProtocol,
    KeeperAct,
    ObservationFailure,
    RestartInitiated,
    ServiceObservation,
)


UNIT = "sakshi.service"


def _quoted(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return f'"{escaped}"'


def _diagnostic(argv: Sequence[str], status: int, output: str) -> str:
    return f"{shlex.join(argv)} ended with {status}\n{output}".rstrip()


class SystemdService:
    def __init__(
        self, account: struct_passwd, log: Path, run: CommandRunnerProtocol,
        living: Callable[[], bool],
    ) -> None:
        self.path = Path(account.pw_dir) / ".config" / "systemd" / "user" / UNIT
        self._account = account
        self._log = log
        self._run = run
        self._living = living

    def prepare(self, command: str, path: str) -> str:
        log = str(self._log).replace("%", "%%")
        return (
            "[Service]\n"
            f"ExecStart={_quoted(command)} --service\n"
            f"Environment={_quoted('PATH=' + path)}\n"
            "Restart=on-failure\n"
            "RestartSec=10\n"
            "TimeoutStopSec=60\n"
            "KillMode=process\n"
            f"StandardOutput=append:{log}\n"
            f"StandardError=append:{log}\n"
            "\n"
            "[Install]\n"
            "WantedBy=default.target\n"
        )

    def observe(
        self, *, timeout: float | None = None
    ) -> ServiceObservation | ObservationFailure:
        argv = ["systemctl", "--user", "show", UNIT,
                "--property=LoadState", "--property=MainPID"]
        try:
            status, output = self._run(argv, timeout=timeout)
        except subprocess.TimeoutExpired as error:
            diagnostic = f"{shlex.join(argv)} timed out: {error}"
            if error.output:
                diagnostic = f"{diagnostic}\n{os.fsdecode(error.output)}".rstrip()
            return ObservationFailure(diagnostic)
        if status != 0:
            return ObservationFailure(_diagnostic(argv, status, output))

        fields = dict(line.split("=", 1) for line in output.splitlines() if "=" in line)
        try:
            raw_pid = fields.get("MainPID", "")
            if re.fullmatch(r"[0-9]+", raw_pid) is None:
                raise ValueError
            pid = int(raw_pid)
        except ValueError:
            return ObservationFailure(
                f"Unreadable MainPID from {_diagnostic(argv, status, output)}")
        return ServiceObservation(registered=fields.get("LoadState") == "loaded",
                                  pid=pid or None)

    def _lingers(self) -> bool:
        status, output = self._run(
            ["loginctl", "show-user", str(self._account.pw_uid), "--property=Linger"])
        return status == 0 and output.strip() == "Linger=yes"

    def _keeper_command(self) -> str:
        return shlex.join(["sudo", "loginctl", "enable-linger", self._account.pw_name])

    def lay(self, definition: str) -> str | KeeperAct:
        observation = self.observe()
        if (isinstance(observation, ServiceObservation)
                and self._living() and observation.pid is None):
            raise SystemExit("A Sakshi is still running and was started by hand. "
                             "End him where he was started, then call setup again")

        try:
            standing = self.path.read_bytes()
        except FileNotFoundError:
            standing = None
        except OSError as error:
            raise SystemExit(f"Cannot read {self.path}: {error}") from None
        outcome = "stood"
        if standing != definition.encode("utf-8"):
            try:
                write_whole(self.path, definition)
            except OSError as error:
                raise SystemExit(f"Cannot write {self.path}: {error}") from None
            outcome = "laid" if standing is None else "corrected"

        if isinstance(observation, ObservationFailure):
            if self._lingers():
                raise SystemExit(observation.diagnostic)
            return KeeperAct(
                self.path, (self._keeper_command(),),
                f"{observation.diagnostic}\n"
                "Run sakshi setup again after the keeper enables lingering.",
            )
        return outcome

    def _systemctl(self, *arguments: str) -> None:
        argv = ["systemctl", "--user", *arguments]
        status, output = self._run(argv)
        if status != 0:
            raise SystemExit(_diagnostic(argv, status, output))

    def start(self, *, living: bool) -> None:
        self._systemctl("daemon-reload")
        if living:
            self._systemctl("enable", UNIT)
        else:
            self._systemctl("enable", "--now", UNIT)
        if not self._lingers():
            print(f"Sakshi ends with your last logout. To keep him running, "
                  f"the keeper can run {self._keeper_command()}")

    def restart(
        self, prior_pid: int | None, require_free_lock: Callable[[], None]
    ) -> RestartInitiated:
        try:
            self._systemctl("restart", UNIT)
        except SystemExit as error:
            raise SystemExit(f"{error}\nSakshi's log is {self._log}") from None
        return RestartInitiated(prior_pid)

    def remove(self) -> str:
        try:
            self.path.lstat()
        except FileNotFoundError:
            return "not there"
        except OSError as error:
            raise SystemExit(f"Cannot inspect {self.path}: {error}") from None
        self._systemctl("disable", "--now", UNIT)
        try:
            self.path.unlink(missing_ok=True)
        except OSError as error:
            raise SystemExit(f"Cannot remove {self.path}: {error}") from None
        self._systemctl("daemon-reload")
        return "taken away"
