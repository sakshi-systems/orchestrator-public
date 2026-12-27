"""The bounded call of an outside command: one asynchronous call that
takes its bound from the caller and, past it or on a cancel, ends the
command's whole process group before it raises.

The command runs in a session of its own, so its group is it and what
it began, and nothing of the caller's.  The call reads both outputs side
by side, so a command that fills one never hangs, and returns the exit
status for the caller to judge.
"""

from __future__ import annotations

import asyncio
import os
import signal
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

KILL_GRACE = 5.0


class OutsideResult(NamedTuple):
    """What an outside command left: its exit status, negative for a
    signal, and what it wrote to standard output and standard error."""

    status: int
    output: bytes
    errors: bytes


async def _end_group(process: asyncio.subprocess.Process) -> None:
    """End the command's whole group.

    SIGTERM goes to the group first, which lets the command clean up
    after itself.  Once the command itself has ended, or after the grace
    seconds, the group is probed: no live member answers with
    ProcessLookupError or PermissionError alike (a group of only zombies
    on macOS answers EPERM), and any other answer is a live member, which
    gets SIGKILL; the command is then waited for.
    """
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        await asyncio.wait_for(process.wait(), KILL_GRACE)
    except TimeoutError:
        pass
    try:
        os.killpg(process.pid, 0)
    except (ProcessLookupError, PermissionError):
        return
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    await process.wait()


async def _end_group_shielded(
        starting: asyncio.Task[asyncio.subprocess.Process]) -> None:
    """End the group of the command ``starting`` starts, kept running to
    its end under cancellation: a cancel while the ending runs waits for
    the ending to finish, so the SIGKILL is not skipped, and the
    cancellation surfaces after it — in place of whatever error began the
    ending.  A start still under way is waited for first; one that failed
    began nothing."""

    async def end_what_began() -> None:
        try:
            process = await starting
        except Exception:
            return
        await _end_group(process)

    ending = asyncio.ensure_future(end_what_began())
    cancelled = False
    while True:
        try:
            await asyncio.shield(ending)
            break
        except asyncio.CancelledError:
            cancelled = True
            if ending.done():
                raise
    if cancelled:
        raise asyncio.CancelledError


async def call_outside(argv: Sequence[str], *, cwd: Path,
                       environment: Mapping[str, str], bound: float,
                       merged: bool = False,
                       umask: int = -1,
                       stdin: bytes | None = None) -> OutsideResult:
    """Run ``argv`` in ``cwd`` with ``environment`` as its whole
    environment, under ``bound`` seconds, and return its exit status and
    its two outputs.

    Standard input is the null device unless bytes are supplied, and the
    command has a session of its own. A non-zero status, a signal's negative
    one among them, is returned and not judged. With ``merged`` both outputs come in
    ``output``, in the order the command wrote them, and ``errors`` is
    empty.  ``umask`` is the command's; -1 leaves the caller's.

    The whole output and the exit are read under one deadline.  The call
    raises in three ways, the command's whole group ended first wherever
    it began, shielded from a second cancel: ``TimeoutError`` past the
    bound, the ``OSError`` of a command that cannot be started, and the
    cancellation of a cancelled call.  ``TimeoutError`` is a subclass of
    ``OSError``, so a caller that tells the two apart catches
    ``TimeoutError`` first.
    """
    starting = asyncio.ensure_future(asyncio.create_subprocess_exec(
        *argv,
        cwd=str(cwd),
        env=environment,
        stdin=(asyncio.subprocess.DEVNULL if stdin is None
               else asyncio.subprocess.PIPE),
        stdout=asyncio.subprocess.PIPE,
        stderr=(asyncio.subprocess.STDOUT if merged
                else asyncio.subprocess.PIPE),
        start_new_session=True,
        umask=umask,
    ))
    try:
        # Shielded, since asyncio answers a cancel during the start by
        # killing the direct child alone, not the rest of its group.
        process = await asyncio.shield(starting)
    except asyncio.CancelledError:
        await _end_group_shielded(starting)
        raise
    # A clause of its own, after the start's: a cancel surfacing from the
    # timeout's ending must not begin a second ending on a process id
    # already reaped.
    try:
        output, errors = await asyncio.wait_for(process.communicate(stdin), bound)
    except TimeoutError:
        await _end_group_shielded(starting)
        raise TimeoutError(f"timed out after {bound} seconds") from None
    except asyncio.CancelledError:
        await _end_group_shielded(starting)
        raise
    return OutsideResult(process.returncode, output, errors or b"")
