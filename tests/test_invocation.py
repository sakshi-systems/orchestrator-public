"""The word `status` gives on how an invocation stands."""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import sys

import pytest

from orchestrator import launcher


INVOCATION = "22222222-2222-4222-8222-222222222222"
OTHER = "11111111-1111-4111-8111-111111111111"


def status(monkeypatch, root, invocation_id=INVOCATION):
    monkeypatch.setattr(sys, "argv", [
        "orchestrator-launch", "status", invocation_id, "--evidence-root", str(root),
    ])
    launcher.cli()


def proof(outcome, invocation_id=INVOCATION):
    return json.dumps({"invocation_id": invocation_id, "outcome": outcome})


def invocation_directory(root, written=None):
    directory = root / INVOCATION
    directory.mkdir(parents=True)
    if written is not None:
        (directory / "completion.json").write_text(written, encoding="utf-8")
    return directory


@contextlib.contextmanager
def locked(directory, operation):
    """Hold a lock of `operation`'s kind on `directory` by an open file of the
    caller's own."""
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        fcntl.flock(descriptor, operation | fcntl.LOCK_NB)
        yield
    finally:
        os.close(descriptor)


@pytest.mark.parametrize("word", ["SUCCESS", "ESCALATION", "FAIL"])
def test_an_ended_run_says_what_its_proof_says(monkeypatch, tmp_path, capsys, word):
    invocation_directory(tmp_path, proof(word))

    status(monkeypatch, tmp_path)

    assert capsys.readouterr().out == f"{word}\n"


@pytest.mark.parametrize("written", [None, "not JSON", proof("SUCCESS", OTHER)],
                         ids=["missing", "malformed", "another-id"])
def test_an_ended_run_without_a_usable_proof_is_a_failure(monkeypatch, tmp_path, capsys, written):
    invocation_directory(tmp_path, written)

    status(monkeypatch, tmp_path)

    assert capsys.readouterr().out == "FAIL\n"


def test_a_held_directory_is_running_whatever_its_proof_says(monkeypatch, tmp_path, capsys):
    directory = invocation_directory(tmp_path, proof("SUCCESS"))

    with locked(directory, fcntl.LOCK_EX):
        status(monkeypatch, tmp_path)

    assert capsys.readouterr().out == "RUNNING\n"


def test_another_who_asks_at_the_same_moment_is_not_a_run(monkeypatch, tmp_path, capsys):
    directory = invocation_directory(tmp_path, proof("SUCCESS"))

    with locked(directory, fcntl.LOCK_SH):
        status(monkeypatch, tmp_path)

    assert capsys.readouterr().out == "SUCCESS\n"


def test_an_id_the_root_does_not_hold_is_unknown(monkeypatch, tmp_path, capsys):
    status(monkeypatch, tmp_path)

    assert capsys.readouterr().out == "UNKNOWN\n"


def test_a_root_that_does_not_exist_is_unknown_and_is_not_made(monkeypatch, tmp_path, capsys):
    root = tmp_path / "absent"

    status(monkeypatch, root)

    assert capsys.readouterr().out == "UNKNOWN\n"
    assert not root.exists()


def test_a_root_that_cannot_be_read_is_one_line_and_status_1(monkeypatch, tmp_path, capsys):
    root = tmp_path / "a-file"
    root.write_text("not a directory", encoding="utf-8")

    with pytest.raises(SystemExit) as stopped:
        status(monkeypatch, root)

    assert stopped.value.code == 1
    captured = capsys.readouterr()
    assert len(captured.err.splitlines()) == 1
    assert captured.out == ""


def test_an_id_not_in_its_form_is_an_argument_error(monkeypatch, tmp_path):
    with pytest.raises(SystemExit) as stopped:
        status(monkeypatch, tmp_path, INVOCATION.replace("-", ""))

    assert stopped.value.code == 2
