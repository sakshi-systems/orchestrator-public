"""The registry of live usage reads and the exit hook that ends them."""

from __future__ import annotations

import subprocess
import time

import pytest

from orchestrator import process_control, state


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


def test_one_bad_member_does_not_stop_the_next(sentinels, monkeypatch):
    first, second = sentinels(), sentinels()
    calls = []
    real_kill = process_control.kill_process_group

    def kill(proc):
        calls.append(proc)
        if len(calls) == 1:
            raise RuntimeError("bad member")
        real_kill(proc)

    monkeypatch.setattr(process_control, "kill_process_group", kill)
    process_control.register_usage_read(first)
    process_control.register_usage_read(second)

    process_control._end_usage_reads()  # must not raise
    process_control.unregister_usage_read(first)
    process_control.unregister_usage_read(second)

    assert len(calls) == 2
    assert _wait_killed(calls[1]) == -9


def test_register_then_unregister_leaves_registry_empty(sentinels):
    proc = sentinels()

    process_control.register_usage_read(proc)
    process_control.unregister_usage_read(proc)
    process_control.unregister_usage_read(proc)

    assert process_control._usage_reads == set()


def test_hook_leaves_active_slot_untouched(sentinels):
    proc, role_child = sentinels(), object()
    process_control.register_usage_read(proc)
    state.active_proc = role_child
    try:
        process_control._end_usage_reads()
        assert state.active_proc is role_child
    finally:
        state.active_proc = None
        process_control.unregister_usage_read(proc)
