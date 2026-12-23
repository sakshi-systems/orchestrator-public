"""Unit tests for notify() — emoji-prefix mapping and telegram gating — and for the
composer (Outcome, compose(), report()) that builds every notification's text and
selects its alert type."""

import pytest

from orchestrator import notify as notify_module
from orchestrator.common_settings import CommonSettings
from orchestrator.notify import (
    Outcome,
    compose,
    notify,
    report_review_failure,
    _ALERT_TYPES,
)
from orchestrator.reviews import ReviewFailureReason, ReviewRequest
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

    monkeypatch.setattr(notify_module, "send_telegram", _fake_send_telegram)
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
