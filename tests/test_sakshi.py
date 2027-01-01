"""Sakshi starts, stays running as a singleton, serves its four doors,
runs the reviews it accepts and stops, its commands `hold`, `release`,
`tell` and `held` reach the running process and `window` looks for it in the
state directory given, `tell` without `--run` is refused with status 2 and a
line that names the tool, `team` prints a repository's heads without it, a
running Sakshi answers the tools `team` and `tell` under the key of a held
head's opening and 401 without one, and a malformed call of `hook` is refused
with nothing on standard output. With `--held`, `hook`
prints the head's line without asking any process whether the session is held,
and nothing where `SAKSHI_HEAD` names no head's folder. Before a letter,
`hook` says nothing with no Sakshi and refuses with status 2 and one line on
standard error where the addressee cannot stand. The root holds a head
on `claude`, on `codex` and on `hermes`. Before he holds anything he raises
his soft limit of open files, never above the hard one, and leaves a higher one
as it is. For a service a
refused start ends with 0 and is reported. `setup` refuses another system
and root, hands the machine in to the acts, and exercises both removal calls
with a subprocess double.
The root looks at the tickets of each project its settings list and at none
where they list none, the stop cuts a look under way before the doors close,
and a look that ends by an error leaves Sakshi running. He looks at the memory
of each repository his settings list for it, without waiting for the App's
first asking, tells the person of one whose list holds no head, and the stop
cuts such a look before the doors close. With a GitHub App
named the root lays its token in `gh`'s sign-in, also with no project listed,
its looks wait for the first asking and go on after one that failed, and the
stop ends a request under way before the runtime is closed. With none named
it starts and looks without importing the App's module. The `git-credential`
command answers git's `get` with the App's token of the owner in the path or
with `quit=1` and one line that says why, and at any other operation reads and
prints nothing.

Every test that starts Sakshi uses a short directory under /tmp: on
macOS a socket path of 104 bytes or more does not bind, and /tmp
resolves to /private/tmp, so pytest's tmp_path is too long there.
"""

import argparse
import asyncio
import contextlib
import errno
import fcntl
import io
import json
import os
import resource
import selectors
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from pwd import struct_passwd
from types import SimpleNamespace

import httpx
import pytest
from mcp.client import Client
from mcp.client.streamable_http import (
    create_mcp_http_client,
    streamable_http_client,
)

from foundation import alert_send
from foundation.locator import HeadIdentity
from foundation.outside_call import OutsideResult
from sakshi import github_app as github_app_module
from sakshi import machine_setup as machine_setup_module
from sakshi import sakshi as sakshi_module
from sakshi import tool_parts as tool_parts_module
from sakshi.adapter import CODEX
from sakshi.agent_session import PAGE_BOUNDS
from sakshi.head_address import LocatorFault, read_address
from sakshi.head_letter import letter_text
from sakshi.heads_door import (
    HeadsAnswer,
    HeadsRefusal,
    HeadsRequest,
    HeldRequest,
    StandRequest,
    TellRequest,
    ask_heads,
    serve_heads,
)
from sakshi.login_service import LoginService
from sakshi.review_door import ask
from sakshi.review_intake import ReviewIntake
from sakshi.reviews import ReviewRequest
from sakshi.sakshi import DoorFault, _run_for_a_service, _stay
from sakshi.sakshi_settings import (
    PARENT_SESSION_NAMES,
    HandSettings,
    HookEvent,
    SakshiSettings,
)
from sakshi.seeds import SeedFault
from sakshi.system_daemon import SystemDaemon
from sakshi.systemd_service import SystemdService
from sakshi.ticket_state import ProjectState, read_record

from tests.held_fakes import (
    ENTRY, FakeClock, FakeOpener, settle, soon, until,
)
from tests.test_adapter import lay
from tests.test_review_run import FakeRuntime

REPO = Path(__file__).resolve().parent.parent
STARTUP_PREFIX = "Sakshi is running. State directory: "
TIMEOUT = 10.0
# the settings under which a stop is sent to the person
ALERTING = {"telegram_bot_token": "t", "telegram_chat_id": "c",
            "telegram_alerts": ["stop"]}

_SHORT_ROOTS: list[Path] = []


def _short(prefix: str) -> Path:
    """A fresh short directory under /tmp, resolved, removed when the
    test ends: Sakshi prints its state directory resolved, and /tmp
    itself resolves to /private/tmp on macOS."""
    directory = Path(tempfile.mkdtemp(
        prefix=f"sx{prefix}-", dir="/tmp")).resolve()
    _SHORT_ROOTS.append(directory)
    return directory


@pytest.fixture(autouse=True)
def _clean_short_roots():
    yield
    while _SHORT_ROOTS:
        shutil.rmtree(_SHORT_ROOTS.pop(), ignore_errors=True)


def _spawn(args: list[str], *, cwd: Path = REPO, env: dict[str, str] | None = None) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-m", "sakshi.sakshi", *args],
        cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )


def _try_start(state_dir: Path, *options: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "sakshi.sakshi", "--state-dir", str(state_dir), *options],
        cwd=str(REPO), capture_output=True, timeout=TIMEOUT,
    )


@pytest.fixture
def sent(monkeypatch):
    """Replace send_telegram with a recorder of the texts; never hits the network."""
    recorded = []

    def _fake_send_telegram(token, chat_id, text):
        recorded.append(text)

    monkeypatch.setattr(alert_send, "send_telegram", _fake_send_telegram)
    return recorded


@pytest.fixture
def sakshi():
    """Spawn Sakshi subprocesses and stop each of them when the test ends, however it ends."""
    started = []

    def spawn(args: list[str], **kwargs) -> subprocess.Popen:
        process = _spawn(args, **kwargs)
        started.append(process)
        return process

    yield spawn

    for process in started:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        for stream in (process.stdout, process.stderr):
            if stream is not None:
                stream.close()


def _wait_for_startup(process: subprocess.Popen, state_dir: Path) -> str:
    """Poll stdout for the startup line naming the state directory; never sleep a fixed time."""
    assert process.stdout is not None and process.stderr is not None
    selector = selectors.DefaultSelector()
    selector.register(process.stdout, selectors.EVENT_READ)
    deadline = time.monotonic() + TIMEOUT
    seen = []
    try:
        while time.monotonic() < deadline:
            if not selector.select(0.1):
                continue
            line = process.stdout.readline()
            if not line:
                break
            seen.append(line.decode())
            if seen[-1] == f"{STARTUP_PREFIX}{state_dir}\n":
                return seen[-1]
        stderr = process.stderr.read().decode() if process.poll() is not None else "(still running)"
        raise AssertionError(f"no startup line within {TIMEOUT}s: saw {seen!r}, stderr {stderr}")
    finally:
        selector.close()


def _wait_exit(process: subprocess.Popen) -> int:
    try:
        process.wait(timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        raise AssertionError(f"{process.args} did not exit within {TIMEOUT}s")
    return process.returncode


def test_the_default_state_directory_is_sakshis_own(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))

    assert sakshi_module._state_dir(None) == (tmp_path / ".local/state/sakshi").resolve()


def test_missing_state_directory_is_created_owner_only_and_named(sakshi):
    state = _short("state")
    process = sakshi(["--state-dir", str(state)])

    line = _wait_for_startup(process, state)

    # the waited-for name is the resolved one, whatever the host
    # resolves /tmp to (on macOS, /private/tmp)
    assert state == state.resolve()
    assert line == f"{STARTUP_PREFIX}{state}\n"
    assert stat.S_IMODE(os.stat(state).st_mode) == 0o700


def test_second_start_on_the_same_directory_is_refused(sakshi):
    state = _short("state")
    first = sakshi(["--state-dir", str(state)])
    _wait_for_startup(first, state)

    second = _try_start(state)

    assert second.returncode != 0
    assert str(state / "sakshi.lock") in second.stderr.decode()
    assert first.poll() is None

    third = _try_start(state)
    assert third.returncode != 0
    assert str(state / "sakshi.lock") in third.stderr.decode()


def test_a_refused_start_by_a_service_ends_with_0(sakshi):
    state = _short("state")
    first = sakshi(["--state-dir", str(state)])
    _wait_for_startup(first, state)

    second = _try_start(state, "--service")

    assert second.returncode == 0
    assert str(state / "sakshi.lock") in second.stderr.decode()
    assert first.poll() is None


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
@pytest.mark.parametrize(("options", "status"), [([], 0), (["--service"], 75)])
def test_a_completed_signal_stop_exits_and_releases_the_lock(
        sakshi, sig, options, status):
    state = _short("state")
    process = sakshi(["--state-dir", str(state), *options])
    _wait_for_startup(process, state)
    assert sakshi_module._is_living(state)

    process.send_signal(sig)

    assert _wait_exit(process) == status
    assert not sakshi_module._is_living(state)


def test_after_sigkill_a_new_start_takes_the_lock(sakshi):
    state = _short("state")
    first = sakshi(["--state-dir", str(state)])
    _wait_for_startup(first, state)
    lock = state / "sakshi.lock"
    assert lock.exists()

    first.kill()
    _wait_exit(first)

    assert lock.exists()
    second = sakshi(["--state-dir", str(state)])
    assert _wait_for_startup(second, state) == f"{STARTUP_PREFIX}{state}\n"


@pytest.mark.parametrize(("start", "found", "raised"), [
    ((256, 2**63 - 1), (4096, 2**63 - 1), True),
    ((256, 1024), (1024, 1024), True),
    ((10000, 2**63 - 1), (10000, 2**63 - 1), False),
], ids=["unlimited hard limit", "lower hard limit", "higher soft limit"])
def test_the_limit_of_open_files_is_raised_before_anything_is_held(
        monkeypatch, start, found, raised) -> None:
    limits = start
    calls = []
    stays = []

    def getrlimit(which):
        assert which == resource.RLIMIT_NOFILE
        return limits

    def setrlimit(which, new):
        nonlocal limits
        assert which == resource.RLIMIT_NOFILE
        calls.append(new)
        limits = new

    async def stay(directory):
        stays.append(resource.getrlimit(resource.RLIMIT_NOFILE))
        return False

    monkeypatch.setattr(resource, "getrlimit", getrlimit)
    monkeypatch.setattr(resource, "setrlimit", setrlimit)
    monkeypatch.setattr(sakshi_module, "_stay", stay)

    sakshi_module._run(_short("state"))

    assert stays == [found]
    assert calls == ([found] if raised else [])


def _settings_payload(git_stand, workspace_root: Path,
                      memory: Path) -> dict:
    return {
        "workspace_root": str(workspace_root),
        "environment": [],
        "repositories": {
            "owner/name": {
                "checkout": str(git_stand.checkout),
                "team": {
                    "memory": str(memory),
                    "deadline_seconds": 30,
                    "roles": {
                        "reviewer-1": {
                            "seed": str(memory.parent / "seeds"
                                        / "reviewer-1"),
                            "user": "review_01",
                            "model": "claude-3",
                            "effort": "high",
                            "head": "01",
                        }
                    },
                    "musafir": {
                        "seed": str(memory.parent / "seeds" / "musafir"),
                        "user": "review_04",
                        "model": "claude-3",
                        "effort": "medium",
                        "head": "04",
                    },
                },
            }
        },
    }


def _record_state(state: Path, git_stand) -> str | None:
    record = (state / "reviews" / "owner" / "name" / "1"
              / f"{git_stand.head_commit}.json")
    if not record.exists():
        return None
    return json.loads(record.read_text(encoding="utf-8"))["state"]


def _ready(state: Path) -> bool:
    return (state / "review.sock").exists()


def test_a_request_reaches_the_roles_the_musafir_and_finishes(
        tmp_path, git_stand, monkeypatch) -> None:
    state = _short("state")
    workspace_root = _short("ws")
    home = _short("home")
    memory = home / "memory"
    memory.mkdir()
    seeds = home / "seeds"
    (seeds / "reviewer-1").mkdir(parents=True)
    (seeds / "musafir").mkdir(parents=True)
    (state / "sakshi.json").write_text(json.dumps(_settings_payload(
        git_stand, workspace_root, memory)), encoding="utf-8")
    runtime = FakeRuntime({})
    monkeypatch.setattr(sakshi_module, "ClaudeHeadRuntime",
                        lambda **kwargs: runtime)

    async def scenario() -> None:
        staying = asyncio.ensure_future(_stay(state))
        deadline = time.monotonic() + 10.0
        while not _ready(state) and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        assert _ready(state)
        answer = await asyncio.to_thread(
            ask, state,
            {"repository": "owner/name", "number": 1,
             "head_commit": git_stand.head_commit,
             "head_repository": "owner/name"})
        assert answer.accepted
        deadline = time.monotonic() + 15.0
        while (_record_state(state, git_stand) != "finished"
               and time.monotonic() < deadline):
            await asyncio.sleep(0.05)
        os.kill(os.getpid(), signal.SIGTERM)
        await staying

    asyncio.run(scenario())
    assert [start["cwd"].name for start in runtime.starts] == [
        "reviewer-1", "musafir"]
    assert _record_state(state, git_stand) == "finished"
    assert runtime.active == 0


def test_a_stop_during_the_roles_ends_them_and_records_failed(
        tmp_path, git_stand, monkeypatch) -> None:
    state = _short("state")
    workspace_root = _short("ws")
    home = _short("home")
    memory = home / "memory"
    memory.mkdir()
    seeds = home / "seeds"
    (seeds / "reviewer-1").mkdir(parents=True)
    (seeds / "musafir").mkdir(parents=True)
    (state / "sakshi.json").write_text(json.dumps(_settings_payload(
        git_stand, workspace_root, memory)), encoding="utf-8")

    async def hold(add_dirs) -> str:
        await asyncio.sleep(30)
        return "late"

    runtime = FakeRuntime({"reviewer-1": hold})
    monkeypatch.setattr(sakshi_module, "ClaudeHeadRuntime",
                        lambda **kwargs: runtime)

    async def scenario() -> None:
        staying = asyncio.ensure_future(_stay(state))
        deadline = time.monotonic() + 10.0
        while not _ready(state) and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        answer = await asyncio.to_thread(
            ask, state,
            {"repository": "owner/name", "number": 1,
             "head_commit": git_stand.head_commit,
             "head_repository": "owner/name"})
        assert answer.accepted
        deadline = time.monotonic() + 10.0
        while ("reviewer-1" not in runtime.entered
               and time.monotonic() < deadline):
            await asyncio.sleep(0.05)
        assert "reviewer-1" in runtime.entered
        os.kill(os.getpid(), signal.SIGTERM)
        await staying

    asyncio.run(scenario())
    assert runtime.cancelled == ["reviewer-1"]
    assert runtime.active == 0
    assert _record_state(state, git_stand) == "failed"


def test_the_stop_runs_in_order(tmp_path, git_stand, monkeypatch) -> None:
    state = _short("state")
    workspace_root = _short("ws")
    home = _short("home")
    memory = home / "memory"
    memory.mkdir()
    seeds = home / "seeds"
    (seeds / "reviewer-1").mkdir(parents=True)
    (seeds / "musafir").mkdir(parents=True)
    (state / "sakshi.json").write_text(json.dumps(_settings_payload(
        git_stand, workspace_root, memory)), encoding="utf-8")
    order: list[str] = []

    class RecordingIntake(ReviewIntake):
        def stop(self) -> None:
            order.append("intake")
            super().stop()

    real_serve = sakshi_module.serve

    def recording_serve(directory, intake):
        door = real_serve(directory, intake)
        real_aclose = door.aclose

        def recording_aclose() -> None:
            order.append("door")
            real_aclose()

        door.aclose = recording_aclose
        return door

    class RecordingRuntime(FakeRuntime):
        async def aclose(self) -> None:
            order.append("runtime")

    async def hold(add_dirs) -> str:
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            order.append("cancelled")
            raise

    runtime = RecordingRuntime({"reviewer-1": hold})
    monkeypatch.setattr(sakshi_module, "ReviewIntake", RecordingIntake)
    monkeypatch.setattr(sakshi_module, "serve", recording_serve)
    monkeypatch.setattr(sakshi_module, "ClaudeHeadRuntime",
                        lambda **kwargs: runtime)

    async def scenario() -> None:
        staying = asyncio.ensure_future(_stay(state))
        deadline = time.monotonic() + 10.0
        while not _ready(state) and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        answer = await asyncio.to_thread(
            ask, state,
            {"repository": "owner/name", "number": 1,
             "head_commit": git_stand.head_commit,
             "head_repository": "owner/name"})
        assert answer.accepted
        deadline = time.monotonic() + 10.0
        while ("reviewer-1" not in runtime.entered
               and time.monotonic() < deadline):
            await asyncio.sleep(0.05)
        os.kill(os.getpid(), signal.SIGTERM)
        await staying

    asyncio.run(scenario())
    assert order == ["intake", "door", "cancelled", "runtime"]
    assert runtime.cancelled == ["reviewer-1"]
    assert _record_state(state, git_stand) == "failed"


def _stop_fixture(git_stand) -> Path:
    """The state a stopping test needs: a short state directory, a
    settings file over the stand, and the seed directories."""
    state = _short("state")
    workspace_root = _short("ws")
    home = _short("home")
    memory = home / "memory"
    memory.mkdir()
    seeds = home / "seeds"
    (seeds / "reviewer-1").mkdir(parents=True)
    (seeds / "musafir").mkdir(parents=True)
    (state / "sakshi.json").write_text(json.dumps(_settings_payload(
        git_stand, workspace_root, memory)), encoding="utf-8")
    return state


@pytest.mark.parametrize(
    ("signal_arrives", "door_fails", "teardown_fails", "fault", "message"),
    [
        (False, True, False, DoorFault, "The review door stopped: boom"),
        (True, True, True, DoorFault, "The review door stopped: boom"),
        (True, False, True, OSError, "teardown failed"),
    ],
    ids=["door-fault", "door-fault-takes-precedence", "teardown-failure"],
)
def test_a_fault_surfaces_after_the_stop(
        git_stand, monkeypatch, signal_arrives, door_fails, teardown_fails,
        fault, message) -> None:
    order: list[str] = []
    state = _stop_fixture(git_stand)
    socket_path = state / "review.sock"
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)

    class RecordingIntake(ReviewIntake):
        def stop(self) -> None:
            order.append("intake")
            super().stop()

    handlers = {}

    class EndingDoor:
        async def serve(self) -> None:
            if signal_arrives:
                handlers[signal.SIGTERM]()
                await asyncio.sleep(0)
            if door_fails:
                raise OSError("boom")

        def aclose(self) -> None:
            order.append("door")
            listener.close()
            socket_path.unlink()
            if teardown_fails:
                raise OSError("teardown failed")

        def close_connections(self) -> None:
            pass

    def ending_serve(directory, intake):
        listener.bind(str(socket_path))
        return EndingDoor()

    class RecordingRuntime(FakeRuntime):
        async def aclose(self) -> None:
            order.append("runtime")

    runtime = RecordingRuntime({})
    monkeypatch.setattr(sakshi_module, "ReviewIntake", RecordingIntake)
    monkeypatch.setattr(sakshi_module, "serve", ending_serve)
    monkeypatch.setattr(sakshi_module, "ClaudeHeadRuntime",
                        lambda **kwargs: runtime)

    async def scenario() -> None:
        def register(sig, handler) -> None:
            handlers[sig] = handler

        monkeypatch.setattr(asyncio.get_running_loop(), "add_signal_handler",
                            register)
        async with asyncio.timeout(TIMEOUT):
            with pytest.raises(fault) as raised:
                await _stay(state)
        assert str(raised.value) == message

    asyncio.run(scenario())
    assert order == ["intake", "door", "runtime"]
    assert not socket_path.exists()


@pytest.mark.parametrize("cancel_waiter", [False, True], ids=["pending", "cancelled"])
def test_a_clean_door_end_without_a_completed_signal(cancel_waiter, monkeypatch):
    state = _short("state")
    real_serve = sakshi_module.serve
    real_wait = asyncio.wait

    async def end() -> None:
        pass

    def ending_serve(directory, intake):
        door = real_serve(directory, intake)
        door.serve = end
        return door

    async def wait_for_stop(tasks, **kwargs):
        (waiter,) = (task for task in tasks
                     if task.get_coro().__qualname__ == "Event.wait")
        if cancel_waiter:
            waiter.cancel()
        done, pending = await real_wait(tasks, **kwargs)
        assert waiter in (done if cancel_waiter else pending)
        return done, pending

    monkeypatch.setattr(sakshi_module, "serve", ending_serve)
    monkeypatch.setattr(asyncio, "wait", wait_for_stop)

    assert _run_for_a_service(state) == 0
    assert not sakshi_module._is_living(state)


def test_cancellation_during_the_drain_surfaces_after_cleanup(monkeypatch):
    state = _short("state")
    real_stop = sakshi_module.HeldHeads.stop

    async def scenario() -> None:
        loop = asyncio.get_running_loop()
        signal_handler = loop.create_future()
        draining = asyncio.Event()
        finish = asyncio.Event()
        heads_stopped = asyncio.Event()

        def register(sig, handler) -> None:
            if sig == signal.SIGTERM:
                signal_handler.set_result(handler)

        async def stop_heads(held) -> None:
            draining.set()
            await finish.wait()
            await real_stop(held)
            heads_stopped.set()

        monkeypatch.setattr(loop, "add_signal_handler", register)
        monkeypatch.setattr(sakshi_module.HeldHeads, "stop", stop_heads)
        staying = asyncio.create_task(_stay(state))
        try:
            async with asyncio.timeout(TIMEOUT):
                request_stop = await signal_handler
                request_stop()
                await draining.wait()
                staying.cancel()
                await asyncio.sleep(0)
                assert not staying.done()
        finally:
            finish.set()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(staying, TIMEOUT)
        assert heads_stopped.is_set()
        assert not _ready(state)

    asyncio.run(scenario())


def test_a_review_admitted_inside_the_stop_is_cut_by_it(
        tmp_path, git_stand, monkeypatch, capsys) -> None:
    order: list[str] = []
    state = _stop_fixture(git_stand)
    real_serve = sakshi_module.serve

    class AdmittingIntake(ReviewIntake):
        def stop(self) -> None:
            order.append("intake")
            answer = self.admit(ReviewRequest(
                repository="owner/name", number=1,
                head_commit=git_stand.head_commit,
                head_repository="owner/name"))
            assert answer.accepted
            super().stop()

    def recording_serve(directory, intake):
        door = real_serve(directory, intake)
        real_aclose = door.aclose

        def recording_aclose() -> None:
            order.append("door")
            real_aclose()

        door.aclose = recording_aclose
        return door

    class RecordingRuntime(FakeRuntime):
        async def aclose(self) -> None:
            order.append("runtime")

    runtime = RecordingRuntime({})
    monkeypatch.setattr(sakshi_module, "ReviewIntake", AdmittingIntake)
    monkeypatch.setattr(sakshi_module, "serve", recording_serve)
    monkeypatch.setattr(sakshi_module, "ClaudeHeadRuntime",
                        lambda **kwargs: runtime)

    async def scenario():
        staying = asyncio.ensure_future(_stay(state))
        deadline = time.monotonic() + TIMEOUT
        while not _ready(state) and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        os.kill(os.getpid(), signal.SIGTERM)
        await staying

    asyncio.run(scenario())
    assert _record_state(state, git_stand) == "failed"
    assert runtime.entered == []
    assert order == ["intake", "door", "runtime"]
    assert capsys.readouterr().out.count(
        "Review owner/name#1 failed: stop-cut-the-review") == 1


def test_an_unreadable_list_of_heads_stops_the_start() -> None:
    state = _short("state")
    heads = state / "heads.json"
    heads.write_text("not json", encoding="utf-8")
    staying: dict = {}

    async def scenario():
        staying["task"] = asyncio.ensure_future(_stay(state))
        done, pending = await asyncio.wait({staying["task"]},
                                           timeout=TIMEOUT)
        assert not pending

    try:
        asyncio.run(scenario())
    except SystemExit as ended:
        error = ended
    else:
        raise AssertionError("_stay ended without a SystemExit")
    staying["task"].exception()
    assert str(heads) in str(error)
    assert not _ready(state)


def test_a_refused_list_of_heads_is_printed_and_reported_for_a_service(
        sent, capsys) -> None:
    state = _short("state")
    (state / "sakshi.json").write_text(json.dumps(ALERTING), encoding="utf-8")
    heads = state / "heads.json"
    heads.write_text("not json", encoding="utf-8")

    assert _run_for_a_service(state) == 0

    assert str(heads) in capsys.readouterr().err
    assert sent == [f"\U0001f7e1 Sakshi did not start\n"
                    f"Reason: his start was refused, and the log says why: "
                    f"{state / 'sakshi.log'}"]


def test_a_refused_settings_file_is_printed_and_not_reported_for_a_service(
        sent, capsys) -> None:
    state = _short("state")
    settings = state / "sakshi.json"
    settings.write_text("not json", encoding="utf-8")

    assert _run_for_a_service(state) == 0

    assert str(settings) in capsys.readouterr().err
    assert sent == []


def test_a_state_directory_that_cannot_be_made_is_a_refusal_for_a_service(
        tmp_path, capsys) -> None:
    # below a file, since root may make a directory everywhere else
    (tmp_path / "file").write_text("", encoding="utf-8")
    state = tmp_path / "file" / "state"

    assert _run_for_a_service(state) == 0

    assert str(state) in capsys.readouterr().err


@pytest.mark.parametrize("kind", [SeedFault, DoorFault])
def test_a_fault_goes_on_up_to_the_service_unreported(
        sent, monkeypatch, kind) -> None:
    state = _short("state")
    (state / "sakshi.json").write_text(json.dumps(ALERTING), encoding="utf-8")
    fault = kind("a fault")

    async def failing(settings) -> None:
        raise fault

    monkeypatch.setattr(sakshi_module, "lay_seeds", failing)

    with pytest.raises(SystemExit) as raised:
        _run_for_a_service(state)

    assert raised.value is fault
    assert sent == []


def test_the_stop_ends_the_heads_between_the_reviews_and_the_runtime(
        tmp_path, git_stand, monkeypatch) -> None:
    order: list[str] = []
    state = _stop_fixture(git_stand)
    # The head's address is written into its folder, so the folder is real.
    folder = str(tmp_path / "held-repo/.ai-factory/architects/someone/01")
    (state / "heads.json").write_text(
        json.dumps({"heads": [asdict(
            replace(ENTRY, folder=folder, start_owed=True))]}),
        encoding="utf-8")
    opener = FakeOpener(FakeClock())

    def record_close(session) -> None:
        real_close = session.close

        async def recording_close() -> None:
            order.append("heads")
            await real_close()

        session.close = recording_close

    opener.prepare = record_close

    class RecordingRuntime(FakeRuntime):
        async def aclose(self) -> None:
            order.append("runtime")

    async def hold(add_dirs) -> str:
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            order.append("cancelled")
            raise

    runtime = RecordingRuntime({"reviewer-1": hold})
    monkeypatch.setattr(sakshi_module, "AcpOpener",
                        lambda bounds: opener)
    monkeypatch.setattr(sakshi_module, "PAGE_BOUNDS",
                        PAGE_BOUNDS._replace(load_wait=0.0))
    monkeypatch.setattr(sakshi_module, "ClaudeHeadRuntime",
                        lambda **kwargs: runtime)

    async def scenario() -> None:
        staying = asyncio.ensure_future(_stay(state))
        deadline = time.monotonic() + TIMEOUT
        while not _ready(state) and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        answer = await asyncio.to_thread(
            ask, state,
            {"repository": "owner/name", "number": 1,
             "head_commit": git_stand.head_commit,
             "head_repository": "owner/name"})
        assert answer.accepted
        deadline = time.monotonic() + TIMEOUT
        while (("reviewer-1" not in runtime.entered or not opener.sessions)
               and time.monotonic() < deadline):
            await asyncio.sleep(0.05)
        assert "reviewer-1" in runtime.entered
        assert opener.sessions
        os.kill(os.getpid(), signal.SIGTERM)
        await staying

    asyncio.run(scenario())
    assert order == ["cancelled", "heads", "runtime"]


def _command(*args: str, input_data: bytes | None = None,
             env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """One run of the `sakshi` command to its end."""
    return subprocess.run(
        [sys.executable, "-m", "sakshi.sakshi", *args],
        cwd=str(REPO), stdin=subprocess.DEVNULL if input_data is None else None,
        input=input_data, env=env, capture_output=True, timeout=TIMEOUT,
    )


class _RecordingHeads:
    """Records each request that reaches the heads' door and gives the set
    answer."""

    def __init__(self, answer: HeadsAnswer) -> None:
        self.answer = answer
        self.requests: list[
            HeadsRequest | StandRequest | TellRequest | HeldRequest] = []

    async def hold(self, request: HeadsRequest) -> HeadsAnswer:
        self.requests.append(request)
        return self.answer

    async def release(self, request: HeadsRequest) -> HeadsAnswer:
        self.requests.append(request)
        return self.answer

    async def stand(self, request: StandRequest) -> HeadsAnswer:
        self.requests.append(request)
        return self.answer

    async def tell(self, request: TellRequest) -> HeadsAnswer:
        self.requests.append(request)
        return self.answer

    async def held(self, request: HeldRequest) -> HeadsAnswer:
        self.requests.append(request)
        return self.answer


@contextlib.asynccontextmanager
async def _heads_door(directory: Path, handler: _RecordingHeads):
    door = serve_heads(directory, handler, ("claude", "codex", "hermes"))
    task = asyncio.ensure_future(door.serve())
    try:
        yield
    finally:
        door.aclose()
        await asyncio.wait_for(task, TIMEOUT)


def _asked(answer: HeadsAnswer, *args: str, settings: str | None = None,
           env: dict[str, str] | None = None,
           ) -> tuple[subprocess.CompletedProcess,
                      list[HeadsRequest | StandRequest | TellRequest
                           | HeldRequest]]:
    """Run one command against a heads' door that gives ``answer``, and give
    the command's end with the requests that reached the door.  ``settings`` is
    the text of the state directory's settings file, where there is one;
    ``env`` is the command's environment."""
    state = _short("state")
    if settings is not None:
        (state / "sakshi.json").write_text(settings, encoding="utf-8")
    handler = _RecordingHeads(answer)

    async def scenario() -> subprocess.CompletedProcess:
        async with _heads_door(state, handler):
            return await asyncio.to_thread(
                _command, *args, "--state-dir", str(state), env=env)

    return asyncio.run(scenario()), handler.requests


HEAD_FOLDER = "/work/repo/.ai-factory/architects/someone/01"
WRITER_FOLDER = "/work/repo/.ai-factory/architects/someone/02"


def _environment(**values: str) -> dict[str, str]:
    """The environment of a command: the suite's own without what says which
    head calls and where its Sakshi is, then the values given."""
    kept = {name: value for name, value in os.environ.items()
            if name not in ("SAKSHI_HEAD", "SAKSHI_STATE_DIR")}
    return {**kept, **values}


@pytest.mark.parametrize("command", ["hold", "release", "held"])
@pytest.mark.parametrize("state_dir_first", [True, False])
def test_a_command_with_no_sakshi_exits_4_naming_the_socket(
        command, state_dir_first) -> None:
    state = _short("state")
    option = ["--state-dir", str(state)]
    args = [command, HEAD_FOLDER]

    ended = _command(*(option + args if state_dir_first else args + option))

    assert ended.returncode == 4
    assert str(state / "heads.sock") in ended.stderr.decode()
    assert ended.stdout == b""


@pytest.mark.parametrize("state_dir_first", [True, False])
def test_window_reads_its_state_directory_before_and_after_the_word(
        state_dir_first) -> None:
    state = _short("state")
    option = ["--state-dir", str(state)]

    ended = _command(*([*option, "window"] if state_dir_first
                       else ["window", *option]))

    assert ended.returncode == 4
    assert ended.stdout == b""
    assert ended.stderr.decode() == (
        f"Sakshi is not running: nothing answers at {state}/window.sock\n")


@pytest.mark.parametrize("command, words", [
    ("hold", ()), ("release", ()), ("tell", ("a letter", "--run")),
    ("held", ())])
def test_a_relative_folder_arrives_absolute_with_its_link_unresolved(
        command, words) -> None:
    root = _short("link")
    target = root / "memory"
    target.mkdir()
    link = root / "repository"
    link.symlink_to(target, target_is_directory=True)
    folder = link / ".ai-factory" / "architects" / "someone" / "01"
    session = "session-1" if command == "hold" else None
    runtime = "claude" if command == "held" else None

    ended, requests = _asked(HeadsAnswer(None, session, runtime),
                             command, os.path.relpath(folder, REPO), *words,
                             env=_environment())

    assert ended.returncode == 0
    assert [request.folder for request in requests] == [str(folder)]


@pytest.mark.parametrize(
    "flags, runtime, model, effort, session, new, roles", [
        ([], None, None, None, None, False, None),
        (["--runtime", "claude"],
         "claude", None, None, None, False, None),
        (["--runtime", "codex"],
         "codex", None, None, None, False, None),
        (["--runtime", "hermes"],
         "hermes", None, None, None, False, None),
        (["--model", "opus", "--effort", "high", "--session", "session-1"],
         None, "opus", "high", "session-1", False, None),
        (["--new"], None, None, None, None, True, None),
        (["--role", "razor", "--role", "navigator"],
         None, None, None, None, False, ("razor", "navigator")),
    ])
def test_a_hold_carries_the_flags_given_and_no_others(
        flags, runtime, model, effort, session, new, roles) -> None:
    ended, requests = _asked(HeadsAnswer(None, "session-1"),
                             "hold", HEAD_FOLDER, *flags)

    assert ended.returncode == 0
    assert requests == [HeadsRequest(
        "hold", HEAD_FOLDER, runtime, model, effort, session, new, roles)]


def test_the_root_holds_a_head_on_every_runtime(tmp_path) -> None:
    folder = tmp_path / "codex-adapter"
    folder.mkdir()
    lay(folder, dict(CODEX.packages))

    assert set(sakshi_module._HELD_RUNTIMES) == {"claude", "codex", "hermes"}
    assert sakshi_module._HELD_RUNTIMES["hermes"](tmp_path).name == "hermes"
    [command] = sakshi_module._HELD_RUNTIMES["codex"](tmp_path).command()
    assert Path(command).is_relative_to(tmp_path)


def test_the_running_root_wires_the_held_runtimes(monkeypatch) -> None:
    state = _short("state")
    repository = _short("repo")
    owner = repository / ".ai-factory/architects/someone"
    claude = replace(ENTRY, folder=str(owner / "01"), start_owed=True)
    codex = replace(ENTRY, folder=str(owner / "02"), runtime="codex",
                    session="session-2", start_owed=True)
    hermes = replace(ENTRY, folder=str(owner / "03"), runtime="hermes",
                     session="session-3", start_owed=True)
    (state / "heads.json").write_text(
        json.dumps({"heads": [asdict(entry) for entry in (claude, codex, hermes)]}),
        encoding="utf-8")
    (state / "sakshi.json").write_text(
        json.dumps({"hand": {"runtime": "codex", "model": "a-model",
                             "effort": "a-effort"}}),
        encoding="utf-8")
    opener = FakeOpener(FakeClock(),
                        heads_by_session={hermes.session: hermes.folder})
    runtimes = {}
    hands = []
    runners = []
    looks = []
    calls = []
    real_held_heads = sakshi_module.HeldHeads

    class Runner:
        def __init__(self, *, state_dir, **kwargs):
            runners.append(state_dir)

        async def run(self, event, folder, session_id, **fields):
            calls.append((event, folder, session_id, fields))
            return "start notice"

    class Look:
        def __init__(self, **kwargs):
            self.given = kwargs

        async def run(self):
            looks.append(self.given)

    def held_heads(**kwargs):
        runtimes.update(kwargs["runtimes"])
        hands.append(kwargs["hand"])
        return real_held_heads(**kwargs)

    monkeypatch.setattr(sakshi_module, "HookRunner", Runner)
    monkeypatch.setattr(sakshi_module, "HeldHeads", held_heads)
    monkeypatch.setattr(sakshi_module, "LetterLook", Look)
    monkeypatch.setenv("CODEX_HOME", str(repository / "codex-home"))
    monkeypatch.setattr(sakshi_module, "AcpOpener", lambda bounds: opener)
    monkeypatch.setattr(sakshi_module, "PAGE_BOUNDS", PAGE_BOUNDS._replace(load_wait=0.0))
    inherited = str(repository / "other-state")
    monkeypatch.setenv("SAKSHI_STATE_DIR", inherited)

    async def scenario() -> None:
        staying = asyncio.create_task(_stay(state))
        try:
            async with asyncio.timeout(TIMEOUT):
                while (len(opener.openings) < 3
                       or not any(session.prompts for session in opener.sessions
                                  if session.session_id == hermes.session)):
                    if staying.done():
                        staying.result()
                    await asyncio.sleep(0.05)
        finally:
            staying.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.wait_for(staying, TIMEOUT)

    asyncio.run(scenario())

    assert {opening.runtime: opening.environment["SAKSHI_STATE_DIR"]
            for opening in opener.openings
            if opening.runtime != "hermes"} == {
                "claude": str(state), "codex": str(state)}
    [hermes_opening] = [opening for opening in opener.openings
                        if opening.runtime == "hermes"]
    assert "SAKSHI_HEAD" not in hermes_opening.environment
    assert "SAKSHI_STATE_DIR" not in hermes_opening.environment
    assert os.environ["SAKSHI_STATE_DIR"] == inherited
    assert {name for name, runtime in runtimes.items()
            if runtime.start_scripts is not None} == {"hermes"}
    assert sakshi_module._HELD_RUNTIMES["hermes"](state).start_scripts is None
    assert {name for name, runtime in runtimes.items()
            if runtime.letters is not None} == {"codex"}
    assert sakshi_module._HELD_RUNTIMES["codex"](state).letters is None
    assert {name for name, runtime in runtimes.items()
            if runtime.loaded_at_start} == {"hermes"}
    assert {name for name, runtime in runtimes.items()
            if runtime.gets_tools} == {"claude", "codex"}
    # Each opening of a runtime that gets the tools has a key of its own at the
    # one loopback address.
    given = {opening.runtime: opening.tools for opening in opener.openings}
    assert given["hermes"] is None
    assert given["claude"].url == given["codex"].url
    assert given["claude"].url.startswith("http://127.0.0.1:")
    assert given["claude"].key != given["codex"].key
    # One look, at the queue of the runtime that has one, and it was begun.
    [look] = looks
    assert look["runtime"] == "codex"
    assert look["queue"] is runtimes["codex"].letters
    assert look["queue"].path == repository / "codex-home/queue_1.sqlite"
    assert runners == [state]
    [hand] = hands
    assert hand() == HandSettings("codex", "a-model", "a-effort")
    assert calls == [
        (HookEvent.SESSION_START, hermes.folder, hermes.session, {"source": "startup"})]
    [session] = [session for session in opener.sessions
                 if session.session_id == hermes.session]
    assert session.prompts == [
        f"/agent-architect Your folder: {hermes.folder}. "
        "Your roles: none recorded.\n\nstart notice"]


def test_an_unknown_runtime_is_a_usage_error() -> None:
    ended = _command("hold", HEAD_FOLDER, "--runtime", "unknown",
                     "--state-dir", str(_short("state")))

    assert ended.returncode == 2


def test_a_session_beside_new_is_a_usage_error() -> None:
    ended = _command("hold", HEAD_FOLDER, "--session", "session-1", "--new",
                     "--state-dir", str(_short("state")))

    assert ended.returncode == 2


@pytest.mark.parametrize("command, answer, code, out, err", [
    ("hold", HeadsAnswer(None, "session-1"), 0, b"session-1\n", b""),
    ("release", HeadsAnswer(None, None), 0, b"", b""),
    ("hold", HeadsAnswer(HeadsRefusal.LOAD_REFUSED, None), 1, b"",
     b"load-refused\n"),
    ("held", HeadsAnswer(None, None, "codex"), 0, b"codex\n", b""),
    ("held", HeadsAnswer(HeadsRefusal.HEAD_NOT_LISTED, None), 1, b"",
     b"head-not-listed\n"),
])
def test_a_command_tells_the_door_s_answer(
        command, answer, code, out, err) -> None:
    ended, _requests = _asked(answer, command, HEAD_FOLDER)

    assert (ended.returncode, ended.stdout, ended.stderr) == (code, out, err)


def test_a_hold_refused_for_the_settings_prints_the_file_s_fault() -> None:
    ended, _requests = _asked(
        HeadsAnswer(HeadsRefusal.SETTINGS_UNUSABLE, None), "hold",
        HEAD_FOLDER, settings='{"unknown": 1}')

    assert (ended.returncode, ended.stdout) == (1, b"")
    value, *fault = ended.stderr.decode().splitlines()
    assert value == "settings-unusable"
    [fault_line] = fault
    for part in ("sakshi.json", "'unknown'", "unknown key"):
        assert part in fault_line


def test_a_settings_file_mended_meanwhile_adds_nothing() -> None:
    ended, _requests = _asked(
        HeadsAnswer(HeadsRefusal.SETTINGS_UNUSABLE, None), "hold",
        HEAD_FOLDER, settings="{}")

    assert (ended.returncode, ended.stdout, ended.stderr) == (
        1, b"", b"settings-unusable\n")


@pytest.mark.parametrize("writer", [WRITER_FOLDER, None],
                         ids=["a head named", "no head named"])
@pytest.mark.parametrize("text", [
    """Скажи "да" или 'нет': `sakshi` стоит $HOME, ёж.\r\n""", "-",
], ids=["quotes and line ends", "a hyphen"])
def test_a_runs_letter_goes_by_the_argument(writer, text) -> None:
    named = {} if writer is None else {"SAKSHI_HEAD": writer}

    ended, requests = _asked(
        HeadsAnswer(None, None), "tell", "--run", HEAD_FOLDER, text,
        env=_environment(**named))

    assert (ended.returncode, ended.stdout, ended.stderr) == (0, b"", b"")
    assert requests == [TellRequest(
        folder=HEAD_FOLDER, writer=None, text=text)]


@pytest.mark.parametrize("writer", [WRITER_FOLDER, None],
                         ids=["a head named", "no head named"])
def test_a_tell_without_run_is_a_usage_error_naming_the_tool(writer) -> None:
    named = {} if writer is None else {"SAKSHI_HEAD": writer}

    ended, requests = _asked(
        HeadsAnswer(None, None), "tell", HEAD_FOLDER, "a letter",
        env=_environment(**named))

    assert (ended.returncode, ended.stdout) == (2, b"")
    assert ended.stderr.decode() == (
        "sakshi tell: a head writes by the tool tell of the server sakshi; "
        "this command, with --run, gives an orchestrator run's letter\n")
    assert requests == []


@pytest.mark.parametrize("command", ["tell", "held"])
@pytest.mark.parametrize(
    "way", ["option", "variable", "no variable", "empty variable"])
def test_a_tell_and_a_held_go_to_the_state_directory_of_their_caller(
        command, way) -> None:
    option: list[str] = []
    values: dict[str, str] = {}
    if command == "tell":
        words: tuple[str, ...] = ("a letter", "--run")
        answer = HeadsAnswer(None, None)
        expected: TellRequest | HeldRequest = TellRequest(
            folder=HEAD_FOLDER, writer=None, text="a letter")
    else:
        words = ()
        answer = HeadsAnswer(None, None, "claude")
        expected = HeldRequest(HEAD_FOLDER)
    if way == "option":
        state = _short("state")
        option = ["--state-dir", str(state)]
        values["SAKSHI_STATE_DIR"] = str(_short("other"))
    elif way == "variable":
        state = _short("state")
        values["SAKSHI_STATE_DIR"] = str(state)
    else:
        home = _short("home")
        state = home / ".local/state/sakshi"
        state.mkdir(parents=True)
        values["HOME"] = str(home)
        if way == "empty variable":
            values["SAKSHI_STATE_DIR"] = ""
    handler = _RecordingHeads(answer)

    async def scenario() -> subprocess.CompletedProcess:
        async with _heads_door(state, handler):
            return await asyncio.to_thread(
                _command, command, HEAD_FOLDER, *words, *option,
                env=_environment(**values))

    ended = asyncio.run(scenario())

    assert ended.returncode == 0
    assert handler.requests == [expected]


def test_a_refused_tell_prints_the_refusal() -> None:
    ended, _requests = _asked(
        HeadsAnswer(HeadsRefusal.HEAD_NOT_LISTED, None), "tell", "--run",
        HEAD_FOLDER, "a letter", env=_environment())

    assert (ended.returncode, ended.stdout, ended.stderr) == (
        1, b"", b"head-not-listed\n")


def test_a_heads_door_that_fails_stops_sakshi_and_runs_the_stop(
        git_stand, monkeypatch) -> None:
    order: list[str] = []
    state = _stop_fixture(git_stand)

    class BoomDoor:
        async def serve(self) -> None:
            raise OSError("boom")

        def aclose(self) -> None:
            order.append("heads door")

        def close_connections(self) -> None:
            pass

    class RecordingRuntime(FakeRuntime):
        async def aclose(self) -> None:
            order.append("runtime")

    runtime = RecordingRuntime({})
    monkeypatch.setattr(sakshi_module, "serve_heads",
                        lambda directory, handler, runtimes: BoomDoor())
    monkeypatch.setattr(sakshi_module, "ClaudeHeadRuntime",
                        lambda **kwargs: runtime)
    staying: dict = {}

    async def scenario():
        staying["task"] = asyncio.ensure_future(_stay(state))
        done, pending = await asyncio.wait({staying["task"]},
                                           timeout=TIMEOUT)
        assert not pending

    try:
        asyncio.run(scenario())
    except SystemExit as ended:
        error = ended
    else:
        raise AssertionError("_stay ended without a SystemExit")
    staying["task"].exception()
    assert str(error) == "The heads' door stopped: boom"
    assert order == ["heads door", "runtime"]
    assert not _ready(state)


def test_a_hold_in_flight_at_the_stop_is_answered_stopping(
        monkeypatch) -> None:
    state = _short("state")
    repository = _short("repo")
    folder = str(repository / ".ai-factory" / "architects" / "someone" / "01")
    opener = FakeOpener(FakeClock())
    monkeypatch.setattr(sakshi_module, "AcpOpener",
                        lambda bounds: opener)

    async def scenario() -> None:
        opener.gate = asyncio.Event()
        staying = asyncio.ensure_future(_stay(state))
        async with asyncio.timeout(TIMEOUT):
            while not (state / "heads.sock").exists():
                await asyncio.sleep(0.05)
        asking = asyncio.ensure_future(asyncio.to_thread(ask_heads, state, {
            "command": "hold", "folder": folder, "runtime": "claude",
            "model": "opus", "effort": "high"}))
        async with asyncio.timeout(TIMEOUT):
            while not opener.openings:
                await asyncio.sleep(0.05)
        os.kill(os.getpid(), signal.SIGTERM)
        answer = await asyncio.wait_for(asking, TIMEOUT)
        await asyncio.wait_for(staying, TIMEOUT)
        assert answer == HeadsAnswer(HeadsRefusal.STOPPING, None)

    asyncio.run(scenario())
    assert not (state / "heads.sock").exists()
    assert not (state / "heads.json").exists()


@contextlib.asynccontextmanager
async def _window(state: Path):
    """A client of the window's door, once its socket is there."""
    path = state / "window.sock"
    async with asyncio.timeout(TIMEOUT):
        while not path.exists():
            await asyncio.sleep(0.05)
        reader, writer = await asyncio.open_unix_connection(str(path))
    try:
        yield reader, writer
    finally:
        writer.close()
        with contextlib.suppress(ConnectionError):
            await asyncio.wait_for(writer.wait_closed(), TIMEOUT)


async def _window_answer(reader: asyncio.StreamReader,
                         writer: asyncio.StreamWriter, request: int,
                         method: str, params: dict) -> dict:
    """Send one request and read up to its answer."""
    writer.write(json.dumps({
        "jsonrpc": "2.0", "id": request, "method": method,
        "params": params}).encode() + b"\n")
    async with asyncio.timeout(TIMEOUT):
        while True:
            message = json.loads(await reader.readline())
            if message.get("id") == request:
                return message


async def _window_end(reader: asyncio.StreamReader) -> bytes:
    """What comes until the connection's end, which is an empty read or a
    ConnectionError."""
    received = bytearray()
    with contextlib.suppress(ConnectionError):
        async with asyncio.timeout(TIMEOUT):
            while chunk := await reader.read(4096):
                received += chunk
    return bytes(received)


def test_the_window_s_door_is_served_until_the_stop() -> None:
    state = _short("state")

    async def scenario() -> None:
        staying = asyncio.ensure_future(_stay(state))
        async with _window(state) as (reader, writer):
            answer = await _window_answer(
                reader, writer, 1, "initialize", {"protocolVersion": 1})
            assert answer["result"]["agentInfo"]["name"] == "sakshi"
            os.kill(os.getpid(), signal.SIGTERM)
            assert await _window_end(reader) == b""
        await asyncio.wait_for(staying, TIMEOUT)

    asyncio.run(scenario())
    assert not (state / "window.sock").exists()


def test_a_window_s_door_that_fails_stops_sakshi_and_is_asked_both_acts(
        monkeypatch) -> None:
    acts: list[str] = []
    state = _short("state")

    class BoomDoor:
        async def serve(self) -> None:
            raise OSError("boom")

        def aclose(self) -> None:
            acts.append("aclose")

        def close_connections(self) -> None:
            acts.append("close_connections")

    monkeypatch.setattr(sakshi_module, "serve_window",
                        lambda directory, heads: BoomDoor())
    staying: dict = {}

    async def scenario():
        staying["task"] = asyncio.ensure_future(_stay(state))
        done, pending = await asyncio.wait({staying["task"]},
                                           timeout=TIMEOUT)
        assert not pending

    try:
        asyncio.run(scenario())
    except SystemExit as ended:
        error = ended
    else:
        raise AssertionError("_stay ended without a SystemExit")
    staying["task"].exception()
    assert str(error) == "The window's door stopped: boom"
    assert acts == ["aclose", "close_connections"]
    assert not _ready(state)


def test_a_tools_door_that_fails_stops_sakshi_and_is_asked_both_acts(
        monkeypatch) -> None:
    acts: list[str] = []
    state = _short("state")

    class BoomDoor:
        def __init__(self, listener: socket.socket) -> None:
            self.listener = listener

        async def serve(self) -> None:
            self.listener.close()
            raise OSError("boom")

        def aclose(self) -> None:
            acts.append("aclose")

        def close_connections(self) -> None:
            acts.append("close_connections")

    monkeypatch.setattr(sakshi_module, "_tools_door",
                        lambda listener, keys, tools: BoomDoor(listener))
    staying: dict = {}

    async def scenario():
        staying["task"] = asyncio.ensure_future(_stay(state))
        done, pending = await asyncio.wait({staying["task"]},
                                           timeout=TIMEOUT)
        assert not pending

    try:
        asyncio.run(scenario())
    except SystemExit as ended:
        error = ended
    else:
        raise AssertionError("_stay ended without a SystemExit")
    staying["task"].exception()
    assert str(error) == "The tools' door stopped: boom"
    assert acts == ["aclose", "close_connections"]
    assert not _ready(state)


def test_a_running_sakshi_answers_its_tools_under_an_opening_s_key_alone(
        monkeypatch) -> None:
    state = _short("state")
    repository = _short("repo")
    folder = str(repository / ".ai-factory" / "architects" / "someone" / "01")
    opener = FakeOpener(FakeClock())
    monkeypatch.setattr(sakshi_module, "AcpOpener", lambda bounds: opener)

    async def scenario() -> None:
        staying = asyncio.ensure_future(_stay(state))
        async with asyncio.timeout(TIMEOUT):
            while not (state / "heads.sock").exists():
                await asyncio.sleep(0.05)
            held = await asyncio.to_thread(ask_heads, state, {
                "command": "hold", "folder": folder, "runtime": "claude",
                "model": "opus", "effort": "high"})
            assert held.refusal is None
            [opening] = opener.openings
            assert opening.tools.name == "sakshi"
            async with create_mcp_http_client(headers={
                    "Authorization": f"Bearer {opening.tools.key}"}) as http:
                async with Client(streamable_http_client(
                        opening.tools.url, http_client=http)) as client:
                    result = await client.call_tool(
                        "team", {"repository": str(repository)})
                    told = await client.call_tool(
                        "tell", {"head": folder, "text": "Do it."})
            async with httpx.AsyncClient(trust_env=False) as http:
                refused = await http.post(opening.tools.url, json={})
            [session] = opener.sessions
            # The writer of the letter is the folder the key names.
            while letter_text(folder, "Do it.") not in session.texts:
                await asyncio.sleep(0.05)
        os.kill(os.getpid(), signal.SIGTERM)
        await asyncio.wait_for(staying, TIMEOUT)

        assert not result.is_error
        [part] = result.content
        assert part.text.startswith("someone/01\t")
        assert part.text.endswith(f"\t{folder}")
        assert not told.is_error
        assert [part.text for part in told.content] == ["accepted"]
        assert refused.status_code == 401

    asyncio.run(scenario())


def test_a_tools_port_that_cannot_be_bound_is_a_refused_start(
        monkeypatch) -> None:
    class Unbindable(socket.socket):
        def bind(self, address) -> None:
            raise OSError("no port")

    # Of the tools' own module alone, so that every other socket binds.
    monkeypatch.setattr(tool_parts_module, "socket", SimpleNamespace(
        socket=Unbindable, AF_INET=socket.AF_INET,
        SOCK_STREAM=socket.SOCK_STREAM))
    state = _short("state")
    staying: dict = {}

    async def scenario():
        staying["task"] = asyncio.ensure_future(_stay(state))
        done, pending = await asyncio.wait({staying["task"]},
                                           timeout=TIMEOUT)
        assert not pending

    try:
        asyncio.run(scenario())
    except SystemExit as ended:
        error = ended
    else:
        raise AssertionError("_stay ended without a SystemExit")
    staying["task"].exception()
    assert str(error) == "Cannot bind the tools' socket: no port"
    assert not isinstance(error, DoorFault)
    assert not _ready(state)


def test_an_open_window_is_closed_after_the_heads_have_stopped(
        monkeypatch) -> None:
    state = _short("state")
    # The head's address is written into its folder, so the folder is real.
    folder = str(_short("repo") / ".ai-factory/architects/someone/01")
    (state / "heads.json").write_text(
        json.dumps({"heads": [asdict(replace(ENTRY, folder=folder))]}),
        encoding="utf-8")
    opener = FakeOpener(FakeClock())

    def hold_the_close(session) -> None:
        session.close_gate = asyncio.Event()

    opener.prepare = hold_the_close
    monkeypatch.setattr(sakshi_module, "AcpOpener",
                        lambda bounds: opener)
    monkeypatch.setattr(sakshi_module, "PAGE_BOUNDS",
                        PAGE_BOUNDS._replace(load_wait=0.0))

    async def scenario() -> None:
        staying = asyncio.ensure_future(_stay(state))
        async with _window(state) as (reader, writer):
            loaded = await _window_answer(
                reader, writer, 1, "session/load", {"sessionId": folder})
            assert loaded["result"] == {}
            [session] = opener.sessions

            os.kill(os.getpid(), signal.SIGTERM)
            async with asyncio.timeout(TIMEOUT):
                while session.closes != 1:
                    await asyncio.sleep(0.05)
            listed = await _window_answer(
                reader, writer, 2, "session/list", {})
            assert [head["sessionId"]
                    for head in listed["result"]["sessions"]] == [folder]

            session.close_gate.set()
            assert await _window_end(reader) == b""
        await asyncio.wait_for(staying, TIMEOUT)

    asyncio.run(scenario())


def test_a_list_changed_while_sakshi_stays_is_the_one_the_next_moment_runs(
        monkeypatch) -> None:
    state = _short("state")
    repository = _short("repo")
    folder = str(repository / ".ai-factory/architects/someone/01")
    entry = replace(ENTRY, folder=folder, runtime="claude")
    (state / "heads.json").write_text(
        json.dumps({"heads": [asdict(entry)]}), encoding="utf-8")

    def list_hook(command: str) -> None:
        (state / "sakshi.json").write_text(json.dumps({"hooks": [
            {"event": "UserPromptSubmit", "command": command},
        ]}), encoding="utf-8")

    list_hook("first")
    opener = FakeOpener(FakeClock(), heads_by_session={entry.session: folder})
    monkeypatch.setattr(sakshi_module, "AcpOpener", lambda bounds: opener)
    monkeypatch.setattr(sakshi_module, "PAGE_BOUNDS",
                        PAGE_BOUNDS._replace(load_wait=0.0))
    commands = []

    async def call(argv, *, cwd, environment, bound, stdin):
        commands.append(argv[-1])
        return OutsideResult(0, b"", b"")

    monkeypatch.setattr(sakshi_module, "call_outside", call)

    async def scenario() -> None:
        staying = asyncio.create_task(_stay(state))
        try:
            async with _window(state) as (reader, writer):
                loaded = await _window_answer(
                    reader, writer, 1, "session/load", {"sessionId": folder})
                assert loaded["result"] == {}
                for number, command in ((2, "first"), (3, "second")):
                    list_hook(command)
                    await _window_answer(
                        reader, writer, number, "session/prompt",
                        {"sessionId": folder,
                         "prompt": [{"type": "text", "text": "hello"}]})
                    await until(lambda: command in commands)
            assert commands == ["first", "second"]
            os.kill(os.getpid(), signal.SIGTERM)
            await soon(staying)
        finally:
            if not staying.done():
                staying.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await staying

    asyncio.run(scenario())


@pytest.mark.parametrize("runtime", ["claude", "codex", "hermes"])
def test_a_window_prompt_runs_its_scripts_and_drains_before_windows_close(
        runtime, monkeypatch) -> None:
    state = _short("state")
    repository = _short("repo")
    folder = str(repository / ".ai-factory/architects/someone/01")
    entry = replace(ENTRY, folder=folder, runtime=runtime)
    (state / "heads.json").write_text(
        json.dumps({"heads": [asdict(entry)]}), encoding="utf-8")
    (state / "sakshi.json").write_text(json.dumps({"hooks": [
        {"event": "UserPromptSubmit", "command": "record-words"},
    ]}), encoding="utf-8")
    opener = FakeOpener(FakeClock(), heads_by_session={entry.session: folder})
    monkeypatch.setattr(sakshi_module, "AcpOpener", lambda bounds: opener)
    monkeypatch.setattr(sakshi_module, "PAGE_BOUNDS",
                        PAGE_BOUNDS._replace(load_wait=0.0))
    blocks = [
        {"type": "text", "text": "  [sakshi]\nhello "},
        {"type": "image", "mimeType": "image/png", "data": "AAAA"},
        {"type": "text", "text": "\tagain\n"},
    ]
    calls = []

    async def scenario() -> None:
        first_job = asyncio.get_running_loop().create_future()
        second_started = asyncio.Event()
        release = asyncio.Event()

        async def call(argv, *, cwd, environment, bound, stdin):
            calls.append((argv, cwd, json.loads(stdin)))
            if len(calls) == 1:
                first_job.set_result(asyncio.current_task())
                return OutsideResult(0, b"script stdout\n", b"")
            second_started.set()
            await soon(release.wait())
            return OutsideResult(0, b"", b"")

        monkeypatch.setattr(sakshi_module, "call_outside", call)
        staying = asyncio.create_task(_stay(state))
        try:
            async with (_window(state) as (observer, observer_writer),
                        _window(state) as (reader, writer)):
                loaded = await _window_answer(
                    reader, writer, 1, "session/load", {"sessionId": folder})
                assert loaded["result"] == {}
                answer = await _window_answer(
                    reader, writer, 2, "session/prompt",
                    {"sessionId": folder, "prompt": blocks})
                assert answer["result"] == {"stopReason": "end_turn"}
                job = await soon(first_job)
                await soon(job)
                await settle()
                [session] = opener.sessions
                assert not session.closed
                assert session.prompts == [blocks]

                answer = await _window_answer(
                    reader, writer, 3, "session/prompt",
                    {"sessionId": folder, "prompt": blocks})
                assert answer["result"] == {"stopReason": "end_turn"}
                await soon(second_started.wait())
                assert session.prompts == [blocks, blocks]
                writer.close()
                await soon(writer.wait_closed())

                os.kill(os.getpid(), signal.SIGTERM)
                await until(lambda: session.closed)
                assert not staying.done()
                listed = await _window_answer(
                    observer, observer_writer, 1, "session/list", {})
                assert [head["sessionId"]
                        for head in listed["result"]["sessions"]] == [folder]

                release.set()
                assert await _window_end(observer) == b""
            await soon(staying)
            assert session.prompts == [blocks, blocks]
        finally:
            release.set()
            if not staying.done():
                staying.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await soon(staying)

    asyncio.run(scenario())
    expected = (["/bin/sh", "-c", "record-words"], repository, {
        "hook_event_name": "UserPromptSubmit",
        "folder": folder,
        "session_id": entry.session,
        "cwd": str(repository),
        "roles": [],
        "prompt": "  [sakshi]\nhello \n\n\tagain\n",
    })
    assert calls == [expected, expected]


def _ticket_projects() -> tuple[Path, list[dict]]:
    """A checkout and the `tickets` of a settings file that list it."""
    checkout = _short("checkout")
    return checkout, [{"checkout": str(checkout), "roadmap": "ROADMAP"}]


def test_with_a_project_listed_its_tickets_are_looked_at(
        monkeypatch) -> None:
    state = _short("state")
    checkout, tickets = _ticket_projects()
    (state / "sakshi.json").write_text(
        json.dumps({"tickets": tickets}), encoding="utf-8")
    parent_name = PARENT_SESSION_NAMES[0]
    monkeypatch.setenv(parent_name, "of the parent")
    calls: list[tuple[list[str], Path, dict]] = []
    texts = json.dumps({
        "number": 7, "id": "I_7", "author": {"login": "alice"},
        "body": "@sakshi please", "createdAt": "2026-12-20T10:00:00Z",
        "comments": []}).encode()

    def answer(argv: list[str]) -> bytes:
        match argv:
            case ["gh", "api", "graphql", "-f", "query={viewer{login}}", *_]:
                return b"sakshi\n"
            case ["gh", "issue", "list", *_]:
                return b'[{"number": 7}]'
            case ["gh", "issue", "view", *_]:
                return texts
            case ["gh", "api", "graphql", *_]:
                return b'{"data":{}}\n'
            case ["gh", "api", *_]:
                return b"write\n"
        return b""

    async def scenario() -> None:
        started = asyncio.Event()

        async def call(argv, *, cwd, environment, bound):
            calls.append((list(argv), cwd, dict(environment)))
            if argv[0] == "orchestrator-launch":
                started.set()
            return OutsideResult(0, answer(list(argv)), b"")

        monkeypatch.setattr(sakshi_module, "call_outside", call)
        staying = asyncio.ensure_future(_stay(state))
        await asyncio.wait_for(started.wait(), TIMEOUT)
        os.kill(os.getpid(), signal.SIGTERM)
        await asyncio.wait_for(staying, TIMEOUT)

    asyncio.run(scenario())
    assert calls[0][0] == [
        "gh", "api", "graphql", "-f", "query={viewer{login}}",
        "--jq", '.data.viewer.login | rtrimstr("[bot]")']
    for _argv, cwd, environment in calls:
        assert cwd == checkout
        assert parent_name not in environment
    record = read_record(state / "tickets", checkout)
    assert (record.state, record.ticket) == (ProjectState.WORKING, 7)
    [launch] = [argv for argv, _cwd, _environment in calls
                if argv[0] == "orchestrator-launch"]
    assert launch[launch.index("--invocation-id") + 1] == record.start


def test_with_no_project_listed_no_outside_call_is_made(
        monkeypatch) -> None:
    state = _short("state")
    (state / "sakshi.json").write_text("{}", encoding="utf-8")
    calls: list[list[str]] = []

    async def call(argv, *, cwd, environment, bound):
        calls.append(list(argv))
        return OutsideResult(0, b"[]", b"")

    monkeypatch.setattr(sakshi_module, "call_outside", call)

    async def scenario() -> None:
        staying = asyncio.ensure_future(_stay(state))
        async with asyncio.timeout(TIMEOUT):
            while not _ready(state):
                await asyncio.sleep(0.05)
        os.kill(os.getpid(), signal.SIGTERM)
        await asyncio.wait_for(staying, TIMEOUT)

    asyncio.run(scenario())
    assert calls == []


def test_the_stop_cuts_a_look_before_the_doors_close(
        git_stand, monkeypatch) -> None:
    order: list[str] = []
    state = _stop_fixture(git_stand)
    settings_path = state / "sakshi.json"
    payload = json.loads(settings_path.read_text(encoding="utf-8"))
    _checkout, tickets = _ticket_projects()
    settings_path.write_text(
        json.dumps({**payload, "tickets": tickets}), encoding="utf-8")

    class RecordingIntake(ReviewIntake):
        def stop(self) -> None:
            order.append("intake")
            super().stop()

    real_serve = sakshi_module.serve

    def recording_serve(directory, intake):
        door = real_serve(directory, intake)
        real_aclose = door.aclose

        def recording_aclose() -> None:
            order.append("door")
            real_aclose()

        door.aclose = recording_aclose
        return door

    class RecordingRuntime(FakeRuntime):
        async def aclose(self) -> None:
            order.append("runtime")

    runtime = RecordingRuntime({})
    monkeypatch.setattr(sakshi_module, "ReviewIntake", RecordingIntake)
    monkeypatch.setattr(sakshi_module, "serve", recording_serve)
    monkeypatch.setattr(sakshi_module, "ClaudeHeadRuntime",
                        lambda **kwargs: runtime)

    async def scenario() -> None:
        entered = asyncio.Event()

        async def call(argv, *, cwd, environment, bound):
            entered.set()
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                order.append("look cut")
                await asyncio.sleep(0.2)
                order.append("look ended")
                raise

        monkeypatch.setattr(sakshi_module, "call_outside", call)
        staying = asyncio.ensure_future(_stay(state))
        await asyncio.wait_for(entered.wait(), TIMEOUT)
        os.kill(os.getpid(), signal.SIGTERM)
        await asyncio.wait_for(staying, TIMEOUT)

    asyncio.run(scenario())
    assert order == ["intake", "look cut", "door", "look ended", "runtime"]


def test_a_look_that_ends_by_an_error_leaves_sakshi_running(
        monkeypatch) -> None:
    state = _short("state")
    _checkout, tickets = _ticket_projects()
    (state / "sakshi.json").write_text(
        json.dumps({"tickets": tickets}), encoding="utf-8")

    async def scenario() -> None:
        ran = asyncio.Event()

        class BrokenLook:
            def __init__(self, *, checkout, roadmap, records, call,
                         fresh_start, report_not_looked_at,
                         report_not_started, report_stopped, sleep,
                         parent_environment) -> None:
                pass

            async def run(self) -> None:
                ran.set()
                raise RuntimeError("the look broke")

        monkeypatch.setattr(sakshi_module, "TicketLook", BrokenLook)
        staying = asyncio.ensure_future(_stay(state))
        await asyncio.wait_for(ran.wait(), TIMEOUT)
        async with _window(state) as (reader, writer):
            answer = await _window_answer(
                reader, writer, 1, "initialize", {"protocolVersion": 1})
            assert answer["result"]["agentInfo"]["name"] == "sakshi"
            assert not staying.done()
            os.kill(os.getpid(), signal.SIGTERM)
            assert await _window_end(reader) == b""
        await asyncio.wait_for(staying, TIMEOUT)

    asyncio.run(scenario())


_GITHUB_APP = {"id": 4242, "key": "/nowhere/app.pem", "owner": "Some_Owner"}


class _StandInApp:
    """In the App's place: it takes the constructor's keywords, and each
    test answers the two questions in its own way."""

    def __init__(self, *, app_id, key, owner, now, transport) -> None:
        self.app_id = app_id
        self.key = key
        self.owner = owner


def _sign_in_folder(tmp_path: Path, monkeypatch) -> Path:
    """A folder of the test's own as ``gh``'s, so that no real sign-in is
    touched."""
    folder = tmp_path / "gh"
    monkeypatch.setenv("GH_CONFIG_DIR", str(folder))
    return folder


def test_the_looks_wait_for_the_first_asking_and_go_on_after_it_failed(
        tmp_path, monkeypatch) -> None:
    state = _short("state")
    _checkout, tickets = _ticket_projects()
    (state / "sakshi.json").write_text(
        json.dumps({"github_app": _GITHUB_APP, "tickets": tickets}),
        encoding="utf-8")
    folder = _sign_in_folder(tmp_path, monkeypatch)
    calls: list[list[str]] = []

    async def scenario() -> None:
        asked = asyncio.Event()
        release = asyncio.Event()
        entered = asyncio.Event()

        class FailingApp(_StandInApp):
            async def installation(self):
                asked.set()
                await release.wait()
                raise RuntimeError("no installation")

        async def call(argv, *, cwd, environment, bound):
            calls.append(list(argv))
            entered.set()
            return OutsideResult(0, b"[]", b"")

        monkeypatch.setattr(github_app_module, "GitHubApp", FailingApp)
        monkeypatch.setattr(sakshi_module, "call_outside", call)
        staying = asyncio.ensure_future(_stay(state))
        await asyncio.wait_for(asked.wait(), TIMEOUT)
        await asyncio.sleep(0.2)
        assert calls == []
        release.set()
        await asyncio.wait_for(entered.wait(), TIMEOUT)
        os.kill(os.getpid(), signal.SIGTERM)
        await asyncio.wait_for(staying, TIMEOUT)

    asyncio.run(scenario())
    assert not (folder / "hosts.yml").exists()


def test_the_token_is_laid_where_no_project_is_listed(
        tmp_path, monkeypatch) -> None:
    state = _short("state")
    (state / "sakshi.json").write_text(
        json.dumps({"github_app": _GITHUB_APP}), encoding="utf-8")
    hosts = _sign_in_folder(tmp_path, monkeypatch) / "hosts.yml"
    made: list[_StandInApp] = []

    class AnsweringApp(_StandInApp):
        def __init__(self, **keywords) -> None:
            super().__init__(**keywords)
            made.append(self)

        async def installation(self):
            return github_app_module.Installation(77, "sakshi-app")

        async def token(self, installation_id):
            return f"token-of-{installation_id}"

    monkeypatch.setattr(github_app_module, "GitHubApp", AnsweringApp)

    async def scenario() -> None:
        staying = asyncio.ensure_future(_stay(state))
        async with asyncio.timeout(TIMEOUT):
            while not hosts.exists():
                await asyncio.sleep(0.05)
        os.kill(os.getpid(), signal.SIGTERM)
        await asyncio.wait_for(staying, TIMEOUT)

    asyncio.run(scenario())
    assert json.loads(hosts.read_text(encoding="utf-8")) == {"github.com": {
        "oauth_token": "token-of-77", "user": "sakshi-app[bot]",
        "git_protocol": "https"}}
    [app] = made
    assert (app.app_id, app.key, app.owner) == (
        4242, Path("/nowhere/app.pem"), "Some_Owner")


def test_a_stop_during_a_request_ends_it_before_the_runtime_is_closed(
        tmp_path, git_stand, monkeypatch) -> None:
    order: list[str] = []
    state = _stop_fixture(git_stand)
    _checkout, tickets = _ticket_projects()
    settings_path = state / "sakshi.json"
    payload = json.loads(settings_path.read_text(encoding="utf-8"))
    settings_path.write_text(json.dumps(
        {**payload, "github_app": _GITHUB_APP, "tickets": tickets}),
        encoding="utf-8")
    _sign_in_folder(tmp_path, monkeypatch)
    calls: list[list[str]] = []

    class RecordingRuntime(FakeRuntime):
        async def aclose(self) -> None:
            order.append("runtime")

    runtime = RecordingRuntime({})
    monkeypatch.setattr(sakshi_module, "ClaudeHeadRuntime",
                        lambda **kwargs: runtime)

    async def scenario() -> None:
        asked = asyncio.Event()

        class HangingApp(_StandInApp):
            async def installation(self):
                asked.set()
                try:
                    await asyncio.sleep(30)
                except asyncio.CancelledError:
                    order.append("asking cut")
                    await asyncio.sleep(0.2)
                    order.append("asking ended")
                    raise

        async def call(argv, *, cwd, environment, bound):
            calls.append(list(argv))
            return OutsideResult(0, b"[]", b"")

        monkeypatch.setattr(github_app_module, "GitHubApp", HangingApp)
        monkeypatch.setattr(sakshi_module, "call_outside", call)
        staying = asyncio.ensure_future(_stay(state))
        await asyncio.wait_for(asked.wait(), TIMEOUT)
        os.kill(os.getpid(), signal.SIGTERM)
        await asyncio.wait_for(staying, TIMEOUT)

    asyncio.run(scenario())
    assert order == ["asking cut", "asking ended", "runtime"]
    # the first asking ending at the stop begins no look
    assert calls == []


def test_with_no_app_named_its_module_is_not_imported_and_nothing_waits(
        tmp_path, monkeypatch) -> None:
    state = _short("state")
    _checkout, tickets = _ticket_projects()
    (state / "sakshi.json").write_text(
        json.dumps({"tickets": tickets}), encoding="utf-8")
    folder = _sign_in_folder(tmp_path, monkeypatch)
    # an import of the module now fails
    monkeypatch.setitem(sys.modules, "sakshi.github_app", None)

    async def scenario() -> None:
        entered = asyncio.Event()

        async def call(argv, *, cwd, environment, bound):
            entered.set()
            return OutsideResult(0, b"[]", b"")

        monkeypatch.setattr(sakshi_module, "call_outside", call)
        staying = asyncio.ensure_future(_stay(state))
        await asyncio.wait_for(entered.wait(), TIMEOUT)
        os.kill(os.getpid(), signal.SIGTERM)
        await asyncio.wait_for(staying, TIMEOUT)

    asyncio.run(scenario())
    assert not folder.exists()


def _lay_head(repository: Path, owner: str, number: str, runtime: str,
              session_id: str, session_name: str | None = None) -> None:
    """A head's folder with its locator."""
    folder = repository / ".ai-factory" / "architects" / owner / number
    folder.mkdir(parents=True)
    fields = {"session-id": session_id, "runtime": runtime}
    if session_name is not None:
        fields["session-name"] = session_name
    (folder / "address.json").write_text(json.dumps(fields), encoding="utf-8")


def _lay_record(repository: Path, owner: str, text: str) -> Path:
    path = repository / ".ai-factory" / "architects" / owner / "team.json"
    path.write_text(text, encoding="utf-8")
    return path


def test_team_prints_one_line_for_each_head(tmp_path) -> None:
    repository = tmp_path / "repo"
    _lay_head(repository, "someone", "01", "claude", "session-1", "repo-01")
    _lay_head(repository, "someone", "02", "codex", "session-2")
    _lay_head(repository, "someone", "04", "hermes", "session-4")
    _lay_record(repository, "someone", json.dumps({"heads": [
        {"folder": "01", "roles": ["razor", "navigator"]},
        {"folder": "03", "roles": ["architect"]},
    ]}))
    with pytest.raises(LocatorFault) as raised:
        read_address(HeadIdentity(repository, "someone", "03"))

    ended = _command("team", str(repository))

    heads = repository / ".ai-factory" / "architects" / "someone"
    assert ended.returncode == 0
    assert ended.stderr == b""
    assert ended.stdout.decode() == (
        "someone/01\trazor, navigator\tclaude repo-01 session-1"
        f"\t{heads / '01'}\n"
        "someone/02\tno role recorded\tcodex session-2"
        f"\t{heads / '02'}\n"
        f"someone/03\tarchitect\t{raised.value}\n"
        "someone/04\tno role recorded\thermes session-4"
        f"\t{heads / '04'}\n"
    )


def test_team_names_a_faulty_record_and_prints_every_head(tmp_path) -> None:
    repository = tmp_path / "repo"
    _lay_head(repository, "amy", "01", "claude", "session-1")
    _lay_head(repository, "zed", "01", "codex", "session-2")
    _lay_record(repository, "amy", json.dumps(
        {"heads": [{"folder": "01", "roles": ["builder"]}]}))
    record = _lay_record(repository, "zed", "{")

    ended = _command("team", str(repository))

    architects = repository / ".ai-factory" / "architects"
    assert ended.returncode == 1
    assert str(record) in ended.stderr.decode()
    assert ended.stdout.decode() == (
        "amy/01\tbuilder\tclaude session-1"
        f"\t{architects / 'amy' / '01'}\n"
        "zed/01\troles unreadable\tcodex session-2"
        f"\t{architects / 'zed' / '01'}\n"
    )


def test_team_writes_the_folder_by_the_path_it_was_given(tmp_path) -> None:
    repository = tmp_path / "repo"
    _lay_head(repository, "amy", "01", "claude", "session-1")
    link = tmp_path / "a link"
    link.symlink_to(repository)

    ended = _command("team", str(link))

    folder = link / ".ai-factory" / "architects" / "amy" / "01"
    assert ended.returncode == 0
    assert ended.stdout.decode() == (
        "amy/01\tno role recorded\tclaude session-1"
        f"\t{folder}\n"
    )


@pytest.mark.parametrize("kind", ["missing", "file"])
def test_team_refuses_a_path_that_is_no_directory(tmp_path, kind) -> None:
    path = tmp_path / "repo"
    if kind == "file":
        path.write_text("", encoding="utf-8")

    ended = _command("team", str(path))

    assert ended.returncode == 1
    assert ended.stdout == b""
    assert str(path) in ended.stderr.decode()


@pytest.mark.parametrize("looped", ["architects", "an owner's folder"])
def test_team_refuses_a_folder_that_cannot_be_listed(tmp_path, looped) -> None:
    repository = tmp_path / "repo"
    architects = repository / ".ai-factory" / "architects"
    if looped == "architects":
        folder = architects
        folder.parent.mkdir(parents=True)
    else:
        _lay_head(repository, "amy", "01", "claude", "session-1")
        folder = architects / "zed"
    # a link to itself cannot be listed by any user
    folder.symlink_to(folder)

    ended = _command("team", str(repository))

    assert ended.returncode == 1
    assert ended.stdout == b""
    assert str(folder) in ended.stderr.decode()
    assert ended.stderr.decode().count("\n") == 1


def test_team_prints_nothing_for_a_repository_with_no_heads(tmp_path) -> None:
    ended = _command("team", str(tmp_path))

    assert (ended.returncode, ended.stdout, ended.stderr) == (0, b"", b"")


def test_team_uses_no_state_directory(tmp_path) -> None:
    state = tmp_path / "state"

    ended = _command("--state-dir", str(state), "team", str(tmp_path))

    assert ended.returncode == 0
    assert not state.exists()


def test_team_without_a_repository_is_a_usage_error() -> None:
    assert _command("team").returncode == 2


def test_buffer_uses_stdin_and_preserves_the_folder_spelling(tmp_path) -> None:
    head = tmp_path / "tête"
    head.mkdir()
    # The byte count exceeds the threshold even though the character count does not.
    (head / "buffer.md").write_bytes("é".encode() * 8192 + b"x")
    folder = f"{head}/."
    other_head = tmp_path / "other"
    other_head.mkdir()
    state = tmp_path / "state"

    ended = _command(
        "--state-dir", str(state), "script", "buffer",
        input_data=json.dumps({"folder": folder}).encode(),
        env={**os.environ, "SAKSHI_HEAD": str(other_head),
             "PYTHONIOENCODING": "ascii:strict"},
    )

    assert (ended.returncode, ended.stderr) == (0, b"")
    assert os.fsdecode(ended.stdout) == (
        f"Your buffer {folder}/buffer.md is 16385 bytes, over 16 KB. Write a "
        "snapshot out of it, distilled from the buffer and not from this "
        "conversation, with where things stand; its first line says that it "
        "was pressed out of the buffer. Then cut the buffer below 16384 bytes: "
        "keep what nothing else would remind you to look for.\n"
    )
    assert not state.exists()


@pytest.mark.parametrize("size", [None, 16_383, 16_384],
                         ids=["missing", "below-limit", "at-limit"])
def test_buffer_is_silent_until_it_exceeds_the_limit(tmp_path, size) -> None:
    if size is not None:
        (tmp_path / "buffer.md").write_bytes(b"x" * size)
    ended = _command("script", "buffer",
                     input_data=json.dumps({"folder": str(tmp_path)}).encode())

    assert (ended.returncode, ended.stdout, ended.stderr) == (0, b"", b"")


def test_buffer_reports_a_metadata_failure(tmp_path) -> None:
    folder = tmp_path / "file"
    folder.touch()
    ended = _command("script", "buffer",
                     input_data=json.dumps({"folder": str(folder)}).encode())

    assert (ended.returncode, ended.stdout) == (1, b"")
    assert str(folder / "buffer.md").encode() in ended.stderr


def test_buffer_reports_a_failed_notice_write(tmp_path) -> None:
    (tmp_path / "buffer.md").write_bytes(b"x" * 16_385)
    reader, writer = os.pipe()
    os.close(reader)
    with os.fdopen(writer, "wb") as sink:
        ended = subprocess.run(
            [sys.executable, "-m", "sakshi.sakshi", "script", "buffer"],
            cwd=str(REPO),
            input=json.dumps({"folder": str(tmp_path)}).encode(),
            stdout=sink, stderr=subprocess.PIPE, timeout=TIMEOUT,
        )

    assert ended.returncode == 1
    assert b"Cannot write buffer notice" in ended.stderr


@pytest.mark.parametrize("payload", [
    b"", b"{", b"[]", b"{}", b'{"folder": 1}', b'{"folder": "relative"}',
    b'{"folder": "/head"} {}',
    b'{"folder": "/head", "context_used": NaN}',
    b'{"folder": "/head", "context_used": Infinity}',
    b'{"folder": "/head", "context_used": -Infinity}',
])
def test_buffer_rejects_malformed_stdin(payload) -> None:
    ended = _command("script", "buffer", input_data=payload)

    assert (ended.returncode, ended.stdout) == (1, b"")
    assert ended.stderr


@pytest.mark.parametrize("source", ["compact", "startup", "resume", "unknown", None])
def test_start_uses_the_stdin_folder_and_speaks_for_the_source(tmp_path, source) -> None:
    folder = tmp_path / "repo" / ".ai-factory" / "architects" / "request-owner" / "01"
    other = folder.parent.parent / "environment-owner" / "02"
    state = tmp_path / "state"
    payload = {"folder": str(folder)}
    if source is not None:
        payload["source"] = source

    ended = _command(
        "--state-dir", str(state), "script", "start",
        input_data=json.dumps(payload).encode(),
        env={**os.environ, "SAKSHI_HEAD": str(other), "SAKSHI_STATE_DIR": str(state)},
    )

    expected = b"The user's slug: request-owner\n"
    if source == "compact":
        expected += (
            b"This compaction unloaded every skill: what still stands of a skill in "
            b"your context is an excerpt and not a load, so a skill is loaded again "
            b"when its time comes. A head runs its start before anything else, the "
            b"next step of the summary included: the summary is not its memory.\n"
        )
    assert (ended.returncode, ended.stdout, ended.stderr) == (0, expected, b"")
    assert not folder.exists()
    assert not state.exists()


def test_start_accepts_utf8_with_ascii_standard_streams() -> None:
    payload = '{"folder": "/repo/.ai-factory/architects/café/01"}'
    ended = _command(
        "script", "start", input_data=payload.encode("utf-8"),
        env={**os.environ, "PYTHONIOENCODING": "ascii:strict"},
    )

    assert (ended.returncode, ended.stdout, ended.stderr) == (
        0, "The user's slug: café\n".encode("utf-8"), b"",
    )


def test_start_rejects_invalid_utf8_with_surrogateescape() -> None:
    ended = _command(
        "script", "start",
        input_data=b'{"folder": "/repo/.ai-factory/architects/owner\xff/01"}',
        env={**os.environ, "PYTHONIOENCODING": "utf-8:surrogateescape"},
    )

    assert (ended.returncode, ended.stdout) == (1, b"")
    assert b"Cannot read start input" in ended.stderr


@pytest.mark.parametrize("payload, diagnostic", [
    (b"{", b"Cannot read start input"),
    (b'{"folder": "/repo/.ai-factory/architects/owner/01"} {}', b"Cannot read start input"),
    (b"[]", b"'folder'"),
    (b"{}", b"'folder'"),
    (b'{"folder": 1}', b"'folder'"),
    (b'{"folder": "relative"}', b"Invalid start folder"),
    (b'{"folder": "/repo/.ai-factory/architects/owner/./01"}', b"Invalid start folder"),
    (b'{"folder": "/repo/.ai-factory/architects/owner/head"}', b"Invalid start folder"),
])
def test_start_rejects_malformed_stdin_and_invalid_folders(payload, diagnostic) -> None:
    ended = _command("script", "start", input_data=payload)

    assert (ended.returncode, ended.stdout) == (1, b"")
    assert diagnostic in ended.stderr


def test_compaction_runs_without_a_daemon(tmp_path) -> None:
    folder = tmp_path / ".ai-factory/architects/café/01"
    state = tmp_path / "state"
    state.mkdir()
    ended = _command(
        "script", "compaction",
        input_data=json.dumps({
            "folder": str(folder), "context_used": 50, "context_size": 100,
        }).encode("utf-8"),
        env={**os.environ, "SAKSHI_STATE_DIR": str(state), "PYTHONIOENCODING": "ascii:strict"},
    )

    assert (ended.returncode, ended.stderr) == (0, b"")
    assert os.fsencode(folder) in ended.stdout
    assert ended.stdout.endswith(b"COMPACT_READY <absolute path of the snapshot of this conversation>\n")


def test_retrospective_runs_without_a_daemon(tmp_path) -> None:
    repository = tmp_path / "dépôt"
    memory = repository / ".ai-factory"
    roadmap = memory / "roadmaps" / "alice.md"
    roadmap.parent.mkdir(parents=True)
    roadmap.write_text("- [x] finished\n" * 60, encoding="utf-8")
    state = tmp_path / "state"
    state.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    settings = memory / "scenario-settings" / "alice.json"
    settings.parent.mkdir()
    head = {"repository": str(repository), "owner": "alice", "folder": "01"}
    settings.write_text(json.dumps({"roles": {"builder": {"runtime": "head", "head": head}}}), encoding="utf-8")
    ended = _command(
        "script", "retrospective", str(other), str(repository),
        input_data=json.dumps({"folder": f"{repository}/.ai-factory/architects/alice/01"}).encode("utf-8"),
        env={**os.environ, "SAKSHI_STATE_DIR": str(state), "PYTHONIOENCODING": "ascii:strict"},
    )

    assert ended.returncode == 0
    assert os.fsencode(other) in ended.stderr
    assert ended.stdout.startswith(f"It is time for a retrospective of {repository.resolve()}.\n".encode())


def _user_words(*folders: Path, **payload) -> subprocess.CompletedProcess:
    return _command(
        "script", "user-words", *(str(folder) for folder in folders),
        input_data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
    )


def test_user_words_appends_exact_utf8_with_the_local_date_and_time(tmp_path) -> None:
    root = tmp_path / "family"
    repository = root / "dépôt"
    repository.mkdir(parents=True)
    directory = root / "user-words"
    directory.mkdir()
    zone = timezone(timedelta(hours=6))
    before = datetime.now(zone)
    previous = "Earlier entry · déjà\n".encode("utf-8")
    for day in (before, before + timedelta(days=1)):
        (directory / f"{day:%Y-%m-%d}.md").write_bytes(previous)
    prompt = "  Привет\n\n café\n  "
    payload = {"cwd": str(repository), "prompt": prompt,
               "session_id": "abcdefghijk", "hook_event_name": "UserPromptSubmit"}

    ended = _command(
        "--state-dir", str(tmp_path / "state"), "script", "user-words", str(root),
        input_data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        env={**os.environ, "TZ": "UTC-6", "PYTHONIOENCODING": "ascii:strict"},
    )

    after = datetime.now(zone)
    assert (ended.returncode, ended.stdout, ended.stderr) == (0, b"", b"")
    assert not (tmp_path / "state").exists()
    changed = [path for path in directory.iterdir() if path.read_bytes() != previous]
    assert len(changed) == 1
    assert (changed[0].name, changed[0].read_bytes()) in [
        (f"{stamp:%Y-%m-%d}.md",
         previous + f"## {stamp:%H:%M} +0600 · dépôt · abcdefgh\n\n{prompt}\n\n".encode("utf-8"))
        for stamp in (before, after)
    ]


@pytest.mark.parametrize("inner_first", [False, True])
def test_user_words_uses_the_first_resolved_folder_including_equality(
    tmp_path, inner_first,
) -> None:
    outer = tmp_path / "outer"
    inner = outer / "inner"
    inner.mkdir(parents=True)
    folder_link = tmp_path / "folder-link"
    folder_link.symlink_to(inner, target_is_directory=True)
    cwd_link = tmp_path / "cwd-link"
    cwd_link.symlink_to(inner, target_is_directory=True)
    folders = (folder_link, outer) if inner_first else (outer, folder_link)
    chosen, other = (inner, outer) if inner_first else (outer, inner)

    ended = _user_words(*folders, cwd=str(cwd_link), prompt=" \t\n ", session_id="short")

    assert (ended.returncode, ended.stdout, ended.stderr) == (0, b"", b"")
    daily, = (chosen / "user-words").glob("*.md")
    assert daily.read_bytes().endswith(" · inner · short\n\n \t\n \n\n".encode("utf-8"))
    assert not (other / "user-words").exists()


@pytest.mark.parametrize(("repository_name", "prompt"), [
    ("family-extra", "outside"),
    ("family", ""),
])
def test_user_words_skips_nonmatching_folders_and_empty_messages(
    tmp_path, repository_name, prompt,
) -> None:
    root = tmp_path / "family"
    root.mkdir()
    repository = tmp_path / repository_name
    repository.mkdir(exist_ok=True)

    ended = _user_words(root, cwd=str(repository), prompt=prompt, session_id="test")

    assert (ended.returncode, ended.stdout, ended.stderr) == (0, b"", b"")
    assert not (root / "user-words").exists()
    assert not (repository / "user-words").exists()


@pytest.mark.parametrize(("payload", "diagnostic"), [
    (b"{", b"Cannot read user-words input"),
    (b"{} {}", b"Cannot read user-words input"),
    (b'{"prompt":"\xff"}', b"Cannot read user-words input"),
    (b"[]", b"JSON object"),
    (b'{"prompt":true,"cwd":"/repo","session_id":"s"}', b"'prompt'"),
    (b'{"prompt":"","cwd":"","session_id":"s"}', b"'cwd'"),
    (b'{"prompt":"x","cwd":"/repo\\u0000","session_id":"s"}', b"'cwd'"),
    (b'{"prompt":"x","cwd":1,"session_id":"s"}', b"'cwd'"),
    (b'{"prompt":"x","cwd":"/repo","session_id":""}', b"'session_id'"),
    (b'{"prompt":"x","cwd":"/repo","session_id":1}', b"'session_id'"),
])
def test_user_words_refuses_bad_input(tmp_path, payload, diagnostic) -> None:
    ended = _command("script", "user-words", str(tmp_path), input_data=payload)

    assert (ended.returncode, ended.stdout) == (1, b"")
    assert diagnostic in ended.stderr
    assert not (tmp_path / "user-words").exists()


def test_user_words_reports_a_filesystem_failure(tmp_path) -> None:
    occupied = tmp_path / "user-words"
    occupied.write_bytes(b"existing file")

    ended = _user_words(tmp_path, cwd=str(tmp_path), prompt="text", session_id="test")

    assert (ended.returncode, ended.stdout) == (1, b"")
    assert b"Cannot record user-words" in ended.stderr
    assert occupied.read_bytes() == b"existing file"


def test_user_words_refuses_a_repository_path_to_a_file(tmp_path) -> None:
    repository = tmp_path / "repo"
    repository.touch()

    ended = _user_words(tmp_path, cwd=str(repository), prompt="text", session_id="test")

    assert (ended.returncode, ended.stdout) == (1, b"")
    assert b"'cwd' must point to a directory" in ended.stderr
    assert not (tmp_path / "user-words").exists()


@pytest.mark.parametrize("component", ["directory", "daily-file"])
def test_user_words_appends_through_symlinks_in_the_journal_destination(
    tmp_path, component,
) -> None:
    root = tmp_path / "family"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    journal = root / "user-words"
    if component == "directory":
        journal.symlink_to(outside, target_is_directory=True)
    else:
        journal.mkdir()

    zone = timezone(timedelta(hours=6))
    before = datetime.now(zone)
    previous = "Earlier entry · déjà\n".encode("utf-8")
    existing = {}
    for day in (before, before + timedelta(days=1)):
        name = f"{day:%Y-%m-%d}.md"
        target = outside / name
        existing[name] = previous
        target.write_bytes(previous)
        if component == "daily-file":
            (journal / name).symlink_to(target)

    prompt = "  Привет\n\n café\n  "
    payload = {"cwd": str(root), "prompt": prompt, "session_id": "abcdefghijk"}
    ended = _command(
        "script", "user-words", str(root),
        input_data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        env={**os.environ, "TZ": "UTC-6", "PYTHONIOENCODING": "ascii:strict"},
    )

    after = datetime.now(zone)
    assert (ended.returncode, ended.stdout, ended.stderr) == (0, b"", b"")
    actual = {path.name: path.read_bytes() for path in outside.iterdir()}
    assert actual in [
        {
            **existing,
            f"{stamp:%Y-%m-%d}.md": previous
            + f"## {stamp:%H:%M} +0600 · family · abcdefgh\n\n{prompt}\n\n".encode("utf-8"),
        }
        for stamp in (before, after)
    ]


@pytest.mark.parametrize("args", [
    ("script",),
    ("script", "unknown"),
    ("script", "buffer", "extra"),
    ("script", "compaction", "extra"),
    ("script", "start", "extra"),
    ("script", "retrospective"),
    ("script", "user-words"),
])
def test_a_malformed_script_call_is_a_usage_error(args) -> None:
    ended = _command(*args)

    assert (ended.returncode, ended.stdout) == (2, b"")
    assert ended.stderr.startswith(b"usage:")


@pytest.mark.parametrize("args", [
    ("hook",),
    ("hook", "compact"),
    ("hook", "session-start", "extra"),
])
def test_a_malformed_hook_call_is_a_usage_error(args) -> None:
    ended = _command(*args)

    assert ended.returncode == 2
    assert ended.stdout == b""


def _hook_of_a_letter(state: Path) -> subprocess.CompletedProcess:
    """The hook of a letter to `repo-01`, run with ``state`` as the state
    directory."""
    return _command(
        "hook", "letter",
        input_data=json.dumps({"tool_input": {"to": "repo-01"}}).encode(),
        env={**os.environ, "SAKSHI_STATE_DIR": str(state)})


def test_the_hook_of_a_letter_says_nothing_with_no_sakshi() -> None:
    ended = _hook_of_a_letter(_short("state"))

    assert (ended.returncode, ended.stdout, ended.stderr) == (0, b"", b"")


def test_a_hook_of_a_letter_that_fails_lets_it_go() -> None:
    # Not UTF-8: a fault that no judgment of the letter takes.
    ended = _command("hook", "letter", input_data=b"\xff")

    assert (ended.returncode, ended.stdout, ended.stderr) == (0, b"", b"")


def test_the_hook_of_a_letter_refuses_it_with_a_status_and_a_line() -> None:
    state = _short("state")
    handler = _RecordingHeads(HeadsAnswer(HeadsRefusal.LOAD_REFUSED, None))

    async def scenario() -> subprocess.CompletedProcess:
        async with _heads_door(state, handler):
            return await asyncio.to_thread(_hook_of_a_letter, state)

    ended = asyncio.run(scenario())

    assert ended.returncode == 2
    assert ended.stderr == b"repo-01 cannot be woken: the agent refused the load\n"
    assert ended.stdout == b""
    assert handler.requests == [StandRequest("repo-01")]


HEAD_LINE = f"Your folder: {HEAD_FOLDER}. Your roles: none recorded.\n"


@pytest.mark.parametrize("held, head, out, asks", [
    (True, HEAD_FOLDER, HEAD_LINE, False),
    (True, None, "", False),
    (True, "/work/repo", "", False),
    (False, HEAD_FOLDER, "", True),
], ids=["held", "held-without-a-head", "held-in-no-head-s-folder",
        "not-held"])
def test_the_hook_asks_about_no_process_of_a_session_said_to_be_held(
        tmp_path, monkeypatch, capfd, held, head, out, asks) -> None:
    monkeypatch.setenv("SAKSHI_STATE_DIR", str(tmp_path))
    asked: list[int] = []
    read = []
    loaded = []
    write = os.write
    stdout = sys.stdout.fileno()

    def read_process(pid, columns) -> None:
        asked.append(pid)

    class EmptyInput(io.BytesIO):
        def read(self, *args):
            read.append(capfd.readouterr().out)
            return b""

    def short_write(descriptor, data):
        return write(descriptor, data[:7] if descriptor == stdout else data)

    monkeypatch.setattr(sakshi_module, "read_process", read_process)
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(EmptyInput()))
    monkeypatch.setattr(sakshi_module, "load_sakshi_settings",
                        lambda path, runtimes: loaded.append(path))
    if head is None:
        monkeypatch.delenv("SAKSHI_HEAD", raising=False)
    else:
        monkeypatch.setenv("SAKSHI_HEAD", head)

    with monkeypatch.context() as patch:
        patch.setattr(os, "write", short_write)
        status = sakshi_module._hook(
            argparse.Namespace(moment="session-start", held=held))

    assert status == 0
    assert read == ([out] if out else [])
    assert capfd.readouterr().out == ""
    assert bool(asked) is asks
    assert loaded == []


@pytest.mark.parametrize("payload", [None, b"{", b"\xff", b'{"session_id":"native-id"}'])
def test_the_held_flag_of_the_hook_command_prints_the_head_s_line(
        tmp_path, monkeypatch, payload) -> None:
    monkeypatch.setenv("SAKSHI_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("SAKSHI_HEAD", HEAD_FOLDER)

    ended = _command("hook", "session-start", "--held", input_data=payload)

    assert ended.returncode == 0
    assert ended.stdout.decode() == HEAD_LINE


def _listed_head_and_hand() -> list[dict]:
    head = replace(ENTRY, folder=HEAD_FOLDER)
    hand = replace(ENTRY, folder=f"{HEAD_FOLDER}/editor",
                   session="session-hand")
    return [asdict(head), asdict(hand)]


def _lay_list(directory: Path, entries: list[dict]) -> None:
    (directory / "heads.json").write_text(
        json.dumps({"heads": entries}), encoding="utf-8")


@pytest.mark.parametrize("held", [True, False],
                         ids=["said-to-be-held", "found-held"])
def test_a_held_session_is_told_its_listed_hand(
        tmp_path, monkeypatch, capfd, held) -> None:
    _lay_list(tmp_path, _listed_head_and_hand())
    monkeypatch.setenv("SAKSHI_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("SAKSHI_HEAD", HEAD_FOLDER)
    read = []

    def read_process(pid, columns) -> str:
        if tuple(columns) == ("command",):
            return "claude --input-format stream-json\n"
        return "1 claude\n"

    class EmptyInput(io.BytesIO):
        def read(self, *args):
            read.append(capfd.readouterr().out)
            return b""

    monkeypatch.setattr(sakshi_module, "read_process", read_process)
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(EmptyInput()))

    status = sakshi_module._hook(
        argparse.Namespace(moment="session-start", held=held))

    assert status == 0
    assert read == [
        f"{HEAD_LINE.removesuffix(chr(10))} Your hand: {HEAD_FOLDER}/editor.\n"]
    assert capfd.readouterr().out == ""


def test_a_session_that_is_not_held_reads_no_list(
        tmp_path, monkeypatch, capfd) -> None:
    monkeypatch.setenv("SAKSHI_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("SAKSHI_HEAD", HEAD_FOLDER)
    reads = []
    monkeypatch.setattr(sakshi_module, "read_process", lambda pid, columns: None)
    monkeypatch.setattr(sakshi_module.HeldList, "read",
                        lambda path, runtimes: reads.append(path))

    status = sakshi_module._hook(
        argparse.Namespace(moment="session-start", held=False))

    assert status == 0
    assert reads == []
    assert capfd.readouterr().out == ""


@pytest.mark.parametrize("fault", [
    "not-json", "outside-the-form", "empty-override", "relative-override"])
def test_a_hook_that_reads_no_list_says_the_folder_and_the_roles(
        tmp_path, monkeypatch, capfd, fault) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SAKSHI_HEAD", HEAD_FOLDER)
    override = str(tmp_path)
    if fault == "not-json":
        (tmp_path / "heads.json").write_text("{", encoding="utf-8")
    elif fault == "outside-the-form":
        entries = _listed_head_and_hand()
        outside = {**entries[0], "folder": "/work/repo", "session": "outside"}
        _lay_list(tmp_path, [*entries, outside])
    elif fault == "empty-override":
        # An empty value read as a path would be the working directory.
        override = ""
        _lay_list(tmp_path, _listed_head_and_hand())
    else:
        override = "state"
        (tmp_path / override).mkdir()
        _lay_list(tmp_path / override, _listed_head_and_hand())
    monkeypatch.setenv("SAKSHI_STATE_DIR", override)
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO()))

    assert _held_start_hook() == 0
    assert capfd.readouterr().out == HEAD_LINE


def _native_start_input(
        monkeypatch, source="startup", session_id="native-id") -> bytes:
    payload = json.dumps({"session_id": session_id, "source": source,
                          "cwd": "/harness/cwd", "roles": ["ignored"]}).encode("utf-8")
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(payload)))
    return payload


def _held_start_hook() -> int:
    return sakshi_module._hook(argparse.Namespace(moment="session-start", held=True))


def test_a_native_start_with_broken_settings_keeps_the_head_line(
        tmp_path, monkeypatch) -> None:
    (tmp_path / "sakshi.json").write_text("{", encoding="utf-8")
    payload = _native_start_input(monkeypatch)
    ended = _command("hook", "session-start", "--held", input_data=payload,
                     env={**os.environ, "SAKSHI_HEAD": HEAD_FOLDER,
                          "SAKSHI_STATE_DIR": str(tmp_path)})

    assert (ended.returncode, ended.stdout, ended.stderr) == (0, HEAD_LINE.encode(), b"")


@pytest.mark.parametrize("selection", ["empty", "relative", "absolute", "absent"])
def test_native_start_selects_only_an_absolute_override_or_the_process_home(
        tmp_path, monkeypatch, capfd, selection) -> None:
    repository = tmp_path / "repo"
    repository.mkdir()
    relative = repository / "state"
    relative.mkdir()
    home = tmp_path / "home"
    default = home / ".local/state/sakshi"
    default.mkdir(parents=True)
    for directory in (repository, relative, default):
        (directory / "sakshi.json").write_text("{}", encoding="utf-8")
    monkeypatch.chdir(repository)
    monkeypatch.setenv("HOME", str(home))
    folder = str(repository / ".ai-factory/architects/someone/01")
    monkeypatch.setenv("SAKSHI_HEAD", folder)
    overrides = {"empty": "", "relative": "state", "absolute": str(relative)}
    if selection == "absent":
        monkeypatch.delenv("SAKSHI_STATE_DIR", raising=False)
    else:
        monkeypatch.setenv("SAKSHI_STATE_DIR", overrides[selection])
    _native_start_input(monkeypatch)
    loaded = []
    resolved = []
    built = []
    calls = []
    resolve = sakshi_module._state_dir

    def resolve_state(value):
        resolved.append(value)
        return resolve(value)

    def load(path, runtimes):
        loaded.append(path)
        return SakshiSettings()

    class Runner:
        def __init__(self, *, state_dir, **kwargs):
            built.append(state_dir)

        async def run(self, event, folder, session_id, *, source):
            calls.append((event, folder, session_id, source))
            return "start notice"

    monkeypatch.setattr(sakshi_module, "_state_dir", resolve_state)
    monkeypatch.setattr(sakshi_module, "load_sakshi_settings", load)
    monkeypatch.setattr(sakshi_module, "HookRunner", Runner)

    assert _held_start_hook() == 0
    line = f"Your folder: {folder}. Your roles: none recorded.\n"
    if selection in {"empty", "relative"}:
        assert capfd.readouterr().out == line
        assert resolved == loaded == built == calls == []
    else:
        state = (default if selection == "absent" else relative).resolve()
        assert capfd.readouterr().out == line + "start notice\n"
        assert resolved == [overrides.get(selection)]
        assert loaded == [state / "sakshi.json"]
        assert built == [state]
        assert calls == [(HookEvent.SESSION_START, folder, "native-id", "startup")]


@pytest.mark.parametrize("source", ["startup", "resume", "compact", "future-source"])
def test_native_start_runs_the_packaged_start_script(
        tmp_path, monkeypatch, capfd, source) -> None:
    monkeypatch.setenv("SAKSHI_HEAD", HEAD_FOLDER)
    monkeypatch.setenv("SAKSHI_STATE_DIR", str(tmp_path))
    _native_start_input(monkeypatch, source)
    commands = []

    async def outside(argv, *, stdin, **kwargs):
        commands.append(argv)
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as stdout:
            stderr = io.StringIO()
            status = sakshi_module.run_start_script(io.BytesIO(stdin), stdout, stderr)
            stdout.seek(0)
            return OutsideResult(status, stdout.read().encode(), stderr.getvalue().encode())

    monkeypatch.setattr(sakshi_module, "call_outside", outside)

    assert _held_start_hook() == 0
    assert commands == [["/bin/sh", "-c", "sakshi script start"]]
    expected = HEAD_LINE + "The user's slug: someone\n"
    if source == "compact":
        expected += (
            "This compaction unloaded every skill: what still stands of a skill in "
            "your context is an excerpt and not a load, so a skill is loaded again "
            "when its time comes. A head runs its start before anything else, the "
            "next step of the summary included: the summary is not its memory.\n")
    assert capfd.readouterr().out == expected


@pytest.mark.parametrize("source", ["startup", "resume", "compact", " future source "])
def test_native_start_runs_only_start_entries_and_keeps_successful_text(
        tmp_path, monkeypatch, capfdbinary, source) -> None:
    repository = tmp_path / "repo"
    folder = repository / ".ai-factory/architects/someone/01"
    folder.mkdir(parents=True)
    (folder.parent / "team.json").write_text(
        '{"heads":[{"folder":"01","roles":["razor","navigator"]}]}', encoding="utf-8")
    (tmp_path / "sakshi.json").write_text(json.dumps({"hooks": [
        {"event": "SessionStart", "command": "first"},
        {"event": "Stop", "command": "stop"},
        {"event": "SessionStart", "command": "broken"},
        {"event": "SessionStart", "command": "last"},
    ]}), encoding="utf-8")
    monkeypatch.setenv("SAKSHI_HEAD", str(folder))
    monkeypatch.setenv("SAKSHI_STATE_DIR", str(tmp_path))
    session_id = " native id "
    _native_start_input(monkeypatch, source, session_id)
    calls = []
    fsencode = os.fsencode
    head_line = f"Your folder: {folder}. Your roles: razor, navigator.\n"
    encoded_hook_lines = []

    def encode_path(value):
        if isinstance(value, str) and value.endswith("\n"):
            encoded_hook_lines.append(value)
        return fsencode(value)

    async def outside(argv, *, cwd, stdin, **kwargs):
        command = argv[-1]
        calls.append((argv, cwd, json.loads(stdin)))
        output = "café" if command == "last" else command
        return OutsideResult(int(command == "broken"), output.encode("utf-8") + b"\n", b"")

    monkeypatch.setattr(sakshi_module, "call_outside", outside)

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsencode", encode_path)
        assert _held_start_hook() == 0
    assert encoded_hook_lines == [head_line]
    assert capfdbinary.readouterr().out == fsencode(head_line) + "first\n\ncafé\n".encode("utf-8")
    payload = {
        "hook_event_name": "SessionStart", "session_id": session_id, "source": source,
        "cwd": str(repository), "folder": str(folder), "roles": ["razor", "navigator"],
    }
    assert calls == [
        (["/bin/sh", "-c", command], repository, payload)
        for command in ("first", "broken", "last")
    ]


def test_whether_a_sakshi_lives_is_asked_of_her_lock() -> None:
    state = _short("living")

    assert sakshi_module._is_living(state) is False
    assert list(state.iterdir()) == []

    claim = sakshi_module._claim(state)
    try:
        assert sakshi_module._is_living(state) is True
    finally:
        os.close(claim)

    assert sakshi_module._is_living(state) is False
    # the question kept nothing, so the lock can be claimed again
    os.close(sakshi_module._claim(state))


@pytest.mark.parametrize("probe_error, living", [
    (None, False),
    (errno.EWOULDBLOCK, True),
    (errno.EAGAIN, True),
    (errno.ENOLCK, None),
], ids=["acquired", "would-block", "again", "no-locks"])
def test_lock_probe_closes_the_descriptor(
        tmp_path, monkeypatch, probe_error, living) -> None:
    lock = tmp_path / sakshi_module.LOCK_NAME
    opened = []
    probed = []
    closed = []
    descriptor = 123

    def open_lock(path, flags):
        opened.append((path, flags))
        return descriptor

    def probe(fd, flags):
        probed.append((fd, flags))
        if probe_error is not None:
            raise OSError(probe_error, os.strerror(probe_error))

    with monkeypatch.context() as patch:
        patch.setattr(os, "open", open_lock)
        patch.setattr(fcntl, "flock", probe)
        patch.setattr(os, "close", closed.append)
        if living is None:
            with pytest.raises(SystemExit, match="Cannot probe") as failed:
                sakshi_module._is_living(tmp_path)
        else:
            assert sakshi_module._is_living(tmp_path) is living

    if living is None:
        assert str(lock) in str(failed.value)
    assert opened == [(lock, os.O_RDWR | os.O_CLOEXEC)]
    assert probed == [(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)]
    assert closed == [descriptor]


def test_an_unexpected_lock_open_error_names_the_path(tmp_path, monkeypatch) -> None:
    lock = tmp_path / sakshi_module.LOCK_NAME

    def open_lock(path, flags):
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))

    with monkeypatch.context() as patch:
        patch.setattr(os, "open", open_lock)
        with pytest.raises(SystemExit, match="Cannot open") as failed:
            sakshi_module._is_living(tmp_path)

    assert str(lock) in str(failed.value)


@pytest.mark.parametrize("act", ["set_up", "start_anew", "take_away"])
@pytest.mark.parametrize("platform, user, word", [
    ("freebsd", 501, "macOS and Linux"),
    ("darwin", 0, "sudo"),
    ("linux", 0, "sudo"),
])
def test_setup_refuses_another_system_and_root(
        tmp_path, monkeypatch, act, platform, user, word) -> None:
    home = tmp_path / "home"
    home.mkdir()

    def reached(*args) -> None:
        raise AssertionError("a refused call reached the machine")

    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(sakshi_module.pwd, "getpwuid", reached)
    monkeypatch.setattr(sakshi_module, "LoginService", reached)
    monkeypatch.setattr(sakshi_module, "set_up", reached)
    monkeypatch.setattr(sakshi_module, "start_anew", reached)
    monkeypatch.setattr(sakshi_module, "take_away", reached)
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(os, "getuid", lambda: user)

    with pytest.raises(SystemExit) as refused:
        sakshi_module._setup(argparse.Namespace(
            remove=act == "take_away", restart=act == "start_anew",
            without_login=False))

    assert word in str(refused.value)
    assert list(home.iterdir()) == []


@pytest.fixture
def setup_homes(tmp_path, monkeypatch, capsys):
    home = tmp_path / "account"
    caller = tmp_path / "caller"
    daemons = tmp_path / "daemons"
    for directory in (home, caller, daemons):
        directory.mkdir()
    account = struct_passwd(("person", "", 501, 20, "", str(home), "/bin/zsh"))

    def lookup(uid):
        assert uid == 501
        return account

    monkeypatch.setenv("HOME", str(caller))
    monkeypatch.setenv("PATH", "/caller's/bin")
    monkeypatch.delenv("HERMES_HOME", raising=False)
    monkeypatch.delenv("SAKSHI_HEAD", raising=False)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(os, "getuid", lambda: 501)
    monkeypatch.setattr(sakshi_module.pwd, "getpwuid", lookup)
    monkeypatch.setattr(sakshi_module, "DAEMON_DIRECTORY", daemons)
    return home, caller, daemons / "sakshi-systems.sakshi.person.plist"


@pytest.mark.parametrize("act", ["set_up", "start_anew", "take_away"])
@pytest.mark.parametrize("runtime_dir", [None, "/custom/run/user"])
def test_linux_setup_hands_the_machine_to_systemd(
        setup_homes, monkeypatch, act, runtime_dir) -> None:
    home, caller, _ = setup_homes
    monkeypatch.setattr(sys, "platform", "linux")
    if runtime_dir is None:
        monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    else:
        monkeypatch.setenv("XDG_RUNTIME_DIR", runtime_dir)

    def daemon_file(*args):
        pytest.fail("Linux setup checked the macOS daemon plist")

    environments = []

    def run(argv, *, env):
        environments.append(env)
        return 0, ""

    called = []
    for name in ("set_up", "start_anew", "take_away"):
        monkeypatch.setattr(sakshi_module, name,
                            lambda machine, name=name: called.append((name, machine)))
    monkeypatch.setattr(sakshi_module, "daemon_file", daemon_file)
    monkeypatch.setattr(sakshi_module, "run_command", run)

    assert sakshi_module._setup(argparse.Namespace(
        remove=act == "take_away", restart=act == "start_anew",
        without_login=False)) == 0

    [(name, machine)] = called
    assert name == act
    assert isinstance(machine.service, SystemdService)
    assert machine.service.path == home / ".config/systemd/user/sakshi.service"
    assert machine.log == (home / ".local/state/sakshi").resolve() / "sakshi.log"
    machine.run(["systemctl", "--user", "daemon-reload"])
    assert environments == [{
        **os.environ, "HOME": str(home),
        "XDG_RUNTIME_DIR": runtime_dir or "/run/user/501",
    }]
    assert os.environ["HOME"] == str(caller)
    assert os.environ.get("XDG_RUNTIME_DIR") == runtime_dir


def test_linux_setup_refuses_without_login(setup_homes, monkeypatch) -> None:
    home, _, _ = setup_homes
    monkeypatch.setattr(sys, "platform", "linux")

    with pytest.raises(SystemExit, match="--without-login is macOS-only"):
        sakshi_module._setup(argparse.Namespace(
            remove=False, restart=False, without_login=True))

    assert list(home.iterdir()) == []


@pytest.mark.parametrize("act, daemon_entry, without_login", [
    ("set_up", False, False),
    ("set_up", False, True),
    ("start_anew", False, False),
    ("start_anew", True, False),
    ("take_away", False, False),
    ("take_away", True, False),
])
@pytest.mark.parametrize("explicit_hermes", [False, True])
def test_setup_hands_the_machine_in(
        setup_homes, monkeypatch, act, daemon_entry, without_login,
        explicit_hermes) -> None:
    home, caller, daemon = setup_homes
    if daemon_entry:
        daemon.symlink_to(daemon.with_name("absent"))
    hermes_home = str(caller / "explicit-hermes")
    if explicit_hermes:
        monkeypatch.setenv("HERMES_HOME", hermes_home)
    parent = dict(os.environ)
    called = []
    for name in ("set_up", "start_anew", "take_away"):
        monkeypatch.setattr(
            sakshi_module, name,
            lambda machine, name=name: called.append(
                (name, machine, sys.stdout.line_buffering)))
    assert sakshi_module._setup(argparse.Namespace(
        remove=act == "take_away", restart=act == "start_anew",
        without_login=without_login)) == 0

    assert [name for name, _, _ in called] == [act]
    _, machine, line_buffering = called[0]
    assert line_buffering is True
    state = (home / ".local/state/sakshi").resolve()
    assert machine.home == home
    if daemon_entry or without_login:
        assert isinstance(machine.service, SystemDaemon)
        assert machine.service.path == daemon
    else:
        assert isinstance(machine.service, LoginService)
        assert machine.service.path == (
            home / "Library/LaunchAgents/sakshi-systems.sakshi.plist")
    assert machine.environment is os.environ
    assert machine.state == state
    assert machine.log == state / "sakshi.log"
    calls = []

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        if kwargs["timeout"] == 1:
            raise subprocess.TimeoutExpired(argv, 1)
        if argv[0] == "absent":
            raise FileNotFoundError("command missing")
        return subprocess.CompletedProcess(argv, 0, stdout=b"notice\nfalse\n")

    monkeypatch.setattr(subprocess, "run", run)
    assert machine_setup_module._lay_profile(machine) == "stood"
    assert len(calls) == 3
    for argv, kwargs in calls:
        assert argv[:5] == ["hermes", "-p", "sakshi-heads", "config", "get"]
        assert kwargs == {
            "check": False, "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE, "stderr": subprocess.STDOUT,
            "timeout": None, "env": {**parent, "HOME": str(home)},
        }
    machine.service.observe(timeout=2)
    assert calls[-1][0][:2] == ["launchctl", "print"]
    assert calls[-1][1]["timeout"] == 2
    assert calls[-1][1]["env"] is calls[0][1]["env"]
    with pytest.raises(subprocess.TimeoutExpired):
        machine.run(["hermes"], timeout=1)
    assert machine.run(["absent"]) == (127, "command missing")
    assert dict(os.environ) == parent
    assert list(caller.iterdir()) == []
    assert machine.sleep is time.sleep
    assert machine.monotonic is time.monotonic
    assert machine.living() is False
    if act == "take_away":
        assert not state.exists()
        return
    assert stat.S_IMODE(state.stat().st_mode) == 0o700
    claim = sakshi_module._claim(state)
    try:
        assert machine.living() is True
    finally:
        os.close(claim)


@pytest.mark.parametrize("args", [
    ["--restart", "--without-login"],
    ["--remove", "--without-login"],
])
def test_setup_without_login_is_exclusive(monkeypatch, args):
    monkeypatch.setattr(sys, "argv", ["sakshi", "setup", *args])
    with pytest.raises(SystemExit) as failure:
        sakshi_module.cli()
    assert failure.value.code == 2


@pytest.mark.parametrize("args", ["--restart", "--remove"])
@pytest.mark.parametrize("variable, value", [
    ("SAKSHI_HEAD", ""),
    ("HERMES_HOME", "/explicit/profiles/sakshi-heads"),
])
def test_setup_refuses_to_end_the_calling_head(
        setup_homes, monkeypatch, args, variable, value):
    monkeypatch.setenv(variable, value)
    monkeypatch.setattr(sys, "argv", ["sakshi", "setup", args])
    monkeypatch.setattr(subprocess, "run", pytest.fail)
    with pytest.raises(SystemExit, match="would end the head"):
        sakshi_module.cli()


def test_setup_removes_the_daemon_then_cleans_the_account_home(
        setup_homes, monkeypatch, capsys):
    home, caller, daemon = setup_homes
    daemon.touch()
    settings = home / ".claude/settings.json"
    settings.parent.mkdir()
    with_head_line = machine_setup_module.with_line(
        '{"model":"opus"}', machine_setup_module.HEAD_LINE)
    settings.write_text(machine_setup_module.with_line(
        with_head_line, machine_setup_module.LETTERS_HOOK))
    state = home / ".local/state/sakshi"
    state.mkdir(mode=0o700, parents=True)
    (state / "adapter").mkdir()
    (state / "codex-adapter").mkdir()
    monkeypatch.setattr(sys, "argv", ["sakshi", "setup", "--remove"])
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        assert kwargs["env"]["HOME"] == str(home)
        return subprocess.CompletedProcess(argv, 125, stdout=b"No login domain")

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(SystemExit, match="keeper must remove"):
        sakshi_module.cli()
    assert f"Service: root's act is owed, {daemon}" in capsys.readouterr().out
    assert calls == []
    assert "SessionStart" in settings.read_text()
    assert "PreToolUse" in settings.read_text()
    assert (state / "adapter").is_dir()
    assert (state / "codex-adapter").is_dir()

    daemon.unlink()
    with pytest.raises(SystemExit) as ended:
        sakshi_module.cli()

    assert ended.value.code == 0
    assert calls == [["launchctl", "bootout", "gui/501/sakshi-systems.sakshi"]]
    assert json.loads(settings.read_text()) == {"model": "opus"}
    assert not (state / "adapter").exists()
    assert not (state / "codex-adapter").exists()
    assert list(caller.iterdir()) == []


_ASKED = b"protocol=https\nhost=github.com\npath=Own/repo.git\n"


def _git_credential(monkeypatch, capfd, state: Path,
                    operation: str) -> tuple[int, str, str, io.BytesIO]:
    """One call of `sakshi git-credential` in the test's own process, git's
    question on its standard input: the exit status, both outputs and the
    input's bytes as the command left them."""
    given = io.BytesIO(_ASKED)
    monkeypatch.setattr(sys, "argv", [
        "sakshi", "--state-dir", str(state), "git-credential", operation])
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(given))
    with pytest.raises(SystemExit) as ended:
        sakshi_module.cli()
    captured = capfd.readouterr()
    return ended.value.code, captured.out, captured.err, given


def test_git_is_given_the_token_of_the_owner_in_the_path(
        tmp_path, monkeypatch, capfd) -> None:
    (tmp_path / "sakshi.json").write_text(
        json.dumps({"github_app": _GITHUB_APP}), encoding="utf-8")
    made: list[_StandInApp] = []

    class AnsweringApp(_StandInApp):
        def __init__(self, **keywords) -> None:
            super().__init__(**keywords)
            made.append(self)

        async def installation(self):
            return github_app_module.Installation(77, "sakshi-app")

        async def token(self, installation_id):
            return f"token-of-{installation_id}"

    monkeypatch.setattr(github_app_module, "GitHubApp", AnsweringApp)

    status, out, err, _given = _git_credential(
        monkeypatch, capfd, tmp_path, "get")

    assert (status, out, err) == (
        0, "username=x-access-token\npassword=token-of-77\n", "")
    [app] = made
    assert (app.app_id, app.key, app.owner) == (
        4242, Path("/nowhere/app.pem"), "Own")


def _raising_app(error: Exception) -> type[_StandInApp]:
    """A stand-in App whose first question ends in ``error``."""

    class RaisingApp(_StandInApp):
        async def installation(self):
            raise error

    return RaisingApp


@pytest.mark.parametrize("settings, app_error, cause", [
    (None, None, "no github_app is named"),
    ("{}", None, "no github_app is named"),
    ("{", None, "not valid JSON"),
    (json.dumps({"github_app": _GITHUB_APP}),
     github_app_module.GitHubAppError("GitHub refused\nthe installation"),
     "GitHub refused the installation"),
    (json.dumps({"github_app": _GITHUB_APP}),
     RuntimeError("the request broke"), "the request broke"),
    (json.dumps({"github_app": _GITHUB_APP}), None, "sakshi.github_app"),
], ids=["no-settings-file", "no-app-named", "settings-no-json",
        "app-refused", "app-broke", "module-not-imported"])
def test_git_is_told_to_quit_where_no_token_can_be_given(
        tmp_path, monkeypatch, capfd, settings, app_error, cause) -> None:
    state = tmp_path / "state"
    if settings is not None:
        state.mkdir()
        (state / "sakshi.json").write_text(settings, encoding="utf-8")
    if app_error is not None:
        monkeypatch.setattr(
            github_app_module, "GitHubApp", _raising_app(app_error))
    elif cause == "sakshi.github_app":
        # an import of the module now fails
        monkeypatch.setitem(sys.modules, "sakshi.github_app", None)

    status, out, err, _given = _git_credential(
        monkeypatch, capfd, state, "get")

    assert (status, out) == (0, "quit=1\n")
    [line] = err.splitlines()
    assert line.startswith("sakshi git-credential: ")
    assert cause in line
    # the state directory is read and never made
    assert state.exists() is (settings is not None)


@pytest.mark.parametrize("operation", ["store", "erase", "frobnicate"])
def test_any_other_operation_of_git_reads_and_prints_nothing(
        tmp_path, monkeypatch, capfd, operation) -> None:
    (tmp_path / "sakshi.json").write_text("{", encoding="utf-8")

    status, out, err, given = _git_credential(
        monkeypatch, capfd, tmp_path, operation)

    assert (status, out, err) == (0, "", "")
    assert given.tell() == 0
