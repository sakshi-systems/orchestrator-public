"""The orchestrator's one peer send and its question about a head, judged with
stand-ins: no real codex or Sakshi."""

import json
import signal
import subprocess
import sys
from types import SimpleNamespace

import pytest

from orchestrator import courier as courier_module
from orchestrator import process_control, state
from orchestrator.courier import HeldAnswer, SendResult, ask_held, send, send_codex
from tests.processes import gone, signalled_in_the_wait

OWNER = "max"
FOLDER = "head"
TEXT = "Line one.\nLine two, with 'quotes' and \"doubles\"."


def _identity(tmp_path, owner=OWNER, folder=FOLDER):
    from foundation.locator import HeadIdentity
    return HeadIdentity(repository=tmp_path, owner=owner, folder=folder)


class Recorder:
    """A stand-in subprocess whose run records the call and answers a success."""

    def __init__(self):
        self.calls = []

    def run(self, argv, **kwargs):
        self.calls.append((list(argv), kwargs))
        return subprocess.CompletedProcess(argv, 0)


def _install(monkeypatch, recorder):
    monkeypatch.setattr(courier_module, "subprocess", SimpleNamespace(
        run=recorder.run,
        DEVNULL=subprocess.DEVNULL, PIPE=subprocess.PIPE, STDOUT=subprocess.STDOUT,
        SubprocessError=subprocess.SubprocessError,
        TimeoutExpired=subprocess.TimeoutExpired,
        CompletedProcess=subprocess.CompletedProcess,
    ))


# ---------------------------------------------------------------------------
# The Codex send


def test_the_codex_argv_and_arguments_equal_the_launcher_s(tmp_path, monkeypatch):
    recorder = Recorder()
    _install(monkeypatch, recorder)

    result = send_codex("thread-id", TEXT)

    assert result == SendResult(sent=True, reason=None)
    (argv, kwargs) = recorder.calls[0]
    assert argv == ["codex", "queue", "--thread", "thread-id", "--message", TEXT]
    assert kwargs == dict(timeout=30, check=True, stdin=subprocess.DEVNULL,
                          stdout=sys.stdout, stderr=subprocess.STDOUT)


# ---------------------------------------------------------------------------
# The send to a head, by Sakshi's command


def _sakshi(tmp_path, monkeypatch, body=None):
    """Let the courier run a real child, and leave on the `PATH` one folder of
    the test's own, holding a `sakshi` that runs `body`, or nothing where no
    body is given. No installed `sakshi` can be found."""
    monkeypatch.setattr(courier_module, "run_active_child", process_control.run_active_child)
    folder = tmp_path / "bin"
    folder.mkdir()
    if body is not None:
        script = folder / "sakshi"
        script.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
        script.chmod(0o755)
    monkeypatch.setenv("PATH", str(folder))


def test_the_line_reaches_sakshi_as_one_argument_after_the_head_s_folder(tmp_path, monkeypatch):
    record = tmp_path / "arguments.json"
    _sakshi(tmp_path, monkeypatch, (
        "import json\n"
        "import sys\n"
        "from pathlib import Path\n"
        f"Path({str(record)!r}).write_text(json.dumps(sys.argv[1:]), encoding='utf-8')\n"
    ))
    line = "A 'single' and a \"double\" quote, $HOME and русские буквы."

    result = send(_identity(tmp_path), line)

    assert result == SendResult(sent=True, reason=None)
    folder = tmp_path / ".ai-factory" / "architects" / OWNER / FOLDER
    assert json.loads(record.read_text(encoding="utf-8")) == ["tell", "--run", str(folder), line]


@pytest.mark.parametrize("written,reason", [
    ("no head is listed for that folder\n", "no head is listed for that folder"),
    ("", "sakshi ended with status 3"),
])
def test_a_non_zero_status_is_a_non_send_with_what_sakshi_wrote(tmp_path, monkeypatch, written, reason):
    _sakshi(tmp_path, monkeypatch, (
        "import sys\n"
        f"sys.stderr.write({written!r})\n"
        "sys.exit(3)\n"
    ))

    result = send(_identity(tmp_path), TEXT)

    assert result == SendResult(sent=False, reason=reason)


def test_no_sakshi_on_the_path_is_a_non_send_raising_nothing(tmp_path, monkeypatch):
    _sakshi(tmp_path, monkeypatch)

    result = send(_identity(tmp_path), TEXT)

    assert result.sent is False
    assert "sakshi" in result.reason


def test_a_held_head_is_asked_about_by_its_folder_and_the_printed_word_is_its_runtime(tmp_path, monkeypatch):
    record = tmp_path / "arguments.json"
    _sakshi(tmp_path, monkeypatch, (
        "import json\n"
        "import sys\n"
        "from pathlib import Path\n"
        f"Path({str(record)!r}).write_text(json.dumps(sys.argv[1:]), encoding='utf-8')\n"
        "print('codex')\n"
    ))

    answer = ask_held(_identity(tmp_path))

    assert answer == HeldAnswer(runtime="codex", reason=None)
    folder = tmp_path / ".ai-factory" / "architects" / OWNER / FOLDER
    assert json.loads(record.read_text(encoding="utf-8")) == ["held", str(folder)]


@pytest.mark.parametrize("status,reason", [
    (1, "head-not-listed"),
    (4, "Sakshi is not running"),
])
def test_a_question_that_ends_non_zero_gives_what_sakshi_wrote_and_no_runtime(
    tmp_path, monkeypatch, status, reason,
):
    """Status 1 is a head Sakshi does not hold, status 4 a Sakshi that is not running."""
    _sakshi(tmp_path, monkeypatch, (
        "import sys\n"
        f"sys.stderr.write({reason + chr(10)!r})\n"
        f"sys.exit({status})\n"
    ))

    answer = ask_held(_identity(tmp_path))

    assert answer == HeldAnswer(runtime=None, reason=reason)


def test_the_command_is_the_run_s_active_child_while_it_waits(tmp_path, monkeypatch):
    """A kill of the active child, as a person's second Ctrl+C makes, ends the
    wait and the command."""
    pid_file = tmp_path / "pid"
    _sakshi(tmp_path, monkeypatch, (
        "import os\n"
        "import time\n"
        "from pathlib import Path\n"
        f"Path({str(pid_file)!r}).write_text(f'{{os.getpid()}}\\n', encoding='utf-8')\n"
        "time.sleep(60)\n"
    ))
    monkeypatch.setattr(state, "active_proc", None)
    held = []

    def handler(number, frame):
        held.append(state.active_proc)
        process_control.kill_active_child()

    with signalled_in_the_wait(signal.SIGUSR1, handler, pid_file):
        result = send(_identity(tmp_path), TEXT)

    pid = int(pid_file.read_text(encoding="utf-8"))
    [child] = held
    assert child.pid == pid
    assert result == SendResult(sent=False, reason="sakshi ended with status -9")
    assert state.active_proc is None
    assert gone(pid)
