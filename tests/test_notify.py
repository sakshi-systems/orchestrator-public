"""Unit tests for notify() — emoji-prefix mapping and telegram gating — and for the
composer (Outcome, compose(), report()) that builds the text of a run's notification
and selects its alert type, and for Sakshi's own reports."""

from pathlib import Path

import pytest

from foundation import alert_send
from foundation.alert_send import notify
from orchestrator.common_settings import CommonSettings
from orchestrator.notify import Outcome, compose, _ALERT_TYPES
from sakshi.agent_session import HoldReason
from sakshi.alerts import (
    report_head_not_compacted,
    report_head_not_held,
    report_memory_not_looked_at,
    report_review_failure,
    report_start_refused,
    report_ticket_not_started,
    report_ticket_stopped,
    report_tickets_not_looked_at,
    report_time_for_retrospective,
    report_token_not_renewed,
)
from sakshi.reviews import ReviewFailureReason, ReviewRequest
from tests.fakes import common_settings


def _config(telegram_alerts, bot_token="t", chat_id="c") -> CommonSettings:
    return common_settings(
        telegram_bot_token=bot_token,
        telegram_chat_id=chat_id,
        telegram_alerts=telegram_alerts,
    )


@pytest.fixture
def sent(monkeypatch):
    """Monkeypatch send_telegram with a recorder; never hits the network."""
    recorded = []

    def _fake_send_telegram(token, chat_id, text):
        recorded.append(text)

    monkeypatch.setattr(alert_send, "send_telegram", _fake_send_telegram)
    return recorded


# ---------------------------------------------------------------------------
# notify() — emoji-prefix mapping
# ---------------------------------------------------------------------------

ALL_ALERTS = ["task-fail", "stop", "task", "done", "whatever"]


def test_task_fail_alert_prefixed_red(sent):
    """Should prefix the message with 🔴 for alert_type 'task-fail'."""
    config = _config(ALL_ALERTS)
    notify(config, "some message", "task-fail")
    assert sent[0].startswith("🔴")


# ---------------------------------------------------------------------------
# notify() — gating (silent no-op)
# ---------------------------------------------------------------------------


def test_alert_type_not_listed_sends_nothing(sent):
    """Should send nothing when alert_type is not present in config.telegram_alerts."""
    config = _config(["task"])
    notify(config, "some message", "stop")
    assert sent == []


def test_missing_bot_token_sends_nothing(sent):
    """Should send nothing when telegram_bot_token is None, even though alert_type is listed and chat_id is set."""
    config = _config(["stop"], bot_token=None)
    notify(config, "some message", "stop")
    assert sent == []


# ---------------------------------------------------------------------------
# compose() — envelope order: word, project, detail (if any), run summary
# ---------------------------------------------------------------------------


def test_compose_with_detail_orders_word_project_detail_summary():
    """Should join word-and-project, then detail, then run summary, in that order, when
    detail is truthy."""
    text = compose(Outcome.HALTED, "myproject", "some detail", "Ran for 1m 0s · 2 tasks done")
    assert text == "Halted: myproject\nsome detail\nRan for 1m 0s · 2 tasks done"


# ---------------------------------------------------------------------------
# _ALERT_TYPES — every Outcome maps to the token its site passes today
# ---------------------------------------------------------------------------


def test_alert_types_covers_every_outcome_with_the_pinned_token():
    """Should map every Outcome member to exactly the alert token that outcome's call
    site passed before composition moved into notify.py, so a telegram_alerts list
    written before this change keeps selecting the same alerts."""
    assert _ALERT_TYPES == {
        Outcome.TASK_DONE: "task",
        Outcome.RUN_DONE: "done",
        Outcome.MANUAL_STOP: "stop",
        Outcome.UNCONVERGED: "task-fail",
        Outcome.HALTED: "stop",
        Outcome.ESCALATED: "escalation",
        Outcome.ERRORED: "stop",
        Outcome.FORCE_QUIT: "stop",
    }


# ---------------------------------------------------------------------------
# A failed review's report: fixed lines, one send, gated like any stop
# ---------------------------------------------------------------------------

REVIEW_FAILURES = [
    (ReviewFailureReason.NO_ROLE_REPORTED, "no role reported"),
    (ReviewFailureReason.STORAGE_FAILED,
     "Sakshi could not write the review's files"),
]


def _review_request() -> ReviewRequest:
    return ReviewRequest(repository="owner/name", number=1,
                         head_commit="a" * 40,
                         head_repository="owner/name")


@pytest.mark.parametrize(("reason", "clause"), REVIEW_FAILURES)
def test_a_failed_review_is_reported_once_with_fixed_lines(
        sent, reason, clause):
    report_review_failure(_config(["stop"]), _review_request(), reason)
    assert sent == [f"\U0001f7e1 Review failed: owner/name#1\n"
                    f"Reason: {clause}\n"
                    f"Head commit: {'a' * 40}"]


# ---------------------------------------------------------------------------
# A head that is not held: two fixed lines, one send, gated like any stop
# ---------------------------------------------------------------------------

HEAD_FOLDER = "/work/repo/.ai-factory/architects/someone/01"

NOT_HELD = [
    (HoldReason.LOAD_REFUSED, "the agent refused the load"),
    (HoldReason.ADAPTER_MISSING,
     "the agent's adapter is missing or cannot be started"),
    (HoldReason.LOAD_UNANSWERED, "the agent did not answer the load"),
    (HoldReason.AGENT_NOT_ENDED, "its agent could not be ended"),
    (HoldReason.AGENT_ENDED,
     "its agent ended again within a minute of its load"),
]


@pytest.mark.parametrize(("reason", "clause"), NOT_HELD)
def test_a_head_not_held_is_reported_once_with_fixed_lines(
        sent, reason, clause):
    report_head_not_held(_config(["stop"]), HEAD_FOLDER, reason)
    assert sent == [f"\U0001f7e1 Head not held: {HEAD_FOLDER}\n"
                    f"Reason: {clause}"]


def test_every_reason_a_head_is_not_held_has_its_clause():
    assert {reason for reason, _clause in NOT_HELD} == set(HoldReason)


def test_a_head_not_held_is_not_reported_where_stop_is_not_listed(sent):
    report_head_not_held(_config(["task-fail", "done"]), HEAD_FOLDER,
                         HoldReason.LOAD_REFUSED)
    assert sent == []


# ---------------------------------------------------------------------------
# A head not compacted: two fixed lines, one send, gated like any stop
# ---------------------------------------------------------------------------


def test_a_head_not_compacted_is_reported_once_with_fixed_lines(sent):
    report_head_not_compacted(_config(["stop"]), HEAD_FOLDER)
    assert sent == [f"\U0001f7e1 Head not compacted: {HEAD_FOLDER}\n"
                    f"Reason: no completed compaction was seen"]


def test_a_head_not_compacted_is_not_reported_where_stop_is_not_listed(sent):
    report_head_not_compacted(_config(["task-fail", "done"]), HEAD_FOLDER)
    assert sent == []


# ---------------------------------------------------------------------------
# A start that was refused: two fixed lines, one send, gated like any stop
# ---------------------------------------------------------------------------


def test_a_refused_start_is_reported_once_with_fixed_lines(sent):
    report_start_refused(_config(["stop"]), Path("/state/sakshi.log"))
    assert sent == ["\U0001f7e1 Sakshi did not start\n"
                    "Reason: his start was refused, and the log says why: "
                    "/state/sakshi.log"]


# ---------------------------------------------------------------------------
# Tickets not looked at: two fixed lines, one send, gated like any stop
# ---------------------------------------------------------------------------


def test_tickets_not_looked_at_are_reported_once_with_fixed_lines(sent):
    report_tickets_not_looked_at(_config(["stop"]), Path("/state/sakshi.log"),
                                 Path("/work/repo"))
    assert sent == ["\U0001f7e1 Tickets not looked at: /work/repo\n"
                    "Reason: the look failed, and the log says why: "
                    "/state/sakshi.log"]


# ---------------------------------------------------------------------------
# The App's token not renewed: two fixed lines, one send, gated like any stop
# ---------------------------------------------------------------------------


def test_a_token_not_renewed_is_reported_once_with_fixed_lines(sent):
    report_token_not_renewed(_config(["stop"]), Path("/state/sakshi.log"),
                             4242)
    assert sent == ["\U0001f7e1 GitHub token not renewed: 4242\n"
                    "Reason: the App gave no new token, and the log says why: "
                    "/state/sakshi.log"]


# ---------------------------------------------------------------------------
# A ticket not started: two fixed lines, one send, gated like any stop
# ---------------------------------------------------------------------------


def test_a_ticket_not_started_is_reported_once_with_fixed_lines(sent):
    report_ticket_not_started(_config(["stop"]), Path("/state/sakshi.log"),
                              Path("/work/repo"), 7)
    assert sent == ["\U0001f7e1 Ticket not started: /work/repo #7\n"
                    "Reason: no start was confirmed, and the log says why: "
                    "/state/sakshi.log"]


# ---------------------------------------------------------------------------
# A ticket stopped: two fixed lines, one send, gated like any stop
# ---------------------------------------------------------------------------


def test_a_ticket_stopped_is_reported_once_with_fixed_lines(sent):
    report_ticket_stopped(_config(["stop"]), Path("/state/sakshi.log"),
                          Path("/work/repo"), 7)
    assert sent == ["\U0001f7e1 Ticket stopped: /work/repo #7\n"
                    "Reason: its run ended with FAIL, and the log says where "
                    "its account lies: /state/sakshi.log. Mention me in the "
                    "ticket once it is mended"]


# ---------------------------------------------------------------------------
# A time for a retrospective: two fixed lines, one send, gated like any stop
# ---------------------------------------------------------------------------


def test_a_time_for_retrospective_is_reported_once_with_fixed_lines(sent):
    report_time_for_retrospective(_config(["stop"]), Path("/work/repo"))
    assert sent == ["\U0001f7e1 Time for a retrospective: /work/repo\n"
                    "Reason: its memory has grown, and I hold no head there "
                    "to tell"]


# ---------------------------------------------------------------------------
# A memory not looked at: two fixed lines, one send, gated like any stop
# ---------------------------------------------------------------------------


def test_a_memory_not_looked_at_is_reported_once_with_fixed_lines(sent):
    report_memory_not_looked_at(_config(["stop"]), Path("/state/sakshi.log"),
                                Path("/work/repo"))
    assert sent == ["\U0001f7e1 Memory not looked at: /work/repo\n"
                    "Reason: the look failed, and the log says why: "
                    "/state/sakshi.log"]
