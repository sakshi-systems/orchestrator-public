"""Tell a head when its buffer needs cutting."""

import json
import os
from typing import TextIO

_BUFFER_LIMIT = 16_384


def _reject_constant(value: str) -> None:
    raise ValueError(f"{value} is not a JSON constant")


def run(stdin: TextIO, stdout: TextIO, stderr: TextIO) -> int:
    try:
        payload = json.load(stdin, parse_constant=_reject_constant)
    except (OSError, ValueError, RecursionError) as error:
        print(f"Cannot read buffer input: {error}", file=stderr)
        return 1

    folder = payload.get("folder") if isinstance(payload, dict) else None
    if not isinstance(folder, str) or not os.path.isabs(folder):
        print("Buffer input must be an object with an absolute 'folder' path",
              file=stderr)
        return 1

    buffer = os.path.join(folder, "buffer.md")
    try:
        size = os.stat(buffer).st_size
    except FileNotFoundError:
        return 0
    except (OSError, ValueError) as error:
        print(f"Cannot read buffer metadata: {error}", file=stderr)
        return 1

    if size <= _BUFFER_LIMIT:
        return 0

    notice = (
        f"Your buffer {buffer} is {size} bytes, over 16 KB. Write a snapshot "
        "out of it, distilled from the buffer and not from this conversation, "
        "with where things stand; its first line says that it was pressed out "
        "of the buffer. Then cut the buffer below 16384 bytes: keep what "
        "nothing else would remind you to look for.\n"
    )
    try:
        # Use filesystem bytes and write directly so encoding and write
        # failures are handled here, with nothing left to flush at exit.
        remaining = memoryview(os.fsencode(notice))
        descriptor = stdout.fileno()
        while remaining:
            written = os.write(descriptor, remaining)
            if written == 0:
                raise OSError("stdout accepted no bytes")
            remaining = remaining[written:]
    except (OSError, ValueError) as error:
        print(f"Cannot write buffer notice: {error}", file=stderr)
        return 1
    return 0
