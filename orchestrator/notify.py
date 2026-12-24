"""A run's words: the outcomes a run or a task reports, the text of each
notification and the kind it is sent as."""

from __future__ import annotations

from enum import Enum

from foundation.alert_send import NotificationSettingsProtocol, notify


class Outcome(Enum):
    """Every terminal state a run or a task can report through notify()."""
    TASK_DONE = "task_done"
    RUN_DONE = "run_done"
    MANUAL_STOP = "manual_stop"  # a requested stop, a person's or the usage watcher's
    UNCONVERGED = "unconverged"  # a verdict on the work: it did not converge
    HALTED = "halted"  # the run could not go on; no verdict on the work
    ESCALATED = "escalated"
    ERRORED = "errored"  # an error the run does not recognise
    FORCE_QUIT = "force_quit"


_WORDS: dict[Outcome, str] = {
    Outcome.TASK_DONE: "Completed",
    Outcome.RUN_DONE: "Finished",
    Outcome.MANUAL_STOP: "Stopped",
    Outcome.UNCONVERGED: "Unconverged",
    Outcome.HALTED: "Halted",
    Outcome.ESCALATED: "Escalated",
    Outcome.ERRORED: "Errored",
    Outcome.FORCE_QUIT: "Force-quit",
}

_ALERT_TYPES: dict[Outcome, str] = {
    Outcome.TASK_DONE: "task",
    Outcome.RUN_DONE: "done",
    Outcome.MANUAL_STOP: "stop",
    Outcome.UNCONVERGED: "task-fail",
    Outcome.HALTED: "stop",
    Outcome.ESCALATED: "escalation",
    Outcome.ERRORED: "stop",
    Outcome.FORCE_QUIT: "stop",
}


def compose(outcome: Outcome, project: str, detail: str | None, run_summary: str) -> str:
    """Build the notification text: word, then project, then detail (if any), then run summary."""
    lines = [f"{_WORDS[outcome]}: {project}"]
    if detail:
        lines.append(detail)
    lines.append(run_summary)
    return "\n".join(lines)


def report(settings: NotificationSettingsProtocol, outcome: Outcome, project: str, detail: str | None, run_summary: str) -> None:
    """Compose and send a notification for a run/task outcome."""
    notify(settings, compose(outcome, project, detail, run_summary), _ALERT_TYPES[outcome])
