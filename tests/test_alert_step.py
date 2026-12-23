"""Unit tests for the scenario's alert step: what each kind of alert says to the
person, with the send replaced by a recorder."""

import pytest

from orchestrator import notify as notify_module
from orchestrator.alert_step import AlertStep
from orchestrator.ports import StepCall, StepResult
from tests.fakes import common_settings

ALL_KINDS = ["task", "done", "task-fail", "escalation"]


@pytest.fixture
def sent(monkeypatch):
    """Monkeypatch send_telegram with a recorder; never hits the network."""
    recorded = []

    def _fake_send_telegram(token, chat_id, text):
        recorded.append(text)

    monkeypatch.setattr(notify_module, "send_telegram", _fake_send_telegram)
    return recorded


def _run(project_dir, kind, named) -> StepResult:
    common = common_settings(
        telegram_bot_token="t",
        telegram_chat_id="c",
        telegram_alerts=ALL_KINDS,
    )
    step = AlertStep(common=common, project_dir=project_dir)
    return step(StepCall(kind, {}, ("0-alert",), named))


@pytest.mark.parametrize(
    ("kind", "colour", "word", "names_task"),
    [
        ("task", "🟢", "Completed", True),
        ("done", "🟢", "Finished", False),
        ("task-fail", "🔴", "Unconverged", True),
        ("escalation", "🔵", "Escalated", False),
    ],
)
def test_each_kind_sends_its_colour_word_and_task(sent, tmp_path, kind, colour, word, names_task):
    """Should send one message with the kind's colour and word, naming the task
    only where the kind does, and end `done`."""
    result = _run(tmp_path, kind, {"task": "1.2"})

    assert result == StepResult("done")
    assert len(sent) == 1
    lines = sent[0].split("\n")
    assert lines[0] == f"{colour} {word}: {tmp_path.name}"
    assert ("1.2" in lines) is names_task


@pytest.mark.parametrize("named", [{}, {"task": ""}])
def test_no_task_held_leaves_no_detail(sent, tmp_path, named):
    """Should send only the first line and the run summary where the kind names
    the task and the run holds none."""
    _run(tmp_path, "task", named)

    assert len(sent) == 1
    lines = sent[0].split("\n")
    assert len(lines) == 2
    assert lines[0] == f"🟢 Completed: {tmp_path.name}"
    assert lines[1].startswith("Ran for ")
