"""The machine's moments, the lines it puts into a head's context: the text of
a moment and, apart from it, whether a session is held over the protocol, since
a caller that already knows its session is held takes the text with no such
question.

Nothing is printed here: a line is returned, and saying it is the caller's.
"""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable, Mapping, Sequence
from typing import BinaryIO

from foundation.locator import FolderFormFault, identity_of_folder

from .team_record import head_sentence

# the names a process that only passes a command on goes by
_SHELLS = frozenset(("sh", "bash", "zsh", "dash", "ksh", "fish"))

PS_TIMEOUT = 5  # seconds, the bound of one `ps` call


def _reject_constant(value: str) -> None:
    raise ValueError(f"{value} is not a JSON constant")


def read_session_start(stdin: BinaryIO) -> tuple[str, str] | None:
    """Read the native session ID and source, preserving the harness's values."""
    try:
        payload = json.loads(
            stdin.read().decode("utf-8"), parse_constant=_reject_constant)
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(payload, dict):
        return None
    session_id, source = payload.get("session_id"), payload.get("source")
    if isinstance(session_id, str) and session_id and isinstance(source, str) and source:
        return session_id, source
    return None


def _head_of(environment: Mapping[str, str]) -> str | None:
    """The folder of `SAKSHI_HEAD`, or None where the variable is absent or is
    not the path of a head's folder or of its hand's."""
    folder = environment.get("SAKSHI_HEAD")
    if folder is None:
        return None
    try:
        identity_of_folder(folder)
    except FolderFormFault:
        return None
    return folder


def session_start_text(
        environment: Mapping[str, str],
        listed_hand: Callable[[str], str | None]) -> str | None:
    """The head's line of the session-start moment: the folder of
    `SAKSHI_HEAD`, the head's roles and the hand `listed_hand` answers for that
    folder. None where the variable is absent or is not the path of a head's
    folder or of its hand's. Whether the session is held is not asked.
    """
    folder = _head_of(environment)
    if folder is None:
        return None
    return head_sentence(folder, listed_hand(folder))


def read_process(pid: int, columns: Sequence[str]) -> str | None:
    """What `ps` says of one process in the named columns, or None where it
    cannot say."""
    argv = ["ps", "-ww"]
    for column in columns:
        argv += ["-o", f"{column}="]
    argv += ["-p", str(pid)]
    try:
        completed = subprocess.run(
            argv, timeout=PS_TIMEOUT, check=False,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    # taken as bytes, so that no command line can fail the decoding
    return os.fsdecode(completed.stdout)


def _reads_a_stream(command: str) -> bool:
    """Whether a command line reads its input as a stream and is no one-shot."""
    words = command.split()
    streams = ("--input-format=stream-json" in words
               or ("--input-format", "stream-json") in zip(words, words[1:]))
    return streams and "-p" not in words and "--print" not in words


def session_is_held(
        parent: int,
        ask: Callable[[int, Sequence[str]], str | None]) -> bool:
    """Whether the session a command runs in is held over the protocol, told by
    the command line of the session's own process: the nearest one, from
    `parent` upwards, that is not a shell.

    `ask` answers about one process as `read_process` does. A process that
    cannot be asked about means not held.
    """
    pid = parent
    while pid > 0:
        answer = ask(pid, ("ppid", "comm"))
        if answer is None:
            return False
        # split once, so that a path with spaces stays whole
        parts = answer.strip().split(None, 1)
        if len(parts) != 2 or not parts[0].isdecimal():
            return False
        above, comm = parts
        if os.path.basename(comm).removeprefix("-") in _SHELLS:
            pid = int(above)
            continue
        # Only the nearest is asked: a one-shot or a terminal session under a
        # held head has the held session further up, and a search for the
        # option there would tell the head's line to a stranger.
        command = ask(pid, ("command",))
        return command is not None and _reads_a_stream(command)
    return False


def session_start_line(
        environment: Mapping[str, str], parent: int,
        ask: Callable[[int, Sequence[str]], str | None],
        listed_hand: Callable[[str], str | None]) -> str | None:
    """What the session-start hook says: the head's line in a session held over
    the protocol, otherwise None. No process is asked about where there is no
    head's folder, and `listed_hand` is not asked in a session that is not
    held."""
    if _head_of(environment) is None or not session_is_held(parent, ask):
        return None
    return session_start_text(environment, listed_hand)
