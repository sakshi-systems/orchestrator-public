"""Tell the builder when the shared memory is due for a retrospective."""

import json
import os
import shlex
import stat
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import BinaryIO, TextIO

from foundation.locator import is_head_number, is_path_text, snapshot_number

from .script_levels import read_level, write_level

_NAMESPACE = "retrospective"
_TASK_BOUND = 60
_SNAPSHOT_BOUND = 30


def _reject_constant(value: str) -> None:
    raise ValueError(f"{value} is not a JSON constant")


def _present(path: Path) -> bool:
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def _finished_tasks(roadmap: Path) -> int:
    with roadmap.open(encoding="utf-8") as lines:
        return sum(line.startswith("- [x]") for line in lines)


def _task_count(memory: Path) -> int:
    default = memory / "ROADMAP.md"
    count = 0
    if _present(default):
        if not stat.S_ISREG(default.stat().st_mode):
            raise ValueError(f"Expected a roadmap file at {default}")
        count = _finished_tasks(default)
    named = memory / "roadmaps"
    if _present(named):
        count += sum(
            _finished_tasks(path) for path in named.iterdir()
            if path.name.endswith(".md") and stat.S_ISREG(path.stat().st_mode)
        )
    return count


def _head_counts(architects: Path) -> Iterator[tuple[int, str, str]]:
    if not _present(architects):
        return
    for owner in architects.iterdir():
        if not stat.S_ISDIR(owner.stat().st_mode):
            continue
        for head in owner.iterdir():
            if not is_head_number(head.name) or not stat.S_ISDIR(head.stat().st_mode):
                continue
            count = sum(
                snapshot_number(path.name) is not None and stat.S_ISREG(path.stat().st_mode)
                for path in head.iterdir()
            )
            yield count, owner.name, head.name


def _notice(repository: Path, tasks: int, snapshots: int, owner: str, head: str) -> str:
    lines = [f"It is time for a retrospective of {repository}."]
    if tasks >= _TASK_BOUND:
        lines.append(f"Its roadmaps hold {tasks} finished tasks, and {_TASK_BOUND} call for one.")
    if snapshots >= _SNAPSHOT_BOUND:
        lines.append(f"{owner}/{head} has {snapshots} snapshots, and {_SNAPSHOT_BOUND} call for one.")
    lines.extend([
        "Agree on the moment with the heads that work the phases, now or after a phase you name. "
        "The person's settings carry his go for it, so start it yourself then, when no run stands on this tree:",
        f"orchestrator-launch run retrospective {shlex.quote(str(repository))}",
        "It calls the heads it needs, and what they have read is then removed from the memory.",
    ])
    return "\n".join(lines)


def run(repositories: list[str], stdin: BinaryIO,
        write_stdout: Callable[[bytes], None], stderr: TextIO) -> int:
    try:
        payload = json.loads(stdin.read().decode("utf-8"), parse_constant=_reject_constant)
        if not isinstance(payload, dict):
            raise ValueError("expected a JSON object")
        cwd = payload.get("cwd")
        roles = payload.get("roles")
        if not isinstance(cwd, str) or not cwd or not is_path_text(cwd):
            raise ValueError("'cwd' must be a nonempty path string")
        if not isinstance(roles, list) or not all(isinstance(role, str) for role in roles):
            raise ValueError("'roles' must be an array of strings")
    except (OSError, ValueError, RecursionError) as error:
        print(f"Cannot read retrospective input: {error}", file=stderr)
        return 1

    if "builder" not in roles:
        return 0
    try:
        repository = Path(cwd).resolve()
        if not any(repository == Path(path).resolve() for path in repositories):
            return 0
        if not repository.is_dir():
            raise ValueError(f"Expected a checkout directory at {repository}")
        state = Path(os.environ.get("SAKSHI_STATE_DIR", ""))
        if not state.is_absolute():
            raise ValueError("SAKSHI_STATE_DIR must name an absolute directory")
        if not state.is_dir() or not os.access(state, os.R_OK | os.W_OK | os.X_OK):
            raise ValueError(f"SAKSHI_STATE_DIR is unavailable at {state}")

        memory = repository / ".ai-factory"
        memory = memory.resolve(strict=_present(memory))
        tasks = _task_count(memory)
        snapshots, owner, head = min(
            _head_counts(memory / "architects"),
            key=lambda entry: (-entry[0], entry[1], entry[2]),
            default=(0, "", ""),
        )
        level = max(tasks // _TASK_BOUND, snapshots // _SNAPSHOT_BOUND)
        previous = read_level(state, _NAMESPACE, memory)
        notice = None
        if level > previous:
            notice = os.fsencode(_notice(repository, tasks, snapshots, owner, head) + "\n")
        if level != previous:
            write_level(state, _NAMESPACE, memory, level)
        if notice is not None:
            write_stdout(notice)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Cannot check retrospective: {error}", file=stderr)
        return 1
    return 0
