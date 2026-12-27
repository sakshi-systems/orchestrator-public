"""Compaction notices follow the saved level of the held folder."""

import io
import json
import os

import pytest

from foundation import whole_file
from sakshi import compaction_script
from sakshi.script_levels import level_path, read_level, write_level


@pytest.fixture
def state(tmp_path, monkeypatch):
    directory = tmp_path / "state"
    directory.mkdir()
    monkeypatch.setenv("SAKSHI_STATE_DIR", str(directory))
    return directory


@pytest.fixture
def folder(tmp_path):
    return tmp_path / "dépôt" / ".ai-factory/architects/owner/01"


def _run(payload):
    stdout, stderr = io.BytesIO(), io.StringIO()
    status = compaction_script.run(io.BytesIO(payload), stdout.write, stderr)
    return status, stdout.getvalue(), stderr.getvalue()


def _check(folder, **fill):
    return _run(json.dumps({"folder": str(folder), **fill}).encode("utf-8"))


def _notice(folder, percent, used, size):
    return os.fsencode(
        f"Your context is {percent}% full: {used} of {size} tokens. When your work comes to a pause, "
        f"are you ready to compact? Write a snapshot of this conversation into {folder} first. "
        "Then end the answer in which you say you are ready with this as its last line, alone "
        "on it, and Sakshi compacts the session and starts you again:\n"
        "COMPACT_READY <absolute path of the snapshot of this conversation>\n"
    )


def test_only_rises_speak_and_falls_are_saved(folder, state):
    for used, level, speaks in [
        (49, 0, False), (50, 5, True), (59, 5, False), (60, 6, True),
        (90, 9, True), (70, 7, False), (60, 6, False), (70, 7, True),
        (105, 10, True),
    ]:
        output = _notice(folder, used, used, 100) if speaks else b""
        assert _check(folder, context_used=used, context_size=100) == (0, output, "")
        assert read_level(state, "compaction", folder) == level


def test_missing_fill_leaves_the_level_and_zero_resets_it(folder, state):
    write_level(state, "compaction", folder, 7)
    record = level_path(state, "compaction", folder)
    before = record.read_bytes()
    assert _check(folder) == (0, b"", "")
    assert record.read_bytes() == before
    assert _check(folder, context_used=0, context_size=100) == (0, b"", "")
    assert read_level(state, "compaction", folder) == 0


@pytest.mark.parametrize("fill", [
    {"context_used": 50}, {"context_size": 100},
    {"context_used": True, "context_size": 100},
    {"context_used": 50, "context_size": True},
    {"context_used": -1, "context_size": 100},
    {"context_used": 50, "context_size": 0},
    {"context_used": 50, "context_size": -100},
    {"context_used": 50.0, "context_size": 100},
    {"context_used": 50, "context_size": "100"},
    {"context_used": None, "context_size": None},
])
def test_invalid_fill_preserves_the_level(folder, state, fill):
    write_level(state, "compaction", folder, 7)
    status, stdout, stderr = _check(folder, **fill)
    assert (status, stdout) == (1, b"")
    assert "context_" in stderr
    assert read_level(state, "compaction", folder) == 7


@pytest.mark.parametrize("payload", [b"{", b"[]", b"{}", b'{"folder":"relative"}'])
def test_invalid_input_fails(state, payload):
    status, stdout, stderr = _run(payload)
    assert (status, stdout) == (1, b"")
    assert stderr


def test_state_must_be_absolute(folder, monkeypatch):
    monkeypatch.setenv("SAKSHI_STATE_DIR", "relative")
    status, stdout, stderr = _check(folder, context_used=50, context_size=100)
    assert (status, stdout) == (1, b"")
    assert "SAKSHI_STATE_DIR" in stderr


def test_level_uses_folder_spelling_and_its_own_namespace(folder, state, tmp_path):
    folder.mkdir(parents=True)
    repository = folder.parents[3]
    alias = tmp_path / "alias"
    alias.symlink_to(repository, target_is_directory=True)
    held = alias / folder.relative_to(repository)
    write_level(state, "retrospective", held, 8)

    assert _check(held, context_used=101, context_size=200) == (
        0, _notice(held, 50, 101, 200), "",
    )
    assert read_level(state, "compaction", held) == 5
    assert read_level(state, "compaction", folder) == 0
    assert read_level(state, "retrospective", held) == 8


def test_failed_replace_preserves_the_level_and_prints_no_notice(folder, state, monkeypatch):
    write_level(state, "compaction", folder, 5)
    record = level_path(state, "compaction", folder)
    before = record.read_bytes()

    def fail_replace(source, target):
        raise PermissionError("cannot write level")

    monkeypatch.setattr(whole_file.os, "replace", fail_replace)
    status, stdout, stderr = _check(folder, context_used=60, context_size=100)

    assert (status, stdout) == (1, b"")
    assert "cannot write level" in stderr
    assert record.read_bytes() == before
