"""The review door: one socket, one line in, one answer out, and the
command that reaches it."""

import asyncio
import json
import shutil
import socket
import stat
import sys
import tempfile
import time
from pathlib import Path

import pytest

from orchestrator.review_door import (
    SOCKET_NAME,
    ReviewDoorUnavailable,
    ask,
    serve,
)
from orchestrator.review_intake import ReviewIntake
from orchestrator.reviews import ReviewAnswer, ReviewRequest
from orchestrator.sakshi_settings import (
    ReviewedRepository,
    ReviewTeam,
    RoleSettings,
    SakshiSettings,
)

REPO = Path(__file__).resolve().parent.parent
COMMIT = "abcdef0123456789abcdef0123456789abcdef12"
FIELDS: dict[str, object] = {
    "repository": "owner/name",
    "number": 7,
    "head_commit": COMMIT,
    "head_repository": "owner/name",
}
ACCEPTED_LINE = b'{"accepted": true}\n'


@pytest.fixture
def short_dirs():
    """Short-lived directories under /tmp; pytest's own paths are long
    enough that the socket's name would not fit."""
    made: list[Path] = []

    def make() -> Path:
        path = Path(tempfile.mkdtemp(dir="/tmp"))
        made.append(path)
        return path

    yield make
    for path in made:
        shutil.rmtree(path, ignore_errors=True)


def _role() -> RoleSettings:
    return RoleSettings(seed=Path("/srv/seeds/architect"),
                        user="review_arch", model="claude-3",
                        effort="high", head="01")


def _intake(directory: Path, *, key: str = "owner/name",
            roles: bool = True) -> tuple[ReviewIntake, list[object]]:
    calls: list[object] = []
    team = ReviewTeam(memory=Path("/srv/memory"),
                      deadline_seconds=30,
                      roles={"architect": _role()} if roles else {},
                      musafir=_role())
    settings = SakshiSettings(
        workspace_root=Path("/srv/sakshi"),
        repositories={key: ReviewedRepository(
            checkout=Path("/srv/checkouts/name"), team=team)})
    return ReviewIntake(settings, directory, calls.append), calls


def _raw_exchange(directory: Path, payload: bytes | None,
                  timeout: float = 5.0) -> bytes:
    path = str(directory / SOCKET_NAME)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(timeout)
        client.connect(path)
        if payload is not None:
            if payload:
                client.sendall(payload)
            else:
                client.shutdown(socket.SHUT_WR)
        return client.recv(4096)


async def _serving(directory: Path, intake: ReviewIntake):
    door = serve(directory, intake)
    task = asyncio.create_task(door.serve())
    return door, task


async def _ended(task: asyncio.Task) -> None:
    """The door's loop ends once aclose() closes the listener, quietly."""
    for _ in range(100):
        if task.done():
            await asyncio.wait_for(task, 5)
            assert not task.cancelled()
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the door's serve loop did not end")


def _padded_line(total: int) -> bytes:
    body = json.dumps(FIELDS).encode()
    return b" " * (total - len(body) - 1) + body + b"\n"


def test_a_request_reaches_admit_and_is_answered(short_dirs) -> None:
    directory = short_dirs()
    intake, calls = _intake(short_dirs())

    async def scenario() -> None:
        door, task = await _serving(directory, intake)
        try:
            answer = await asyncio.to_thread(ask, directory, FIELDS)
            assert answer == ReviewAnswer(refusal=None)
        finally:
            door.aclose()
            await _ended(task)

    asyncio.run(scenario())
    assert calls[0].request == ReviewRequest(
        repository="owner/name", number=7, head_commit=COMMIT,
        head_repository="owner/name")
    assert calls[0].checkout == Path("/srv/checkouts/name")


def test_a_stale_socket_file_is_replaced(short_dirs) -> None:
    directory = short_dirs()
    path = directory / SOCKET_NAME
    stale = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    stale.bind(str(path))
    stale.close()
    assert path.is_socket()
    serve(directory, _intake(short_dirs())[0])
    assert path.is_socket()


def test_the_socket_is_owner_only_and_closes_cleanly(short_dirs) -> None:
    directory = short_dirs()
    path = directory / SOCKET_NAME
    door = serve(directory, _intake(short_dirs())[0])
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    door.aclose()
    assert not path.exists()


class _GarbageServer:
    """A server at the socket's name that behaves however a test needs:
    it answers with a fixed line, never answers, closes silently, or
    holds the line open without an end."""

    def __init__(self, directory: Path, mode: str,
                 reply: bytes = b"garbage\n") -> None:
        self._directory = directory
        self._mode = mode
        self._reply = reply

    async def __aenter__(self) -> None:
        async def handler(reader: asyncio.StreamReader,
                          writer: asyncio.StreamWriter) -> None:
            await reader.readline()
            if self._mode == "never":
                await reader.read()
            if self._mode == "answer" or self._mode == "hold":
                writer.write(self._reply)
                await writer.drain()
                if self._mode == "hold":
                    await reader.read()
            writer.close()

        self._server = await asyncio.start_unix_server(
            handler, path=str(self._directory / SOCKET_NAME))

    async def __aexit__(self, *exc: object) -> None:
        self._server.close()
        await self._server.wait_closed()


def test_an_acceptance_line_is_an_acceptance(short_dirs) -> None:
    directory = short_dirs()

    async def scenario() -> ReviewAnswer:
        async with _GarbageServer(directory, "answer", ACCEPTED_LINE):
            return await asyncio.to_thread(ask, directory, FIELDS)

    answer = asyncio.run(scenario())
    assert answer == ReviewAnswer(refusal=None)
    assert answer.accepted


def test_a_reply_past_the_limit_without_an_end_is_unavailable(
        short_dirs) -> None:
    directory = short_dirs()
    reply = b'{"accepted": ' + b"1" * 5000

    async def scenario() -> None:
        async with _GarbageServer(directory, "hold", reply):
            start = time.monotonic()
            with pytest.raises(ReviewDoorUnavailable):
                await asyncio.to_thread(ask, directory, FIELDS,
                                        timeout=10.0)
            assert time.monotonic() - start < 5

    asyncio.run(scenario())


async def _run_command(argv: list[str]) -> tuple[int, bytes, bytes]:
    process = await asyncio.create_subprocess_exec(
        *argv, cwd=str(REPO), stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    stdout, stderr = await asyncio.wait_for(process.communicate(), 30)
    return process.returncode or 0, stdout, stderr


def _review_command(state_dir: Path, *, before: bool = False,
                    repository: str = "owner/name",
                    number: str = "7") -> list[str]:
    argv = [sys.executable, "-m", "orchestrator.sakshi"]
    if before:
        argv += ["--state-dir", str(state_dir)]
    argv += ["review", repository, number, "--head-commit", COMMIT,
             "--head-repository", "owner/name"]
    if not before:
        argv += ["--state-dir", str(state_dir)]
    return argv


def test_the_command_answers_over_the_door(short_dirs) -> None:
    directory = short_dirs()
    intake, calls = _intake(short_dirs())

    async def scenario() -> None:
        door, task = await _serving(directory, intake)
        try:
            code, stdout, stderr = await _run_command(
                _review_command(directory))
            assert (code, stdout, stderr) == (0, b"", b"")
            refused = await _run_command(
                _review_command(directory, before=True,
                                repository="other/repo"))
            assert refused == (1, b"", b"repository-not-reviewed\n")
        finally:
            door.aclose()
            await _ended(task)

    asyncio.run(scenario())
    assert calls[0].request.number == 7


def test_a_line_of_exactly_the_limit_is_accepted(short_dirs) -> None:
    directory = short_dirs()
    intake, calls = _intake(short_dirs())

    async def scenario() -> None:
        door, task = await _serving(directory, intake)
        try:
            reply = await asyncio.to_thread(
                _raw_exchange, directory, _padded_line(64 * 1024))
            assert reply == ACCEPTED_LINE
        finally:
            door.aclose()
            await _ended(task)

    asyncio.run(scenario())
    assert len(calls) == 1
