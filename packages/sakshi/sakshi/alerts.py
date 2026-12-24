"""What Sakshi reports to the person, each in fixed lines: a failed review, a
head that is not held, a head that is not compacted, a start that was
refused."""

from __future__ import annotations

from pathlib import Path

from foundation.alert_send import NotificationSettingsProtocol, notify

from .agent_session import NOT_HELD_CLAUSES, HoldReason
from .reviews import ReviewFailureReason, ReviewRequest


# The clause of each reason a review fails, fixed: no free text, no
# path and nothing an agent wrote reaches the person.
_REVIEW_FAILURE_CLAUSES: dict[ReviewFailureReason, str] = {
    ReviewFailureReason.NO_ROLE_REPORTED: "no role reported",
    ReviewFailureReason.MUSAFIR_GAVE_NO_OUTPUT: "the musafir gave no output",
    ReviewFailureReason.STOP_CUT_THE_REVIEW: "a stop cut the review",
    ReviewFailureReason.WORKSPACE_NOT_LAID: "the workspace could not be laid",
    ReviewFailureReason.STORAGE_FAILED:
        "Sakshi could not write the review's files",
}


def report_review_failure(settings: NotificationSettingsProtocol,
                          request: ReviewRequest,
                          reason: ReviewFailureReason) -> None:
    """Compose and send the fixed three lines of a failed review, one
    send, as a stop: the machine got in the way and no verdict is given
    on the pull request. The text carries nothing an agent wrote."""
    text = "\n".join([
        f"Review failed: {request.repository}#{request.number}",
        f"Reason: {_REVIEW_FAILURE_CLAUSES[reason]}",
        f"Head commit: {request.head_commit}",
    ])
    notify(settings, text, "stop")


def report_head_not_held(settings: NotificationSettingsProtocol, folder: str,
                         reason: HoldReason) -> None:
    """Compose and send the fixed two lines of a head that is not held, one
    send, as a stop. The text carries nothing an agent wrote."""
    text = "\n".join([
        f"Head not held: {folder}",
        f"Reason: {NOT_HELD_CLAUSES[reason]}",
    ])
    notify(settings, text, "stop")


def report_head_not_compacted(settings: NotificationSettingsProtocol,
                              folder: str) -> None:
    """Compose and send the fixed two lines of a head for which no completed
    compaction was seen, one send, as a stop. The text carries nothing an
    agent wrote."""
    text = "\n".join([
        f"Head not compacted: {folder}",
        "Reason: no completed compaction was seen",
    ])
    notify(settings, text, "stop")


def report_start_refused(settings: NotificationSettingsProtocol,
                         log: Path) -> None:
    """Compose and send the fixed two lines of a start that was refused, one
    send, as a stop. The refusal's own text stays out of it, since it can
    hold a key's name or git's words."""
    text = "\n".join([
        "Sakshi did not start",
        f"Reason: her start was refused, and the log says why: {log}",
    ])
    notify(settings, text, "stop")
