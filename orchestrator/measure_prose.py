"""The prose of a project's Markdown files at two refs: each file's words, the
findings of the style rules and their density for a file that is not Cyrillic,
the mean length of its sentences and how much it varies, and the variety of its
words, for each file and over all of them as one text.

Each ref's files are laid by the frame the measures share and are measured
here. The comparison of the two measurements reads no file and calls no tool.
The behaviour is docs/shared-services/measures.md; the values are in
docs/shared-services/reference/measures.md.
"""

from __future__ import annotations

import statistics
import unicodedata
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

from .measures import measure_between
from .prose_blocks import ProseFinding, block_texts, page_findings
from .run_data import _print_object

# The two define the measure and are no settings: the fewest words of a measured
# file, and the words of one stretch of the word variety.
_MEASURED_WORDS = 150
_STRETCH_WORDS = 50

# What may stand between a sentence's mark and the space after it: quotes,
# brackets and the marks of emphasis and of code.
_CLOSING_MARKS = "\"'”’“‘»«›‹)]}*_~`"
_SENTENCE_ENDS = (".", "!", "?", "…")


class ProseParts(NamedTuple):
    """What the values of a measured file are taken from."""

    sentences: tuple[int, ...]
    stretches: int
    # The counts of different words of all the stretches, added up.
    different: int
    # None for a Cyrillic file, which the style rules do not know.
    findings: tuple[ProseFinding, ...] | None = None


class FileProse(NamedTuple):
    words: int
    # None for a file too short to measure.
    parts: ProseParts | None

    @property
    def measured(self) -> bool:
        return self.parts is not None


def sentence_lengths(block: str) -> list[int]:
    """The words of each sentence of one block's text. A sentence ends at its
    mark and at the end of the block."""
    lengths: list[int] = []
    length = 0
    for word in block.split():
        length += 1
        if word.rstrip(_CLOSING_MARKS).endswith(_SENTENCE_ENDS):
            lengths.append(length)
            length = 0
    if length:
        lengths.append(length)
    return lengths


def _stretches(words: Sequence[str]) -> tuple[int, int]:
    """How many stretches of consecutive words there are, each beginning one word
    after the one before, and the sum over them of the count of different
    words."""
    window: Counter[str] = Counter()
    stretches = different = 0
    for index, word in enumerate(words):
        window[word] += 1
        if index >= _STRETCH_WORDS:
            leaving = words[index - _STRETCH_WORDS]
            window[leaving] -= 1
            # The window's size is the count of different words.
            if not window[leaving]:
                del window[leaving]
        if index >= _STRETCH_WORDS - 1:
            stretches += 1
            different += len(window)
    return stretches, different


def _compared(word: str) -> str:
    """The word as two are compared, in small letters and from its first letter
    or digit to its last: neither case nor the marks around it make it a
    different one. A word of marks alone stands as it is."""
    lowered = word.lower()
    kept = [index for index, char in enumerate(lowered) if char.isalnum()]
    if not kept:
        return lowered
    end = kept[-1] + 1
    # A combining sign, a vowel sign for one, is a part of the letter it follows.
    while end < len(lowered) and unicodedata.category(lowered[end]).startswith("M"):
        end += 1
    return lowered[kept[0]:end]


def _is_cyrillic(blocks: Sequence[str]) -> bool:
    """Whether more than half of the letters of a page's prose are Cyrillic; a
    page with no letter is not."""
    letters = [char for block in blocks for char in block if char.isalpha()]
    cyrillic = sum(unicodedata.name(char, "").startswith("CYRILLIC") for char in letters)
    return 2 * cyrillic > len(letters)


def _file_prose(blocks: Sequence[str]) -> FileProse:
    sentences = tuple(length for block in blocks for length in sentence_lengths(block))
    words = sum(sentences)
    if words < _MEASURED_WORDS:
        return FileProse(words, None)
    stretches, different = _stretches([_compared(word) for block in blocks
                                       for word in block.split()])
    return FileProse(words, ProseParts(sentences, stretches, different))


def measure(directory: Path, names: Sequence[str]) -> dict[str, FileProse]:
    """The measurement of one ref's files laid in `directory`: that of each
    Markdown file, by its path. A Cyrillic file has no findings."""
    pages = {name: (directory / name).read_text(encoding="utf-8", errors="replace")
             for name in names if name.endswith(".md")}
    # Also with no page, so that a missing tool is refused.
    blocks = block_texts(pages)
    files = {name: _file_prose(texts) for name, texts in blocks.items()}
    # The letters are those of the blocks, so that a page's code does not count.
    # Asked also with no file to score, so that a missing model is refused.
    findings = page_findings({name: pages[name] for name, file in files.items()
                              if file.measured and not _is_cyrillic(blocks[name])})
    for name, found in findings.items():
        files[name] = files[name]._replace(parts=files[name].parts._replace(findings=found))
    return files


def _values(parts: Sequence[ProseParts]) -> dict[str, float | dict[str, float] | None]:
    """The values over the measured files of `parts`, taken as one text; one
    file's are those over its parts alone. The density and the rules are over
    the files that were scored."""
    if not parts:
        return dict.fromkeys(("density", "rules", "sentence_length", "sentence_variation",
                              "word_variety"))
    lengths = [length for file in parts for length in file.sentences]
    words = sum(lengths)
    mean = words / len(lengths)
    density = rules = None
    scored = [file for file in parts if file.findings is not None]
    if scored:
        findings = [finding for file in scored for finding in file.findings]
        scored_words = sum(length for file in scored for length in file.sentences)
        density = 100 * sum(finding.weight for finding in findings) / scored_words
        counts = Counter(finding.rule for finding in findings)
        rules = {rule: 1000 * count / scored_words
                 for rule, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))}
    return {
        "density": density,
        "rules": rules,
        "sentence_length": mean,
        "sentence_variation": statistics.pstdev(lengths) / mean,
        "word_variety": (sum(file.different for file in parts)
                         / (_STRETCH_WORDS * sum(file.stretches for file in parts))),
    }


def compare(before: Mapping[str, FileProse], after: Mapping[str, FileProse]) -> dict:
    """What two measurements hold: `totals` and `files`, the files ordered by
    the size of the change of their words."""
    return {
        "totals": {"from": _totals(before), "to": _totals(after)},
        "files": _files(before, after),
    }


def _totals(files: Mapping[str, FileProse]) -> dict[str, int | float | dict[str, float] | None]:
    measured = [file for file in files.values() if file.measured]
    return {
        "files": len(files),
        "measured": len(measured),
        "words": sum(file.words for file in measured),
        **_values([file.parts for file in measured]),
    }


def _files(before: Mapping[str, FileProse], after: Mapping[str, FileProse]) -> list[dict]:
    """Every file of either side, those whose count of words changed first and
    the rest by their words, the longest first."""

    def order(path: str) -> tuple[int, int, str]:
        old = before[path].words if path in before else 0
        new = after[path].words if path in after else 0
        change = new - old
        return -abs(change), -new if change == 0 else 0, path

    return [{"path": path, "from": _file_side(before.get(path)), "to": _file_side(after.get(path))}
            for path in sorted(before.keys() | after.keys(), key=order)]


def _file_side(file: FileProse | None) -> dict | None:
    if file is None:
        return None
    return {"words": file.words, "measured": file.measured,
            **_values([file.parts] if file.measured else [])}


def prose_object(project_dir: Path, *, from_ref: str, to_ref: str,
                 paths: Sequence[str]) -> dict:
    """The measurements of the prose under `paths` at both refs and what differs
    between them."""
    head, before, after = measure_between(project_dir, from_ref=from_ref, to_ref=to_ref,
                                          paths=paths, measure=measure)
    return {**head, **compare(before, after)}


def measure_prose(project_dir: Path, *, from_ref: str, to_ref: str,
                  paths: Sequence[str]) -> None:
    """The `measure-prose` command: print the object `prose_object` builds."""
    _print_object(prose_object(project_dir, from_ref=from_ref, to_ref=to_ref, paths=paths))
