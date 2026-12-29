"""Unit tests for the line a scenario run says of itself at the end of an alert,
the scenario's own `summary` included, with the elapsed time replaced by a fixed
one."""

import pytest

from orchestrator import run_line as run_line_module
from orchestrator.run_line import RunLine


@pytest.fixture(autouse=True)
def elapsed(monkeypatch):
    monkeypatch.setattr(run_line_module, "_run_elapsed", lambda: "41m 10s")


def test_a_scenario_without_arguments_says_its_name_alone():
    """Should lay nothing between the scenario's name and the time."""
    line = RunLine(scenario="retrospective", arguments={}, summary=None)

    assert line() == "retrospective · Ran for 41m 10s"


def test_the_arguments_stand_in_declared_order():
    """Should say each argument as name=value in the order they are given."""
    line = RunLine(scenario="reverse", arguments={"source": "billing", "depth": "full"}, summary=None)

    assert line() == "reverse, source=billing, depth=full · Ran for 41m 10s"


def test_the_line_of_an_alert_that_names_a_task_says_the_time_alone():
    """Should leave out the scenario and its arguments."""
    line = RunLine(scenario="implement", arguments={"roadmap": "alice"}, summary=None)

    assert line.of_task() == "Ran for 41m 10s"


def test_the_summary_is_filled_with_an_argument_and_a_value():
    """Should end in the scenario's line, each value put in as it is."""
    line = RunLine(scenario="reverse", arguments={"source": "billing"}, summary="{source}: {task}")
    line.hold({"task": "Fix the door"})

    assert line() == "reverse, source=billing · Ran for 41m 10s · billing: Fix the door"


@pytest.mark.parametrize("summary", ["{tasks} of {phase}", None], ids=["one-of-two-not-held", "none-declared"])
def test_the_line_ends_at_the_time_where_the_summary_cannot_be_said(summary):
    """Should leave out the whole of the scenario's line, never a part of it."""
    line = RunLine(scenario="implement", arguments={"roadmap": "alice"}, summary=summary)
    line.hold({"tasks": "7"})

    assert line() == "implement, roadmap=alice · Ran for 41m 10s"


def test_the_line_of_an_alert_that_names_a_task_ends_in_the_summary():
    """Should say the time and the scenario's line, without the scenario's name."""
    line = RunLine(scenario="implement", arguments={"roadmap": "alice"}, summary="{tasks} tasks done")
    line.hold({"tasks": "7"})

    assert line.of_task() == "Ran for 41m 10s · 7 tasks done"
