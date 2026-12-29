"""The alert step of a scenario: it sends the person the notification of the
kind the step names, through the one send both engines use, and ends `done`.

The behaviour is docs/scenario-engine/scenario-engine.md, in its section
"An alert".
"""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

from .common_settings import CommonSettings
from .notify import Outcome, report
from .ports import DONE, TASK, StepCall, StepResult
from .run_line import RunLine


class AlertKind(NamedTuple):
    """What one kind of alert sends: the outcome the notification reports, and
    whether it names the task the run holds."""

    outcome: Outcome
    names_task: bool


ALERT_KINDS: dict[str, AlertKind] = {
    "task": AlertKind(Outcome.TASK_DONE, names_task=True),
    "done": AlertKind(Outcome.RUN_DONE, names_task=False),
    "task-fail": AlertKind(Outcome.UNCONVERGED, names_task=True),
    "escalation": AlertKind(Outcome.ESCALATED, names_task=False),
}


class AlertStep:
    """The step kind `alert`: sends one notification of the kind the step's
    value names and ends `done`, whether or not the send went out.

    Where the kind names the task and the run holds one, the detail is the
    task's roadmap and its printed address, the address alone where `roadmap`,
    the declared value of the scenario that holds the step, is `None`. The last
    line is `run_line`'s, the line of the scenario the run was started with, also
    where a called one holds the step."""

    def __init__(
        self, *, common: CommonSettings, project_dir: Path, run_line: RunLine, roadmap: str | None,
    ) -> None:
        self._common = common
        self._project_dir = project_dir
        self._run_line = run_line
        self._roadmap = roadmap

    def __call__(self, call: StepCall) -> StepResult:
        kind = ALERT_KINDS[call.value]
        task = call.named.get(TASK) if kind.names_task else None
        if task:
            detail = task if self._roadmap is None else f"{self._roadmap} {task}"
            last_line = self._run_line.of_task()
        else:
            detail = None
            last_line = self._run_line()
        report(self._common, kind.outcome, self._project_dir.name, detail, last_line)
        return StepResult(DONE)
