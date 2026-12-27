"""Tests for foundation.outside_call over real processes."""

from __future__ import annotations

import asyncio
import os
import shlex
import signal
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import pytest

from foundation import outside_call
from foundation.outside_call import OutsideResult, call_outside

from tests.processes import gone, member_pid, poll

# More than a pipe holds, so a command writing it waits for a reader.
_SIZE = 1024 * 1024


def _python(program: str) -> list[str]:
    return [sys.executable, "-I", "-c", program]


def _leaving_a_member(pid_file: Path) -> list[str]:
    """A shell that waits on a member of its group, not its leader, whose
    pid it writes to ``pid_file``."""
    script = f"sleep 300 & echo $! > {shlex.quote(str(pid_file))}; wait"
    return ["/bin/sh", "-c", script]


async def _call(argv: list[str], cwd: Path,
                bound: float = 60.0) -> OutsideResult:
    return await call_outside(argv, cwd=cwd, environment=dict(os.environ),
                              bound=bound)


def test_the_two_outputs_come_apart(tmp_path: Path) -> None:
    program = (
        "import sys\n"
        f"sys.stderr.buffer.write(b'e' * {_SIZE})\n"
        "sys.stderr.flush()\n"
        f"sys.stdout.buffer.write(b'o' * {_SIZE})\n"
        "sys.stdout.flush()\n"
        "sys.exit(3)\n"
    )

    async def scenario() -> OutsideResult:
        return await _call(_python(program), tmp_path)

    result = asyncio.run(scenario())
    assert result.status == 3
    assert result.output == b"o" * _SIZE
    assert result.errors == b"e" * _SIZE


@pytest.mark.parametrize("payload", [b"", b"input\x00\xff" * _SIZE])
def test_supplied_input_comes_from_a_pipe(tmp_path: Path, payload: bytes) -> None:
    program = (
        "import os, stat, sys\n"
        "assert stat.S_ISFIFO(os.fstat(0).st_mode)\n"
        "sys.stdout.buffer.write(sys.stdin.buffer.read())\n"
    )
    result = asyncio.run(call_outside(
        _python(program), cwd=tmp_path, environment=dict(os.environ),
        bound=60.0, stdin=payload))
    assert result == OutsideResult(0, payload, b"")


def test_default_input_is_the_null_device(tmp_path: Path) -> None:
    program = (
        "import os\n"
        "assert os.fstat(0).st_rdev == os.stat(os.devnull).st_rdev\n"
        "assert os.read(0, 1) == b''\n"
    )
    result = asyncio.run(_call(_python(program), tmp_path))
    assert result == OutsideResult(0, b"", b"")


@asynccontextmanager
async def _running_group(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, payload: bytes | None,
        bound: float) -> AsyncIterator[tuple[asyncio.Task[OutsideResult], int, int]]:
    program = (
        "import os, signal, subprocess, sys\n"
        "from pathlib import Path\n"
        f"assert sys.stdin.buffer.read() == {(payload or b'')!r}\n"
        "Path('leader.pid').write_text(f'{os.getpid()}\\n')\n"
        "def stop(*_):\n"
        "    raise SystemExit\n"
        "signal.signal(signal.SIGTERM, stop)\n"
        "member = subprocess.Popen(['/bin/sleep', '300'])\n"
        "try:\n"
        "    Path('member.pid').write_text(f'{member.pid}\\n')\n"
        "    member.wait()\n"
        "finally:\n"
        "    member.wait()\n"
    )
    process = None
    real_exec = asyncio.create_subprocess_exec

    async def capture_process(*argv, **kwargs):
        nonlocal process
        process = await real_exec(*argv, **kwargs)
        return process

    monkeypatch.setattr(outside_call.asyncio, "create_subprocess_exec",
                        capture_process)
    task = asyncio.create_task(call_outside(
        _python(program), cwd=tmp_path, environment=dict(os.environ),
        bound=bound, stdin=payload))
    verified = False
    try:
        # The member PID is published last, after stdin reaches EOF.
        async with asyncio.timeout(5.0):
            member = await member_pid(tmp_path / "member.pid")
            leader = await member_pid(tmp_path / "leader.pid")
        assert not task.done()
        yield task, leader, member
        verified = True
    finally:
        if not task.done():
            task.cancel()
        draining = asyncio.gather(task, return_exceptions=True)
        try:
            # Waiting on the gather without cancelling it keeps this deadline
            # independent of the command's shielded teardown.
            await asyncio.wait({draining}, timeout=1.0)
        finally:
            if not verified and process is not None:
                with suppress(ProcessLookupError, PermissionError):
                    os.killpg(process.pid, signal.SIGKILL)
        await asyncio.wait({draining}, timeout=1.0)


@pytest.mark.parametrize("payload", [None, b"hook input"])
def test_a_call_past_its_bound_raises_and_leaves_no_member(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        payload: bytes | None) -> None:
    async def scenario() -> None:
        bound = 8.0
        async with _running_group(tmp_path, monkeypatch, payload, bound) as (
                task, leader, member):
            done, _ = await asyncio.wait({task}, timeout=bound + 8.0)
            assert done, "call did not finish after its deadline"
            with pytest.raises(TimeoutError):
                await task
            assert await poll(lambda: gone(leader) and gone(member))

    asyncio.run(scenario())


@pytest.mark.parametrize("payload", [None, b"hook input"])
def test_a_cancelled_call_leaves_no_member(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        payload: bytes | None) -> None:
    async def scenario() -> None:
        async with _running_group(tmp_path, monkeypatch, payload, 60.0) as (
                task, leader, member):
            task.cancel()
            done, _ = await asyncio.wait({task}, timeout=8.0)
            assert done, "call did not finish after cancellation"
            with pytest.raises(asyncio.CancelledError):
                await task
            assert await poll(lambda: gone(leader) and gone(member))

    asyncio.run(scenario())


def test_a_cancel_while_the_command_is_being_started_leaves_no_member(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pid_file = tmp_path / "member.pid"
    real_exec = asyncio.create_subprocess_exec

    async def scenario() -> None:
        released = asyncio.Event()

        async def held_back(*argv: str, **kwargs):
            process = await real_exec(*argv, **kwargs)
            await released.wait()
            return process

        monkeypatch.setattr(outside_call.asyncio, "create_subprocess_exec",
                            held_back)
        task = asyncio.create_task(
            _call(_leaving_a_member(pid_file), tmp_path))
        pid = await member_pid(pid_file)
        task.cancel()
        await asyncio.sleep(0)
        released.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await poll(lambda: gone(pid))

    asyncio.run(scenario())


def test_a_command_that_cannot_be_found_raises(tmp_path: Path) -> None:
    async def scenario() -> None:
        with pytest.raises(FileNotFoundError):
            await _call([str(tmp_path / "absent")], tmp_path)

    asyncio.run(scenario())


def test_a_process_that_left_the_group_and_holds_no_pipe_does_not_hold_the_call(
        tmp_path: Path) -> None:
    program = (
        "import subprocess\n"
        "left = subprocess.Popen(['sleep', '30'], start_new_session=True,\n"
        "                        stdin=subprocess.DEVNULL,\n"
        "                        stdout=subprocess.DEVNULL,\n"
        "                        stderr=subprocess.DEVNULL)\n"
        "print(left.pid)\n"
    )

    async def scenario() -> OutsideResult:
        return await _call(_python(program), tmp_path, bound=10.0)

    result = asyncio.run(scenario())
    pid = int(result.output)
    try:
        assert result.status == 0
        assert not gone(pid)
    finally:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
