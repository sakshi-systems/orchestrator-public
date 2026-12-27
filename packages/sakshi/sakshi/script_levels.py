"""Store a script's last level for a caller-supplied identity."""

import hashlib
import json
import os
from pathlib import Path

from foundation.whole_file import write_whole


def level_path(state: Path, namespace: str, identity: Path) -> Path:
    digest = hashlib.sha256(os.fsencode(identity)).hexdigest()
    return state / "scripts" / namespace / f"{digest}.json"


def _validated_level(level: object, path: Path) -> int:
    if type(level) is not int or level < 0:
        raise ValueError(f"Invalid script level in {path} (expected a nonnegative integer)")
    return level


def read_level(state: Path, namespace: str, identity: Path) -> int:
    path = level_path(state, namespace, identity)
    try:
        try:
            contents = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return 0
        level = json.loads(contents)
    except (ValueError, RecursionError) as error:
        raise ValueError(f"Cannot read the script level in {path}: {error}") from error
    return _validated_level(level, path)


def write_level(state: Path, namespace: str, identity: Path, level: int) -> None:
    path = level_path(state, namespace, identity)
    write_whole(path, json.dumps(_validated_level(level, path)))
