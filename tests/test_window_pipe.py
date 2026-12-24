"""The pipe Zed starts, over a socket the test binds: bytes pass whole both
ways, and its end tells what happened by its status and its line.

Each test starts the command as Zed does, a process with pipes for its three
streams, since only a process shows that it ends beside a read that cannot be
interrupted.
"""

from __future__ import annotations

import contextlib
import shutil
import socket
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import BinaryIO

import pytest

REPO = Path(__file__).resolve().parent.parent
NAME = "window.sock"
TIMEOUT = 10.0
#: 4 MiB that are no UTF-8, past what the pipes and the socket hold.
MEGABYTES = bytes(range(256)) * (16 * 1024)
#: A few bytes each way, no UTF-8 and with no newline.
FROM_ZED = b"\xff\xfe from zed \x80"
FROM_SAKSHI = b"\xc3\x28 from sakshi \xfe"


@pytest.fixture
def short_dir() -> Iterator[Path]:
    """A short-lived directory under /tmp; pytest's own paths are long enough
    that the socket's name would not fit.  Resolved, since the command names
    the path resolved and /tmp is a link on macOS."""
    path = Path(tempfile.mkdtemp(dir="/tmp")).resolve()
    yield path
    shutil.rmtree(path, ignore_errors=True)


def _arguments(directory: Path) -> list[str]:
    return [sys.executable, "-m", "sakshi.sakshi",
            "window", "--state-dir", str(directory)]


@contextlib.contextmanager
def _joined(directory: Path,
            ) -> Iterator[tuple[subprocess.Popen, socket.socket]]:
    """The command's process and Sakshi's end of its connection.

    The process is killed before the connection is closed, so that a thread
    that still stands in a transfer comes to its end.
    """
    with (socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener,
          contextlib.ExitStack() as accepted):
        listener.bind(str(directory / NAME))
        listener.listen()
        listener.settimeout(TIMEOUT)
        process = subprocess.Popen(
            _arguments(directory), cwd=str(REPO), stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            connection, _address = listener.accept()
            accepted.enter_context(connection)
            connection.settimeout(TIMEOUT)
            yield process, connection
        finally:
            process.kill()
            process.wait(timeout=TIMEOUT)
            for stream in (process.stdin, process.stdout, process.stderr):
                with contextlib.suppress(OSError):
                    stream.close()


def _give(stream: BinaryIO, data: bytes) -> None:
    stream.write(data)
    stream.flush()


def _send(connection: socket.socket, data: bytes) -> None:
    """Send to a command that may end meanwhile, which is no fault."""
    with contextlib.suppress(OSError):
        connection.sendall(data)


def _receive(connection: socket.socket, length: int) -> bytes:
    """The next ``length`` bytes, fewer where the connection ends before."""
    received = bytearray()
    while len(received) < length:
        chunk = connection.recv(length - len(received))
        if not chunk:
            break
        received += chunk
    return bytes(received)


def _to_the_end(connection: socket.socket) -> bytes:
    received = bytearray()
    while chunk := connection.recv(64 * 1024):
        received += chunk
    return bytes(received)


def _ended(process: subprocess.Popen) -> tuple[int, str]:
    """The command's status and what it wrote on standard error, once it has
    ended by itself."""
    status = process.wait(timeout=TIMEOUT)
    return status, process.stderr.read().decode()


def test_megabytes_pass_whole_both_ways_at_the_same_time(
        short_dir: Path) -> None:
    with (ThreadPoolExecutor(max_workers=4) as pool,
          _joined(short_dir) as (process, connection)):
        transfers = [
            pool.submit(_give, process.stdin, MEGABYTES),
            pool.submit(connection.sendall, MEGABYTES),
            pool.submit(_receive, connection, len(MEGABYTES)),
            pool.submit(process.stdout.read, len(MEGABYTES)),
        ]
        _, _, received, given_out = [
            transfer.result(timeout=TIMEOUT) for transfer in transfers]

    # compared outside the assert, which would print megabytes
    input_whole = received == MEGABYTES
    output_whole = given_out == MEGABYTES
    assert input_whole
    assert output_whole


def test_a_few_bytes_arrive_while_everything_stays_open(
        short_dir: Path) -> None:
    with (ThreadPoolExecutor(max_workers=1) as pool,
          _joined(short_dir) as (process, connection)):
        _give(process.stdin, FROM_ZED)
        assert _receive(connection, len(FROM_ZED)) == FROM_ZED

        connection.sendall(FROM_SAKSHI)
        given_out = pool.submit(process.stdout.read, len(FROM_SAKSHI))
        assert given_out.result(timeout=TIMEOUT) == FROM_SAKSHI

        assert process.poll() is None


def test_the_end_of_the_input_ends_it_with_0(short_dir: Path) -> None:
    with _joined(short_dir) as (process, connection):
        process.stdin.write(FROM_ZED)
        process.stdin.close()
        assert _to_the_end(connection) == FROM_ZED

        connection.sendall(FROM_SAKSHI)
        connection.close()

        assert _ended(process) == (0, "")
        assert process.stdout.read() == FROM_SAKSHI


def test_an_output_nobody_reads_does_not_hold_the_end_of_the_input(
        short_dir: Path) -> None:
    with (ThreadPoolExecutor(max_workers=1) as pool,
          _joined(short_dir) as (process, connection)):
        pool.submit(_send, connection, MEGABYTES)
        _give(process.stdin, FROM_ZED)
        assert _receive(connection, len(FROM_ZED)) == FROM_ZED

        process.stdin.close()

        assert _ended(process) == (0, "")


def test_sakshi_closing_ends_it_with_4_beside_an_open_input(
        short_dir: Path) -> None:
    with _joined(short_dir) as (process, connection):
        connection.sendall(FROM_SAKSHI)
        connection.close()

        assert _ended(process) == (
            4, f"Sakshi has closed the window at {short_dir / NAME}\n")
        assert process.stdout.read() == FROM_SAKSHI


@pytest.mark.parametrize("stale", [False, True],
                         ids=["no socket file", "a stale socket file"])
def test_nothing_listening_ends_it_with_4(
        short_dir: Path, stale: bool) -> None:
    path = short_dir / NAME
    if stale:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            listener.bind(str(path))
            listener.listen()
    assert path.exists() == stale

    ended = subprocess.run(
        _arguments(short_dir), cwd=str(REPO), input=b"",
        capture_output=True, timeout=TIMEOUT)

    assert ended.returncode == 4
    assert ended.stdout == b""
    assert ended.stderr.decode() == (
        f"Sakshi is not running: nothing answers at {path}\n")


def test_a_reader_that_is_gone_ends_it_with_0(short_dir: Path) -> None:
    with _joined(short_dir) as (process, connection):
        process.stdout.close()
        connection.sendall(FROM_SAKSHI)

        assert _ended(process) == (0, "")


def test_both_streams_closing_together_lose_nothing_of_the_input(
        short_dir: Path) -> None:
    with _joined(short_dir) as (process, connection):
        process.stdin.write(FROM_ZED)
        process.stdin.close()
        process.stdout.close()
        connection.sendall(FROM_SAKSHI)

        # it stays until Sakshi has read what was sent
        with pytest.raises(subprocess.TimeoutExpired):
            process.wait(timeout=0.5)
        connection.sendall(MEGABYTES)
        assert _to_the_end(connection) == FROM_ZED
        connection.close()

        assert _ended(process) == (0, "")
