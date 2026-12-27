"""Tell a head its owner's slug and what a compaction unloaded."""

import json
import os
from typing import BinaryIO, TextIO

from foundation.locator import FolderFormFault, identity_of_folder

_COMPACTION_NOTICE = (
    "This compaction unloaded every skill: what still stands of a skill in "
    "your context is an excerpt and not a load, so a skill is loaded again "
    "when its time comes. A head runs its start before anything else, the "
    "next step of the summary included: the summary is not its memory.\n"
)


def _reject_constant(value: str) -> None:
    raise ValueError(f"{value} is not a JSON constant")


def run(stdin: BinaryIO, stdout: TextIO, stderr: TextIO) -> int:
    try:
        payload = json.loads(stdin.read().decode("utf-8"), parse_constant=_reject_constant)
    except (OSError, ValueError, RecursionError) as error:
        print(f"Cannot read start input: {error}", file=stderr)
        return 1

    folder = payload.get("folder") if isinstance(payload, dict) else None
    if not isinstance(folder, str):
        print("Start input must be an object with a 'folder' path string",
              file=stderr)
        return 1
    try:
        identity = identity_of_folder(folder)
    except FolderFormFault as error:
        print(f"Invalid start folder: {error}", file=stderr)
        return 1

    notice = f"The user's slug: {identity.owner}\n"
    if payload.get("source") == "compact":
        notice += _COMPACTION_NOTICE
    try:
        # Write filesystem bytes directly so failures are handled before exit.
        remaining = memoryview(os.fsencode(notice))
        descriptor = stdout.fileno()
        while remaining:
            written = os.write(descriptor, remaining)
            if written == 0:
                raise OSError("stdout accepted no bytes")
            remaining = remaining[written:]
    except (OSError, ValueError) as error:
        print(f"Cannot write start notice: {error}", file=stderr)
        return 1
    return 0
