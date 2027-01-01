"""A head's identity and the rules of its folder: what one path component is,
what a head's number is, what a snapshot's file is called, where a head's
folder and its hand's lie, and the way back from either path to the identity.

A head's folder is `<repository>/.ai-factory/architects/<owner>/<folder>/`,
and its hand's folder lies directly beneath it. The module imports the standard
library alone.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import NamedTuple

HAND_FOLDER_NAME = "editor"

_SNAPSHOT_NAME = re.compile(r"([0-9]+)-.*\.md")


class HeadIdentity(NamedTuple):
    """A head's identity: the repository it works in, its owner and its folder.

    A hand carries its head's repository, owner and folder, with `hand` true.
    """

    repository: Path
    owner: str
    folder: str
    hand: bool = False


class FolderFormFault(ValueError):
    """A path outside the form of a head's folder and of its hand's."""


def _why_not_path_text(value: str) -> str | None:
    """Why a string is not text the filesystem can name, in the fault's words,
    or None where it is."""
    if "\x00" in value:
        return "holds a NUL character"
    try:
        os.fsencode(value)
    except UnicodeEncodeError:
        return "does not encode to the filesystem's encoding"
    return None


def is_path_text(value: str) -> bool:
    """True for a string the filesystem can name: no NUL character, and it
    encodes to the filesystem's encoding."""
    return _why_not_path_text(value) is None


# The separators the platform names: `/` on every platform.
_SEPARATORS = frozenset(sep for sep in ("/", os.sep, os.altsep) if sep)


def why_not_component(value: object) -> str | None:
    """Why a value is not one path component, in the fault's words, or None
    where it is one."""
    if not isinstance(value, str) or not value or value in (".", "..") or any(sep in value for sep in _SEPARATORS):
        return "is not a single path component"
    return _why_not_path_text(value)


def is_single_component(value: object) -> bool:
    """True for a name that is one path component: a nonempty string holding no
    separator the platform names, not `.` or `..`, and text the filesystem can
    name."""
    return why_not_component(value) is None


def is_head_number(value: object) -> bool:
    """True for a head's number: a nonempty string of the characters `0` to `9`
    alone, of any length and with any beginning."""
    return isinstance(value, str) and value.isascii() and value.isdigit()


def snapshot_number(name: str) -> int | None:
    """The number of the snapshot a file of this name is, or None where the
    name is no snapshot's. 0 is a number, so a caller compares with None."""
    found = _SNAPSHOT_NAME.fullmatch(name)
    return None if found is None else int(found.group(1))


def folder_of(identity: HeadIdentity) -> Path:
    """The folder of a head, or of its hand."""
    folder = identity.repository / ".ai-factory" / "architects" / identity.owner / identity.folder
    return folder / HAND_FOLDER_NAME if identity.hand else folder


def _head_segments(folder: str) -> tuple[list[str], bool]:
    """The segments of the head's folder that an absolute path's text names, and
    whether the path is its hand's: a last segment of the hand's name is
    dropped, once."""
    segments = folder.split("/")[1:]
    if segments[-1] == HAND_FOLDER_NAME:
        return segments[:-1], True
    return segments, False


def _why_not_head_folder(folder: str) -> str | None:
    """Why a path is outside the form of a head's folder and of its hand's, or
    None where it is in one of them."""
    why = _why_not_path_text(folder)
    if why is not None:
        return why
    if not folder.startswith("/"):
        return "is not an absolute path"
    if any(segment in ("", ".", "..") for segment in folder.split("/")[1:]):
        return "has an empty, `.` or `..` segment"
    segments, _ = _head_segments(folder)
    if len(segments) < 5:
        return "has no repository before `.ai-factory/architects/<owner>/<folder>`"
    ai_factory, architects, owner, number = segments[-4:]
    if ai_factory != ".ai-factory" or architects != "architects":
        return ("does not end in `.ai-factory/architects/<owner>/<folder>`, "
                "or in the hand's folder beneath it")
    if not is_single_component(owner):
        return "has an owner that is not a single path component"
    if not is_head_number(number):
        return "has a folder number that is not of the digits 0 to 9 alone"
    return None


def identity_of_folder(folder: str) -> HeadIdentity:
    """Read an identity from the path of a head's folder or of its hand's, by
    its text alone. A hand's folder gives its head's parts, with `hand` true.

    No link is resolved and the filesystem is not asked: a head's folder may
    lie behind a link into the memory's own repository, and resolved it would
    no longer be the head's address. A path outside the form raises
    FolderFormFault.
    """
    why = _why_not_head_folder(folder)
    if why is not None:
        raise FolderFormFault(f"the head's folder {folder!r} {why}")
    segments, hand = _head_segments(folder)
    return HeadIdentity(repository=Path("/" + "/".join(segments[:-4])),
                        owner=segments[-2], folder=segments[-1], hand=hand)


def hand_folder(folder: str) -> str:
    """The folder of a head's hand, from the head's folder as written, by its
    text alone: no path is normalised and the filesystem is not asked."""
    return f"{folder}/{HAND_FOLDER_NAME}"
