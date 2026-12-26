"""What he says of a repository's memory: the word he has said, the function
that gives the next one from how much has grown, the text the heads are told
and the record's file, read strictly and written whole.

Sakshi alone writes the record. Nothing here calls a command or knows a head:
what was counted is handed in.
"""

from __future__ import annotations

import json
import os
import shlex
from collections.abc import Callable, Sequence
from enum import StrEnum
from pathlib import Path
from typing import NamedTuple

from foundation.whole_file import write_whole

from .ticket_state import record_path

#: The lines of a roadmap's closed phases at which its level is one.
_LINES_BOUND = 200
#: The snapshots of a head at which its level is one.
_SNAPSHOTS_BOUND = 15
_RECORD_KEYS = ("repository", "said")


class Said(StrEnum):
    """What he has said of a repository's memory, as its record holds it."""

    NONE = "none"
    TOLD = "told"
    REMINDED = "reminded"


class RoadmapLines(NamedTuple):
    """The lines a roadmap's closed phases take."""

    roadmap: str
    lines: int


class HeadSnapshots(NamedTuple):
    """The snapshots a head's folder holds."""

    owner: str
    number: str
    count: int


#: The last line of what the heads are told, by the word that is said.
_LAST_LINES = {
    Said.TOLD: "I say this once more when as much again has piled up.",
    Said.REMINDED: "I say this no more.",
}


def level_of(roadmaps: Sequence[RoadmapLines],
             heads: Sequence[HeadSnapshots]) -> int:
    """How many times its bound the largest of the roadmaps and heads has
    reached, and ``0`` where nothing is counted."""
    return max((
        *(each.lines // _LINES_BOUND for each in roadmaps),
        *(each.count // _SNAPSHOTS_BOUND for each in heads),
    ), default=0)


def next_word(said: Said, level: int) -> Said:
    """The next word, from the one said and the level."""
    if level < 1:
        return Said.NONE
    if level >= 2 or said is Said.REMINDED:
        return Said.REMINDED
    return Said.TOLD


def speaks(said: Said, following: Said) -> bool:
    """Whether he speaks: the word changed and the new one is not ``none``."""
    return following is not said and following is not Said.NONE


def text_of(repository: Path, roadmaps: Sequence[RoadmapLines],
            heads: Sequence[HeadSnapshots], word: Said) -> str:
    """What the heads are told with the word ``told`` or ``reminded``: a line
    for each roadmap at its bound or past it and then one for each head at its
    bound or past it, each in the order given.

    The fixed line over it is laid by whoever gives the turn."""
    return "\n".join([
        f"The memory of {repository} has grown, and it is time for a "
        "retrospective.",
        *(f"{each.roadmap}: its closed phases take {each.lines} lines, "
          f"of {_LINES_BOUND}."
          for each in roadmaps if each.lines >= _LINES_BOUND),
        *(f"{each.owner}/{each.number}: {each.count} snapshots, "
          f"of {_SNAPSHOTS_BOUND}."
          for each in heads if each.count >= _SNAPSHOTS_BOUND),
        "Agree on the moment with every head that works the phases, those I "
        "do not hold too: now, or after a phase or a moment you name. The "
        "builder begins that talk. One of you then starts it:",
        f"orchestrator-launch run retrospective {shlex.quote(str(repository))}",
        _LAST_LINES[word],
    ])


def write_said(directory: Path, repository: Path, said: Said) -> None:
    """Write a repository's record as a whole, replacing what stands there."""
    # The default ASCII escaping stays: a path may hold surrogate escapes,
    # which the file's UTF-8 encoding refuses unescaped.
    write_whole(record_path(directory, repository), json.dumps({
        "repository": str(repository.resolve()),
        "said": said.value,
    }, indent=2))


def read_said(directory: Path, repository: Path) -> Said:
    """Read what he has said of a repository, writing nothing.

    A path where nothing exists is ``none``. What stands there and is not a
    record in its form raises a ``ValueError`` that names the file; a file the
    system does not let him read raises its ``OSError``."""
    path = record_path(directory, repository)
    try:
        os.lstat(path)
    except FileNotFoundError:
        return Said.NONE
    try:
        data = json.loads(path.read_text(encoding="utf-8"),
                          object_pairs_hook=_unique_keys(path))
    except (ValueError, RecursionError) as error:
        raise ValueError(
            f"Cannot read the memory record {path}: {error}") from error
    if not isinstance(data, dict) or set(data) != set(_RECORD_KEYS):
        raise ValueError(
            f"Invalid memory record in {path} (must be an object of "
            f"{' and '.join(_RECORD_KEYS)})")
    if data["repository"] != str(repository.resolve()):
        raise ValueError(
            f"Invalid 'repository' in {path} (must be the repository's "
            "resolved path)")
    said = data["said"]
    if not isinstance(said, str) or said not in tuple(Said):
        raise ValueError(
            f"Invalid 'said' in {path} (must be one of: {', '.join(Said)})")
    return Said(said)


def _unique_keys(path: Path) -> Callable[[list[tuple[str, object]]],
                                          dict[str, object]]:
    """Refuse a key written twice in one object while the file is read, which
    ``json`` would otherwise settle by the last without a word."""

    def hook(pairs: list[tuple[str, object]]) -> dict[str, object]:
        seen: set[str] = set()
        for key, _value in pairs:
            if key in seen:
                raise ValueError(f"Invalid '{key}' in {path}: written twice")
            seen.add(key)
        return dict(pairs)

    return hook
