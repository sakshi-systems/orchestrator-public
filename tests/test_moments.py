"""The session-start moment: which session counts as held over the protocol,
told by the command line of its own process, and what the hook says there."""

import io
import json
import subprocess

import pytest

from sakshi.moments import (read_process, read_session_start, session_is_held,
                            session_start_line)

HELD = "claude --output-format stream-json --verbose --input-format stream-json"


@pytest.mark.parametrize("payload", [
    b"", b"{", b"\xff", b"[]", b"null", b"{}",
    b'{"session_id":"","source":"startup"}',
    b'{"session_id":1,"source":"startup"}',
    b'{"session_id":"id","source":""}',
    b'{"session_id":"id","source":true}',
    b'{"session_id":"id","source":"startup","other":NaN}',
])
def test_unusable_native_start_input_returns_no_values(payload) -> None:
    assert read_session_start(io.BytesIO(payload)) is None


def test_unreadable_native_start_input_returns_no_values() -> None:
    class Unreadable(io.BytesIO):
        def read(self, *args):
            raise OSError("unreadable stdin")

    assert read_session_start(Unreadable()) is None


@pytest.mark.parametrize("source", ["startup", "resume", "compact", " new source "])
def test_native_start_keeps_the_harness_values(source) -> None:
    session_id = " сессия "
    payload = json.dumps({"session_id": session_id, "source": source},
                         ensure_ascii=False).encode("utf-8")

    assert read_session_start(io.BytesIO(payload)) == (session_id, source)


class _Processes:
    """A table of processes, `pid -> (ppid, comm, command)`, that answers as
    `ps` does and records what it was asked."""

    def __init__(self, table: dict[int, tuple[int, str, str | None]]) -> None:
        self.table = table
        self.asked: list[tuple[int, tuple[str, ...]]] = []

    def __call__(self, pid, columns) -> str | None:
        self.asked.append((pid, tuple(columns)))
        if pid not in self.table:
            return None
        ppid, comm, command = self.table[pid]
        if tuple(columns) == ("ppid", "comm"):
            return f"{ppid:>5} {comm}\n"
        assert tuple(columns) == ("command",)
        return None if command is None else command + "\n"

    def pids_asked(self) -> set[int]:
        return {pid for pid, _columns in self.asked}


def _session(comm="claude", command=HELD) -> _Processes:
    """A hook whose parent is the session's process, 100."""
    return _Processes({100: (1, comm, command)})


def _under_a_held_session(command: str) -> _Processes:
    """A hook's shell, 300, under a session of its own, 200, that a shell of
    the held session, 100, started."""
    return _Processes({
        300: (200, "zsh", "zsh -c sakshi hook session-start"),
        200: (150, "claude", command),
        150: (100, "zsh", "zsh -c claude"),
        100: (1, "claude", HELD),
    })


def _folder(tmp_path) -> str:
    return f"{tmp_path}/repo/.ai-factory/architects/max/01"


def _lay_record(tmp_path, text: str):
    path = tmp_path / "repo" / ".ai-factory" / "architects" / "max" / "team.json"
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")
    return path


def _sound_record(tmp_path):
    return _lay_record(tmp_path, json.dumps(
        {"heads": [{"folder": "01", "roles": ["razor", "navigator"]}]}))


def test_a_session_that_reads_a_stream_is_held() -> None:
    assert session_is_held(100, _session()) is True


@pytest.mark.parametrize("shell", ["/bin/sh", "bash", "-zsh"])
def test_a_shell_between_is_passed_over(shell) -> None:
    processes = _Processes({
        200: (100, shell, f"{shell} -c sakshi hook session-start"),
        100: (1, "claude", HELD),
    })

    assert session_is_held(200, processes) is True


def test_the_option_may_be_joined_to_its_value() -> None:
    processes = _session(command="claude --input-format=stream-json --verbose")

    assert session_is_held(100, processes) is True


def test_the_process_need_not_be_named_claude() -> None:
    processes = _session(comm="/opt/some agent/node")

    assert session_is_held(100, processes) is True


@pytest.mark.parametrize("flag", ["-p", "--print"])
def test_a_one_shot_under_a_held_session_is_not_held(flag) -> None:
    processes = _under_a_held_session(
        f"claude {flag} --input-format stream-json")

    assert session_is_held(300, processes) is False
    assert processes.pids_asked() == {300, 200}


def test_an_interactive_session_under_a_held_one_is_not_held() -> None:
    processes = _under_a_held_session("claude")

    assert session_is_held(300, processes) is False
    assert processes.pids_asked() == {300, 200}


@pytest.mark.parametrize("table", [
    {},
    {100: (1, "claude", None)},
    {100: (50, "zsh", "zsh"), 50: (0, "-zsh", "-zsh")},
], ids=["no first answer", "no command line", "shells alone"])
def test_a_session_whose_process_cannot_be_read_is_not_held(table) -> None:
    assert session_is_held(100, _Processes(table)) is False


def _absent(argv, **options):
    raise FileNotFoundError("ps")


def _hung(argv, **options):
    raise subprocess.TimeoutExpired(argv, options["timeout"])


def _failed(argv, **options):
    return subprocess.CompletedProcess(argv, 1, stdout=b"    1 claude\n")


@pytest.mark.parametrize("run", [_absent, _hung, _failed])
def test_a_ps_that_does_not_answer_reads_as_none(run, monkeypatch) -> None:
    monkeypatch.setattr(subprocess, "run", run)

    assert read_process(100, ("ppid", "comm")) is None


def _no_hand(folder) -> None:
    """A list that holds no head's hand."""
    return None


def test_a_held_session_is_told_the_recorded_roles(tmp_path) -> None:
    _sound_record(tmp_path)
    folder = _folder(tmp_path)

    said = session_start_line(
        {"SAKSHI_HEAD": folder}, 100, _session(), _no_hand)

    assert said == f"Your folder: {folder}. Your roles: razor, navigator."


def test_a_held_session_is_told_that_no_role_is_recorded(tmp_path) -> None:
    folder = _folder(tmp_path)

    said = session_start_line(
        {"SAKSHI_HEAD": folder}, 100, _session(), _no_hand)

    assert said == f"Your folder: {folder}. Your roles: none recorded."


def test_a_held_session_is_told_that_the_record_is_faulty(tmp_path) -> None:
    record = _lay_record(tmp_path, "{")
    folder = _folder(tmp_path)

    said = session_start_line(
        {"SAKSHI_HEAD": folder}, 100, _session(), _no_hand)

    assert said == (
        f"Your folder: {folder}. Your roles cannot be read: {record}.")


def test_a_session_that_is_not_held_is_told_nothing(tmp_path) -> None:
    _sound_record(tmp_path)
    listed: list[str] = []

    said = session_start_line(
        {"SAKSHI_HEAD": _folder(tmp_path)}, 100, _session(command="claude"),
        listed.append)

    assert said is None
    assert listed == []


@pytest.mark.parametrize("environment", [
    {},
    {"SAKSHI_HEAD": ""},
    {"SAKSHI_HEAD": "repo/.ai-factory/architects/max/01"},
    {"SAKSHI_HEAD": "/srv/repo/architects/max/01"},
], ids=["absent", "empty", "relative", "outside the form"])
def test_with_no_head_s_folder_nothing_is_said_or_asked(environment) -> None:
    processes = _session()
    listed: list[str] = []

    assert session_start_line(
        environment, 100, processes, listed.append) is None
    assert processes.asked == []
    assert listed == []
