"""What the tests over real processes ask of a pid.

A test asks a pid that its own command writes to a file and polls
``os.kill(pid, 0)``, never pgrep: on macOS ``pgrep -a`` prints process
ids only, so a name-based ask would answer that nothing runs whatever is
running.
"""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path


def gone(pid: int) -> bool:
    """True when the pid names no live process; PermissionError counts
    as gone, being what a group of only zombies answers on macOS."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return True
    return False


async def poll(predicate, limit: float = 8.0) -> bool:
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.1)
    return predicate()


async def member_pid(pid_file: Path) -> int:
    """The pid the command wrote once its member is running.

    A file the writer has not finished — empty, without its
    terminating newline, or not all decimal digits — is read again
    after the sleep, until the deadline; a complete line returns its
    pid at once.
    """
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if pid_file.exists():
            text = pid_file.read_text(encoding="utf-8")
            pid = text.strip()
            if text.endswith("\n") and pid.isdecimal():
                return int(pid)
        await asyncio.sleep(0.05)
    raise AssertionError(f"no pid was written to {pid_file}")
