"""The functions of laid files, each by its name, first line, length, cyclomatic
complexity and number of parameters.

This module alone imports lizard, and only when it reads, so an install without
the extra `measures` runs everything else. The behaviour is
docs/shared-services/measures.md.
"""

from __future__ import annotations

import contextlib
import io
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

from .errors import MeasureRefusal


class CodeFunction(NamedTuple):
    name: str
    line: int
    length: int
    complexity: int
    parameters: int


def functions_of(directory: Path, names: Sequence[str]) -> dict[str, tuple[CodeFunction, ...]]:
    """The functions of each file of `names` laid in `directory`, with an entry
    for every name."""
    # What lizard writes to standard error, at its import or at a read, would
    # stand beside a command's one line.
    with contextlib.redirect_stderr(io.StringIO()):
        try:
            import lizard
        # lizard ends the process where a part of its own is missing.
        except (ImportError, SystemExit):
            raise MeasureRefusal(
                "lizard is not installed: it comes with the orchestrator's extra `measures`"
            ) from None

        found: dict[str, tuple[CodeFunction, ...]] = {}
        for name in names:
            path = str(directory / name)
            found[name] = ()
            # For a name it has no reader for, lizard reads the file as C and
            # finds functions that are none.
            if lizard.get_reader_for(path) is None:
                continue
            try:
                found[name] = tuple(
                    CodeFunction(function.name, function.start_line, function.length,
                                 function.cyclomatic_complexity, function.parameter_count)
                    for function in lizard.analyze_file(path).function_list
                )
            except Exception:
                # A file the tool fails on is counted by its lines alone.
                continue
        return found
