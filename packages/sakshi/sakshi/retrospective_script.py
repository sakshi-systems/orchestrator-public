"""Tell the head each listed repository names as builder when its memory is due
for a retrospective."""

import json
import os
import shlex
import stat
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import BinaryIO, TextIO

from foundation.locator import HeadIdentity, identity_of_folder, is_head_number, snapshot_number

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


def _is_builder(repository: Path, identity: HeadIdentity) -> bool:
    """Whether the repository's settings name this head, and never its hand, as builder."""
    settings = repository / ".ai-factory" / "scenario-settings" / f"{identity.owner}.json"
    document = json.loads(settings.read_text(encoding="utf-8"), parse_constant=_reject_constant)
    roles = document.get("roles") if isinstance(document, dict) else None
    builder = roles.get("builder") if isinstance(roles, dict) else None
    head = builder.get("head") if isinstance(builder, dict) and builder.get("runtime") == "head" else None
    if not (
        isinstance(head, dict)
        and all(isinstance(head.get(field), str) for field in ("repository", "owner", "folder"))
        and Path(head["repository"]).is_absolute()
    ):
        raise ValueError(f"{settings} names no head under roles.builder")
    return (
        not identity.hand
        and head["owner"] == identity.owner
        and head["folder"] == identity.folder
        and Path(head["repository"]).resolve() == identity.repository.resolve()
    )


def _due_notice(repository: Path, identity: HeadIdentity) -> bytes | None:
    """The text this head is due for one repository, keeping the level of its memory."""
    if not _is_builder(repository, identity):
        return None
    state = Path(os.environ.get("SAKSHI_STATE_DIR", ""))
    if not state.is_absolute():
        raise ValueError("SAKSHI_STATE_DIR must name an absolute directory")
    if not state.is_dir() or not os.access(state, os.R_OK | os.W_OK | os.X_OK):
        raise ValueError(f"SAKSHI_STATE_DIR is unavailable at {state}")

    repository = repository.resolve()
    memory = (repository / ".ai-factory").resolve(strict=True)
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
    return notice


def run(repositories: list[str], stdin: BinaryIO,
        write_stdout: Callable[[bytes], None], stderr: TextIO) -> int:
    try:
        payload = json.loads(stdin.read().decode("utf-8"), parse_constant=_reject_constant)
        if not isinstance(payload, dict):
            raise ValueError("expected a JSON object")
        folder = payload.get("folder")
        if not isinstance(folder, str):
            raise ValueError("'folder' must be a string")
        identity = identity_of_folder(folder)
    except (OSError, ValueError, RecursionError) as error:
        print(f"Cannot read retrospective input: {error}", file=stderr)
        return 1

    notices: list[bytes] = []
    faulted = False
    for listed in repositories:
        try:
            notice = _due_notice(Path(listed), identity)
        except (OSError, ValueError, RuntimeError) as error:
            print(f"Cannot check retrospective of {listed}: {error}", file=stderr)
            faulted = True
            continue
        if notice is not None:
            notices.append(notice)

    if not notices:
        return 1 if faulted else 0
    try:
        write_stdout(b"\n".join(notices))
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Cannot write retrospective notice: {error}", file=stderr)
        return 1
    return 0
