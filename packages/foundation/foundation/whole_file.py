"""The one home of the write that lays a file down whole."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


def write_whole(path: Path, content: str | bytes) -> None:
    """Write a file so that it appears whole, replacing what stands there:
    the parent directories are created, a temporary sibling is written and
    renamed over the target. A text is encoded as UTF-8, bytes are laid as they
    are. The temporary file is removed where the write fails."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=str(path.parent), prefix=".whole-", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as written:
            written.write(content.encode("utf-8") if isinstance(content, str) else content)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
