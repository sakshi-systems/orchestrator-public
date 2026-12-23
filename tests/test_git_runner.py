"""Tests for orchestrator.git_runner: the real git in a hermetic clone.

The process tests ask a pid that the alias itself writes to a file and
poll ``os.kill(pid, 0)``, never pgrep: on macOS ``pgrep -a`` prints
process ids only, so a name-based ask would answer that nothing runs
whatever is running.
"""

from __future__ import annotations

import asyncio
import os
import shlex
import stat
import time
from pathlib import Path

import pytest

import subprocess

from orchestrator import git_runner
from orchestrator.git_runner import GitError, run_git, run_git_sync

from tests.conftest import GitStand


def _gone(pid: int) -> bool:
    """True when the pid names no live process; PermissionError counts
    as gone, being what a group of only zombies answers on macOS."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return True
    return False


async def _poll(predicate, limit: float = 8.0) -> bool:
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.1)
    return predicate()


async def _member_pid(pid_file: Path) -> int:
    """The pid the alias wrote once its member is running.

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


def _poll_sync(predicate, limit: float = 8.0) -> bool:
    """The synchronous twin of ``_poll``."""
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.1)
    return predicate()


def _written_pid(pid_file: Path, limit: float = 5.0) -> int:
    """The synchronous twin of ``_member_pid``: the pid a member wrote
    once it is running; the wait fails when nothing is written."""
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        if pid_file.exists():
            text = pid_file.read_text(encoding="utf-8")
            pid = text.strip()
            if text.endswith("\n") and pid.isdecimal():
                return int(pid)
        time.sleep(0.05)
    raise AssertionError(f"no pid was written to {pid_file}")


def test_git_returns_its_output_with_standard_error_merged(
        git_stand: GitStand) -> None:
    async def scenario() -> tuple[str, str]:
        resolved = await run_git(
            ["rev-parse", "--verify", f"{git_stand.head_commit}^{{commit}}"],
            cwd=git_stand.checkout, timeout=30.0)
        refetched = await run_git(
            ["fetch", "origin", "refs/pull/1/head"],
            cwd=git_stand.checkout, timeout=30.0)
        return resolved, refetched

    resolved, refetched = asyncio.run(scenario())
    assert resolved.strip() == git_stand.head_commit
    assert "From" in refetched


def test_git_lays_files_readable_by_others_whatever_the_umask(
        git_stand: GitStand, tmp_path: Path) -> None:
    tree = tmp_path / "tree"

    async def scenario() -> None:
        await run_git(["worktree", "add", "--detach", str(tree),
                       git_stand.head_commit],
                      cwd=git_stand.checkout, timeout=30.0)

    old = os.umask(0o077)
    try:
        asyncio.run(scenario())
    finally:
        os.umask(old)
    assert stat.S_IMODE(tree.stat().st_mode) == 0o755
    assert stat.S_IMODE((tree / "file.txt").stat().st_mode) == 0o644
    assert stat.S_IMODE((tree / "run.sh").stat().st_mode) == 0o755
    assert stat.S_IMODE((tree / "sub").stat().st_mode) == 0o755


def test_git_is_told_never_to_prompt(git_stand: GitStand,
                                     monkeypatch: pytest.MonkeyPatch) -> None:
    async def scenario() -> str:
        return await run_git(
            ["-c", 'alias.ask=!printf %s "$GIT_TERMINAL_PROMPT"', "ask"],
            cwd=git_stand.checkout, timeout=30.0)

    monkeypatch.delenv("GIT_TERMINAL_PROMPT", raising=False)
    assert asyncio.run(scenario()) == "0"
    monkeypatch.setenv("GIT_TERMINAL_PROMPT", "1")
    assert asyncio.run(scenario()) == "0"


def test_the_child_environment_holds_no_repository_location_name(
        git_stand: GitStand,
        monkeypatch: pytest.MonkeyPatch) -> None:
    recorded: dict[str, str] = {}
    real_exec = asyncio.create_subprocess_exec

    async def recorder(program: str, *arguments: str, **kwargs):
        recorded.update(kwargs["env"])
        return await real_exec(program, *arguments, **kwargs)

    monkeypatch.setattr(git_runner.asyncio, "create_subprocess_exec",
                        recorder)
    for name in git_runner.REPOSITORY_LOCATION_VARIABLES:
        monkeypatch.setenv(name, "/a/decoy")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "0")

    async def scenario() -> None:
        await run_git(["rev-parse", "--git-dir"],
                      cwd=git_stand.checkout, timeout=30.0)

    asyncio.run(scenario())
    assert not (set(git_runner.REPOSITORY_LOCATION_VARIABLES)
                & set(recorded))
    assert recorded["GIT_CONFIG_COUNT"] == "0"
    assert recorded["GIT_TERMINAL_PROMPT"] == "0"


def test_a_call_past_its_timeout_raises_and_leaves_no_member(
        git_stand: GitStand, tmp_path: Path) -> None:
    pid_file = tmp_path / "member.pid"
    script = f"echo $$ > {shlex.quote(str(pid_file))}; sleep 300"
    alias = f"alias.hang=!sh -c {shlex.quote(script)}"

    async def scenario() -> GitError:
        with pytest.raises(GitError) as raised:
            await run_git(["-c", alias, "hang"],
                          cwd=git_stand.checkout, timeout=1.0)
        pid = await _member_pid(pid_file)
        assert await _poll(lambda: _gone(pid))
        return raised.value

    raised = asyncio.run(scenario())
    assert raised.returncode == 124
    assert "timed out" in str(raised)


def test_a_cancelled_call_leaves_no_member(git_stand: GitStand,
                                           tmp_path: Path) -> None:
    pid_file = tmp_path / "member.pid"
    script = f"echo $$ > {shlex.quote(str(pid_file))}; sleep 300"
    alias = f"alias.hang=!sh -c {shlex.quote(script)}"

    async def scenario() -> None:
        task = asyncio.create_task(
            run_git(["-c", alias, "hang"],
                    cwd=git_stand.checkout, timeout=60.0))
        await _member_pid(pid_file)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        pid = int(pid_file.read_text(encoding="utf-8").strip())
        assert await _poll(lambda: _gone(pid))

    asyncio.run(scenario())


def test_a_second_cancel_during_the_grace_still_ends_the_member(
        git_stand: GitStand, tmp_path: Path) -> None:
    """Git is stopped, so it answers no signal until it is continued:
    the ending's grace stays open for its five seconds, and a second
    cancel in that window must not leave the ending before its
    SIGKILL."""
    pid_file = tmp_path / "member.pid"
    script = (f"kill -STOP $PPID; "
              f"echo $$ > {shlex.quote(str(pid_file))}; "
              "trap '' 15; sleep 300")
    alias = f"alias.hang=!sh -c {shlex.quote(script)}"

    async def scenario() -> None:
        task = asyncio.create_task(
            run_git(["-c", alias, "hang"],
                    cwd=git_stand.checkout, timeout=60.0))
        await _member_pid(pid_file)
        task.cancel()
        await asyncio.sleep(0.5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        pid = int(pid_file.read_text(encoding="utf-8").strip())
        assert await _poll(lambda: _gone(pid), limit=12.0)

    asyncio.run(scenario())


def test_a_cancel_during_a_timeouts_ending_cancels_the_call(
        git_stand: GitStand, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """Git is stopped, so the timeout's ending holds its grace open; a
    cancel in that window surfaces as a cancellation, not as the
    timeout's error, once the ending has finished."""
    monkeypatch.setattr(git_runner, "_KILL_GRACE", 1.5)
    pid_file = tmp_path / "member.pid"
    script = (f"kill -STOP $PPID; "
              f"echo $$ > {shlex.quote(str(pid_file))}; "
              "trap '' 15; sleep 300")
    alias = f"alias.hang=!sh -c {shlex.quote(script)}"

    async def scenario() -> None:
        task = asyncio.create_task(
            run_git(["-c", alias, "hang"],
                    cwd=git_stand.checkout, timeout=0.5))
        await asyncio.sleep(1.0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        pid = int(pid_file.read_text(encoding="utf-8").strip())
        assert await _poll(lambda: _gone(pid), limit=8.0)

    asyncio.run(scenario())


def test_run_git_sync_raises_for_a_call_past_its_bound_and_ends_the_ssh_process_it_started(
        git_stand: GitStand, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch) -> None:
    pid_file = tmp_path / "ssh.pid"
    monkeypatch.setattr(git_runner, "SYNC_GIT_TIMEOUT", 0.5)
    script = f"echo $$ > {shlex.quote(str(pid_file))}; sleep 30"
    monkeypatch.setenv("GIT_SSH_COMMAND", f"sh -c {shlex.quote(script)}")

    started = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired) as raised:
        run_git_sync(["ls-remote", "ssh://nowhere/repo.git"],
                     cwd=git_stand.checkout)
    elapsed = time.monotonic() - started

    assert elapsed < 10.0  # the module's bound, not the 120 it holds
    assert raised.value.timeout == 0.5
    pid = _written_pid(pid_file)
    assert _poll_sync(lambda: _gone(pid))


def test_run_git_sync_returns_a_failed_process_without_raising(
        git_stand: GitStand) -> None:
    completed = run_git_sync(["rev-parse", "--verify", "refs/heads/absent"],
                             cwd=git_stand.checkout)

    assert completed.returncode != 0
    assert isinstance(completed.stderr, str)
    assert completed.stderr  # a call that writes to standard error on every machine
