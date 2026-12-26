"""The measures of code between two refs: the comparison over measurements made
by hand, the `measure-code` command over a repository with no `.ai-factory`, and
the measurement of laid files, lizard being the real tool and jscpd a
stand-in."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from orchestrator.code_copies import CodeCopies, CodeCopy, Place
from orchestrator.code_functions import CodeFunction
from orchestrator.errors import MeasureRefusal
from orchestrator.measure_code import FileMeasure, Measurement, compare, measure
from tests.conftest import EMPTY_COPIES_REPORT, git_environment, git_in, jscpd_stand_in

REPO = Path(__file__).resolve().parents[1]


def _function(name: str, line: int, length: int = 3, complexity: int = 1,
              parameters: int = 0) -> CodeFunction:
    return CodeFunction(name, line, length, complexity, parameters)


def _file(*functions: CodeFunction, lines: int = 50) -> FileMeasure:
    return FileMeasure(lines, functions)


def _measurement(files: dict[str, FileMeasure], copies: tuple[CodeCopy, ...] = (),
                 copied_lines: int = 0) -> Measurement:
    return Measurement(files, CodeCopies(copied_lines, copies))


def _side(length: int = 3, complexity: int = 1, parameters: int = 0) -> dict:
    return {"length": length, "complexity": complexity, "parameters": parameters}


def _entry(path: str, name: str, old: dict | None, new: dict | None) -> dict:
    return {"path": path, "name": name, "from": old, "to": new}


def test_a_namesake_put_in_above_two_others_leaves_those_two_unlisted():
    before = {"a.py": _file(_function("__init__", 5, length=3), _function("__init__", 20, length=5))}
    after = {"a.py": _file(_function("__init__", 2, length=2), _function("__init__", 9, length=3),
                           _function("__init__", 24, length=5))}

    compared = compare(_measurement(before), _measurement(after))
    assert compared["functions"] == [_entry("a.py", "__init__", None, _side(2))]


def test_of_three_namesakes_one_is_gone():
    before = {"a.py": _file(_function("run", 1, length=2), _function("run", 10, length=4),
                            _function("run", 20, length=6))}
    after = {"a.py": _file(_function("run", 1, length=2), _function("run", 14, length=6))}

    compared = compare(_measurement(before), _measurement(after))
    assert compared["functions"] == [_entry("a.py", "run", _side(4), None)]


def test_one_of_two_namesakes_changed():
    before = {"a.py": _file(_function("run", 1, length=2), _function("run", 10, length=4))}
    after = {"a.py": _file(_function("run", 1, length=2), _function("run", 10, length=7))}

    compared = compare(_measurement(before), _measurement(after))
    assert compared["functions"] == [_entry("a.py", "run", _side(4), _side(7))]


def test_equal_functions_that_only_moved_are_not_listed():
    before = {"a.py": _file(_function("first", 1, length=3), _function("second", 10, length=5))}
    after = {"a.py": _file(_function("second", 1, length=5), _function("first", 30, length=3))}

    assert compare(_measurement(before), _measurement(after))["functions"] == []


def test_a_change_of_parameters_alone_is_listed():
    before = {"a.py": _file(_function("run", 1, parameters=1))}
    after = {"a.py": _file(_function("run", 1, parameters=2))}

    assert compare(_measurement(before), _measurement(after))["functions"] == [
        _entry("a.py", "run", _side(parameters=1), _side(parameters=2))]


def test_a_function_that_shrank_by_more_stands_above_one_that_grew_by_less():
    before = {"a.py": _file(_function("grown", 1, length=5), _function("shrunk", 30, length=20))}
    after = {"a.py": _file(_function("grown", 1, length=9), _function("shrunk", 30, length=10))}

    compared = compare(_measurement(before), _measurement(after))
    assert [entry["name"] for entry in compared["functions"]] == ["shrunk", "grown"]


def test_a_function_renamed_in_place_is_one_gone_and_one_new_in_the_order_of_their_names():
    # The old name sorts first on some lines and the new one on others.
    renames = [(1, "a1", "z1"), (10, "z2", "a2"), (20, "b3", "c3"), (30, "c4", "b4"),
               (40, "a5", "z5"), (50, "z6", "a6")]
    before = {"a.py": _file(*(_function(old, line) for line, old, _ in renames))}
    after = {"a.py": _file(*(_function(new, line) for line, _, new in renames))}

    expected = []
    for _, old, new in renames:
        pair = [_entry("a.py", old, _side(), None), _entry("a.py", new, None, _side())]
        expected.extend(sorted(pair, key=lambda entry: entry["name"]))
    assert compare(_measurement(before), _measurement(after))["functions"] == expected


def test_the_files_stand_by_the_change_of_their_lines_and_the_unchanged_after_them():
    before = {
        "a_short.py": _file(lines=3),
        "also_grew.py": _file(lines=5),
        "grew.py": _file(lines=10),
        "shrank.py": _file(lines=50),
        "z_long.py": _file(lines=100),
    }
    after = {
        "a_short.py": _file(lines=3),
        "also_grew.py": _file(lines=15),
        "grew.py": _file(lines=20),
        "new.py": _file(lines=5),
        "shrank.py": _file(lines=20),
        "z_long.py": _file(lines=100),
    }

    compared = compare(_measurement(before), _measurement(after))
    assert [entry["path"] for entry in compared["files"]] == [
        "shrank.py", "also_grew.py", "grew.py", "new.py", "z_long.py", "a_short.py"]


def test_equals_stand_by_path_and_by_first_line_whatever_the_order_given():
    # A nested function is given before the one that holds it.
    nested_first = (_function("inner", 5, length=10, complexity=4),
                    _function("outer", 1, length=10, complexity=4))
    after = {"b.py": _file(*nested_first), "a.py": _file(*nested_first)}

    compared = compare(_measurement({}), _measurement(after))

    assert [(entry["path"], entry["name"]) for entry in compared["functions"]] == [
        ("a.py", "outer"), ("a.py", "inner"), ("b.py", "outer"), ("b.py", "inner")]
    assert [entry["path"] for entry in compared["files"]] == ["a.py", "b.py"]
    outer = {"name": "outer", "length": 10, "complexity": 4}
    for entry in compared["files"]:
        assert entry["to"]["longest"] == outer
        assert entry["to"]["most_complex"] == outer


def test_a_file_at_one_ref_alone_has_null_at_the_other():
    before = {"gone.py": _file(_function("left", 1), lines=8)}
    after = {"new.py": _file(lines=4)}

    compared = compare(_measurement(before), _measurement(after))

    left = {"name": "left", "length": 3, "complexity": 1}
    assert compared["files"] == [
        {"path": "gone.py", "from": {"lines": 8, "longest": left, "most_complex": left}, "to": None},
        {"path": "new.py", "from": None, "to": {"lines": 4, "longest": None, "most_complex": None}},
    ]
    assert compared["functions"] == [_entry("gone.py", "left", _side(), None)]


def test_two_measurements_with_nothing_in_them():
    nothing = {"files": 0, "lines": 0, "functions": 0, "copies": 0, "copied_share": 0.0}

    assert compare(_measurement({}), _measurement({})) == {
        "totals": {"from": nothing, "to": nothing}, "files": [], "functions": [], "copies": []}


def _copy(first: tuple[str, int], second: tuple[str, int], lines: int = 12,
          text: str = "the copied text") -> CodeCopy:
    return CodeCopy(lines, text, Place(*first), Place(*second))


def _places(first: tuple[str, int], second: tuple[str, int]) -> dict:
    return {"first": {"path": first[0], "line": first[1]},
            "second": {"path": second[0], "line": second[1]}}


def _copy_entry(old: dict | None, new: dict | None, lines: int = 12) -> dict:
    return {"lines": lines, "from": old, "to": new}


def _compared_copies(before: tuple[CodeCopy, ...], after: tuple[CodeCopy, ...]) -> list[dict]:
    return compare(_measurement({}, before), _measurement({}, after))["copies"]


def test_a_copy_whose_places_are_named_the_other_way_round_is_the_same_copy():
    before = (_copy(("a.py", 1), ("b.py", 5)),)
    after = (_copy(("b.py", 7), ("a.py", 3)),)

    assert _compared_copies(before, after) == [
        _copy_entry(_places(("a.py", 1), ("b.py", 5)), _places(("b.py", 7), ("a.py", 3)))]


def test_of_two_copies_of_one_identity_one_is_gone():
    # Given out of the order of their lines.
    before = (_copy(("a.py", 40), ("b.py", 50)), _copy(("a.py", 1), ("b.py", 10)))
    after = (_copy(("a.py", 2), ("b.py", 11)),)

    assert _compared_copies(before, after) == [
        _copy_entry(_places(("a.py", 40), ("b.py", 50)), None),
        _copy_entry(_places(("a.py", 1), ("b.py", 10)), _places(("a.py", 2), ("b.py", 11))),
    ]


def test_a_copy_whose_places_moved_and_whose_text_did_not_is_the_same_copy():
    before = (_copy(("a.py", 1), ("b.py", 10)),)
    after = (_copy(("a.py", 30), ("b.py", 50)),)

    assert _compared_copies(before, after) == [
        _copy_entry(_places(("a.py", 1), ("b.py", 10)), _places(("a.py", 30), ("b.py", 50)))]


def test_the_new_copies_stand_first_then_the_gone_and_then_those_at_both_refs():
    kept = _copy(("a.py", 1), ("d.py", 1), lines=40, text="kept")
    gone = _copy(("a.py", 1), ("d.py", 1), lines=30, text="gone")
    new = (
        _copy(("b.py", 1), ("d.py", 1), lines=11, text="fourth"),
        _copy(("a.py", 50), ("d.py", 1), lines=11, text="third"),
        _copy(("a.py", 5), ("d.py", 1), lines=11, text="second"),
        _copy(("c.py", 1), ("d.py", 1), lines=20, text="first"),
    )

    assert _compared_copies((kept, gone), (kept, *new)) == [
        _copy_entry(None, _places(("c.py", 1), ("d.py", 1)), lines=20),
        _copy_entry(None, _places(("a.py", 5), ("d.py", 1)), lines=11),
        _copy_entry(None, _places(("a.py", 50), ("d.py", 1)), lines=11),
        _copy_entry(None, _places(("b.py", 1), ("d.py", 1)), lines=11),
        _copy_entry(_places(("a.py", 1), ("d.py", 1)), None, lines=30),
        _copy_entry(_places(("a.py", 1), ("d.py", 1)), _places(("a.py", 1), ("d.py", 1)),
                    lines=40),
    ]


def test_the_copied_share_is_the_copied_lines_over_the_refs_own():
    before = _measurement({"a.py": _file(lines=30), "b.py": _file(lines=10)}, copied_lines=10)
    after = _measurement({"empty.py": _file(lines=0)})

    totals = compare(before, after)["totals"]

    assert totals["from"]["copied_share"] == 0.25
    assert totals["to"]["copied_share"] == 0


STANDING = b"""def standing(first, second):
    if first:
        return second
    return first
"""

GROWN_BEFORE = b"""def grown(first):
    return first
"""

GROWN_AFTER = b"""def grown(first):
    if first:
        return 1
    return first
"""

NOTES = b"""# Notes
if (a) { b(); }
The end.
"""


def _commit(repository: Path, files: dict[str, bytes], message: str) -> str:
    for name, content in files.items():
        (repository / name).write_bytes(content)
    git_in(repository, "add", "-A")
    git_in(repository, "commit", "-q", "-m", message)
    return git_in(repository, "rev-parse", "HEAD").strip()


def _project(tmp_path: Path) -> tuple[Path, str, str]:
    """A repository with no `.ai-factory` and two commits, between which one
    function of `a.py` grew."""
    repository = tmp_path / "project"
    repository.mkdir()
    git_in(repository, "init", "-q", "-b", "main", ".")
    first = _commit(repository, {"a.py": GROWN_BEFORE + b"\n\n" + STANDING, "notes.md": NOTES},
                    "the base")
    second = _commit(repository, {"a.py": GROWN_AFTER + b"\n\n" + STANDING}, "the change")
    return repository, first, second


def _measure_code(repository: Path, tools: Path, from_ref: str, to_ref: str,
                  *paths: str) -> subprocess.CompletedProcess[bytes]:
    """Run `measure-code` as a client runs it, with git's configuration files
    silenced and the folder of `tools` first on the `PATH`."""
    environment = git_environment()
    environment["PATH"] = os.pathsep.join([str(tools), environment["PATH"]])
    return subprocess.run(
        [sys.executable, "-m", "orchestrator.main", "measure-code", "--project-dir",
         str(repository), "--from", from_ref, "--to", to_ref, *paths],
        cwd=REPO, env=environment, capture_output=True,
    )


def test_the_command_prints_both_measurements_and_what_changed(tmp_path):
    repository, first, second = _project(tmp_path)
    report = {
        "duplicates": [{"firstFile": {"name": "a.py", "start": 1},
                        "secondFile": {"name": "a.py", "start": 6},
                        "fragment": "the copied text", "lines": 4}],
        "statistics": {"total": {"duplicatedLines": 4}},
    }
    jscpd_stand_in(tmp_path / "tools", json.dumps(report))

    result = _measure_code(repository, tmp_path / "tools", first, second, "notes.md", "a.py")

    assert result.returncode == 0, result.stderr.decode("utf-8")
    standing = {"name": "standing", "length": 4, "complexity": 2}
    grown = {"name": "grown", "length": 4, "complexity": 2}
    notes = {"lines": 3, "longest": None, "most_complex": None}
    places = _places(("a.py", 1), ("a.py", 6))
    expected = {
        "version": 1,
        "from": first,
        "to": second,
        "paths": ["notes.md", "a.py"],
        "totals": {"from": {"files": 2, "lines": 11, "functions": 2, "copies": 1,
                            "copied_share": 4 / 11},
                   "to": {"files": 2, "lines": 13, "functions": 2, "copies": 1,
                          "copied_share": 4 / 13}},
        "files": [
            {"path": "a.py",
             "from": {"lines": 8, "longest": standing, "most_complex": standing},
             "to": {"lines": 10, "longest": grown, "most_complex": grown}},
            {"path": "notes.md", "from": notes, "to": notes},
        ],
        "functions": [_entry("a.py", "grown", _side(2, 1, 1), _side(4, 2, 1))],
        "copies": [_copy_entry(places, places, lines=4)],
    }
    assert result.stdout == (json.dumps(expected, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def test_a_path_neither_ref_holds_is_refused_beside_one_that_is_held(tmp_path):
    repository, first, second = _project(tmp_path)
    jscpd_stand_in(tmp_path / "tools", EMPTY_COPIES_REPORT)

    result = _measure_code(repository, tmp_path / "tools", first, second, "a.py", "absent.py")

    assert result.returncode == 1
    assert result.stdout == b""
    lines = result.stderr.decode("utf-8").splitlines()
    assert len(lines) == 1
    assert "absent.py" in lines[0]


def _laid(directory: Path, files: dict[str, bytes]) -> list[str]:
    for name, content in files.items():
        (directory / name).write_bytes(content)
    return list(files)


@pytest.fixture
def _jscpd_finds_no_copy(tmp_path_factory, monkeypatch):
    """A stand-in for jscpd that finds no copy, first on the `PATH`."""
    tools = tmp_path_factory.mktemp("tools") / "bin"
    jscpd_stand_in(tools, EMPTY_COPIES_REPORT)
    monkeypatch.setenv("PATH", str(tools), prepend=os.pathsep)


@pytest.mark.usefixtures("_jscpd_finds_no_copy")
def test_a_file_the_tool_does_not_parse_has_its_lines_and_no_function(tmp_path):
    names = _laid(tmp_path, {"notes.md": NOTES})

    assert measure(tmp_path, names).files == {"notes.md": FileMeasure(3, ())}


@pytest.mark.usefixtures("_jscpd_finds_no_copy")
def test_a_file_the_tool_fails_on_keeps_its_lines_and_its_neighbour_its_functions(
        tmp_path, monkeypatch):
    import lizard

    analyze_file = lizard.analyze_file

    def failing(path):
        if path.endswith("broken.py"):
            raise IndexError("the tool fails on this file")
        return analyze_file(path)

    monkeypatch.setattr(lizard, "analyze_file", failing)
    names = _laid(tmp_path, {"broken.py": GROWN_BEFORE, "sound.py": GROWN_BEFORE})

    assert measure(tmp_path, names).files == {
        "broken.py": FileMeasure(2, ()),
        "sound.py": FileMeasure(2, (CodeFunction("grown", 1, 2, 1, 1),)),
    }


def test_a_missing_tool_is_refused_in_one_line(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "lizard", None)

    with pytest.raises(MeasureRefusal) as refused:
        measure(tmp_path, [])

    message = str(refused.value)
    assert message.splitlines() == [message]
    assert "lizard" in message
    assert "measures" in message


@pytest.mark.usefixtures("_jscpd_finds_no_copy")
def test_a_line_ends_at_a_newline_alone_and_a_last_one_without_it_counts(tmp_path):
    names = _laid(tmp_path, {
        "empty.txt": b"",
        "unended.txt": b"one\ntwo",
        "form_feed.txt": b"one\x0ctwo\n",
    })

    measured = measure(tmp_path, names).files

    assert {name: file.lines for name, file in measured.items()} == {
        "empty.txt": 0, "unended.txt": 2, "form_feed.txt": 1}
