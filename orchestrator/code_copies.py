"""The copies of code among laid files: of each its lines, its text and its two
places, and beside them the count of lines taken for copied.

This module alone starts jscpd, and reads its report strictly. The behaviour is
docs/shared-services/measures.md; the values are in
docs/shared-services/reference/measures.md.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple, TypeVar

from .errors import measure_refusal

_REPORT = "jscpd-report.json"

_Kind = TypeVar("_Kind")


class Place(NamedTuple):
    path: str
    line: int


class CodeCopy(NamedTuple):
    lines: int
    text: str
    first: Place
    second: Place


class CodeCopies(NamedTuple):
    copied_lines: int
    found: tuple[CodeCopy, ...]


def copies_of(directory: Path, names: Sequence[str]) -> CodeCopies:
    """The copies among the files of `names` laid in `directory`."""
    if not names:
        return CodeCopies(0, ())
    # It starts in an empty directory: a config of the measured project in the
    # directory it starts in would hide copies.
    with tempfile.TemporaryDirectory() as empty, tempfile.TemporaryDirectory() as output:
        # A file over its limit of size is skipped in silence, so the limit is
        # set above any file.
        arguments = ["jscpd", "--min-lines", "10", "--min-tokens", "50", "--max-size", "1gb",
                     "--no-gitignore", "--reporters", "json", "--output", output,
                     "--silent", str(directory)]
        try:
            # No bound: how long it takes is the size of the project's. What it
            # prints despite `--silent` must not stand before a command's object.
            result = subprocess.run(arguments, cwd=empty, stdin=subprocess.DEVNULL,
                                    capture_output=True)
        except OSError:
            raise measure_refusal("jscpd cannot be started",
                                  "it is not installed: `npm install --global jscpd@5.4.3` "
                                  "installs it") from None
        # With status 0 it may still warn on standard error, which is no fault.
        if result.returncode != 0:
            lines = result.stderr.decode("utf-8", "replace").strip().splitlines()
            raise measure_refusal("jscpd failed",
                                  lines[0] if lines else f"it exited {result.returncode}")
        return _read(Path(output) / _REPORT)


def _read(report: Path) -> CodeCopies:
    try:
        parsed = json.loads(report.read_bytes())
    except OSError as error:
        raise measure_refusal("The report of jscpd cannot be read", str(error)) from None
    except ValueError as error:
        raise measure_refusal("The report of jscpd is no JSON", str(error)) from None
    found = tuple(_copy(entry) for entry in _field(parsed, "duplicates", list))
    total = _field(_field(parsed, "statistics", dict), "total", dict)
    return CodeCopies(_field(total, "duplicatedLines", int), found)


def _copy(entry: object) -> CodeCopy:
    return CodeCopy(_field(entry, "lines", int), _field(entry, "fragment", str),
                    _place(_field(entry, "firstFile", dict)),
                    _place(_field(entry, "secondFile", dict)))


def _place(file: dict) -> Place:
    return Place(_field(file, "name", str), _field(file, "start", int))


def _field(value: object, key: str, kind: type[_Kind]) -> _Kind:
    """The value's field `key`, refused where it is missing or of another type."""
    if isinstance(value, dict) and key in value:
        found = value[key]
        # The exact type: a `bool` is no count.
        if type(found) is kind:
            return found
    raise measure_refusal("The report of jscpd is not in the known form",
                          f"its field `{key}` is missing or no {kind.__name__}")
