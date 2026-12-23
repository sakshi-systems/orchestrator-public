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
from .ports import DONE, StepCall, StepResult
from .runtime import _run_summary
from .task_rounds import TASK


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
    value names, with the printed task's address as its detail where the kind
    names the task and the run holds one, and ends `done`, whether or not the
    send went out."""

    def __init__(self, *, common: CommonSettings, project_dir: Path) -> None:
        self._common = common
        self._project_dir = project_dir

    def __call__(self, call: StepCall) -> StepResult:
        kind = ALERT_KINDS[call.value]
        detail = (call.named.get(TASK) or None) if kind.names_task else None
        report(self._common, kind.outcome, self._project_dir.name, detail, _run_summary())
        return StepResult(DONE)
