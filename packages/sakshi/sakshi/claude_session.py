"""What tells a saved Claude session: the configuration directory, the form of a
session's id and the directory a session was saved for."""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path


def claude_config_dir() -> Path:
    """Return Claude's configuration directory, read from the environment at
    call time: `CLAUDE_CONFIG_DIR` when set to a non-empty value, else
    `~/.claude`."""
    value = os.environ.get("CLAUDE_CONFIG_DIR")
    if value:
        return Path(value)
    return Path.home() / ".claude"


def is_session_id(value: str) -> bool:
    """True only when value is a canonical lowercase hyphenated UUID string."""
    try:
        parsed = uuid.UUID(value)
    except (ValueError, AttributeError, TypeError):
        return False
    return value == str(parsed)


def session_start_directory(session_id: str) -> Path | None:
    """Return the directory the Claude session was saved for, or None.

    The session's transcript is `<config dir>/projects/<project key>/<id>.jsonl`;
    the project key cannot be rebuilt from the directory (non-ASCII and long
    paths mangle it), so every project directory is searched and the session
    id must match exactly one transcript. The first transcript entry whose
    `cwd` is a non-empty string names the directory the session was saved for;
    lines that are not JSON objects are skipped. None is returned for an id
    that is not a session id (before anything touches the filesystem), for no
    match, more than one match, an unreadable or undecodable transcript and a
    transcript carrying no `cwd`.
    """
    if not is_session_id(session_id):
        return None
    matches = list(claude_config_dir().glob(f"projects/*/{session_id}.jsonl"))
    if len(matches) != 1:
        return None
    try:
        with matches[0].open("r", encoding="utf-8") as transcript:
            for line in transcript:
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(entry, dict):
                    continue
                cwd = entry.get("cwd")
                if isinstance(cwd, str) and cwd:
                    return Path(cwd)
    except (OSError, UnicodeDecodeError):
        return None
    return None
