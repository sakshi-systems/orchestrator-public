"""The scenario's program step over real processes: what the program is handed,
what the step keeps and prints of it, and how it halts and stops."""

import asyncio
import json
import os
import signal
import sys
from pathlib import Path

import pytest

from orchestrator import state
from orchestrator.errors import HaltError
from orchestrator.ports import StepCall, StepResult
from orchestrator.program_step import ProgramStep
from orchestrator.run_record import RunRecord
from orchestrator.runtime import _handle_sigint
from tests.processes import gone, member_pid, signalled_in_the_wait

PLACE = ("0-cycle", "2", "1-program")
# A program that lays the arguments it is handed, as JSON.
LAYS_ITS_ARGUMENTS = "import json, sys; print(json.dumps(sys.argv[1:]))"


@pytest.fixture
def project(tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    return folder


def _run(project, *words, outcomes=None, named=None, arguments=None) -> StepResult:
    step = ProgramStep(
        project_dir=project, calls=_record(project).calls, arguments=arguments or {},
    )
    options = {"program": words}
    if outcomes is not None:
        options["outcomes"] = outcomes
    return step(StepCall("program", options, PLACE, named or {}))


def _record(project) -> RunRecord:
    return RunRecord(project, "scenario", ())


def _deposit(project):
    return _record(project).deposit_path(PLACE)


def _python(code) -> tuple[str, ...]:
    return (sys.executable, "-I", "-c", code)


def test_the_words_reach_the_program_unsplit_and_unexpanded(project):
    words = ("two words", "$HOME", "*")

    result = _run(project, *_python(LAYS_ITS_ARGUMENTS), *words)

    assert result == StepResult("done")
    assert json.loads(_deposit(project).read_bytes()) == list(words)


def test_a_value_reaches_the_program_as_it_is_inside_its_word(project):
    value = "it's \"$HOME\" now"

    _run(project, *_python(LAYS_ITS_ARGUMENTS), "--from={source}", named={"source": value})

    assert json.loads(_deposit(project).read_bytes()) == [f"--from={value}"]


def test_an_empty_value_leaves_an_empty_argument_in_its_place(project):
    _run(project, *_python(LAYS_ITS_ARGUMENTS), "before", "{slice}", "after", named={"slice": ""})

    assert json.loads(_deposit(project).read_bytes()) == ["before", "", "after"]


def test_an_argument_is_filled_over_a_held_value_of_the_same_word(project):
    _run(
        project, *_python(LAYS_ITS_ARGUMENTS), "{source}", "{project}",
        named={"source": "held"}, arguments={"source": "given"},
    )

    assert json.loads(_deposit(project).read_bytes()) == ["given", str(project)]


def test_the_deposit_is_the_output_byte_for_byte(project):
    _run(project, *_python(r'import sys; sys.stdout.buffer.write(b"\xff\x00one\r\ntwo")'))

    assert _deposit(project).read_bytes() == b"\xff\x00one\r\ntwo"


def test_standard_error_is_printed_once_and_kept_out_of_the_deposit(project, capsys):
    _run(project, *_python(
        r'import sys; sys.stdout.buffer.write(b"kept"); sys.stderr.buffer.write(b"a bad \xff byte")'
    ))

    assert capsys.readouterr().out.count("a bad \ufffd byte\n") == 1
    assert _deposit(project).read_bytes() == b"kept"


def test_the_step_ends_while_a_child_the_program_left_holds_its_output(project, tmp_path):
    pid_file = tmp_path / "member.pid"

    _run(project, "/bin/sh", "-c", 'sleep 60 & echo $! > "$0"; echo done', str(pid_file))

    pid = asyncio.run(member_pid(pid_file))
    try:
        assert not gone(pid)
        assert _deposit(project).read_bytes() == b"done\n"
    finally:
        if not gone(pid):
            os.kill(pid, signal.SIGKILL)


def test_another_exit_status_halts_with_what_the_program_wrote(project, capsys):
    slicer = project / "tools" / "slicer"
    slicer.parent.mkdir()
    slicer.write_text('#!/bin/sh\necho "half a slice"\necho "no knife" >&2\nexit 3\n')
    slicer.chmod(0o755)

    with pytest.raises(HaltError) as halted:
        _run(project, "tools/slicer", "tidy")

    first, *below = str(halted.value).splitlines()
    assert first == "The program 'slicer' exited with status 3"
    assert "Step 0-cycle/2/1-program: ['tools/slicer', 'tidy']" in below
    assert "half a slice" in below
    assert "no knife" in below
    assert "no knife" not in capsys.readouterr().out
    assert not _deposit(project).exists()


@pytest.mark.parametrize(("outcomes", "written", "ended"), [
    (None, b"found\n", "done"),
    (("found", "no-more"), b"looking\nfound\n", "found"),
    (("found", "no-more"), b"no-more \r\n\n \t\n", "no-more"),
    (("found", "no-more"), b"looking\nfound", "found"),
    (("found", "no-more"), b"\xff\xe2\nfound\n", "found"),
    (("found", "done"), b"found\n", "found"),
    (("found", "done"), b"found\n3 commits\n", "done"),
    (("found", "done"), b"found 3 commits\n", "done"),
    (("found", "done"), b"", "done"),
], ids=[
    "none-declared", "on-the-last-line", "blank-lines-after-it", "no-line-break",
    "not-utf-8-before-it", "beside-a-declared-done", "on-an-earlier-line",
    "beside-other-words", "nothing-written",
])
def test_the_last_line_of_the_output_says_the_outcome(project, outcomes, written, ended):
    code = f"import sys; sys.stdout.buffer.write({written!r})"

    result = _run(project, *_python(code), outcomes=outcomes)

    assert result == StepResult(ended)
    assert _deposit(project).read_bytes() == written


@pytest.mark.parametrize(
    "written", [b"found\n3 commits\n", b"found 3 commits\n", b"", b" \n\n"],
    ids=["on-an-earlier-line", "beside-other-words", "nothing-written", "blank-lines-alone"],
)
def test_an_end_in_no_declared_outcome_halts_with_what_the_program_wrote(
    project, capsys, written,
):
    code = f"import sys; sys.stdout.buffer.write({written!r}); sys.stderr.write('no knife')"

    with pytest.raises(HaltError) as halted:
        _run(project, *_python(code), outcomes=("found", "no-more"))

    message = str(halted.value)
    first, *below = message.splitlines()
    name = Path(sys.executable).name
    assert first == f"The program {name!r} ended in no outcome its step declares"
    assert below[0].startswith("Step 0-cycle/2/1-program: ")
    assert below[1] == "Declared outcomes: ['found', 'no-more']"
    assert message.endswith(f"\nStandard output:\n{written.decode()}\nStandard error:\nno knife")
    assert "no knife" not in capsys.readouterr().out
    assert not _deposit(project).exists()


def test_a_declared_outcome_with_another_exit_status_halts(project):
    code = "import sys; print('found'); sys.exit(3)"

    with pytest.raises(HaltError) as halted:
        _run(project, *_python(code), outcomes=("found", "no-more"))

    assert str(halted.value).splitlines()[0].endswith("exited with status 3")
    assert not _deposit(project).exists()


def test_a_program_that_is_not_there_halts_with_the_system_s_error(project):
    with pytest.raises(HaltError) as halted:
        _run(project, "tools/absent")

    first, *below = str(halted.value).splitlines()
    assert first == "The program 'absent' could not be started"
    assert "Step 0-cycle/2/1-program: ['tools/absent']" in below
    assert "No such file or directory" in below[-1]
    assert not _deposit(project).exists()


def test_a_halt_names_the_program_and_shows_the_words_as_filled(project):
    with pytest.raises(HaltError) as halted:
        _run(project, "tools/{tool}", "{slice}", named={"tool": "absent", "slice": "two words"})

    first, *below = str(halted.value).splitlines()
    assert first == "The program 'absent' could not be started"
    assert "Step 0-cycle/2/1-program: ['tools/absent', 'two words']" in below


def test_a_stop_by_force_prints_standard_error_and_leaves_no_deposit(
    project, tmp_path, monkeypatch, capsys,
):
    # The second press of Ctrl+C, in a run that sends no alert.
    for name, value in (
        ("sigint_presses", 1), ("config", None), ("project_dir", None), ("active_proc", None),
    ):
        monkeypatch.setattr(state, name, value)
    pid_file = tmp_path / "member.pid"
    script = 'echo "half said" >&2; echo out; sleep 60 & echo $! > "$0"; wait'

    with pytest.raises(SystemExit) as stopped:
        with signalled_in_the_wait(signal.SIGINT, _handle_sigint, pid_file):
            _run(project, "/bin/sh", "-c", script, str(pid_file))

    assert stopped.value.code == 1
    assert capsys.readouterr().out.count("half said") == 1
    assert not _deposit(project).exists()
