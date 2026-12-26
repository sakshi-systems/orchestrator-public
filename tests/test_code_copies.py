"""The reading of copies from jscpd: how it is called, what is read of its
report and where it is refused. A stand-in on the `PATH` takes the tool's place,
so none of it needs jscpd installed."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path

import pytest

from orchestrator.code_copies import CodeCopies, CodeCopy, Place, copies_of
from orchestrator.errors import MeasureRefusal
from tests.conftest import EMPTY_COPIES_REPORT, jscpd_stand_in

REPORT = {
    "duplicates": [{
        "firstFile": {"name": "a.py", "start": 4, "end": 17},
        "secondFile": {"name": "sub/b.py", "start": 5, "end": 18},
        "format": "python",
        "fragment": "def one(items, limit):\n    total = 0\n",
        "lines": 14,
    }],
    "statistics": {"total": {"clones": 1, "duplicatedLines": 14, "lines": 55, "sources": 2}},
}

_ABSENT = object()


def _stand_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, report: str | None,
              **ending) -> Path:
    """The stand-in first on the `PATH`; returns the path of its record."""
    record = jscpd_stand_in(tmp_path / "tools", report, **ending)
    monkeypatch.setenv("PATH", str(tmp_path / "tools"), prepend=os.pathsep)
    return record


def _temporary_directories(record: Path) -> tuple[Path, Path]:
    """The directory the call started in and the one of its output."""
    call = json.loads(record.read_text())
    output = call["arguments"][call["arguments"].index("--output") + 1]
    return Path(call["directory"]).resolve(), Path(output).resolve()


def _refused(directory: Path) -> str:
    with pytest.raises(MeasureRefusal) as refused:
        copies_of(directory, ["a.py"])
    message = str(refused.value)
    assert message.splitlines() == [message]
    assert "jscpd" in message
    return message


def _changed(keys: tuple, value: object) -> str:
    """The report with the field at `keys` given another value, or taken out."""
    report = copy.deepcopy(REPORT)
    *holders, last = keys
    holder = report
    for key in holders:
        holder = holder[key]
    if value is _ABSENT:
        del holder[last]
    else:
        holder[last] = value
    return json.dumps(report)


def test_the_call_starts_in_an_empty_directory_apart_from_the_laid_files(tmp_path, monkeypatch):
    record = _stand_in(tmp_path, monkeypatch, EMPTY_COPIES_REPORT)
    laid = tmp_path / "laid"
    laid.mkdir()
    (laid / "a.py").write_text("pass\n")

    copies_of(laid, ["a.py"])

    call = json.loads(record.read_text())
    start, output = _temporary_directories(record)
    assert call["arguments"] == [
        "--min-lines", "10", "--min-tokens", "50", "--max-size", "1gb", "--no-gitignore",
        "--reporters", "json", "--output",
        call["arguments"][call["arguments"].index("--output") + 1], "--silent", str(laid)]
    assert call["listing"] == []
    directories = [start, output, laid.resolve()]
    for index, directory in enumerate(directories):
        for other in directories[:index] + directories[index + 1:]:
            assert not directory.is_relative_to(other)
    assert not start.exists()
    assert not output.exists()


def test_a_report_is_read_into_its_copies_and_the_count_of_copied_lines(tmp_path, monkeypatch):
    _stand_in(tmp_path, monkeypatch, json.dumps(REPORT))

    assert copies_of(tmp_path, ["a.py", "sub/b.py"]) == CodeCopies(14, (
        CodeCopy(14, "def one(items, limit):\n    total = 0\n",
                 Place("a.py", 4), Place("sub/b.py", 5)),))


def test_another_status_than_0_is_refused_with_the_first_line_said(tmp_path, monkeypatch):
    record = _stand_in(tmp_path, monkeypatch, None, status=2,
                       stderr="the first line\nthe second line\nthe third line\n")

    message = _refused(tmp_path)

    assert "the first line" in message
    assert "the second line" not in message
    start, output = _temporary_directories(record)
    assert not start.exists()
    assert not output.exists()


def test_status_0_with_no_report_is_refused(tmp_path, monkeypatch):
    _stand_in(tmp_path, monkeypatch, None)

    _refused(tmp_path)


@pytest.mark.parametrize("report", [
    "not a report",
    _changed(("duplicates", 0, "secondFile", "name"), _ABSENT),
    _changed(("statistics", "total"), _ABSENT),
    _changed(("duplicates",), {}),
    _changed(("duplicates", 0, "lines"), True),
    _changed(("duplicates", 0, "fragment"), None),
    _changed(("duplicates", 0, "firstFile", "start"), "4"),
    _changed(("statistics", "total", "duplicatedLines"), 14.0),
], ids=["no-json", "no-name", "no-total", "duplicates-object", "lines-bool", "fragment-null",
        "start-string", "copied-lines-float"])
def test_a_report_in_another_form_is_refused(tmp_path, monkeypatch, report):
    _stand_in(tmp_path, monkeypatch, report)

    _refused(tmp_path)


def test_a_missing_jscpd_is_refused_with_the_command_that_installs_it(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))

    assert "npm install --global jscpd@5.4.3" in _refused(tmp_path)


def test_with_no_laid_file_jscpd_is_not_called(tmp_path, monkeypatch):
    record = _stand_in(tmp_path, monkeypatch, EMPTY_COPIES_REPORT)

    assert copies_of(tmp_path, []) == CodeCopies(0, ())
    assert not record.exists()
