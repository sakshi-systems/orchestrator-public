"""The values of the login agent that starts Sakshi on a person's Mac: where
its file lies, the text of it, and the calls of `launchctl` that load it and
unload it.

They are made apart from the acts that lay the service, so nothing here
touches a file or starts a process.
"""

from __future__ import annotations

import plistlib
from pathlib import Path

LABEL = "sakshi-systems.sakshi"

# what `launchctl bootout` ends with for a job that is still ending, and for
# one that is not there
IN_PROGRESS = 36
NOT_THERE = 3


def service_file(home: Path) -> Path:
    """Where the service's file lies in a home, no link resolved."""
    return home / "Library/LaunchAgents" / f"{LABEL}.plist"


def service_text(command: str, path: str, log: Path) -> str:
    """The service's file: Sakshi started at login and again after a fault, with
    `path` as her `PATH`, the one variable the file sets, writing what she
    prints into `log`."""
    return plistlib.dumps({
        "Label": LABEL,
        "ProgramArguments": [command, "--service"],
        "EnvironmentVariables": {"PATH": path},
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ExitTimeOut": 60,
        "StandardOutPath": str(log),
        "StandardErrorPath": str(log),
    }).decode("utf-8")


def bootout(user: int) -> list[str]:
    """The call that ends the service and unloads it."""
    return ["launchctl", "bootout", f"gui/{user}/{LABEL}"]


def bootstrap(user: int, file: Path) -> list[str]:
    """The call that loads the service, which starts it."""
    return ["launchctl", "bootstrap", f"gui/{user}", str(file)]
