"""The one home of what an invocation is on disk: its directory, the lock on
it, the completion proof's form and the word on how it stands.

The launcher makes the directory, the ordinary command writes the proof, and the
waiter and `status` read it, all through this module:
docs/launcher/reference.md, "The status command" and "Completion proof".
"""

from __future__ import annotations

from enum import StrEnum
import fcntl
import json
import os
from pathlib import Path
import secrets
import shutil

from .tree_locks import take_lock

# The words on how an invocation stands that no proof says.
UNKNOWN = "UNKNOWN"
RUNNING = "RUNNING"


class ProofWord(StrEnum):
    SUCCESS = "SUCCESS"
    ESCALATION = "ESCALATION"
    FAIL = "FAIL"


def _proof_object(invocation_id: str, word: ProofWord) -> dict[str, str]:
    return {"invocation_id": invocation_id, "outcome": word.value}


def write_proof(path: Path, invocation_id: str, word: ProofWord) -> None:
    """Publish the correlated terminal result through a sibling temporary file."""
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(_proof_object(invocation_id, word)), encoding="utf-8")
    os.replace(temporary, path)


def read_proof(path: Path, invocation_id: str) -> ProofWord:
    """The word the proof of `invocation_id` says, and `FAIL` for an unusable one."""
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ProofWord.FAIL
    for word in ProofWord:
        if loaded == _proof_object(invocation_id, word):
            return word
    return ProofWord.FAIL


def make_invocation_directory(directory: Path) -> int:
    """Make the invocation's `directory`, held, with an empty `waiter.log` in
    it, and return the descriptor that holds it.

    The directory is made under another name beside its place and given its own
    last, so one found under its id and not held is one whose run has ended.
    A failure removes what this call made and leaves everything else as it was.
    """
    directory.parent.mkdir(parents=True, exist_ok=True)
    # A plain `mkdir`, so the directory has ordinary permissions.
    sibling = directory.with_name(f"starting-{secrets.token_hex(16)}")
    sibling.mkdir()
    descriptor: int | None = None
    try:
        descriptor = take_lock(sibling, os.O_RDONLY)
        # The order matters: a rename replaces an empty directory without an
        # error and fails on one that holds a file. So `waiter.log` has to be
        # there first, and the rename is then the guard against two starts by
        # one id at the same moment.
        (sibling / "waiter.log").touch()
        os.rename(sibling, directory)
    except BaseException:
        if descriptor is not None:
            os.close(descriptor)
        shutil.rmtree(sibling, ignore_errors=True)
        raise
    return descriptor


def invocation_word(root: Path, invocation_id: str) -> str:
    """The word on how the invocation `invocation_id` under the evidence `root`
    stands. Nothing is created or changed.

    Any `OSError` but an absent directory and a held one goes to the caller.
    """
    directory = root / invocation_id
    try:
        descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    except FileNotFoundError:
        return UNKNOWN
    try:
        # The lock is shared: two who asked for an exclusive one at once would
        # take each other for a run.
        try:
            fcntl.flock(descriptor, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return RUNNING
        # Read only now, so a proof published by a run that still lives is not
        # taken for its end.
        return read_proof(directory / "completion.json", invocation_id)
    finally:
        os.close(descriptor)
