"""What Sakshi reports to the person, each in fixed lines: a failed review, a
head that is not held, a head that is not compacted, a start that was
refused, tickets not looked at, a ticket not started, a ticket whose run
ended with ``FAIL``, the App's token that was not renewed, a time for a
retrospective where no head is held to be told, a memory not looked at."""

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
        f"Reason: his start was refused, and the log says why: {log}",
    ])
    notify(settings, text, "stop")


def report_tickets_not_looked_at(settings: NotificationSettingsProtocol,
                                 log: Path, checkout: Path) -> None:
    """Compose and send the fixed two lines of a project whose tickets were
    not looked at, one send, as a stop. The text carries nothing of the
    commands' own words."""
    text = "\n".join([
        f"Tickets not looked at: {checkout}",
        f"Reason: the look failed, and the log says why: {log}",
    ])
    notify(settings, text, "stop")


def report_ticket_not_started(settings: NotificationSettingsProtocol,
                              log: Path, checkout: Path, number: int) -> None:
    """Compose and send the fixed two lines of a ticket that was not
    started, one send, as a stop. The text carries nothing of the commands'
    own words."""
    text = "\n".join([
        f"Ticket not started: {checkout} #{number}",
        f"Reason: no start was confirmed, and the log says why: {log}",
    ])
    notify(settings, text, "stop")


def report_ticket_stopped(settings: NotificationSettingsProtocol,
                          log: Path, checkout: Path, number: int) -> None:
    """Compose and send the fixed two lines of a ticket whose run ended with
    ``FAIL``, one send, as a stop. The text carries nothing of the commands'
    own words."""
    text = "\n".join([
        f"Ticket stopped: {checkout} #{number}",
        "Reason: its run ended with FAIL, and the log says where its account "
        f"lies: {log}. Mention me in the ticket once it is mended",
    ])
    notify(settings, text, "stop")


def report_token_not_renewed(settings: NotificationSettingsProtocol,
                             log: Path, app_id: int) -> None:
    """Compose and send the fixed two lines of an App's token that was not
    renewed, one send, as a stop. The text carries nothing of the failure's
    own words."""
    text = "\n".join([
        f"GitHub token not renewed: {app_id}",
        f"Reason: the App gave no new token, and the log says why: {log}",
    ])
    notify(settings, text, "stop")


def report_time_for_retrospective(settings: NotificationSettingsProtocol,
                                  repository: Path) -> None:
    """Compose and send the fixed two lines of a repository whose memory has
    grown and whose list holds no head to tell, one send, as a stop."""
    text = "\n".join([
        f"Time for a retrospective: {repository}",
        "Reason: its memory has grown, and I hold no head there to tell",
    ])
    notify(settings, text, "stop")


def report_memory_not_looked_at(settings: NotificationSettingsProtocol,
                                log: Path, repository: Path) -> None:
    """Compose and send the fixed two lines of a repository whose memory was
    not looked at, one send, as a stop. The text carries nothing of the
    command's own words."""
    text = "\n".join([
        f"Memory not looked at: {repository}",
        f"Reason: the look failed, and the log says why: {log}",
    ])
    notify(settings, text, "stop")
