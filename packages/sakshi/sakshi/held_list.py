"""The list of the heads Sakshi holds, one file: read strictly, refused by
key with the file named, and written whole.

Only a path where nothing exists reads as an empty list. Nothing of the
run, the flow or Sakshi's root is imported.
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Callable, Collection, Iterable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import NoReturn

from foundation.locator import FolderFormFault, identity_of_folder
from foundation.whole_file import write_whole

LIST_NAME = "heads.json"

_ENTRY_KEYS = ("folder", "runtime", "session", "model", "effort",
               "start_owed", "since", "share", "touched")
_TEXT_KEYS = ("session", "model", "effort")
#: The runtime of an entry with no ``runtime``: such an entry was written
#: before the field was, and all of those are Claude's.
_BEFORE_THE_FIELD = "claude"


@dataclass(frozen=True)
class HeldEntry:
    """One listed head: its folder as written, the runtime its session belongs
    to, the session Sakshi loads with its model and effort, and whether a start
    is owed.

    ``since`` is the time a snapshot has to be newer than, in seconds since
    1970.  ``share`` is the tenth of the window at the last notice, or
    ``None`` where the next notice is the first.  ``touched`` is when the last
    turn of the session ended, in seconds since 1970, or ``None`` once the
    snapshot was asked for, until the next touch."""

    folder: str
    runtime: str
    session: str
    model: str
    effort: str
    start_owed: bool
    since: float
    share: float | None
    touched: float | None


def _fail(key: str, requirement: str, path: Path) -> NoReturn:
    raise SystemExit(f"Invalid '{key}' in {path} ({requirement})")


def _missing(key: str, path: Path) -> NoReturn:
    raise SystemExit(f"Missing '{key}' in {path}")


def _unique_keys(path: Path) -> Callable[[list[tuple[str, object]]],
                                          dict[str, object]]:
    """Refuse a key written twice in one object while the file is read,
    naming the key as written, before the structure is known."""

    def hook(pairs: list[tuple[str, object]]) -> dict[str, object]:
        seen: set[str] = set()
        for key, _value in pairs:
            if key in seen:
                raise SystemExit(f"Invalid '{key}' in {path}: written twice")
            seen.add(key)
        return dict(pairs)

    return hook


def _finite_number(value: object) -> bool:
    """Whether a value is a finite number, which a boolean is not."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _entry(key: str, value: object, path: Path,
           runtimes: Collection[str]) -> HeldEntry:
    if not isinstance(value, dict):
        _fail(key, "must be an object", path)
    # Under the value, so neither a ``runtime`` nor a ``touched`` that is
    # written is replaced.  An entry with no ``touched`` was written before the
    # field was.
    value = {"runtime": _BEFORE_THE_FIELD, "touched": value.get("since"),
             **value}
    for name in value:
        if name not in _ENTRY_KEYS:
            _fail(f"{key}.{name}", "unknown key", path)
    for name in _ENTRY_KEYS:
        if name not in value:
            _missing(f"{key}.{name}", path)
    folder = value["folder"]
    if not isinstance(folder, str):
        _fail(f"{key}.folder", "must be a string", path)
    try:
        identity_of_folder(folder)
    except FolderFormFault as e:
        _fail(f"{key}.folder", str(e), path)
    runtime = value["runtime"]
    # The type first: a list or an object cannot be looked up in every
    # collection.
    if not isinstance(runtime, str) or runtime not in runtimes:
        _fail(f"{key}.runtime", f"must be one of: {', '.join(runtimes)}", path)
    for name in _TEXT_KEYS:
        if not isinstance(value[name], str) or not value[name]:
            _fail(f"{key}.{name}", "must be a non-empty string", path)
    if not isinstance(value["start_owed"], bool):
        _fail(f"{key}.start_owed", "must be a boolean", path)
    if not _finite_number(value["since"]):
        _fail(f"{key}.since", "must be a finite number", path)
    share = value["share"]
    if share is not None and (not _finite_number(share) or share <= 0):
        _fail(f"{key}.share", "must be null or a finite number above 0", path)
    touched = value["touched"]
    if touched is not None and not _finite_number(touched):
        _fail(f"{key}.touched", "must be null or a finite number", path)
    return HeldEntry(**value)


def _entries_of(data: object, path: Path,
                runtimes: Collection[str]) -> list[HeldEntry]:
    """The entries of a parsed list, each in its form and no two with one
    folder or one session."""
    if not isinstance(data, dict):
        raise SystemExit(f"Invalid list of heads in {path} (must be an object)")
    for key in data:
        if key != "heads":
            _fail(key, "unknown key", path)
    if "heads" not in data:
        _missing("heads", path)
    heads = data["heads"]
    if not isinstance(heads, list):
        _fail("heads", "must be a list", path)
    entries: list[HeldEntry] = []
    folders: dict[str, str] = {}
    sessions: dict[str, str] = {}
    for index, value in enumerate(heads):
        key = f"heads[{index}]"
        entry = _entry(key, value, path, runtimes)
        if entry.folder in folders:
            _fail(f"{key}.folder",
                  f"names the same folder as '{folders[entry.folder]}'", path)
        if entry.session in sessions:
            _fail(f"{key}.session",
                  f"names the same session as '{sessions[entry.session]}'",
                  path)
        folders[entry.folder] = key
        sessions[entry.session] = key
        entries.append(entry)
    return entries


class HeldList:
    """The listed heads by folder, in the order they were put.

    No method awaits, so two tasks never meet inside one.
    """

    def __init__(self, path: Path, entries: Iterable[HeldEntry]) -> None:
        self._path = path
        self._entries = {entry.folder: entry for entry in entries}

    @classmethod
    def read(cls, path: Path, runtimes: Collection[str]) -> HeldList:
        """Read the list from its file, ``runtimes`` being the names an entry's
        runtime may have. A path where nothing exists is an empty list and
        nothing is written; whatever stands there and cannot be read as the
        list stops with a message naming the file."""
        try:
            os.lstat(path)
        except FileNotFoundError:
            return cls(path, ())
        except OSError as e:
            raise SystemExit(f"Cannot read the list of heads {path}: {e}")
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as e:
            raise SystemExit(f"Cannot read the list of heads {path}: {e}")
        try:
            data = json.loads(text, object_pairs_hook=_unique_keys(path))
        except json.JSONDecodeError as e:
            raise SystemExit(f"The list of heads is not valid JSON: {path}\n{e}")
        except (ValueError, RecursionError) as e:
            raise SystemExit(f"Cannot read the list of heads {path}: {e}")
        return cls(path, _entries_of(data, path, runtimes))

    def entries(self) -> tuple[HeldEntry, ...]:
        """The entries in their order, as they stand at this call."""
        return tuple(self._entries.values())

    def get(self, folder: str) -> HeldEntry | None:
        """The entry of a folder."""
        return self._entries.get(folder)

    def holder_of(self, session: str) -> HeldEntry | None:
        """The entry that holds a session."""
        return next((entry for entry in self._entries.values()
                     if entry.session == session), None)

    def put(self, entry: HeldEntry) -> None:
        """Put an entry in its folder's place, or last for a folder not listed."""
        self._write({**self._entries, entry.folder: entry})

    def remove(self, folder: str) -> None:
        """Take a folder's entry off the list, where it has one."""
        self._write({listed: entry for listed, entry in self._entries.items()
                     if listed != folder})

    def _write(self, entries: dict[str, HeldEntry]) -> None:
        """Write the whole file, then hold what was written: a failed write
        raises and leaves the object and the file as they were."""
        # The default ASCII escaping stays: a folder's name may hold surrogate
        # escapes, which the file's UTF-8 encoding refuses unescaped.
        write_whole(self._path, json.dumps(
            {"heads": [asdict(entry) for entry in entries.values()]}, indent=2))
        self._entries = entries
