"""A team's record, one file beside the heads' folders of an owner that says
which roles each head plays: its form, its strict reading, the writing of one
head's roles, the sentence that tells a head its folder, its roles and the hand
it is said to have, and the title a head has in a window.

Only a path where nothing exists reads as an empty record. A fault is raised as
TeamRecordFault and never ends the process, and nothing read is kept: the file
is changed from outside, so every call reads it afresh.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import NoReturn

from foundation.locator import HeadIdentity, identity_of_folder, is_head_number
from foundation.whole_file import write_whole

from .reviews import is_slug

RECORD_NAME = "team.json"

_ENTRY_KEYS = ("folder", "roles")


class TeamRecordFault(Exception):
    """A team's record that cannot be read, is outside its form or cannot be
    written. The text names the file and, where there is one, the key."""


def _fail(key: str, requirement: str, path: Path) -> NoReturn:
    raise TeamRecordFault(f"Invalid '{key}' in {path} ({requirement})")


def _missing(key: str, path: Path) -> NoReturn:
    raise TeamRecordFault(f"Missing '{key}' in {path}")


def _unique_keys(path: Path) -> Callable[[list[tuple[str, object]]],
                                          dict[str, object]]:
    """Refuse a key written twice in one object while the file is read,
    naming the key as written, before the structure is known."""

    def hook(pairs: list[tuple[str, object]]) -> dict[str, object]:
        seen: set[str] = set()
        for key, _value in pairs:
            if key in seen:
                raise TeamRecordFault(
                    f"Invalid '{key}' in {path}: written twice")
            seen.add(key)
        return dict(pairs)

    return hook


def _roles(key: str, value: object, path: Path) -> tuple[str, ...]:
    if not isinstance(value, list) or not value:
        _fail(key, "must be a list of at least one role", path)
    roles: list[str] = []
    for index, role in enumerate(value):
        if not is_slug(role):
            _fail(f"{key}[{index}]", "must be a slug", path)
        if role in roles:
            _fail(f"{key}[{index}]", "names a role twice", path)
        roles.append(role)
    return tuple(roles)


def _entry(key: str, value: object,
           path: Path) -> tuple[str, tuple[str, ...]]:
    """One head's entry as its folder number and its roles."""
    if not isinstance(value, dict):
        _fail(key, "must be an object", path)
    for name in value:
        if name not in _ENTRY_KEYS:
            _fail(f"{key}.{name}", "unknown key", path)
    for name in _ENTRY_KEYS:
        if name not in value:
            _missing(f"{key}.{name}", path)
    folder = value["folder"]
    if not is_head_number(folder):
        _fail(f"{key}.folder", "must be a string of the digits 0 to 9", path)
    return folder, _roles(f"{key}.roles", value["roles"], path)


def _record_of(data: object, path: Path) -> dict[str, tuple[str, ...]]:
    """The roles by folder of a parsed record, each entry in its form and no two
    with one folder."""
    if not isinstance(data, dict):
        raise TeamRecordFault(
            f"Invalid team record in {path} (must be an object)")
    for key in data:
        if key != "heads":
            _fail(key, "unknown key", path)
    if "heads" not in data:
        _missing("heads", path)
    heads = data["heads"]
    if not isinstance(heads, list):
        _fail("heads", "must be a list", path)
    record: dict[str, tuple[str, ...]] = {}
    keys: dict[str, str] = {}
    for index, value in enumerate(heads):
        key = f"heads[{index}]"
        folder, roles = _entry(key, value, path)
        if folder in record:
            _fail(f"{key}.folder",
                  f"names the same folder as '{keys[folder]}'", path)
        keys[folder] = key
        record[folder] = roles
    return record


def read_roles(owner_folder: Path) -> dict[str, tuple[str, ...]]:
    """The roles by head number, in the file's order, of the record in an
    owner's folder. A path where nothing exists is an empty record and nothing
    is created; whatever stands there and cannot be read as the record raises
    TeamRecordFault."""
    path = owner_folder / RECORD_NAME
    try:
        os.lstat(path)
    except FileNotFoundError:
        return {}
    except OSError as e:
        raise TeamRecordFault(f"Cannot read the team record {path}: {e}") from e
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise TeamRecordFault(f"Cannot read the team record {path}: {e}") from e
    try:
        data = json.loads(text, object_pairs_hook=_unique_keys(path))
    except json.JSONDecodeError as e:
        raise TeamRecordFault(
            f"The team record is not valid JSON: {path}\n{e}") from e
    except (ValueError, RecursionError) as e:
        raise TeamRecordFault(f"Cannot read the team record {path}: {e}") from e
    return _record_of(data, path)


def _owner_folder(identity: HeadIdentity) -> Path:
    """The folder of a head's owner, by its text alone: no link is resolved."""
    return identity.repository / ".ai-factory" / "architects" / identity.owner


def write_roles(identity: HeadIdentity, roles: Sequence[str]) -> bool:
    """Record the whole of one head's roles and return whether they differ from
    what was recorded. The roles are already in form: at least one slug, none
    twice. Their order counts.

    The head's entry keeps its place, or goes last where it has none, and the
    other entries stay. Where the roles do not differ nothing is written. A
    faulty record is never written over, and it and a write that fails raise
    TeamRecordFault with the file as it was.
    """
    owner_folder = _owner_folder(identity)
    recorded = read_roles(owner_folder)
    written = tuple(roles)
    if recorded.get(identity.folder) == written:
        return False
    record = {**recorded, identity.folder: written}
    text = json.dumps(
        {"heads": [{"folder": folder, "roles": list(held)}
                   for folder, held in record.items()]},
        indent=2) + "\n"
    path = owner_folder / RECORD_NAME
    try:
        write_whole(path, text)
    except OSError as e:
        raise TeamRecordFault(f"Cannot write the team record {path}: {e}") from e
    return True


def head_sentence(folder: str, hand: str | None) -> str:
    """The sentence that tells a head its folder, as written, and its roles from
    its owner's record, or that the record cannot be read, and then its hand's
    folder where the caller gives one. A hand is told its own folder and its
    head's roles.

    A folder outside the form of a head's folder and of its hand's raises
    FolderFormFault, which callers check.
    """
    identity = identity_of_folder(folder)
    owner_folder = _owner_folder(identity)
    said_hand = "" if hand is None else f" Your hand: {hand}."
    try:
        roles = read_roles(owner_folder).get(identity.folder)
    except TeamRecordFault:
        return (f"Your folder: {folder}. Your roles cannot be read: "
                f"{owner_folder / RECORD_NAME}.{said_hand}")
    said = ", ".join(roles) if roles else "none recorded"
    return f"Your folder: {folder}. Your roles: {said}.{said_hand}"


def roles_of(identity: HeadIdentity) -> list[str]:
    """Read the head's roles in record order, or return an empty list. A hand
    has none of its own, so its list is empty."""
    if identity.hand:
        return []
    try:
        return list(read_roles(_owner_folder(identity)).get(identity.folder, ()))
    except TeamRecordFault:
        return []


def head_title(folder: str) -> str:
    """The title a head has in a window: its owner and number, followed by its
    roles where its owner's record holds them. A record that cannot be read is
    as one that holds none. A hand's title is its head's owner and number
    followed by `hand`, whatever the record holds.

    A folder outside the form of a head's folder and of its hand's raises
    FolderFormFault, which callers check.
    """
    identity = identity_of_folder(folder)
    name = f"{identity.owner}/{identity.folder}"
    if identity.hand:
        return f"{name} hand"
    roles = roles_of(identity)
    return f"{name} — {', '.join(roles)}" if roles else name
