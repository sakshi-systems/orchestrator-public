"""The values of the adapters that Sakshi's heads are started through: which
versions of which packages, where each lies, the calls that install one and ask
it, and what an install says of itself.

The calls are made by `machine_setup`. This is the one place in the code that
names the versions.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Adapter:
    """One adapter: the name its line is printed by, the name of its folder in
    Sakshi's state directory, its packages, each with its version, in the order
    npm is given them, and the question that asks it whether its harness came,
    a command among those npm lays for it and then that command's arguments."""

    name: str
    folder: str
    packages: tuple[tuple[str, str], ...]
    question: tuple[str, ...]


CLAUDE = Adapter(
    name="Adapter",
    folder="adapter",
    packages=(("@agentclientprotocol/claude-agent-acp", "0.119.2"),),
    question=("claude-agent-acp", "--cli", "--version"))

# Codex is named beside its adapter, since the adapter alone lets npm take a
# later one.
CODEX = Adapter(
    name="Codex's adapter",
    folder="codex-adapter",
    packages=(("@agentclientprotocol/codex-acp", "2.16.1"),
              ("@openai/codex", "0.178.0")),
    question=("codex", "--version"))


def adapter_folder(adapter: Adapter, state: Path) -> Path:
    """The adapter's own folder in Sakshi's state directory."""
    return state / adapter.folder


def commands_folder(folder: Path) -> Path:
    """Where npm lays the commands of what it installs into an adapter's
    folder."""
    return folder / "node_modules/.bin"


def service_path(path: str, folder: Path) -> str:
    """The `PATH` of the service: the commands of the adapter in `folder` first,
    then the entries of `path` in their order.

    The commands' folder is taken out of `path`: a head that calls the set-up
    has the service's `PATH` in its shell, and the text of the service would
    differ from call to call."""
    commands = str(commands_folder(folder))
    others = [entry for entry in path.split(os.pathsep) if entry != commands]
    return os.pathsep.join([commands, *others])


def install(adapter: Adapter, folder: Path) -> list[str]:
    """The call that installs the adapter's packages, all at once, into its
    folder. `--engine-strict` has npm refuse a Node older than a package asks
    for."""
    return ["npm", "install", "--prefix", str(folder), "--save-exact",
            "--engine-strict",
            *(f"{package}@{version}" for package, version in adapter.packages)]


def check(adapter: Adapter, folder: Path) -> list[str]:
    """The call that asks the harness the adapter carries for its version, after
    which it ends.

    It is asked since that harness comes as an optional package: npm calls an
    install a success without it."""
    command, *arguments = adapter.question
    return [str(commands_folder(folder) / command), *arguments]


def installed(adapter: Adapter, folder: Path) -> bool:
    """Whether the adapter's folder says that each of its packages was installed
    at its version."""
    dependencies = _dependencies(folder)
    return all(dependencies.get(package) == version
               for package, version in adapter.packages)


def named(adapter: Adapter, folder: Path) -> bool:
    """Whether the adapter's folder names any of its packages, at whatever
    version."""
    dependencies = _dependencies(folder)
    return any(package in dependencies for package, _ in adapter.packages)


def _dependencies(folder: Path) -> dict[str, object]:
    """What the `package.json` of an adapter's folder says was installed,
    nothing where the file is not there or does not say."""
    try:
        data = json.loads((folder / "package.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    dependencies = data.get("dependencies") if isinstance(data, dict) else None
    return dependencies if isinstance(dependencies, dict) else {}
