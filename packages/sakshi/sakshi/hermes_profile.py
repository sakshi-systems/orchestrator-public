"""The values of the held heads' Hermes profile: its name, the keys that are off
in it, the calls that ask one, make the profile and switch a key off, what an
answer says and how a shell of one of its heads is told.

The calls are made by `machine_setup`. Nothing here starts a process or touches
a file.
"""

from __future__ import annotations

from pathlib import Path

PROFILE = "sakshi-heads"

# Hermes switches both, its compaction and its memory, for a whole profile.
# Sakshi compacts a head only after its snapshot, and one memory would be laid
# into the sessions of every project's heads.
KEYS = (
    "compression.enabled",
    "memory.memory_enabled",
    "memory.user_profile_enabled")


def ask(key: str) -> list[str]:
    """The call that asks the profile for the value of a key. It fails where
    there is no profile."""
    return ["hermes", "-p", PROFILE, "config", "get", key]


def make() -> list[str]:
    """The call that makes the profile, a copy of the person's own.

    Without `--no-alias` Hermes writes a command of the profile's name into
    `~/.local/bin`, through a link that stands there."""
    return ["hermes", "profile", "create", PROFILE, "--clone", "--no-alias"]


def switch_off(key: str) -> list[str]:
    """The call that sets a key of the profile to `false`."""
    return ["hermes", "-p", PROFILE, "config", "set", key, "false"]


def is_off(status: int, output: str) -> bool:
    """Whether the answer to an ask says that the key is `false`.

    The value is looked for as a line of its own, since Hermes may print a
    notice beside it."""
    return status == 0 and any(
        line.strip() == "false" for line in output.splitlines())


def is_home_of_heads(home: str) -> bool:
    """Whether a `HERMES_HOME` is the profile's own folder, told by its text
    alone: no link is resolved."""
    return Path(home).parts[-2:] == ("profiles", PROFILE)
