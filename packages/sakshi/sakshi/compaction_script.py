"""Ask a head to prepare for compaction as its context fills."""

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO, TextIO

from foundation.locator import identity_of_folder

from .head_words import COMPACT_READY
from .script_levels import read_level, write_level

_NAMESPACE = "compaction"


def _notice(folder: str, used: int, size: int) -> str:
    percent = used * 100 // size
    return (
        f"Your context is {percent}% full: {used} of {size} tokens. When your work "
        f"comes to a pause, are you ready to compact? Write a snapshot of this conversation "
        f"into {folder} first. Then end the answer in which you say you are ready "
        "with this as its last line, alone on it, and Sakshi compacts the session "
        "and starts you again:\n"
        f"{COMPACT_READY} <absolute path of the snapshot of this conversation>\n"
    )


def run(stdin: BinaryIO, write_stdout: Callable[[bytes], None], stderr: TextIO) -> int:
    try:
        payload = json.loads(stdin.read().decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("expected a JSON object")
        folder = payload.get("folder")
        if not isinstance(folder, str):
            raise ValueError("'folder' must be a string")
        identity_of_folder(folder)
        state = Path(os.environ.get("SAKSHI_STATE_DIR", ""))
        if not state.is_absolute():
            raise ValueError("SAKSHI_STATE_DIR must name an absolute directory")
        if "context_used" not in payload and "context_size" not in payload:
            return 0
        used = payload.get("context_used")
        size = payload.get("context_size")
        if type(used) is not int or used < 0:
            raise ValueError("'context_used' must be a nonnegative integer")
        if type(size) is not int or size <= 0:
            raise ValueError("'context_size' must be a positive integer")

        identity = Path(folder)
        tenth = used * 10 // size
        level = tenth if tenth >= 5 else 0
        previous = read_level(state, _NAMESPACE, identity)
        notice = os.fsencode(_notice(folder, used, size)) if level > previous else None
        if level != previous:
            write_level(state, _NAMESPACE, identity, level)
        if notice is not None:
            write_stdout(notice)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Cannot check compaction: {error}", file=stderr)
        return 1
    return 0
