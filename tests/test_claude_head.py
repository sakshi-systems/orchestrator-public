"""A Claude head's turn is one `claude -p --resume` call, played against a
fake executable that records how it was called.

The real claude is never invoked and the real ~/.claude is never read:
CLAUDE_CONFIG_DIR points at a temporary directory holding the session's
transcript.
"""

import asyncio
import json
import os
import signal
import subprocess
import time
from pathlib import Path

import pytest

from foundation.claude_facts import TURN_DISALLOWED_TOOLS, TURN_ENVIRONMENT
from sakshi import claude_head
from sakshi.claude_head import ClaudeHeadRuntime
from sakshi.heads import HeadTurn, HeadTurnError, HeadTurnFailure

SESSION_ID = "3f2b8a10-9c4d-4e5f-8a7b-1c2d3e4f5a6b"
PROJECT_KEY = "-home-head-work"

FAKE_CLAUDE = '''#!/usr/bin/env python3
"""Append one JSON line per event to the record file. Modes, by
FAKE_CLAUDE_AFTER: "" plays the stream and exits; "sleep" plays it and
stays 5s; "serve" starts a grandchild and waits; "stubborn" ignores SIGTERM
and waits; "term-grand" starts a grandchild that ignores SIGTERM and waits;
"linger" plays the stream and then waits holding stdout open; "flood"
writes 40 MB of plain 100-byte lines and exits 0 with no event;
"holdwait" plays the stream, closes stdout and stderr and then closes
descriptors 1 and 2 themselves — closing a standard stream leaves its
descriptor open, so the caller sees the end of the stream only once the
descriptors are closed, while this fake still runs — then notes
"waiting" and waits with a grandchild detached from the stream."""
import json
import os
import signal
import subprocess
import sys
import time

# under a stripped environment a python child cannot resolve its own
# executable, so the grandchild runs by an absolute path
INTERPRETER = sys.executable or "/usr/bin/python3"

mode = os.environ.get("FAKE_CLAUDE_AFTER", "")
record = {
    "phase": "start",
    "argv": sys.argv,
    "cwd": os.getcwd(),
    "pid": os.getpid(),
    "stdin": "eof-at-once" if sys.stdin.buffer.read(1) == b"" else "inherited",
    "disable_background_tasks": os.environ.get("CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"),
    "config_dir": os.environ.get("CLAUDE_CONFIG_DIR"),
    "environment": dict(os.environ),
}
if mode in ("serve", "term-grand", "holdwait", "stubborn"):
    if mode == "term-grand":
        # the grandchild must have SIGTERM ignored before this fake is
        # considered ready, so a SIGTERM to the group cannot win the race
        # with its handler installation
        args = [INTERPRETER, "-c", "import os, signal, time; "
                "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                "open(os.environ['FAKE_CLAUDE_GC_READY'], 'w').write('r'); "
                "time.sleep(300)"]
    else:
        args = [INTERPRETER, "-c", "import time; time.sleep(300)"]
    if mode == "holdwait":
        # detached from the stream, so the caller sees its end while this
        # fake still runs
        spawned = subprocess.Popen(
            args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        spawned = subprocess.Popen(args)
    record["grandchild_pid"] = spawned.pid
    if mode == "term-grand":
        while (not os.path.exists(os.environ["FAKE_CLAUDE_GC_READY"])
               and spawned.poll() is None):
            time.sleep(0.01)
if mode == "stubborn":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
with open(os.environ["FAKE_CLAUDE_RECORD"], "a", encoding="utf-8") as handle:
    handle.write(json.dumps(record) + "\\n")
if mode == "plain":
    # one plain-text line on standard error and exit 1: what the CLI
    # answers a session id already in use, writing no event at all
    sys.stderr.write(os.environ.get(
        "FAKE_CLAUDE_PLAIN", "Error: Session ID is already in use.") + "\\n")
    sys.stderr.flush()
    sys.exit(int(os.environ.get("FAKE_CLAUDE_EXIT", "1")))
if mode in ("serve", "stubborn", "term-grand"):
    time.sleep(300)
    sys.exit(0)
if mode == "flood":
    # 40 MB of plain 100-byte lines, no event: a reader that kept every
    # line would hold about a hundred megabytes of them
    block = (b"p" * 99 + b"\\n") * 400
    for _ in range(1000):
        sys.stdout.buffer.write(block)
    sys.stdout.buffer.flush()
    sys.exit(0)
with open(os.environ["FAKE_CLAUDE_STREAM"], "rb") as handle:
    sys.stdout.buffer.write(handle.read())
sys.stdout.buffer.flush()
if mode == "linger":
    time.sleep(300)
    sys.exit(0)
if mode == "holdwait":
    sys.stdout.close()
    sys.stderr.close()
    # a standard stream's close() leaves its descriptor open, so the
    # descriptors themselves are closed: the caller sees the end of the
    # stream while this fake still runs
    os.close(1)
    os.close(2)
    with open(os.environ["FAKE_CLAUDE_RECORD"], "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"phase": "waiting", "pid": os.getpid()}) + "\\n")
    time.sleep(300)
    sys.exit(0)
if mode == "sleep":
    time.sleep(5)
with open(os.environ["FAKE_CLAUDE_RECORD"], "a", encoding="utf-8") as handle:
    handle.write(json.dumps({"phase": "end", "pid": os.getpid()}) + "\\n")
sys.exit(int(os.environ.get("FAKE_CLAUDE_EXIT", "0")))
'''


def _event(**fields) -> bytes:
    return json.dumps(fields).encode("utf-8")


FAKE_SUDO = '''#!/usr/bin/env python3
"""A fake sudo: it checks the calling shape -n -u <user> -H --, records
its argv, and runs the rest. FAKE_SUDO_MODE picks how: "" execs the
rest, as sudo runs its command; "refuse" prints one plain line and
exits 1; "dummy" answers every kill with exit 0 without killing
anything, ignores SIGTERM itself and runs the rest as a child."""
import json
import os
import signal
import sys

mode = os.environ.get("FAKE_SUDO_MODE", "")
argv = sys.argv[1:]
if (len(argv) < 6 or argv[0] != "-n" or argv[1] != "-u"
        or argv[3] != "-H" or argv[4] != "--"):
    print("fake sudo: usage is -n -u <user> -H -- <command>",
          file=sys.stderr)
    sys.exit(2)
user = argv[2]
command = argv[5:]
record_path = os.environ.get("FAKE_SUDO_RECORD")
if record_path:
    with open(record_path, "a", encoding="utf-8") as handle:
        print(json.dumps({"user": user, "argv": argv,
                          "pid": os.getpid()}), file=handle)
if mode == "refuse":
    print("sudo: a password is required", file=sys.stderr)
    sys.exit(1)
if os.path.basename(command[0]) == "kill":
    if mode == "dummy":
        sys.exit(0)
    os.execv(command[0], command)
if mode == "dummy":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    child = os.fork()
    if child == 0:
        os.execv(command[0], command)
    os.waitpid(child, 0)
    sys.exit(0)
os.execv(command[0], command)
'''


def _lines(record: Path) -> list[dict]:
    if not record.exists():
        return []
    return [json.loads(line) for line in
            record.read_text(encoding="utf-8").splitlines() if line.strip()]


def _starts(record: Path) -> list[dict]:
    return [line for line in _lines(record) if line.get("phase") == "start"]


def _poll(predicate, timeout: float = 5.0, interval: float = 0.02) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


async def _apoll(predicate, timeout: float = 5.0, interval: float = 0.02) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(interval)
    return predicate()


def _gone(pid: int, timeout: float = 5.0) -> bool:
    def dead() -> bool:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        return False
    return _poll(dead, timeout)


_RECORDS: list[Path] = []


@pytest.fixture(autouse=True)
def _no_fake_left_running():
    """End any fake child or grandchild a test (or a failing test) leaves
    behind, so nothing outlives the run."""
    _RECORDS.clear()
    yield
    for path in _RECORDS:
        for line in _lines(path):
            for key in ("pid", "grandchild_pid"):
                pid = line.get(key)
                if pid:
                    for kill in (os.killpg, os.kill):
                        try:
                            kill(pid, signal.SIGTERM)
                        except (ProcessLookupError, PermissionError):
                            pass
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        alive = False
        for path in _RECORDS:
            for line in _lines(path):
                for key in ("pid", "grandchild_pid"):
                    pid = line.get(key)
                    if pid:
                        try:
                            os.kill(pid, 0)
                        except (ProcessLookupError, PermissionError):
                            continue
                        alive = True
                        # direct: a grandchild does not lead the group
                        try:
                            os.kill(pid, signal.SIGKILL)
                        except (ProcessLookupError, PermissionError):
                            pass
        if not alive:
            break
        time.sleep(0.05)


SUCCESS_STREAM = [
    _event(type="user", session_id=SESSION_ID),
    _event(type="result", subtype="success", is_error=False, result="done",
           session_id=SESSION_ID),
    _event(type="system", subtype="turn_aborted"),
]


def _setup(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stream: list[bytes],
           *, exit_code: int = 0, after: str = ""
           ) -> tuple[ClaudeHeadRuntime, Path, Path]:
    """A fake claude by path plus a temporary config directory holding a
    transcript that saves SESSION_ID in the working directory. The record
    file exists only if the fake was invoked; `after` selects the fake's
    mode after the stream (see FAKE_CLAUDE)."""
    fake = tmp_path / "fake-claude"
    fake.write_text(FAKE_CLAUDE, encoding="utf-8")
    fake.chmod(0o755)
    stream_file = tmp_path / "stream.txt"
    stream_file.write_bytes(b"".join(line + b"\n" for line in stream))
    record = tmp_path / "record.json"
    monkeypatch.setenv("FAKE_CLAUDE_RECORD", str(record))
    monkeypatch.setenv("FAKE_CLAUDE_STREAM", str(stream_file))
    monkeypatch.setenv("FAKE_CLAUDE_EXIT", str(exit_code))
    monkeypatch.setenv("FAKE_CLAUDE_GC_READY", str(tmp_path / "gc-ready"))
    if after:
        monkeypatch.setenv("FAKE_CLAUDE_AFTER", after)
    config = tmp_path / "claude-config"
    project = config / "projects" / PROJECT_KEY
    project.mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    work = tmp_path / "work"
    work.mkdir()
    (project / f"{SESSION_ID}.jsonl").write_text(
        json.dumps({"type": "user", "cwd": str(work)}) + "\n", encoding="utf-8")
    _RECORDS.append(record)
    return ClaudeHeadRuntime(executable=str(fake)), record, work


@pytest.mark.parametrize("prompt", ["--model opus"])
def test_prompt_is_data_after_the_separator(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path, prompt: str) -> None:
    runtime, record, work = _setup(monkeypatch, tmp_path, SUCCESS_STREAM)
    turn = asyncio.run(runtime.turn(session_id=SESSION_ID, cwd=work, prompt=prompt))
    assert turn == HeadTurn("done", SESSION_ID)
    argv = _lines(record)[0]["argv"]
    assert argv[-2:] == ["--", prompt]
    assert argv.count("--") == 1


def test_argv_carries_the_head_flags_and_no_run_flags(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    runtime, record, work = _setup(monkeypatch, tmp_path, SUCCESS_STREAM)
    asyncio.run(runtime.turn(session_id=SESSION_ID, cwd=work, prompt="hello"))
    argv = _lines(record)[0]["argv"]
    assert argv[1] == "-p"
    assert argv[2:4] == ["--resume", SESSION_ID]
    assert argv[argv.index("--output-format") + 1] == "stream-json"
    assert "--verbose" in argv
    assert "--dangerously-skip-permissions" in argv
    assert argv[argv.index("--disallowedTools") + 1] == TURN_DISALLOWED_TOOLS
    for flag in ("--system-prompt", "--allowedTools", "--model", "--effort",
                 "--mcp-config"):
        assert flag not in argv


def test_error_during_execution_is_turn_failed(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    lines = [_event(type="result", subtype="error_during_execution", is_error=True,
                    errors=["No conversation found with session ID: " + SESSION_ID],
                    session_id=SESSION_ID)]
    runtime, record, work = _setup(monkeypatch, tmp_path, lines, exit_code=1)
    with pytest.raises(HeadTurnError) as exc:
        asyncio.run(runtime.turn(session_id=SESSION_ID, cwd=work, prompt="hello"))
    assert exc.value.failure is HeadTurnFailure.TURN_FAILED
    assert str(exc.value) == (
        "turn-failed: No conversation found with session ID: " + SESSION_ID)


def test_exit_zero_without_a_result_event_is_outcome_unknown(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    lines = [_event(type="system", subtype="init"),
             _event(type="user", session_id=SESSION_ID)]
    runtime, record, work = _setup(monkeypatch, tmp_path, lines, exit_code=0)
    with pytest.raises(HeadTurnError) as exc:
        asyncio.run(runtime.turn(session_id=SESSION_ID, cwd=work, prompt="hello"))
    assert exc.value.failure is HeadTurnFailure.OUTCOME_UNKNOWN


def test_final_result_event_is_found_and_stray_lines_ignored(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    lines = [
        b"this line is not json",
        b"[1, 2]",
        _event(type="result", subtype="success", is_error=False,
               result="early text", session_id=SESSION_ID),
        _event(type="user", session_id=SESSION_ID),
        _event(type="result", subtype="success", is_error=False, result="done",
               session_id=SESSION_ID),
        _event(type="system", subtype="turn_aborted"),
    ]
    runtime, record, work = _setup(monkeypatch, tmp_path, lines)
    turn = asyncio.run(runtime.turn(session_id=SESSION_ID, cwd=work, prompt="hello"))
    assert turn == HeadTurn("done", SESSION_ID)


def test_limit_text_with_exit_one_is_rate_limited(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    lines = [_event(type="result", is_error=True,
                    result="You've hit your limit; it resets at 5pm",
                    session_id=SESSION_ID)]
    runtime, record, work = _setup(monkeypatch, tmp_path, lines, exit_code=1)
    with pytest.raises(HeadTurnError) as exc:
        asyncio.run(runtime.turn(session_id=SESSION_ID, cwd=work, prompt="hello"))
    assert exc.value.failure is HeadTurnFailure.RATE_LIMITED


def test_transport_fault_with_exit_one_is_outcome_unknown(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    lines = [_event(type="result", is_error=True,
                    result="fetch failed: socket hang up",
                    session_id=SESSION_ID)]
    runtime, record, work = _setup(monkeypatch, tmp_path, lines, exit_code=1)
    with pytest.raises(HeadTurnError) as exc:
        asyncio.run(runtime.turn(session_id=SESSION_ID, cwd=work, prompt="hello"))
    assert exc.value.failure is HeadTurnFailure.OUTCOME_UNKNOWN


def test_returns_the_final_events_id_when_it_differs(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    lines = [
        _event(type="user", session_id="first-seen-id"),
        _event(type="result", subtype="success", is_error=False, result="done",
               session_id="final-event-id"),
    ]
    runtime, record, work = _setup(monkeypatch, tmp_path, lines)
    turn = asyncio.run(runtime.turn(session_id=SESSION_ID, cwd=work, prompt="hello"))
    assert turn == HeadTurn("done", "final-event-id")


def test_a_line_beyond_the_limit_ends_the_child_and_is_outcome_unknown(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(claude_head, "_LINE_LIMIT", 64)
    monkeypatch.setenv("FAKE_CLAUDE_AFTER", "sleep")
    runtime, record, work = _setup(monkeypatch, tmp_path, [b"x" * 200 + b"\n"])
    with pytest.raises(HeadTurnError) as exc:
        asyncio.run(runtime.turn(session_id=SESSION_ID, cwd=work, prompt="hello"))
    assert exc.value.failure is HeadTurnFailure.OUTCOME_UNKNOWN
    pid = _lines(record)[0]["pid"]
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_missing_executable_is_cli_unavailable(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    runtime, record, work = _setup(monkeypatch, tmp_path, SUCCESS_STREAM)
    missing = ClaudeHeadRuntime(executable=str(tmp_path / "no-such-claude"))
    with pytest.raises(HeadTurnError) as exc:
        asyncio.run(missing.turn(session_id=SESSION_ID, cwd=work, prompt="hello"))
    assert exc.value.failure is HeadTurnFailure.CLI_UNAVAILABLE


def test_turns_of_one_session_run_one_after_the_other(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    runtime, record, work = _setup(monkeypatch, tmp_path, SUCCESS_STREAM, after="serve")

    async def scenario() -> None:
        first = asyncio.create_task(
            runtime.turn(session_id=SESSION_ID, cwd=work, prompt="one"))
        assert await _apoll(lambda: len(_starts(record)) == 1)
        first_pid = _starts(record)[0]["pid"]
        second = asyncio.create_task(
            runtime.turn(session_id=SESSION_ID, cwd=work, prompt="two"))
        # the second turn waits: no second child while the first runs
        assert not await _apoll(lambda: len(_starts(record)) == 2, timeout=0.5)
        os.killpg(first_pid, signal.SIGTERM)
        with pytest.raises(HeadTurnError) as first_error:
            await asyncio.wait_for(first, 10)
        assert first_error.value.failure is HeadTurnFailure.OUTCOME_UNKNOWN
        # only now does the second turn start
        assert await _apoll(lambda: len(_starts(record)) == 2)
        second_pid = _starts(record)[1]["pid"]
        assert second_pid != first_pid
        second.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(second, 10)
        assert _gone(first_pid) and _gone(second_pid)

    asyncio.run(scenario())


def test_aclose_ends_the_running_child_and_stops_the_waiting_turn(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    runtime, record, work = _setup(monkeypatch, tmp_path, SUCCESS_STREAM, after="serve")

    async def scenario() -> dict:
        running = asyncio.create_task(
            runtime.turn(session_id=SESSION_ID, cwd=work, prompt="one"))
        assert await _apoll(lambda: len(_starts(record)) == 1)
        start = _starts(record)[0]
        waiting = asyncio.create_task(
            runtime.turn(session_id=SESSION_ID, cwd=work, prompt="two"))
        assert not await _apoll(lambda: len(_starts(record)) == 2, timeout=0.5)
        await runtime.aclose()
        with pytest.raises(HeadTurnError) as running_error:
            await asyncio.wait_for(running, 10)
        assert running_error.value.failure is HeadTurnFailure.OUTCOME_UNKNOWN
        with pytest.raises(HeadTurnError) as waiting_error:
            await asyncio.wait_for(waiting, 10)
        assert waiting_error.value.failure is HeadTurnFailure.STOPPING
        return start

    start = asyncio.run(scenario())
    assert _gone(start["pid"])
    assert _gone(start["grandchild_pid"])
    assert len(_starts(record)) == 1


def test_cancelling_a_turn_ends_its_child_and_grandchild(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    runtime, record, work = _setup(monkeypatch, tmp_path, SUCCESS_STREAM, after="serve")

    async def scenario() -> dict:
        task = asyncio.create_task(
            runtime.turn(session_id=SESSION_ID, cwd=work, prompt="one"))
        assert await _apoll(lambda: len(_starts(record)) == 1)
        start = _starts(record)[0]
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 10)
        return start

    start = asyncio.run(scenario())
    assert _gone(start["pid"])
    assert _gone(start["grandchild_pid"])


def test_a_refused_signal_to_the_group_leaves_the_turn_its_answer(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    runtime, _, work = _setup(monkeypatch, tmp_path, SUCCESS_STREAM)

    def refuse(pid: int, sig: int) -> None:
        raise PermissionError

    monkeypatch.setattr(os, "killpg", refuse)
    turn = asyncio.run(runtime.turn(session_id=SESSION_ID, cwd=work, prompt="hello"))
    assert turn == HeadTurn("done", SESSION_ID)


def test_a_child_ignoring_sigterm_is_killed_after_the_grace(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    runtime, record, work = _setup(monkeypatch, tmp_path, SUCCESS_STREAM,
                                   after="stubborn")
    monkeypatch.setattr(claude_head, "_CLOSE_GRACE", 0.3)

    async def scenario() -> int:
        task = asyncio.create_task(
            runtime.turn(session_id=SESSION_ID, cwd=work, prompt="one"))
        assert await _apoll(lambda: len(_starts(record)) == 1)
        pid = _starts(record)[0]["pid"]
        started = time.monotonic()
        await asyncio.wait_for(runtime.aclose(), 10)
        assert time.monotonic() - started >= 0.3
        with pytest.raises(HeadTurnError):
            await asyncio.wait_for(task, 10)
        return pid

    assert _gone(asyncio.run(scenario()))


def test_a_stop_after_a_result_is_outcome_unknown(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    runtime, record, work = _setup(monkeypatch, tmp_path, SUCCESS_STREAM,
                                   after="linger")

    async def scenario() -> int:
        task = asyncio.create_task(
            runtime.turn(session_id=SESSION_ID, cwd=work, prompt="one"))
        assert await _apoll(lambda: len(_starts(record)) == 1)
        pid = _starts(record)[0]["pid"]
        await asyncio.wait_for(runtime.aclose(), 10)
        with pytest.raises(HeadTurnError) as error:
            await asyncio.wait_for(task, 10)
        assert error.value.failure is HeadTurnFailure.OUTCOME_UNKNOWN
        return pid

    assert _gone(asyncio.run(scenario()))


def _dead_now(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def test_a_stop_racing_the_spawn_is_outcome_unknown(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    runtime, record, work = _setup(monkeypatch, tmp_path, SUCCESS_STREAM,
                                   after="serve")
    real_exec = asyncio.create_subprocess_exec
    spawned: list[int] = []
    stops: list[asyncio.Task] = []

    async def racing_exec(*args, **kwargs):
        proc = await real_exec(*args, **kwargs)
        spawned.append(proc.pid)
        # the stop lands inside the spawn window, with the child created
        # but the spawn unreturned; a close awaited from here would wait
        # for the spawn it runs inside, so the stop runs as a task of
        # its own, and the window stays open a measurable while
        stops.append(asyncio.create_task(runtime.aclose()))
        await asyncio.sleep(1.0)
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", racing_exec)

    async def scenario() -> int | None:
        task = asyncio.create_task(
            runtime.turn(session_id=SESSION_ID, cwd=work, prompt="one"))
        assert await _apoll(lambda: bool(stops)), "the stop never started"
        # the close is awaited first: it must find the spawn in flight
        # and leave no child it was told of when it returns
        await asyncio.wait_for(stops[0], 20)
        assert _dead_now(spawned[0]), "child alive when the close ended"
        with pytest.raises(HeadTurnError) as error:
            await asyncio.wait_for(task, 10)
        assert error.value.failure is HeadTurnFailure.OUTCOME_UNKNOWN
        # the child may be ended before the fake writes its record
        lines = _lines(record)
        return lines[0].get("grandchild_pid") if lines else None

    grandchild = asyncio.run(scenario())
    if grandchild:
        assert _gone(grandchild)


FRESH_ID = "0d9e6f21-3c4b-4a55-8d67-9e8f0a1b2c3d"
START_NAMES = ("FAKE_CLAUDE_RECORD", "FAKE_CLAUDE_STREAM", "FAKE_CLAUDE_EXIT",
               "FAKE_CLAUDE_GC_READY", "FAKE_CLAUDE_AFTER", "FAKE_CLAUDE_PLAIN",
               "CLAUDE_CONFIG_DIR", "SAKSHI_ABSENT_NAME")


def _start_setup(monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
                 stream: list[bytes], *, after: str = ""
                 ) -> tuple[ClaudeHeadRuntime, Path, Path]:
    """The scaffolding of _setup with a runtime allowed to name the
    environment a fresh session is given, fake's own names included."""
    runtime, record, work = _setup(monkeypatch, tmp_path, stream, after=after)
    starter = ClaudeHeadRuntime(executable=str(tmp_path / "fake-claude"),
                                environment_names=START_NAMES)
    return starter, record, work


def test_start_argv_begins_a_fresh_session(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    starter, record, work = _start_setup(monkeypatch, tmp_path, SUCCESS_STREAM)
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    memory = tmp_path / "memory"
    memory.mkdir()
    turn = asyncio.run(starter.start(
        session_id=FRESH_ID, cwd=work, prompt="review it", model="opus",
        effort="xhigh", add_dirs=(checkout, memory)))
    assert turn == HeadTurn("done", SESSION_ID)
    argv = _lines(record)[0]["argv"]
    assert argv == [str(tmp_path / "fake-claude"), "-p",
                    "--session-id", FRESH_ID,
                    "--output-format", "stream-json",
                    "--verbose",
                    "--dangerously-skip-permissions",
                    "--disallowedTools", TURN_DISALLOWED_TOOLS,
                    "--model", "opus",
                    "--effort", "xhigh",
                    "--add-dir", str(checkout),
                    "--add-dir", str(memory),
                    "--", "review it"]
    assert starter._locks == {}


def _baseline_environment(fake: Path, work: Path,
                          names: tuple[str, ...]) -> None:
    """Run the same fake once under a clean environment of exactly the
    listed present names and TURN_ENVIRONMENT's; whatever the platform
    and the interpreter add lands in its recorded start line, which the
    runtime's child is then measured against."""
    env = {name: os.environ[name] for name in names if name in os.environ}
    env.update(TURN_ENVIRONMENT)
    subprocess.run([str(fake)], cwd=str(work), env=env, check=False,
                   stdin=subprocess.DEVNULL, capture_output=True)


def test_the_parent_sessions_messaging_and_identity_never_reach_the_child(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ("CLAUDE_CODE_MESSAGING_SOCKET",
                 "CLAUDE_CODE_MESSAGING_TOKEN", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.setenv(name, "planted")
    monkeypatch.setenv("LC_CTYPE", "a-value-no-interpreter-chooses")
    starter, record, work = _start_setup(monkeypatch, tmp_path,
                                         SUCCESS_STREAM)
    names = tuple(name for name in START_NAMES
                  if name != "CLAUDE_CONFIG_DIR")
    starter = ClaudeHeadRuntime(executable=str(tmp_path / "fake-claude"),
                                environment_names=names)
    _baseline_environment(tmp_path / "fake-claude", work, names)
    asyncio.run(starter.start(session_id=FRESH_ID, cwd=work, prompt="hello",
                              model="opus", effort="high"))
    starts = _starts(record)
    assert len(starts) == 2
    assert starts[1]["environment"] == starts[0]["environment"]


def test_start_returns_the_result_session_id(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    other = "11111111-2222-4333-8444-555555555555"
    stream = [_event(type="result", subtype="success", is_error=False,
                     result="done", session_id=other)]
    starter, record, work = _start_setup(monkeypatch, tmp_path, stream)
    turn = asyncio.run(starter.start(session_id=FRESH_ID, cwd=work,
                                     prompt="hello", model="opus",
                                     effort="high"))
    assert turn.session_id == other
    assert _starts(record)[0]["argv"][2:4] == ["--session-id", FRESH_ID]


def _sudo_lines(record: Path) -> list[dict]:
    return _lines(record)


def _sudo_setup(monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
                stream: list[bytes], *, after: str = "", mode: str = "",
                ) -> tuple[ClaudeHeadRuntime, Path, Path, Path, str]:
    """The scaffolding of _start_setup with a fake sudo and the real
    /bin/kill, a runtime that starts a role as `role-x` through the
    fake, and the fake sudo's own record file."""
    runtime, record, work = _setup(monkeypatch, tmp_path, stream,
                                   after=after)
    fake_sudo = tmp_path / "fake-sudo"
    fake_sudo.write_text(FAKE_SUDO, encoding="utf-8")
    fake_sudo.chmod(0o755)
    sudo_record = tmp_path / "sudo-record.json"
    monkeypatch.setenv("FAKE_SUDO_RECORD", str(sudo_record))
    monkeypatch.setenv("FAKE_SUDO_MODE", mode)
    starter = ClaudeHeadRuntime(
        executable=str(tmp_path / "fake-claude"),
        environment_names=START_NAMES + ("FAKE_SUDO_RECORD",
                                         "FAKE_SUDO_MODE"),
        sudo=str(fake_sudo), kill="/bin/kill")
    return starter, record, sudo_record, work, "role-x"


def test_start_with_a_user_runs_through_sudo(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    starter, record, sudo_record, work, user = _sudo_setup(
        monkeypatch, tmp_path, SUCCESS_STREAM)

    async def scenario() -> None:
        await starter.start(session_id=FRESH_ID, cwd=work,
                            prompt="review it", model="opus",
                            effort="high", user=user)

    asyncio.run(scenario())
    lines = [line for line in _sudo_lines(sudo_record)
             if line["argv"][5] != "/bin/kill"]
    assert len(lines) == 1
    assert lines[0]["user"] == user
    assert lines[0]["argv"] == [
        "-n", "-u", user, "-H", "--",
        str(tmp_path / "fake-claude"),
        "-p", "--session-id", FRESH_ID,
        "--output-format", "stream-json",
        "--verbose", "--dangerously-skip-permissions",
        "--disallowedTools", TURN_DISALLOWED_TOOLS,
        "--model", "opus", "--effort", "high",
        "--", "review it",
    ]
    # the fake claude's argv carries its own path first; sudo's does not
    assert _starts(record)[0]["argv"][1:] == lines[0]["argv"][6:]


def test_a_stop_ends_the_roles_group_as_the_user(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    starter, record, sudo_record, work, user = _sudo_setup(
        monkeypatch, tmp_path, SUCCESS_STREAM, after="serve")

    async def scenario() -> HeadTurnError:
        task = asyncio.create_task(
            starter.start(session_id=FRESH_ID, cwd=work,
                          prompt="review it", model="opus",
                          effort="high", user=user))
        assert await _apoll(lambda: len(_starts(record)) == 1)
        await starter.aclose()
        with pytest.raises(HeadTurnError) as raised:
            await task
        return raised.value

    error = asyncio.run(scenario())
    assert error.failure is HeadTurnFailure.OUTCOME_UNKNOWN
    # the fake sudo execs the fake claude, so its pid is the group id
    pid = _starts(record)[0]["pid"]
    grandchild = _starts(record)[0]["grandchild_pid"]
    assert _gone(pid)
    assert _gone(grandchild)
    kills = [line for line in _sudo_lines(sudo_record)
             if line["argv"][5] == "/bin/kill"]
    assert any(line["argv"][6:] == ["-TERM", "--", f"-{pid}"]
               for line in kills)
    assert any(line["argv"][6:] == ["-KILL", "--", f"-{pid}"]
               for line in kills)
