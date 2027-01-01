"""The reader of Codex's queue, over a real SQLite file: the waiting letters
come back with their sessions, Codex's home is ``CODEX_HOME`` or ``.codex`` of
the home, as an absolute path, a home whose path has the characters of a URI
in it is read from the right file, and a file that is not there is a fault and is
not made."""

from __future__ import annotations

import contextlib
import sqlite3
from pathlib import Path

import pytest

from sakshi.codex_queue import CodexQueue, codex_home
from sakshi.held_runtime import WaitingLetter


def _lay_queue(home: Path, *letters: tuple[str, str]) -> None:
    """Lay a queue with Codex's columns under ``home``, each letter given as its
    id and its session."""
    home.mkdir(parents=True, exist_ok=True)
    with contextlib.closing(
            sqlite3.connect(home / "queue_1.sqlite")) as connection:
        connection.execute(
            "CREATE TABLE queued_items (id TEXT, thread_id TEXT, "
            "payload_json TEXT, queue_order INTEGER, created_at_ms INTEGER, "
            "updated_at_ms INTEGER)")
        connection.executemany(
            "INSERT INTO queued_items VALUES (?, ?, '{}', 1, 2, 3)", letters)
        connection.commit()


def test_the_letters_come_back_with_their_sessions(tmp_path: Path):
    _lay_queue(tmp_path, ("letter-1", "session-1"), ("letter-2", "session-2"))

    assert sorted(CodexQueue(tmp_path).read()) == [
        WaitingLetter("letter-1", "session-1"),
        WaitingLetter("letter-2", "session-2")]


def test_codex_home_is_the_variable_where_it_is_set(tmp_path: Path):
    named = tmp_path / "named"

    assert codex_home({"CODEX_HOME": str(named)}, tmp_path) == named
    assert codex_home({"CODEX_HOME": "codex"}, tmp_path) == Path.cwd() / "codex"


@pytest.mark.parametrize("environment", [{}, {"CODEX_HOME": ""}],
                         ids=["absent", "empty"])
def test_codex_home_is_in_the_home_without_the_variable(
        tmp_path: Path, environment: dict[str, str]):
    assert codex_home(environment, tmp_path) == tmp_path / ".codex"


def test_a_home_with_the_characters_of_a_uri_is_read_from_its_own_file(
        tmp_path: Path):
    home = tmp_path / "a#b?c%20d"
    _lay_queue(home, ("letter-1", "session-1"))

    assert CodexQueue(home).read() == [
        WaitingLetter("letter-1", "session-1")]


def test_a_queue_that_is_not_there_fails_the_read_and_is_not_made(
        tmp_path: Path):
    with pytest.raises(sqlite3.OperationalError):
        CodexQueue(tmp_path).read()

    assert list(tmp_path.iterdir()) == []
