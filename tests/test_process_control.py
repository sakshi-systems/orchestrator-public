"""The run of a child as the run's active one, and the registry of live usage
reads with the exit hook that ends them."""

from __future__ import annotations

import asyncio
import signal
import subprocess
import time

import pytest

from orchestrator import process_control, state
from tests.processes import gone, member_pid, poll, signalled_in_the_wait


def _sentinel() -> subprocess.Popen:
    return subprocess.Popen(["sleep", "60"], start_new_session=True)


def _dispose(proc: subprocess.Popen) -> None:
    for action in (proc.kill, proc.wait):
        try:
            action()
        except (PermissionError, ProcessLookupError):
            pass


@pytest.fixture
def sentinels():
    """Disposable real processes; the real hook runs at the test process's exit, so none may linger registered."""
    made: list[subprocess.Popen] = []

    def make() -> subprocess.Popen:
        proc = _sentinel()
        made.append(proc)
        return proc

    yield make
    with process_control._usage_reads_lock:
        leftover = set(process_control._usage_reads)
        process_control._usage_reads.clear()
    for proc in made:
        _dispose(proc)
    assert not leftover


def _wait_killed(proc: subprocess.Popen) -> int:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        code = proc.poll()
        if code is not None:
            return code
        time.sleep(0.01)
    raise AssertionError("the sentinel was not killed")


def test_hook_kills_registered_group_without_reaping(sentinels):
    proc = sentinels()
    process_control.register_usage_read(proc)

    process_control._end_usage_reads()
    process_control.unregister_usage_read(proc)

    assert proc.returncode is None, "the hook reaped the process"
    assert _wait_killed(proc) == -9


def test_hook_leaves_unregistered_process_alive(sentinels):
    registered, bystander = sentinels(), sentinels()
    process_control.register_usage_read(registered)

    process_control._end_usage_reads()
    process_control.unregister_usage_read(registered)

    _wait_killed(registered)
    time.sleep(0.1)
    assert bystander.poll() is None


def test_a_stop_raised_out_of_the_wait_ends_the_child_s_whole_group(tmp_path, monkeypatch):
    monkeypatch.setattr(state, "active_proc", None)
    pid_file = tmp_path / "member.pid"
    held = []

    def stop(number, frame):
        # Kills nothing itself, so what ends the group is the function's own.
        held.append(state.active_proc)
        raise SystemExit(7)

    argv = ["/bin/sh", "-c", 'sleep 60 & echo $! > "$0"; wait', str(pid_file)]
    with open(tmp_path / "out", "wb") as out, open(tmp_path / "err", "wb") as err:
        with pytest.raises(SystemExit) as stopped:
            with signalled_in_the_wait(signal.SIGUSR1, stop, pid_file):
                process_control.run_active_child(argv, tmp_path, out, err)

    assert stopped.value.code == 7
    assert state.active_proc is None
    (child,) = held
    assert child.returncode is not None
    pid = asyncio.run(member_pid(pid_file))
    assert asyncio.run(poll(lambda: gone(pid)))
