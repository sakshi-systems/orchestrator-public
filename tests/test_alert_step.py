"""Unit tests for the scenario's alert step: what each kind of alert says to the
person, with the send replaced by a recorder."""

import pytest

from foundation import alert_send
from orchestrator import run_line as run_line_module
from orchestrator.alert_step import AlertStep
from orchestrator.ports import StepCall, StepResult
from orchestrator.run_line import RunLine
from tests.fakes import common_settings

ALL_KINDS = ["task", "done", "task-fail", "escalation"]


@pytest.fixture
def sent(monkeypatch):
    """Monkeypatch send_telegram with a recorder, which never hits the network, and
    the run's elapsed time with a fixed one."""
    recorded = []

    def _fake_send_telegram(token, chat_id, text):
        recorded.append(text)

    monkeypatch.setattr(alert_send, "send_telegram", _fake_send_telegram)
    monkeypatch.setattr(run_line_module, "_run_elapsed", lambda: "41m 10s")
    return recorded


def _run(project_dir, kind, named, *, roadmap="alice") -> StepResult:
    common = common_settings(
        telegram_bot_token="t",
        telegram_chat_id="c",
        telegram_alerts=ALL_KINDS,
    )
    step = AlertStep(
        common=common,
        project_dir=project_dir,
        run_line=RunLine(scenario="top", arguments={"source": "billing"}, summary=None),
        roadmap=roadmap,
    )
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
    """Should send one message with the kind's colour and word and end `done`:
    the task with its roadmap and the time alone where the kind names the task,
    and the scenario with its arguments, and no task, where it does not."""
    result = _run(tmp_path, kind, {"task": "1.2"})

    assert result == StepResult("done")
    assert len(sent) == 1
    said = ["alice 1.2", "Ran for 41m 10s"] if names_task else ["top, source=billing · Ran for 41m 10s"]
    assert sent[0].split("\n") == [f"{colour} {word}: {tmp_path.name}", *said]


def test_the_task_is_named_alone_where_no_roadmap_is_declared(sent, tmp_path):
    """Should say the task's address without a roadmap before it."""
    _run(tmp_path, "task", {"task": "1.2"}, roadmap=None)

    assert len(sent) == 1
    assert sent[0].split("\n") == [f"🟢 Completed: {tmp_path.name}", "1.2", "Ran for 41m 10s"]


@pytest.mark.parametrize("named", [{}, {"task": ""}])
def test_no_task_held_leaves_no_detail(sent, tmp_path, named):
    """Should send no detail, and the scenario with its arguments on the last
    line, where the kind names the task and the run holds none."""
    _run(tmp_path, "task", named)

    assert len(sent) == 1
    assert sent[0].split("\n") == [
        f"🟢 Completed: {tmp_path.name}", "top, source=billing · Ran for 41m 10s",
    ]
