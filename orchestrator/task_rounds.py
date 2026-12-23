"""The task a scenario's call works on and the rounds kept for it: the lookup of
a call's task and its group, used by the commands and by the keeping, the halt
at a record the script engine holds, and the keeping of a round in the task's
artifacts, which serves a role's answer and a command's test run alike:
`keep_round`, and `RoundKeeper`, which keeps a role's answer by it. With a
round the record takes the time its call or command ran, and in the same
write it takes the account of an escalating role's answer as the task's
`escalation`, which any other keep removes.

The behaviour is docs/scenario-engine/scenario-engine.md, in its section
"A role", and docs/shared-services/resume.md, in its section
"What the record holds".
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from .artifact_layout import (
    IMPLEMENT_STEP,
    PLAN_REVIEW_STEP,
    PLAN_STEP,
    REVIEW_STEP,
    TASK_STEPS,
    artifact_dir,
    sidecar_path,
)
from .errors import HaltError, RunDataRefusal
from .layout import _artifact_subdir
from .ports import TASK
from .protocol import (
    _escalation_excerpt,
    _has_escalation,
    _read_sessions,
    _replace_sessions,
    _write_artifact,
)
from .roadmap import Task, find_task, parse_roadmap
from .run_data import TaskGroup, locate_task

# The steps whose round a role step keeps.
ROLE_KEPT_STEPS = (PLAN_STEP, PLAN_REVIEW_STEP, IMPLEMENT_STEP, REVIEW_STEP)
# The way out for a run whose position stands inside a task with no record.
_START_OVER = "Start the run with --from-start"


def call_task(project_dir: Path, roadmap: str, named: Mapping[str, str], subject: str) -> Task:
    """The task a call works on, named by the address the call holds under
    `task` and looked for over the whole of the roadmap, the path `roadmap`
    under `.ai-factory`, past its `---STOP---` marker too. With no address, one
    the roadmap does not hold, or one that stands on more than one line, the
    run halts naming the `subject`, a command's name or the word a step keeps;
    where an address was given the halt ends with the refusal's own text."""
    address = named.get(TASK, "")
    refusal = None
    if address:
        tasks = parse_roadmap(project_dir / ".ai-factory" / roadmap, keep_after_breakpoint=True).tasks
        try:
            return find_task(tasks, address)
        except RunDataRefusal as error:
            refusal = error
    message = f"A step needs a task the roadmap holds\n{subject}\n{address or '(none)'}"
    if refusal is not None:
        message = f"{message}\n{refusal}"
    raise HaltError(message) from refusal


def require_scenario_engine(plan_path: Path) -> None:
    """Halt where the group's record names no engine: the task is the script
    engine's. The halt names the way out of each case: the rollback to `start`
    frees an unfinished task, and a done one, which that rollback refuses, is
    left by a start with `--from-start`."""
    if "engine" not in _read_sessions(plan_path):
        raise HaltError(
            f"A task is held by the script engine\n{sidecar_path(plan_path)}\n"
            "Roll the task back to `start` to free it.\n"
            "Where the task is done, start the run with --from-start instead."
        )


def task_group(project_dir: Path, roadmap: str, task: Task, subject: str) -> TaskGroup:
    """The group of a call's task, a finished one too. The commands working on
    a task's record all take it from here. A task with no group halts the run
    naming the `subject`, the task's address and the start with `--from-start`,
    and a group whose record names no engine halts it as the script engine's."""
    group = locate_task(project_dir, roadmap, task)
    if group is None:
        raise HaltError(f"A command's task has no record\n{subject}\n{task.address}\n{_START_OVER}")
    require_scenario_engine(group.plan_path)
    return group


def keep_round(
    project_dir: Path, roadmap: str, group: TaskGroup, *, word: str, place: Sequence[str], text: str,
    seconds: float, role: str | None,
) -> None:
    """Keep `text` as a round of the step `word` in `group`'s artifacts and
    record, for the roadmap at `roadmap` under `.ai-factory`.

    The record's `rounds` holds, by a step's word, the places that left its
    rounds, and a round's number is its index there plus one, read from the
    record and never from the disk. A text from the place of the word's last
    round is that round again and replaces its file; any other place is a new
    round. The plan's places are kept as any other word's, while its file is
    one and each text replaces it.

    `seconds` is the time the call or the command that gave the text took. It is
    added, rounded to whole seconds, to the record's `elapsed` in the write that
    records the round, a replaced round's too.

    `role` is the role as the scenario names it where `text` is a role's answer,
    and `None` where it is a command's test run. A role's answer that escalates
    writes the record's `escalation` as `<role>: <excerpt> (<path>)`, the path
    being the kept file's; any other keep removes it, a test run's whatever its
    output holds. That is part of the same write as the round and the time."""
    record = _read_sessions(group.plan_path)
    rounds = record.get("rounds", {})
    elapsed = int(record.get("elapsed", "0")) + round(seconds)
    places = rounds.get(word, [])
    place = list(place)
    if not places or places[-1] != place:
        places = [*places, place]
    files = TASK_STEPS[word]
    directory = artifact_dir(project_dir, files.dirname, _artifact_subdir(roadmap))
    # The file comes first: a stop between the two leaves the record as it
    # was, so the next run takes the same number and lays the same file.
    path = directory / files.name(group.seq, group.slug, len(places))
    _write_artifact(path, text)
    record = {**record, "rounds": {**rounds, word: places}, "elapsed": str(elapsed)}
    if role is not None and _has_escalation(text):
        record["escalation"] = f"{role}: {_escalation_excerpt(text)} ({path})"
    else:
        record.pop("escalation", None)
    # The record is written whole: a merge would keep an `escalation` left out.
    _replace_sessions(group.plan_path, record)


class RoundKeeper:
    """`RoundKeeperProtocol` over the task's artifacts and record, for the
    roadmap at `roadmap` under `.ai-factory`, keeping by `keep_round`."""

    def __init__(self, *, project_dir: Path, roadmap: str) -> None:
        self._project_dir = project_dir
        self._roadmap = roadmap

    def check(self, named: Mapping[str, str], word: str) -> None:
        self._group(named, word)

    def keep(
        self, named: Mapping[str, str], *, word: str, place: Sequence[str], text: str, seconds: float,
        role: str,
    ) -> None:
        group = self._group(named, word)
        keep_round(
            self._project_dir, self._roadmap, group, word=word, place=place, text=text, seconds=seconds,
            role=role,
        )

    def _group(self, named: Mapping[str, str], word: str) -> TaskGroup:
        """The group a round of `word` is kept in. A task with no record halts
        the run, and so does a record that names no engine."""
        task = call_task(self._project_dir, self._roadmap, named, word)
        group = locate_task(self._project_dir, self._roadmap, task)
        if group is None:
            raise HaltError(f"A role's answer has no task record to be kept in\n{task.address}\n{_START_OVER}")
        require_scenario_engine(group.plan_path)
        return group
