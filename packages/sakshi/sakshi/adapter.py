"""The values of the adapter that Sakshi's heads are started through: which
version of it, where it lies, the calls that install it and ask it, and what an
install says of itself.

The calls are made by `machine_setup`. This is the one place in the code that
names the version.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

PACKAGE = "@agentclientprotocol/claude-agent-acp"
VERSION = "0.119.2"


def adapter_folder(state: Path) -> Path:
    """The adapter's own folder in Sakshi's state directory."""
    return state / "adapter"


def commands_folder(folder: Path) -> Path:
    """Where npm lays the commands of what it installs into the adapter's
    folder."""
    return folder / "node_modules/.bin"


def service_path(path: str, folder: Path) -> str:
    """The `PATH` of the service: the adapter's commands first, then the entries
    of `path` in their order.

    The commands' folder is taken out of `path`: a head that calls the set-up
    has the service's `PATH` in its shell, and the text of the service would
    differ from call to call."""
    commands = str(commands_folder(folder))
    others = [entry for entry in path.split(os.pathsep) if entry != commands]
    return os.pathsep.join([commands, *others])


def install(folder: Path) -> list[str]:
    """The call that installs the version into the adapter's folder.
    `--engine-strict` has npm refuse a Node older than the package asks for."""
    return ["npm", "install", "--prefix", str(folder), "--save-exact",
            "--engine-strict", f"{PACKAGE}@{VERSION}"]


def check(folder: Path) -> list[str]:
    """The call that starts the Claude the adapter carries, which says its
    version and ends.

    It is asked since that Claude is an optional package: npm calls an install a
    success without it."""
    return [str(commands_folder(folder) / "claude-agent-acp"),
            "--cli", "--version"]


def installed(folder: Path) -> str | None:
    """The version that the adapter's folder says was installed, or `None` where
    its `package.json` is not there or does not say."""
    try:
        data = json.loads((folder / "package.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None
    dependencies = data.get("dependencies") if isinstance(data, dict) else None
    if not isinstance(dependencies, dict):
        return None
    version = dependencies.get(PACKAGE)
    return version if isinstance(version, str) else None
