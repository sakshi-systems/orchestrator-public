"""The measures of prose between two refs: what is counted on a Markdown page,
slopometer being the real tool; the counts and the comparison over blocks and
measurements made by hand, without it; the findings of the style rules and their
density, with a stand-in for the scorer and once over the real one and its model;
and the `measure-prose` command over a repository with no `.ai-factory`."""

from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from orchestrator import measure_prose
from orchestrator.errors import MeasureRefusal
from orchestrator.measure_prose import FileProse, compare, measure, sentence_lengths
from orchestrator.prose_blocks import block_texts
from tests.conftest import git_environment, git_in

REPO = Path(__file__).resolve().parents[1]

BOLD_OPENING = "**The first point stands.** The rest follows here.\n"
WRAPPED = "One sentence runs\nover three lines of the\nsource. Then a second one.\n"
UNSTOPPED_LIST = "- alpha beta gamma\n- delta epsilon\n"
NUMBERED_ITEM = "1. First thing.\n"
HEADING = "## A short heading\n"
VERSION_NUMBER = "The tool is version 1.2.1 and it runs.\n"
TABLE_AND_CODE = "| a | b. |\n|---|----|\n| c | d. |\n\n```\nNot counted. At all.\n```\n"


def _lengths(page: str) -> list[int]:
    return [length for block in block_texts({"page.md": page})["page.md"]
            for length in sentence_lengths(block)]


@pytest.mark.parametrize(("page", "lengths"), [
    pytest.param(BOLD_OPENING, [4, 4], id="bold-sentence"),
    pytest.param(WRAPPED, [9, 4], id="wrapped-paragraph"),
    pytest.param(UNSTOPPED_LIST, [3, 2], id="items-with-no-stop"),
    pytest.param(NUMBERED_ITEM, [2], id="numbered-item"),
    pytest.param(HEADING, [3], id="heading"),
    pytest.param(VERSION_NUMBER, [8], id="version-number"),
    pytest.param(TABLE_AND_CODE, [], id="table-and-code"),
])
def test_the_sentences_of_a_markdown_page(page, lengths):
    assert _lengths(page) == lengths


def test_the_sentences_of_a_whole_page_hold_the_words_the_tool_scores():
    from slopometer.segment import scored_words, segment

    page = "\n".join([BOLD_OPENING, WRAPPED, UNSTOPPED_LIST, NUMBERED_ITEM, HEADING,
                      VERSION_NUMBER, TABLE_AND_CODE])

    assert sum(_lengths(page)) == 39
    assert scored_words(segment(page)) == 39


def test_a_sentence_ends_at_its_mark_behind_closing_marks_and_at_the_end_of_the_block():
    block = 'He said "stop." Then _left…_ Why?! (Yes.) trailing words'

    assert sentence_lengths(block) == [3, 2, 1, 1, 2]
    assert sentence_lengths("") == []


@pytest.fixture
def _a_page_is_one_block(monkeypatch):
    """Every page is taken as one block of prose, so the counts are tried without
    the tool that reads Markdown."""
    monkeypatch.setattr(measure_prose, "block_texts",
                        lambda pages: {name: (page,) for name, page in pages.items()})


def _measured(directory: Path, pages: dict[str, str]) -> dict[str, FileProse]:
    for name, page in pages.items():
        (directory / name).write_text(page, encoding="utf-8")
    return measure(directory, list(pages))


def _sentences(count: int, length: int, stem: str = "word") -> str:
    """`count` sentences of `length` words each, no word twice."""
    return " ".join(
        " ".join(f"{stem}{sentence * length + word}" for word in range(length)) + "."
        for sentence in range(count))


def _values(sentence_length: float | None, sentence_variation: float | None,
            word_variety: float | None) -> dict:
    return {"density": None, "rules": None,
            "sentence_length": sentence_length, "sentence_variation": sentence_variation,
            "word_variety": word_variety}


def _side(words: int, sentence_length: float | None = None,
          sentence_variation: float | None = None, word_variety: float | None = None) -> dict:
    return {"words": words, "measured": sentence_length is not None,
            **_values(sentence_length, sentence_variation, word_variety)}


def _totals(files: int, measured: int, words: int, sentence_length: float | None = None,
            sentence_variation: float | None = None, word_variety: float | None = None) -> dict:
    return {"files": files, "measured": measured, "words": words,
            **_values(sentence_length, sentence_variation, word_variety)}


@pytest.mark.usefixtures("_a_page_is_one_block")
def test_a_surface_is_measured_as_one_text_and_never_as_a_mean_over_its_files(tmp_path):
    measured = _measured(tmp_path, {"long.md": _sentences(2, 75, "слово"),
                                    "short.md": _sentences(30, 5, "слово")})

    totals = compare({}, measured)["totals"]["to"]

    # The mean of the two files' means would be 40, of their variations 0.
    assert totals["sentence_length"] == 300 / 32
    assert totals["sentence_variation"] == pytest.approx(math.sqrt(49 / 15))


@pytest.mark.usefixtures("_a_page_is_one_block")
def test_no_stretch_crosses_from_one_file_into_another(tmp_path):
    words = [f"слово{number}" for number in range(150)]
    measured = _measured(tmp_path, {"a.md": " ".join(words), "b.md": " ".join(reversed(words))})

    totals = compare({}, measured)["totals"]["to"]

    assert totals["measured"] == 2
    assert totals["word_variety"] == 1.0


@pytest.mark.usefixtures("_a_page_is_one_block")
def test_neither_case_nor_the_marks_around_a_word_make_it_a_different_one(tmp_path):
    # Fifty words told three times over, so every stretch holds each of them
    # once: one word stands in two cases and between marks, two words are marks
    # alone, and two differ by their vowel signs.
    told = [f"слово{number}" for number in range(44)]
    told += ["_Альфа_", "«альфа»,", "—", "→", "की", "का"]
    measured = _measured(tmp_path, {"a.md": " ".join(told * 3)})

    assert compare({}, measured)["totals"]["to"]["word_variety"] == 49 / 50


@pytest.mark.usefixtures("_a_page_is_one_block")
def test_one_sentence_alone_does_not_vary(tmp_path):
    measured = _measured(tmp_path, {"a.md": _sentences(1, 150, "слово")})

    assert compare({}, measured)["files"] == [
        {"path": "a.md", "from": None, "to": _side(150, 150.0, 0.0, 1.0)}]


@pytest.mark.usefixtures("_a_page_is_one_block")
def test_a_short_file_is_told_and_goes_into_no_sum_but_the_count_of_files(tmp_path):
    measured = _measured(tmp_path, {"long.md": _sentences(30, 5, "слово"),
                                    "short.md": _sentences(1, 149, "слово")})

    compared = compare(measured, measured)

    totals = _totals(2, 1, 150, 5.0, 0.0, 1.0)
    long, short = _side(150, 5.0, 0.0, 1.0), _side(149)
    assert compared == {
        "totals": {"from": totals, "to": totals},
        "files": [{"path": "long.md", "from": long, "to": long},
                  {"path": "short.md", "from": short, "to": short}],
    }


def test_where_nothing_is_measured_every_value_is_none():
    compared = compare({}, {"short.md": FileProse(12, None)})

    assert compared["totals"] == {"from": _totals(0, 0, 0), "to": _totals(1, 0, 0)}


def _unmeasured(**words: int) -> dict[str, FileProse]:
    return {f"{name}.md": FileProse(count, None) for name, count in words.items()}


def test_the_files_stand_by_the_change_of_their_words_and_the_unchanged_after_them():
    before = _unmeasured(a_same=40, also_grown=100, b_same=40, grown=100, shrunk=300, z_long=500)
    after = _unmeasured(a_same=40, also_grown=130, b_same=40, grown=130, shrunk=200, z_long=500)

    assert [entry["path"] for entry in compare(before, after)["files"]] == [
        "shrunk.md", "also_grown.md", "grown.md", "z_long.md", "a_same.md", "b_same.md"]


def test_a_file_at_one_ref_alone_changed_from_nothing_and_has_none_at_the_other():
    before = _unmeasured(gone=20, kept=50)
    after = _unmeasured(kept=60, new=8)

    assert compare(before, after)["files"] == [
        {"path": "gone.md", "from": _side(20), "to": None},
        {"path": "kept.md", "from": _side(50), "to": _side(60)},
        {"path": "new.md", "from": None, "to": _side(8)},
    ]


class _Scorer:
    """Stands in for the tool's scorer: the findings of each page are held under
    its text, each as its rule and weight, and the texts it is given are
    recorded."""

    def __init__(self) -> None:
        self.findings: dict[str, list[tuple[str, float]]] = {}
        self.scored: list[str] = []

    def score_text(self, text: str) -> SimpleNamespace:
        self.scored.append(text)
        return SimpleNamespace(findings=[SimpleNamespace(rule=rule, weight=weight)
                                         for rule, weight in self.findings.get(text, [])])


@pytest.fixture
def scorer(monkeypatch):
    stand_in = _Scorer()
    monkeypatch.setitem(sys.modules, "slopometer.score", stand_in)
    return stand_in


@pytest.mark.usefixtures("_a_page_is_one_block")
def test_a_surfaces_density_comes_from_the_weights_of_its_files(tmp_path, scorer):
    first, second = _sentences(30, 5, "first"), _sentences(60, 5, "second")
    scorer.findings = {first: [("banned", 1)], second: [("banned", 1)]}

    compared = compare({}, _measured(tmp_path, {"a.md": first, "b.md": second}))

    # The files' densities rounded, 0.7 and 0.3, would give 0.5 as a mean and
    # 0.433 weighted by words.
    assert compared["totals"]["to"]["density"] == 100 * 2 / 450
    assert {entry["path"]: entry["to"]["density"] for entry in compared["files"]} == {
        "a.md": 100 / 150, "b.md": 100 / 300}


@pytest.mark.usefixtures("_a_page_is_one_block")
def test_a_finding_of_no_weight_is_counted_and_the_rules_stand_by_their_counts(tmp_path, scorer):
    page = _sentences(30, 5)
    scorer.findings = {page: [("hedges", 2), ("passive", 0), ("passive", 0), ("banned", 4)]}

    totals = compare({}, _measured(tmp_path, {"a.md": page}))["totals"]["to"]

    assert list(totals["rules"]) == ["passive", "banned", "hedges"]
    assert totals["rules"] == {"passive": 2000 / 150, "banned": 1000 / 150, "hedges": 1000 / 150}
    assert totals["density"] == 100 * 6 / 150


@pytest.mark.usefixtures("_a_page_is_one_block")
def test_a_rule_that_found_at_one_ref_alone_stands_in_that_side_alone(tmp_path, scorer):
    old, new = _sentences(30, 5, "old"), _sentences(30, 5, "new")
    scorer.findings = {old: [("banned", 4)], new: [("hedges", 2)]}
    directories = tmp_path / "from", tmp_path / "to"
    for directory in directories:
        directory.mkdir()

    before, after = (_measured(directory, {"a.md": page})
                     for directory, page in zip(directories, (old, new)))
    compared = compare(before, after)

    assert compared["totals"]["from"]["rules"] == {"banned": 1000 / 150}
    assert compared["totals"]["to"]["rules"] == {"hedges": 1000 / 150}


@pytest.mark.usefixtures("_a_page_is_one_block")
def test_a_short_english_file_is_not_scored(tmp_path, scorer):
    long, short = _sentences(30, 5, "long"), _sentences(1, 149, "short")

    measured = _measured(tmp_path, {"long.md": long, "short.md": short})

    assert scorer.scored == [long]
    sides = {entry["path"]: entry["to"] for entry in compare({}, measured)["files"]}
    assert (sides["short.md"]["density"], sides["short.md"]["rules"]) == (None, None)
    # A text that was scored and has no finding is not one that was not.
    assert (sides["long.md"]["density"], sides["long.md"]["rules"]) == (0.0, {})


@pytest.mark.usefixtures("_a_page_is_one_block")
def test_a_long_cyrillic_page_is_not_scored(tmp_path, scorer):
    measured = _measured(tmp_path, {"a.md": _sentences(30, 5, "слово")})

    compared = compare({}, measured)

    assert scorer.scored == []
    totals, side = compared["totals"]["to"], compared["files"][0]["to"]
    assert (totals["density"], totals["rules"]) == (None, None)
    assert (side["density"], side["rules"]) == (None, None)


@pytest.mark.usefixtures("_a_page_is_one_block")
def test_a_mixed_surfaces_density_and_rules_are_those_of_its_scored_files(tmp_path, scorer):
    cyrillic, latin = _sentences(30, 5, "слово"), _sentences(20, 10)
    scorer.findings = {latin: [("banned", 4)]}

    compared = compare({}, _measured(tmp_path, {"a.md": cyrillic, "b.md": latin}))

    assert scorer.scored == [latin]
    totals = compared["totals"]["to"]
    sides = {entry["path"]: entry["to"] for entry in compared["files"]}
    assert totals["density"] == sides["b.md"]["density"] == 100 * 4 / 200
    assert totals["rules"] == sides["b.md"]["rules"] == {"banned": 1000 / 200}
    assert totals["density"] != 100 * 4 / 350
    assert totals["sentence_length"] == 350 / 50
    assert (sides["a.md"]["density"], sides["a.md"]["rules"]) == (None, None)


def test_the_letters_of_a_pages_code_do_not_make_it_latin(tmp_path, scorer):
    code = "print(value)\n" * 200
    page = f"{_sentences(30, 5, 'слово')}\n\n```\n{code}```\n"

    measured = _measured(tmp_path, {"a.md": page})

    assert scorer.scored == []
    side = compare({}, measured)["files"][0]["to"]
    assert (side["words"], side["measured"]) == (150, True)
    assert (side["density"], side["rules"]) == (None, None)


@pytest.mark.usefixtures("_a_page_is_one_block")
@pytest.mark.parametrize("pages", [
    pytest.param({"long.md": _sentences(30, 5)}, id="a-long-page"),
    pytest.param({"long.md": _sentences(30, 5, "слово")}, id="a-long-cyrillic-page-alone"),
    pytest.param({}, id="no-page"),
])
def test_a_missing_model_is_refused_in_one_line(tmp_path, scorer, monkeypatch, pages):
    monkeypatch.setitem(sys.modules, "en_core_web_md", None)

    with pytest.raises(MeasureRefusal) as refused:
        _measured(tmp_path, pages)

    message = str(refused.value)
    assert message.splitlines() == [message]
    assert "en_core_web_md" in message
    assert "measures" in message
    assert scorer.scored == []


ENGLISH_PAGE = """# How the garden is kept

The garden behind the old house is kept by two neighbours who share the work
between them. One of them waters the beds in the morning, before the sun gets
high, and the other comes in the evening to pull the weeds. They write down
what they did in a small notebook that hangs by the door of the shed.

In spring they plant beans, peas and lettuce along the southern wall, where the
soil warms first. Tomatoes follow in May, once the nights stay mild. The herbs
grow in clay pots near the kitchen window, so that anyone who cooks can reach
them without putting on boots.

The notebook holds a comprehensive list of what was sown and when. Each line
names the plant, the bed and the day. A reader who joins them next year can see
which seeds came up well and which ones failed.

## When something goes wrong

Slugs eat the young lettuce after a week of rain. The neighbours set boards on
the ground overnight and collect the slugs from under them at dawn. If the
beans turn yellow, they check the drainage first and add compost afterwards.
Frost is rare after April, but they keep old sheets ready all the same.
"""


def test_the_tool_itself_finds_a_banned_word_on_an_english_page(tmp_path):
    measured = _measured(tmp_path, {"page.md": ENGLISH_PAGE})

    side = compare({}, measured)["files"][0]["to"]
    assert "banned" in side["rules"]
    assert side["density"] > 0


def _commit(repository: Path, files: dict[str, str], message: str) -> str:
    for name, content in files.items():
        path = repository / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    git_in(repository, "add", "-A")
    git_in(repository, "commit", "-q", "-m", message)
    return git_in(repository, "rev-parse", "HEAD").strip()


def _project(tmp_path: Path) -> tuple[Path, str, str]:
    """A repository with no `.ai-factory` and two commits, between which its long
    Russian page was rewritten."""
    repository = tmp_path / "project"
    repository.mkdir()
    git_in(repository, "init", "-q", "-b", "main", ".")
    first = _commit(repository, {
        "docs/long.md": _sentences(30, 5, "слово") + "\n",
        "docs/short.md": "Короткая страница.\n",
        "docs/tool.py": "# Это не проза.\nprint(1)\n",
    }, "the base")
    second = _commit(repository, {"docs/long.md": _sentences(20, 10, "слово") + "\n"},
                     "the change")
    return repository, first, second


def _measure_prose(repository: Path, from_ref: str, to_ref: str,
                   *paths: str) -> subprocess.CompletedProcess[bytes]:
    """Run `measure-prose` as a client runs it, with git's configuration files
    silenced."""
    return subprocess.run(
        [sys.executable, "-m", "orchestrator.main", "measure-prose", "--project-dir",
         str(repository), "--from", from_ref, "--to", to_ref, *paths],
        cwd=REPO, env=git_environment(), capture_output=True,
    )


def _printed(expected: dict) -> bytes:
    return (json.dumps(expected, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def test_the_command_prints_both_measurements(tmp_path):
    repository, first, second = _project(tmp_path)

    result = _measure_prose(repository, first, second, "docs")

    assert result.returncode == 0, result.stderr.decode("utf-8")
    short = _side(2)
    assert result.stdout == _printed({
        "version": 1,
        "from": first,
        "to": second,
        "paths": ["docs"],
        "totals": {"from": _totals(2, 1, 150, 5.0, 0.0, 1.0),
                   "to": _totals(2, 1, 200, 10.0, 0.0, 1.0)},
        "files": [
            {"path": "docs/long.md",
             "from": _side(150, 5.0, 0.0, 1.0), "to": _side(200, 10.0, 0.0, 1.0)},
            {"path": "docs/short.md", "from": short, "to": short},
        ],
    })


def test_a_held_path_with_no_markdown_gives_no_file(tmp_path):
    repository, first, second = _project(tmp_path)

    result = _measure_prose(repository, first, second, "docs/tool.py")

    assert result.returncode == 0, result.stderr.decode("utf-8")
    nothing = _totals(0, 0, 0)
    assert result.stdout == _printed({
        "version": 1,
        "from": first,
        "to": second,
        "paths": ["docs/tool.py"],
        "totals": {"from": nothing, "to": nothing},
        "files": [],
    })


def test_a_missing_tool_is_refused_in_one_line(tmp_path, monkeypatch):
    # The submodule too: an earlier import would otherwise still be found.
    monkeypatch.setitem(sys.modules, "slopometer", None)
    monkeypatch.setitem(sys.modules, "slopometer.segment", None)

    with pytest.raises(MeasureRefusal) as refused:
        measure(tmp_path, [])

    message = str(refused.value)
    assert message.splitlines() == [message]
    assert "slopometer" in message
    assert "measures" in message
