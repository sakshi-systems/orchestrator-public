"""The shape of a project's code at two refs: each file's lines, its longest and
its most complex function, the functions that changed, are new or are gone, and
the copies of code at both refs.

Each ref's files are laid by the frame the measures share and are measured
here. The comparison of the two measurements reads no file and calls no tool.
The behaviour is docs/shared-services/measures.md; the values are in
docs/shared-services/reference/measures.md.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from itertools import zip_longest
from pathlib import Path
from typing import NamedTuple

from .code_copies import CodeCopies, CodeCopy, copies_of
from .code_functions import CodeFunction, functions_of
from .measures import measure_between
from .run_data import _print_object


class FileMeasure(NamedTuple):
    lines: int
    functions: tuple[CodeFunction, ...]


class Measurement(NamedTuple):
    files: Mapping[str, FileMeasure]
    copies: CodeCopies


def measure(directory: Path, names: Sequence[str]) -> Measurement:
    """The measurement of one ref's files laid in `directory`: each file's by its
    path, and the copies among them."""
    functions = functions_of(directory, names)
    files = {name: FileMeasure(_line_count((directory / name).read_bytes()), functions[name])
             for name in names}
    return Measurement(files, copies_of(directory, names))


def _line_count(content: bytes) -> int:
    """A line ends at a newline alone, and a last one without it counts too."""
    unended = bool(content) and not content.endswith(b"\n")
    return content.count(b"\n") + unended


def compare(before: Measurement, after: Measurement) -> dict:
    """What two measurements hold and what differs between them: `totals`,
    `files`, `functions` and `copies`. Files and functions are ordered by the
    size of the change; copies, the new, the gone and then those at both, by
    their lines."""
    return {
        "totals": {"from": _totals(before), "to": _totals(after)},
        "files": _files(before.files, after.files),
        "functions": _functions(before.files, after.files),
        "copies": _copies(before.copies, after.copies),
    }


def _totals(measurement: Measurement) -> dict[str, int | float]:
    files = measurement.files.values()
    lines = sum(file.lines for file in files)
    return {
        "files": len(files),
        "lines": lines,
        "functions": sum(len(file.functions) for file in files),
        "copies": len(measurement.copies.found),
        # Over the lines counted here: jscpd's own count leaves small files out.
        "copied_share": measurement.copies.copied_lines / lines if lines else 0.0,
    }


def _files(before: Mapping[str, FileMeasure], after: Mapping[str, FileMeasure]) -> list[dict]:
    """Every file of either side, those whose count of lines changed first and
    the rest by their lines, the longest first."""

    def order(path: str) -> tuple[int, int, str]:
        old = before[path].lines if path in before else 0
        new = after[path].lines if path in after else 0
        change = new - old
        return -abs(change), -new if change == 0 else 0, path

    return [{"path": path, "from": _file_side(before.get(path)), "to": _file_side(after.get(path))}
            for path in sorted(before.keys() | after.keys(), key=order)]


def _file_side(file: FileMeasure | None) -> dict | None:
    if file is None:
        return None
    return {
        "lines": file.lines,
        "longest": _greatest(file.functions, lambda function: function.length),
        "most_complex": _greatest(file.functions, lambda function: function.complexity),
    }


def _greatest(functions: Sequence[CodeFunction],
              value: Callable[[CodeFunction], int]) -> dict | None:
    """The function with the greatest value, of equals the one that starts first."""
    if not functions:
        return None
    # By the first line: the tool's order is not the order in the file.
    greatest = min(functions, key=lambda function: (-value(function), function.line))
    return {"name": greatest.name, "length": greatest.length, "complexity": greatest.complexity}


_Pair = tuple[CodeFunction | None, CodeFunction | None]


def _functions(before: Mapping[str, FileMeasure], after: Mapping[str, FileMeasure]) -> list[dict]:
    """The functions that changed, are new or are gone, a function being known
    by its file and its name."""
    differing: list[tuple[str, str, _Pair]] = []
    for path in before.keys() | after.keys():
        old, new = _namesakes(before.get(path)), _namesakes(after.get(path))
        for name in old.keys() | new.keys():
            differing.extend((path, name, pair)
                             for pair in _differing_pairs(old.get(name, []), new.get(name, [])))
    # Entries that tie are namesakes of one file, and the stable sort keeps them
    # in the order of their pairing.
    differing.sort(key=_function_order)
    return [{"path": path, "name": name, "from": _function_side(old), "to": _function_side(new)}
            for path, name, (old, new) in differing]


def _namesakes(file: FileMeasure | None) -> dict[str, list[CodeFunction]]:
    """A file's functions under their names, each name's in the order of their
    first lines."""
    named: dict[str, list[CodeFunction]] = {}
    if file is not None:
        # By the first line alone: namesakes that share one keep the order given.
        for function in sorted(file.functions, key=lambda function: function.line):
            named.setdefault(function.name, []).append(function)
    return named


def _differing_pairs(old: Sequence[CodeFunction], new: Sequence[CodeFunction]) -> list[_Pair]:
    """What differs among the functions of one name in one file. Those whose
    measures are equal at both refs are the same ones first and are left out,
    the rest are matched by their order, and what is left on one side is gone or
    new."""
    unpaired_new = list(new)
    unpaired_old: list[CodeFunction] = []
    for function in old:
        for index, other in enumerate(unpaired_new):
            if _measures(other) == _measures(function):
                del unpaired_new[index]
                break
        else:
            unpaired_old.append(function)
    return list(zip_longest(unpaired_old, unpaired_new))


def _measures(function: CodeFunction) -> tuple[int, int, int]:
    return function.length, function.complexity, function.parameters


def _function_order(entry: tuple[str, str, _Pair]) -> tuple[int, int, str, int, str]:
    """By the change of length and then of complexity, the largest first, then
    by path and first line, that at `to` where the function is there."""
    path, name, (old, new) = entry
    length = (new.length if new else 0) - (old.length if old else 0)
    complexity = (new.complexity if new else 0) - (old.complexity if old else 0)
    # The name decides between a function gone and one new at the same place,
    # whose order would otherwise differ from one process to the next.
    return -abs(length), -abs(complexity), path, (new or old).line, name


def _function_side(function: CodeFunction | None) -> dict | None:
    if function is None:
        return None
    return {"length": function.length, "complexity": function.complexity,
            "parameters": function.parameters}


_CopyPair = tuple[CodeCopy | None, CodeCopy | None]
_Identity = tuple[tuple[str, ...], str]


def _copies(before: CodeCopies, after: CodeCopies) -> list[dict]:
    """Every copy of either side. A copy is known by its two files, in either
    order, and its text; several of one identity are matched by their order, and
    what is left on one side is gone or new."""
    old, new = _by_identity(before), _by_identity(after)
    pairs: list[_CopyPair] = []
    # Not over a set, whose order differs from one process to the next.
    for identity in dict.fromkeys([*old, *new]):
        pairs.extend(zip_longest(old.get(identity, []), new.get(identity, [])))
    pairs.sort(key=_copy_order)
    return [{"lines": (to or gone).lines, "from": _copy_side(gone), "to": _copy_side(to)}
            for gone, to in pairs]


def _by_identity(copies: CodeCopies) -> dict[_Identity, list[CodeCopy]]:
    """The copies under their identities, each identity's in the order of their
    places' lines."""
    grouped: dict[_Identity, list[CodeCopy]] = {}
    for copy in sorted(copies.found, key=lambda copy: (copy.first.line, copy.second.line)):
        identity = tuple(sorted((copy.first.path, copy.second.path))), copy.text
        grouped.setdefault(identity, []).append(copy)
    return grouped


def _copy_order(pair: _CopyPair) -> tuple[int, int, str, int, str, int]:
    """The new, then the gone, then those at both refs, each by its lines, the
    most first, then by its places, those at `to` where the copy is there."""
    old, new = pair
    rank = 0 if old is None else 1 if new is None else 2
    copy = new or old
    return (rank, -copy.lines, copy.first.path, copy.first.line,
            copy.second.path, copy.second.line)


def _copy_side(copy: CodeCopy | None) -> dict | None:
    if copy is None:
        return None
    return {"first": copy.first._asdict(), "second": copy.second._asdict()}


def code_object(project_dir: Path, *, from_ref: str, to_ref: str, paths: Sequence[str],
                left_out: Callable[[str], bool] | None = None) -> dict:
    """The measurements of the code under `paths` at both refs, its copies among
    them, and what changed between them, without the files whose name
    `left_out` is true of."""
    head, before, after = measure_between(project_dir, from_ref=from_ref, to_ref=to_ref,
                                          paths=paths, measure=measure, left_out=left_out)
    return {**head, **compare(before, after)}


def measure_code(project_dir: Path, *, from_ref: str, to_ref: str,
                 paths: Sequence[str]) -> None:
    """The `measure-code` command: print the object `code_object` builds over
    every file under `paths`."""
    _print_object(code_object(project_dir, from_ref=from_ref, to_ref=to_ref, paths=paths))
