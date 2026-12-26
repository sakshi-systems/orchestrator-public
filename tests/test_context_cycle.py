"""One head's context cycle over real files: a good snapshot compacts once, a
path through a link names the same file, any other file is refused in one text,
a text that ends in no word does nothing, and nor does a word while a
compaction is under way or one of a head with no entry.

A fill asks for one notice at half of the window and one at each further tenth,
below a half the notices begin anew, and a head with no entry is asked
nothing."""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

import pytest

from sakshi.agent_session import ContextFill
from sakshi.context_cycle import ContextCycle
from sakshi.held_list import HeldEntry, HeldList
from tests.held_fakes import PUT, WALL


class Head:
    """A stand-in for the head: it counts the compactions asked of it, records
    what it is told and asked, and writes each share over its entry as the head
    does."""

    def __init__(self, *, compacting: bool = False) -> None:
        self.compacting = compacting
        self.compactions = 0
        self.told: list[str] = []
        self.asked: list[tuple[str, float]] = []
        self.begun_anew = 0
        #: The list and the folder whose entry takes each share.
        self.entries: HeldList | None = None
        self.folder: str | None = None

    def ask(self, text: str, share: float) -> None:
        self.asked.append((text, share))
        self._write_share(share)

    def begin_notices_anew(self) -> None:
        self.begun_anew += 1
        self._write_share(None)

    def _write_share(self, share: float | None) -> None:
        entry = self.entries.get(self.folder)
        self.entries.put(replace(entry, share=share))

    def compact(self) -> bool:
        self.compactions += 1
        return True

    def tell(self, text: str) -> None:
        self.told.append(text)


def folder_of(tmp_path: Path) -> Path:
    folder = tmp_path / "repo" / ".ai-factory" / "architects" / "someone" / "01"
    folder.mkdir(parents=True)
    return folder


def cycle_of(tmp_path: Path, folder: Path, head: Head,
             share: float | None = None) -> ContextCycle:
    """The cycle of a listed head of the folder."""
    entry = HeldEntry(str(folder), "claude", "session-1", "opus", "high", False,
                      PUT, share, WALL)
    entries = HeldList(tmp_path / "heads.json", [entry])
    head.entries, head.folder = entries, str(folder)
    return ContextCycle(str(folder), head=head, entries=entries)


def written(path: Path, at: float = PUT + 1) -> Path:
    """A file written at the given time."""
    path.write_text("a snapshot", encoding="utf-8")
    os.utime(path, (at, at))
    return path


def refusal_of(folder: Path) -> str:
    return (
        "Not compacted: the path you named is no file of yours that lies in "
        f"{folder} and is newer than the last notice or compaction. Write "
        "your snapshot there, then say it again, on the last line of an "
        "answer and alone on it:\n"
        "COMPACT_READY <absolute path of the snapshot>")


def notice_of(folder: Path, percent: int, used: int, size: int) -> str:
    return (
        f"Your context is {percent}% full: {used} of {size} tokens. When your "
        "work comes to a pause, are you ready to compact? Write your snapshot "
        f"into {folder} first, after this message. Then end any answer with "
        "this as its last line, alone on it, and Sakshi compacts the session "
        "and starts you again:\n"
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


def test_a_notice_is_asked_at_half_and_at_each_further_tenth(tmp_path: Path):
    folder = folder_of(tmp_path)
    head = Head()
    cycle = cycle_of(tmp_path, folder, head)

    cycle.filled(ContextFill(98_000, 200_000))
    assert head.asked == []

    cycle.filled(ContextFill(100_000, 200_000))
    half = (notice_of(folder, 50, 100_000, 200_000), 0.5)
    assert head.asked == [half]

    cycle.filled(ContextFill(118_000, 200_000))
    assert head.asked == [half]

    cycle.filled(ContextFill(120_000, 200_000))
    sixth = (notice_of(folder, 60, 120_000, 200_000), 0.6)
    assert head.asked == [half, sixth]

    cycle.filled(ContextFill(120_000, 200_000))
    assert head.asked == [half, sixth]
    assert head.begun_anew == 0


def test_a_fill_that_jumps_tenths_asks_one_notice(tmp_path: Path):
    folder = folder_of(tmp_path)
    head = Head()
    cycle = cycle_of(tmp_path, folder, head)

    cycle.filled(ContextFill(90_000, 200_000))
    cycle.filled(ContextFill(144_000, 200_000))

    assert head.asked == [(notice_of(folder, 72, 144_000, 200_000), 0.7)]


def test_a_fill_below_a_half_begins_the_notices_anew(tmp_path: Path):
    folder = folder_of(tmp_path)
    head = Head()
    cycle = cycle_of(tmp_path, folder, head, share=0.7)

    cycle.filled(ContextFill(90_000, 200_000))

    assert head.begun_anew == 1
    assert head.entries.get(str(folder)).share is None
    assert head.asked == []

    cycle.filled(ContextFill(100_000, 200_000))

    assert head.asked == [(notice_of(folder, 50, 100_000, 200_000), 0.5)]


def test_a_fill_of_a_head_not_listed_asks_nothing(tmp_path: Path):
    folder = folder_of(tmp_path)
    head = Head()
    cycle = ContextCycle(str(folder), head=head, entries=HeldList(
        tmp_path / "heads.json", []))

    cycle.filled(ContextFill(100_000, 200_000))
    cycle.filled(ContextFill(90_000, 200_000))

    assert head.asked == []
    assert head.begun_anew == 0
    assert not (tmp_path / "heads.json").exists()
