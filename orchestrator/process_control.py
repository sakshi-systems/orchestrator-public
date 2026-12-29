"""Shared child-process control — running a child as the run's active one, killing a process group, killing the active child, and the registry of live usage-read processes that an exit hook ends when the interpreter exits."""

from __future__ import annotations

import atexit
import os
import signal
import subprocess
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import IO

from . import state


def kill_process_group(proc: subprocess.Popen) -> None:
    """Kill a child's process group, falling back to the child alone; never raises.

    Touches no slot and does not check liveness — the caller decides both.
    """
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        try:
            proc.kill()
        except Exception:
            pass


def kill_active_child() -> None:
    """Kill the process group of the run's active child, an agent or a program, if any."""
    proc = state.active_proc
    if proc is None or proc.poll() is not None:
        state.active_proc = None
        return
    kill_process_group(proc)
    state.active_proc = None


def run_active_child(argv: Sequence[str], cwd: Path, stdout: IO[bytes], stderr: IO[bytes]) -> int:
    """Run `argv` in `cwd` as the run's active child and return its exit
    status, negative for a signal.

    The child is started with no shell, in a session of its own, with no input
    and with the run's environment, and writes to the two open files. The wait
    is for the child itself: another process it left running does not hold it.
    An `OSError` of the start passes through. Whatever is raised out of the
    wait passes through too, once the child's group is killed and the child
    reaped. The active child's slot is empty again in every case.
    """
    proc = subprocess.Popen(
        argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr, start_new_session=True,
    )
    try:
        state.active_proc = proc
        return proc.wait()
    except BaseException:
        # `returncode` and not `poll()`: a child not yet reaped still holds its
        # process id, so the group is its own, even where the child has ended
        # and others of its group live. `poll()` would reap it and leave them.
        # The number of a reaped child's group may be another's by now.
        if proc.returncode is None:
            kill_process_group(proc)
            proc.wait()
        raise
    finally:
        state.active_proc = None


# A usage read runs on a daemon thread, which the interpreter's exit stops
# mid-read: the read's own cleanup never runs. Each read registers its
# process here for its whole life, and the exit hook kills what is left.
_usage_reads: set[subprocess.Popen] = set()
_usage_reads_lock = threading.Lock()


def register_usage_read(proc: subprocess.Popen) -> None:
    """Record a usage-read process as live."""
    with _usage_reads_lock:
        _usage_reads.add(proc)


def unregister_usage_read(proc: subprocess.Popen) -> None:
    """Remove a usage-read process; a handle never added or already removed is harmless."""
    with _usage_reads_lock:
        _usage_reads.discard(proc)


def _end_usage_reads() -> None:
    """Kill the process group of every live usage read; never waits, reaps or raises."""
    with _usage_reads_lock:
        snapshot = list(_usage_reads)
    # Outside the lock: a read on the daemon thread may still reach its own
    # removal while the interpreter exits.
    for proc in snapshot:
        try:
            kill_process_group(proc)
        except Exception:
            pass


atexit.register(_end_usage_reads)
