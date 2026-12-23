"""The placement of a head exchange: the one home of the message, the marker
and the answer files, outside every project's tree, and of the write that lays
a file down whole."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

from .artifact_layout import PLAN_REVIEWS_DIRNAME, PLANS_DIRNAME, REVIEWS_DIRNAME, artifact_dir

POLL_SECONDS = 2

_ROOT = Path.home() / ".local/state/orchestrator/exchanges"
_DIRS = (PLANS_DIRNAME, PLAN_REVIEWS_DIRNAME, REVIEWS_DIRNAME)
_MESSAGE_SUFFIX = ".message.md"
_SENT_SUFFIX = ".sent"
_ANSWER_SUFFIX = ".answer"


def answer_command() -> Path:
    """The answer command's path: the directory of the running interpreter
    joined with `orchestrator-answer`, the one home of the recipe."""
    return Path(sys.executable).parent / "orchestrator-answer"


class ExchangePaths(NamedTuple):
    """A call's three files: the message sent, the marker of the send and the deposited answer."""

    message: Path
    sent: Path
    answer: Path


def project_digest(project_dir: Path) -> str:
    """The SHA-256 hexadecimal digest of the project's resolved path."""
    return hashlib.sha256(str(project_dir.resolve()).encode("utf-8")).hexdigest()


def exchange_root(project_dir: Path) -> Path:
    """The script engine's root of calls for the project:
    `~/.local/state/orchestrator/exchanges/<digest>`, the digest being that of
    the project's resolved path."""
    return _ROOT / project_digest(project_dir)


def exchange_paths(root: Path, name: str, message_id: str) -> ExchangePaths:
    """A call's three files under `root`: `<root>/<name>.<message_id>` plus the
    suffixes `.message.md`, `.sent` and `.answer`, `name` being the call's path
    relative to the root and `message_id` the id of its message."""
    return ExchangePaths(
        message=root / f"{name}.{message_id}{_MESSAGE_SUFFIX}",
        sent=root / f"{name}.{message_id}{_SENT_SUFFIX}",
        answer=root / f"{name}.{message_id}{_ANSWER_SUFFIX}",
    )


def _id_in(entry: str, segment: str, suffix: str) -> str | None:
    """The message id a directory entry holds where it is `<segment>.<id>` plus
    `suffix`, the id being 32 lowercase hexadecimal characters, else `None`.
    The name is compared as text, never as a pattern: a role's name may hold
    `[` or `*`."""
    prefix = f"{segment}."
    if not (entry.startswith(prefix) and entry.endswith(suffix)):
        return None
    middle = entry[len(prefix):-len(suffix)]
    return middle if re.fullmatch(r"[0-9a-f]{32}", middle) else None


def standing_id(root: Path, name: str) -> str | None:
    """The id of the message that stands for the call, or `None` where none
    stands."""
    call = root / name
    if not call.parent.is_dir():
        return None
    for entry in call.parent.iterdir():
        message_id = _id_in(entry.name, call.name, _MESSAGE_SUFFIX)
        if message_id is not None:
            return message_id
    return None


def answer_copy(root: Path, name: str) -> Path:
    """`<root>/<name>.answer`: a step's deposit, a role's or a command's, no
    exchange file."""
    return root / f"{name}{_ANSWER_SUFFIX}"


def message_beside(answer_path: Path) -> Path:
    """The path of the message a deposit belongs to: the deposit's, of the same
    name and id, with `.message.md` for `.answer`. A role step's copy, which
    carries no id, has none beside it."""
    return answer_path.with_name(answer_path.name.removesuffix(_ANSWER_SUFFIX) + _MESSAGE_SUFFIX)


def deposit(answer_path: Path, text: str) -> None:
    """Deposit an answer so that it appears whole: a temporary sibling is
    written and linked into place, and a deposit that exists is left as it is,
    raising FileExistsError. The temporary file is removed in any case."""
    handle, temporary = tempfile.mkstemp(dir=str(answer_path.parent), prefix=".deposit-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as deposited:
            deposited.write(text)
        os.link(temporary, answer_path)
    finally:
        os.unlink(temporary)


def write_whole(path: Path, text: str) -> None:
    """Write a file so that it appears whole, replacing what stands there,
    where `deposit` refuses: the parent directories are created, a temporary
    sibling is written and renamed over the target. The temporary file is
    removed where the write fails."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=str(path.parent), prefix=".whole-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as written:
            written.write(text)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def remove_call(root: Path, name: str) -> None:
    """Remove every exchange file of the call, of whatever id and whether or
    not its message still stands: for each id the message first, then the
    marker and the answer. The role step's copy carries no id and is spared; a
    missing file or directory is no error."""
    call = root / name
    if not call.parent.is_dir():
        return
    message_ids = {
        message_id
        for entry in call.parent.iterdir()
        for suffix in (_MESSAGE_SUFFIX, _SENT_SUFFIX, _ANSWER_SUFFIX)
        if (message_id := _id_in(entry.name, call.name, suffix)) is not None
    }
    for message_id in message_ids:
        for path in exchange_paths(root, name, message_id):
            path.unlink(missing_ok=True)


def remove_calls(root: Path) -> None:
    """Remove every call under `root`: first every call's message, at any
    depth, then the root with all that is left in it. So a removal stopped in
    the middle leaves no message whose answer is gone, a call that would be
    waited for with no end. A missing root is no error; a failed removal
    raises."""
    if not root.is_dir():
        return
    for message in list(root.rglob(f"*{_MESSAGE_SUFFIX}")):
        # A step's directory is named after its value and may end in the suffix.
        if message.is_file():
            message.unlink(missing_ok=True)
    shutil.rmtree(root)


def remove_task(project_dir: Path, plan_path: Path, prefixes: tuple[str, ...]) -> None:
    """Remove the task's exchange files under its roadmap's artifact segment.

    In the exchange's `plans`, `plan-reviews` and `reviews` directories under
    the segment — `plan_path`'s directory relative to `<project>/.ai-factory/
    plans` — every file whose name begins with one of `prefixes`, which the
    caller names, and nothing else. A directory that does not exist is not an
    error, and nothing that does not exist is removed. Within each directory
    the messages go first and then the rest, so a sweep stopped in the middle
    leaves no message whose answer is gone.
    """
    root = exchange_root(project_dir)
    segment = plan_path.parent.relative_to(artifact_dir(project_dir, PLANS_DIRNAME, None))
    for name in _DIRS:
        directory = root / name
        if segment.parts:
            directory = directory.joinpath(*segment.parts)
        if not directory.is_dir():
            continue
        taken = [entry for entry in directory.iterdir() if entry.name.startswith(prefixes)]
        for entry in sorted(taken, key=lambda entry: not entry.name.endswith(_MESSAGE_SUFFIX)):
            entry.unlink(missing_ok=True)
