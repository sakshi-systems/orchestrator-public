"""Sakshi starts, stays running as a singleton, serves its three doors,
runs the reviews it accepts and stops, its commands `hold` and `release`
reach the running process and `window` looks for it in the state directory
given, `team` prints a repository's heads without it, and a malformed call
of `hook` is refused with nothing on standard output. With `--held`, `hook`
prints the head's line without asking any process whether the session is held,
and nothing where `SAKSHI_HEAD` names no head's folder. The root holds a head
on `claude`, on `codex` and on `hermes`. For a service a
refused start ends with 0 and is reported. `setup` refuses another system
and root, and hands the machine in to the acts, which no test here calls.
The root looks at the tickets of each project its settings list and at none
where they list none, the stop cuts a look under way before the doors close,
and a look that ends by an error leaves Sakshi running. He looks at the memory
of each repository his settings list for it, without waiting for the App's
first asking, tells the person of one whose list holds no head, and the stop
cuts such a look before the doors close. With a GitHub App
named the root lays its token in `gh`'s sign-in, also with no project listed,
its looks wait for the first asking and go on after one that failed, and the
stop ends a request under way before the runtime is closed. With none named
it starts and looks without importing the App's module.

Every test that starts Sakshi uses a short directory under /tmp: on
macOS a socket path of 104 bytes or more does not bind, and /tmp
resolves to /private/tmp, so pytest's tmp_path is too long there.
"""

import argparse
import asyncio
import contextlib
import json
import os
import selectors
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict
from pathlib import Path

import pytest

from foundation import alert_send
from foundation.locator import HeadIdentity, LocatorFault, read_address
from foundation.outside_call import OutsideResult
from sakshi import github_app as github_app_module
from sakshi import sakshi as sakshi_module
from sakshi.adapter import CODEX
from sakshi.agent_session import PAGE_BOUNDS
from sakshi.heads_door import (
    HeadsAnswer,
    HeadsRefusal,
    HeadsRequest,
    ask_heads,
    serve_heads,
)
from sakshi.machine_setup import run_command
from sakshi.memory_word import Said, read_said
from sakshi.review_door import ask
from sakshi.review_intake import ReviewIntake
from sakshi.reviews import ReviewRequest
from sakshi.sakshi import DoorFault, _run_for_a_service, _stay
from sakshi.sakshi_settings import PARENT_SESSION_NAMES
from sakshi.seeds import SeedFault
from sakshi.ticket_state import ProjectState, read_record

from tests.held_fakes import ENTRY, FOLDER, FakeClock, FakeOpener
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


def test_a_door_that_fails_stops_sakshi_and_runs_the_stop(
        tmp_path, git_stand, monkeypatch) -> None:
    order: list[str] = []
    state = _stop_fixture(git_stand)
    socket_path = state / "review.sock"
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)

    class RecordingIntake(ReviewIntake):
        def stop(self) -> None:
            order.append("intake")
            super().stop()

    class BoomDoor:
        async def serve(self) -> None:
            raise OSError("boom")

        def aclose(self) -> None:
            order.append("door")
            listener.close()
            socket_path.unlink()

        def close_connections(self) -> None:
            pass

    def boom_serve(directory, intake):
        listener.bind(str(socket_path))
        return BoomDoor()

    class RecordingRuntime(FakeRuntime):
        async def aclose(self) -> None:
            order.append("runtime")

    runtime = RecordingRuntime({})
    monkeypatch.setattr(sakshi_module, "ReviewIntake", RecordingIntake)
    monkeypatch.setattr(sakshi_module, "serve", boom_serve)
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
    assert isinstance(error, DoorFault)
    assert str(error) == "The review door stopped: boom"
    assert order == ["intake", "door", "runtime"]
    assert not socket_path.exists()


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

    _run_for_a_service(state)

    assert str(heads) in capsys.readouterr().err
    assert sent == [f"\U0001f7e1 Sakshi did not start\n"
                    f"Reason: his start was refused, and the log says why: "
                    f"{state / 'sakshi.log'}"]


def test_a_refused_settings_file_is_printed_and_not_reported_for_a_service(
        sent, capsys) -> None:
    state = _short("state")
    settings = state / "sakshi.json"
    settings.write_text("not json", encoding="utf-8")

    _run_for_a_service(state)

    assert str(settings) in capsys.readouterr().err
    assert sent == []


def test_a_state_directory_that_cannot_be_made_is_a_refusal_for_a_service(
        tmp_path, capsys) -> None:
    # below a file, since root may make a directory everywhere else
    (tmp_path / "file").write_text("", encoding="utf-8")
    state = tmp_path / "file" / "state"

    _run_for_a_service(state)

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
    (state / "heads.json").write_text(
        json.dumps({"heads": [asdict(ENTRY)]}), encoding="utf-8")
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


def _command(*args: str) -> subprocess.CompletedProcess:
    """One run of the `sakshi` command to its end."""
    return subprocess.run(
        [sys.executable, "-m", "sakshi.sakshi", *args],
        cwd=str(REPO), stdin=subprocess.DEVNULL, capture_output=True,
        timeout=TIMEOUT,
    )


class _RecordingHeads:
    """Records each request that reaches the heads' door and gives the set
    answer."""

    def __init__(self, answer: HeadsAnswer) -> None:
        self.answer = answer
        self.requests: list[HeadsRequest] = []

    async def hold(self, request: HeadsRequest) -> HeadsAnswer:
        self.requests.append(request)
        return self.answer

    async def release(self, request: HeadsRequest) -> HeadsAnswer:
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


def _asked(answer: HeadsAnswer, *args: str,
           ) -> tuple[subprocess.CompletedProcess, list[HeadsRequest]]:
    """Run one command against a heads' door that gives ``answer``, and give
    the command's end with the requests that reached the door."""
    state = _short("state")
    handler = _RecordingHeads(answer)

    async def scenario() -> subprocess.CompletedProcess:
        async with _heads_door(state, handler):
            return await asyncio.to_thread(
                _command, *args, "--state-dir", str(state))

    return asyncio.run(scenario()), handler.requests


HEAD_FOLDER = "/work/repo/.ai-factory/architects/someone/01"


@pytest.mark.parametrize("command", ["hold", "release"])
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


@pytest.mark.parametrize("command", ["hold", "release"])
def test_a_relative_folder_arrives_absolute_with_its_link_unresolved(
        command) -> None:
    root = _short("link")
    target = root / "memory"
    target.mkdir()
    link = root / "repository"
    link.symlink_to(target, target_is_directory=True)
    folder = link / ".ai-factory" / "architects" / "someone" / "01"
    session = "session-1" if command == "hold" else None

    ended, requests = _asked(HeadsAnswer(None, session),
                             command, os.path.relpath(folder, REPO))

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
])
def test_a_command_tells_the_door_s_answer(
        command, answer, code, out, err) -> None:
    ended, _requests = _asked(answer, command, HEAD_FOLDER)

    assert (ended.returncode, ended.stdout, ended.stderr) == (code, out, err)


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


def test_an_open_window_is_closed_after_the_heads_have_stopped(
        monkeypatch) -> None:
    state = _short("state")
    (state / "heads.json").write_text(
        json.dumps({"heads": [asdict(ENTRY)]}), encoding="utf-8")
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
                reader, writer, 1, "session/load", {"sessionId": FOLDER})
            assert loaded["result"] == {}
            [session] = opener.sessions

            os.kill(os.getpid(), signal.SIGTERM)
            async with asyncio.timeout(TIMEOUT):
                while session.closes != 1:
                    await asyncio.sleep(0.05)
            listed = await _window_answer(
                reader, writer, 2, "session/list", {})
            assert [head["sessionId"]
                    for head in listed["result"]["sessions"]] == [FOLDER]

            session.close_gate.set()
            assert await _window_end(reader) == b""
        await asyncio.wait_for(staying, TIMEOUT)

    asyncio.run(scenario())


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


def _listed_tickets() -> dict:
    """The settings' key under which a project's tickets are looked at."""
    return {"tickets": _ticket_projects()[1]}


def _listed_memory() -> dict:
    """The settings' key under which a repository's memory is looked at."""
    return {"retrospectives": [str(_short("memory"))]}


@pytest.mark.parametrize("listed", [_listed_tickets, _listed_memory])
def test_the_stop_cuts_a_look_before_the_doors_close(
        git_stand, monkeypatch, listed) -> None:
    order: list[str] = []
    state = _stop_fixture(git_stand)
    settings_path = state / "sakshi.json"
    payload = json.loads(settings_path.read_text(encoding="utf-8"))
    settings_path.write_text(
        json.dumps({**payload, **listed()}), encoding="utf-8")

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


def test_the_memory_is_looked_at_while_the_first_asking_has_not_ended(
        tmp_path, monkeypatch, sent) -> None:
    state = _short("state")
    grown = _short("grown")
    small = _short("small")
    (state / "sakshi.json").write_text(json.dumps({
        **ALERTING, "github_app": _GITHUB_APP,
        "retrospectives": [str(grown), str(small)]}), encoding="utf-8")
    _sign_in_folder(tmp_path, monkeypatch)
    parent_name = PARENT_SESSION_NAMES[0]
    monkeypatch.setenv(parent_name, "of the parent")
    calls: list[tuple[list[str], Path, dict]] = []
    lines = {grown: 200, small: 0}

    class HangingApp(_StandInApp):
        async def installation(self):
            await asyncio.sleep(30)

    async def call(argv, *, cwd, environment, bound):
        calls.append((list(argv), cwd, dict(environment)))
        return OutsideResult(0, json.dumps({"roadmaps": [
            {"roadmap": "ROADMAP", "lines": lines[cwd]}]}).encode(), b"")

    monkeypatch.setattr(github_app_module, "GitHubApp", HangingApp)
    monkeypatch.setattr(sakshi_module, "call_outside", call)
    alert = f"Time for a retrospective: {grown}\n"

    async def scenario() -> None:
        staying = asyncio.ensure_future(_stay(state))
        async with asyncio.timeout(TIMEOUT):
            while len(calls) < 2 or not any(alert in text for text in sent):
                await asyncio.sleep(0.05)
        os.kill(os.getpid(), signal.SIGTERM)
        await asyncio.wait_for(staying, TIMEOUT)

    asyncio.run(scenario())
    assert sorted((argv, cwd) for argv, cwd, _environment in calls) == sorted(
        (["orchestrator", "closed", "--project-dir", str(repository)],
         repository) for repository in (grown, small))
    for _argv, _cwd, environment in calls:
        assert parent_name not in environment
    assert read_said(state / "retrospectives", grown) is Said.TOLD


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
    _lay_record(repository, "someone", json.dumps({"heads": [
        {"folder": "01", "roles": ["razor", "navigator"]},
        {"folder": "03", "roles": ["architect"]},
    ]}))
    with pytest.raises(LocatorFault) as raised:
        read_address(HeadIdentity(repository, "someone", "03"))

    ended = _command("team", str(repository))

    assert ended.returncode == 0
    assert ended.stderr == b""
    assert ended.stdout.decode() == (
        "someone/01\trazor, navigator\tclaude repo-01 session-1\n"
        "someone/02\tno role recorded\tcodex session-2\n"
        f"someone/03\tarchitect\t{raised.value}\n"
    )


def test_team_names_a_faulty_record_and_prints_every_head(tmp_path) -> None:
    repository = tmp_path / "repo"
    _lay_head(repository, "amy", "01", "claude", "session-1")
    _lay_head(repository, "zed", "01", "codex", "session-2")
    _lay_record(repository, "amy", json.dumps(
        {"heads": [{"folder": "01", "roles": ["builder"]}]}))
    record = _lay_record(repository, "zed", "{")

    ended = _command("team", str(repository))

    assert ended.returncode == 1
    assert str(record) in ended.stderr.decode()
    assert ended.stdout.decode() == (
        "amy/01\tbuilder\tclaude session-1\n"
        "zed/01\troles unreadable\tcodex session-2\n"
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


@pytest.mark.parametrize("args", [
    ("hook",),
    ("hook", "compact"),
    ("hook", "session-start", "extra"),
])
def test_a_malformed_hook_call_is_a_usage_error(args) -> None:
    ended = _command(*args)

    assert ended.returncode == 2
    assert ended.stdout == b""


HEAD_LINE = f"Your folder: {HEAD_FOLDER}. Your roles: none recorded.\n"


@pytest.mark.parametrize("held, head, out, asks", [
    (True, HEAD_FOLDER, HEAD_LINE, False),
    (True, None, "", False),
    (True, "/work/repo", "", False),
    (False, HEAD_FOLDER, "", True),
], ids=["held", "held-without-a-head", "held-in-no-head-s-folder",
        "not-held"])
def test_the_hook_asks_about_no_process_of_a_session_said_to_be_held(
        monkeypatch, capfd, held, head, out, asks) -> None:
    asked: list[int] = []

    def read_process(pid, columns) -> None:
        asked.append(pid)

    monkeypatch.setattr(sakshi_module, "read_process", read_process)
    if head is None:
        monkeypatch.delenv("SAKSHI_HEAD", raising=False)
    else:
        monkeypatch.setenv("SAKSHI_HEAD", head)

    status = sakshi_module._hook(
        argparse.Namespace(moment="session-start", held=held))

    assert status == 0
    assert capfd.readouterr().out == out
    assert bool(asked) is asks


def test_the_held_flag_of_the_hook_command_prints_the_head_s_line(
        monkeypatch) -> None:
    monkeypatch.setenv("SAKSHI_HEAD", HEAD_FOLDER)

    ended = _command("hook", "session-start", "--held")

    assert ended.returncode == 0
    assert ended.stdout.decode() == HEAD_LINE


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


@pytest.mark.parametrize("act", ["set_up", "start_anew", "take_away"])
@pytest.mark.parametrize("platform, user, word", [
    ("linux", 501, "macOS"),
    ("darwin", 0, "sudo"),
])
def test_setup_refuses_another_system_and_root(
        tmp_path, monkeypatch, act, platform, user, word) -> None:
    home = tmp_path / "home"
    home.mkdir()

    def reached(machine) -> None:
        raise AssertionError("a refused call reached the machine")

    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(sakshi_module, "set_up", reached)
    monkeypatch.setattr(sakshi_module, "start_anew", reached)
    monkeypatch.setattr(sakshi_module, "take_away", reached)
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(os, "getuid", lambda: user)

    with pytest.raises(SystemExit) as refused:
        sakshi_module._setup(argparse.Namespace(
            remove=act == "take_away", restart=act == "start_anew"))

    assert word in str(refused.value)
    assert list(home.iterdir()) == []


@pytest.mark.parametrize("act", ["set_up", "start_anew", "take_away"])
def test_setup_hands_the_machine_in(
        tmp_path, monkeypatch, capsys, act) -> None:
    # capsys gives every form an output of its own, not line-buffered yet
    home = tmp_path / "home"
    home.mkdir()
    called = []
    monkeypatch.setenv("HOME", str(home))
    for name in ("set_up", "start_anew", "take_away"):
        monkeypatch.setattr(
            sakshi_module, name,
            lambda machine, name=name: called.append(
                (name, machine, sys.stdout.line_buffering)))
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(os, "getuid", lambda: 501)

    assert sakshi_module._setup(argparse.Namespace(
        remove=act == "take_away", restart=act == "start_anew")) == 0

    assert [name for name, _, _ in called] == [act]
    _, machine, line_buffering = called[0]
    assert line_buffering is True
    state = (home / ".local/state/sakshi").resolve()
    assert machine.home == home
    assert machine.user == 501
    assert machine.environment is os.environ
    assert machine.state == state
    assert machine.log == state / "sakshi.log"
    assert machine.run is run_command
    assert machine.sleep is time.sleep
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
