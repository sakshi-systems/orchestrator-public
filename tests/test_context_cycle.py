"""One head's context cycle over real files: a good snapshot compacts once, a
path through a link names the same file, any other file is refused in one text,
a text that ends in no word does nothing, and nor does a word while a
compaction is under way or one of a head with no entry."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from sakshi.context_cycle import ContextCycle
from sakshi.held_list import HeldEntry, HeldList
from tests.held_fakes import PUT


class Head:
    """A stand-in for the head: it counts the compactions asked of it, records
    what it is told."""

    def __init__(self, *, compacting: bool = False) -> None:
        self.compacting = compacting
        self.compactions = 0
        self.told: list[str] = []

    def compact(self) -> bool:
        self.compactions += 1
        return True

    def tell(self, text: str) -> None:
        self.told.append(text)


def folder_of(tmp_path: Path) -> Path:
    folder = tmp_path / "repo" / ".ai-factory" / "architects" / "someone" / "01"
    folder.mkdir(parents=True)
    return folder


def cycle_of(tmp_path: Path, folder: Path, head: Head) -> ContextCycle:
    """The cycle of a listed head of the folder."""
    entry = HeldEntry(str(folder), "claude", "session-1", "opus", "high", False,
                      PUT)
    entries = HeldList(tmp_path / "heads.json", [entry])
    return ContextCycle(str(folder), head=head, entries=entries)


def written(path: Path, at: float = PUT + 1) -> Path:
    """A file written at the given time."""
    path.write_text("a snapshot", encoding="utf-8")
    os.utime(path, (at, at))
    return path


def refusal_of(folder: Path) -> str:
    return (
        "Not compacted: the path you named is no file of yours that lies in "
        f"{folder} and is newer than the last compaction. Write "
        "your snapshot there, then say it again, on the last line of an "
        "answer and alone on it:\n"
        "COMPACT_READY <absolute path of the snapshot>")


def test_a_good_snapshot_compacts_once(tmp_path: Path):
    folder = folder_of(tmp_path)
    snapshot = written(folder / "snapshot.md")
    head = Head()

    cycle_of(tmp_path, folder, head).said(
        f"The snapshot is written.\nCOMPACT_READY {snapshot}  \n\n")

    assert head.compactions == 1
    assert head.told == []


def test_a_path_through_a_link_to_the_folder_is_good(tmp_path: Path):
    folder = folder_of(tmp_path)
    written(folder / "snapshot.md")
    link = tmp_path / "link"
    link.symlink_to(folder, target_is_directory=True)
    head = Head()

    cycle_of(tmp_path, folder, head).said(
        f"COMPACT_READY {link / 'snapshot.md'}")

    assert head.compactions == 1
    assert head.told == []


def test_a_folder_reached_through_a_link_is_good(tmp_path: Path):
    memory = tmp_path / "memory"
    real = memory / "architects" / "someone" / "01"
    real.mkdir(parents=True)
    repository = tmp_path / "repo"
    repository.mkdir()
    (repository / ".ai-factory").symlink_to(memory, target_is_directory=True)
    folder = repository / ".ai-factory" / "architects" / "someone" / "01"
    snapshot = written(real / "snapshot.md")
    head = Head()

    cycle_of(tmp_path, folder, head).said(f"COMPACT_READY {snapshot}")

    assert head.compactions == 1
    assert head.told == []


def test_a_path_with_a_space_is_read_whole(tmp_path: Path):
    folder = folder_of(tmp_path)
    snapshot = written(folder / "the last snapshot.md")
    head = Head()

    cycle_of(tmp_path, folder, head).said(f"COMPACT_READY {snapshot}")

    assert head.compactions == 1
    assert head.told == []


def under_the_folder(folder: Path) -> str:
    (folder / "below").mkdir()
    return f"COMPACT_READY {written(folder / 'below' / 'snapshot.md')}"


def beside_the_folder(folder: Path) -> str:
    return f"COMPACT_READY {written(folder.parent / 'snapshot.md')}"


def a_directory(folder: Path) -> str:
    directory = folder / "snapshot.md"
    directory.mkdir()
    os.utime(directory, (PUT + 1, PUT + 1))
    return f"COMPACT_READY {directory}"


def a_missing_file(folder: Path) -> str:
    return f"COMPACT_READY {folder / 'snapshot.md'}"


def a_relative_path(folder: Path) -> str:
    written(folder / "snapshot.md")
    return "COMPACT_READY snapshot.md"


def the_token_alone(folder: Path) -> str:
    written(folder / "snapshot.md")
    return "COMPACT_READY"


def as_old_as_since(folder: Path) -> str:
    return f"COMPACT_READY {written(folder / 'snapshot.md', PUT)}"


def a_path_with_a_nul(folder: Path) -> str:
    return f"COMPACT_READY {folder / 'snapshot.md'}\0"


@pytest.mark.parametrize("word", [
    under_the_folder,
    beside_the_folder,
    a_directory,
    a_missing_file,
    a_relative_path,
    the_token_alone,
    as_old_as_since,
    a_path_with_a_nul,
])
def test_any_other_file_is_refused_once(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, word):
    folder = folder_of(tmp_path)
    # So a relative path names a file that is there.
    monkeypatch.chdir(folder)
    head = Head()
    cycle = cycle_of(tmp_path, folder, head)

    cycle.said(word(folder))

    assert head.told == [refusal_of(folder)]
    assert head.compactions == 0


@pytest.mark.parametrize("text", [
    "COMPACT_READY {path}\nand more after it",
    "I will say COMPACT_READY {path}",
    "COMPACT_READYX {path}",
    "",
], ids=["not-the-last-line", "inside-a-line", "letters-joined", "empty"])
def test_a_text_that_ends_in_no_word_does_nothing(tmp_path: Path, text: str):
    folder = folder_of(tmp_path)
    snapshot = written(folder / "snapshot.md")
    head = Head()

    cycle_of(tmp_path, folder, head).said(text.format(path=snapshot))

    assert head.compactions == 0
    assert head.told == []


def test_a_word_during_a_compaction_does_nothing(tmp_path: Path):
    folder = folder_of(tmp_path)
    snapshot = written(folder / "snapshot.md")
    head = Head(compacting=True)
    cycle = cycle_of(tmp_path, folder, head)

    cycle.said(f"COMPACT_READY {snapshot}")
    cycle.said(f"COMPACT_READY {folder / 'missing.md'}")

    assert head.compactions == 0
    assert head.told == []


def test_a_word_of_a_head_not_listed_does_nothing(tmp_path: Path):
    folder = folder_of(tmp_path)
    snapshot = written(folder / "snapshot.md")
    head = Head()
    cycle = ContextCycle(str(folder), head=head, entries=HeldList(
        tmp_path / "heads.json", []))

    cycle.said(f"COMPACT_READY {snapshot}")

    assert head.compactions == 0
    assert head.told == []
