"""Append the person's message to the daily file of their words."""

import json
from datetime import datetime
from pathlib import Path
from typing import BinaryIO, TextIO


def _reject_constant(value: str) -> None:
    raise ValueError(f"{value} is not a JSON constant")


def _resolve(path: str) -> Path:
    directory = Path(path)
    try:
        return directory.resolve(strict=True)
    except FileNotFoundError:
        return directory.resolve()


def _append_entry(root: Path, name: str, entry: bytes) -> None:
    journal = root / "user-words"
    journal.mkdir(exist_ok=True)
    with (journal / name).open("ab", buffering=0) as daily:
        if daily.write(entry) != len(entry):
            raise OSError("short write while appending an entry")


def run(folders: list[str], stdin: BinaryIO, stderr: TextIO) -> int:
    try:
        payload = json.loads(stdin.read().decode("utf-8"), parse_constant=_reject_constant)
        if not isinstance(payload, dict):
            raise ValueError("expected a JSON object")
        prompt = payload.get("prompt")
        cwd = payload.get("cwd")
        session_id = payload.get("session_id")
        if not isinstance(prompt, str):
            raise ValueError("'prompt' must be a string")
        if not isinstance(cwd, str) or not cwd or "\0" in cwd:
            raise ValueError("'cwd' must be a nonempty path string")
        if not isinstance(session_id, str) or not session_id:
            raise ValueError("'session_id' must be a nonempty string")
    except (OSError, ValueError, RecursionError) as error:
        print(f"Cannot read user-words input: {error}", file=stderr)
        return 1

    try:
        repository = Path(cwd).resolve(strict=True)
        if not repository.is_dir():
            raise ValueError("'cwd' must point to a directory")
        if not prompt:
            return 0

        for folder in folders:
            if not folder:
                raise ValueError("folder must be a nonempty path")
            root = _resolve(folder)
            if repository.is_relative_to(root):
                break
        else:
            return 0

        parts = repository.relative_to(root).parts
        label = parts[0] if parts else root.name
        now = datetime.now().astimezone()
        entry = (
            f"## {now:%H:%M %z} · {label} · {session_id[:8]}\n\n{prompt}\n\n"
        ).encode("utf-8")
        _append_entry(root, f"{now:%Y-%m-%d}.md", entry)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Cannot record user-words: {error}", file=stderr)
        return 1
    return 0
