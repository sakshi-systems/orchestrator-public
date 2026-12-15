from __future__ import annotations

import json

import pytest

from orchestrator import main as main_module
from orchestrator.errors import EscalationError, HaltError, PipelineStopError, RunStoppedError
from orchestrator.run_record import RunRecord
from orchestrator.scenario_file import Cycle, Scenario, Step
from orchestrator.scenario_run import PositionMiss, StartPoint, resolve_position, run_scenario, top_of


class StepFailed(Exception):
    pass


class LoggingRecord:
    """A run record that logs its calls into a list the steps may share."""

    def __init__(self, events: list | None = None) -> None:
        self.events = [] if events is None else events

    def read(self) -> None:
        return None

    def write(self, position) -> None:
        self.events.append(("write", tuple(position)))

    def remove(self) -> None:
        self.events.append(("remove",))


def _logged(events: list, outcomes: dict[str, list] | None = None):
    """A step callable logging its value into `events`. A value named in
    `outcomes` takes the next of its list, an exception being raised; any other
    value returns "ok"."""

    def run(value, options):
        events.append(("step", value))
        if outcomes is None or value not in outcomes:
            return "ok"
        outcome = outcomes[value].pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    return run


def test_steps_run_in_order_once_with_their_values():
    calls: list[tuple[str, str]] = []

    def record(name: str):
        def run(value, options):
            calls.append((name, value))
            return "ok"

        return run

    kinds = {"a": record("a"), "b": record("b")}
    scenario = Scenario(steps=(Step("a", "x"), Step("b", "y"), Step("a", "z")))

    run_scenario(scenario, kinds, LoggingRecord(), top_of(scenario))

    assert calls == [("a", "x"), ("b", "y"), ("a", "z")]


def test_step_options_reach_the_callable_as_given():
    seen: list[object] = []

    def run(value, options):
        seen.append((value, options))
        return "ok"

    scenario = Scenario(steps=(Step("a", "x", {"stop": "closure-owed"}), Step("a", "y")))

    run_scenario(scenario, {"a": run}, LoggingRecord(), top_of(scenario))

    assert seen == [("x", {"stop": "closure-owed"}), ("y", {})]


def test_raising_step_stops_the_scenario():
    calls: list[tuple[str, str]] = []
    failure = StepFailed("second step")

    def ok(value, options):
        calls.append(("a", value))
        return "ok"

    def fail(value, options):
        calls.append(("b", value))
        raise failure

    scenario = Scenario(steps=(Step("a", "x"), Step("b", "y"), Step("a", "z")))

    with pytest.raises(StepFailed) as raised:
        run_scenario(scenario, {"a": ok, "b": fail}, LoggingRecord(), top_of(scenario))

    assert raised.value is failure
    assert calls == [("a", "x"), ("b", "y")]


def test_cycle_repeats_its_steps_until_one_returns_until_then_the_scenario_goes_on():
    calls: list[str] = []
    b_passes = 0

    def a(value, options):
        calls.append(value)
        return "again"

    def b(value, options):
        nonlocal b_passes
        b_passes += 1
        calls.append(value)
        return "stop" if b_passes == 2 else "again"

    scenario = Scenario(
        steps=(Cycle("stop", (Step("a", "a"), Step("b", "b"))), Step("a", "after"))
    )

    run_scenario(scenario, {"a": a, "b": b}, LoggingRecord(), top_of(scenario))

    assert calls == ["a", "b", "a", "b", "after"]


def test_cycle_ends_at_the_first_member_returning_until_and_skips_the_rest_of_the_pass():
    calls: list[str] = []

    def first(value, options):
        calls.append(value)
        return "stop"

    def later(value, options):
        calls.append(value)
        return "ok"

    scenario = Scenario(steps=(Cycle("stop", (Step("f", "first"), Step("l", "later"))),))

    run_scenario(scenario, {"f": first, "l": later}, LoggingRecord(), top_of(scenario))

    assert calls == ["first"]


def test_an_outcome_no_cycle_names_lets_a_plain_step_go_on():
    calls: list[str] = []

    def run(value, options):
        calls.append(value)
        return "closure-owed"

    scenario = Scenario(steps=(Step("a", "x"), Step("a", "y")))

    run_scenario(scenario, {"a": run}, LoggingRecord(), top_of(scenario))

    assert calls == ["x", "y"]


def test_exception_inside_a_cycle_ends_the_scenario():
    calls: list[str] = []
    failure = StepFailed("in the cycle")

    def ok(value, options):
        calls.append(value)
        return "again"

    def fail(value, options):
        calls.append(value)
        raise failure

    scenario = Scenario(
        steps=(Cycle("stop", (Step("a", "a"), Step("b", "b"))), Step("a", "after"))
    )

    with pytest.raises(StepFailed) as raised:
        run_scenario(scenario, {"a": ok, "b": fail}, LoggingRecord(), top_of(scenario))

    assert raised.value is failure
    assert calls == ["a", "b"]


def test_the_first_place_is_written_before_the_first_step_and_each_later_one_as_the_move_on():
    events: list = []
    scenario = Scenario(steps=(Step("a", "x"), Step("a", "y"), Step("a", "z")))

    run_scenario(scenario, {"a": _logged(events)}, LoggingRecord(events), top_of(scenario))

    assert events == [
        ("write", ("0-x",)),
        ("step", "x"),
        ("write", ("1-y",)),
        ("step", "y"),
        ("write", ("2-z",)),
        ("step", "z"),
        ("remove",),
    ]


def test_a_cycle_moves_member_by_member_and_back_to_the_first_then_on_to_the_next_item():
    events: list = []
    scenario = Scenario(
        steps=(Cycle("stop", (Step("a", "a"), Step("a", "b"))), Step("a", "after"))
    )
    step = _logged(events, {"a": ["ok", "ok"], "b": ["ok", "stop"]})

    run_scenario(scenario, {"a": step}, LoggingRecord(events), top_of(scenario))

    assert events == [
        ("write", ("0-cycle", "0-a")),
        ("step", "a"),
        ("write", ("0-cycle", "1-b")),
        ("step", "b"),
        ("write", ("0-cycle", "0-a")),
        ("step", "a"),
        ("write", ("0-cycle", "1-b")),
        ("step", "b"),
        ("write", ("1-after",)),
        ("step", "after"),
        ("remove",),
    ]


def test_a_member_returning_until_skips_the_later_members_and_moves_to_the_next_item():
    events: list = []
    scenario = Scenario(
        steps=(
            Step("a", "before"),
            Cycle("stop", (Step("a", "a"), Step("a", "b"))),
            Step("a", "after"),
        )
    )

    run_scenario(scenario, {"a": _logged(events, {"a": ["stop"]})}, LoggingRecord(events), top_of(scenario))

    assert events == [
        ("write", ("0-before",)),
        ("step", "before"),
        ("write", ("1-cycle", "0-a")),
        ("step", "a"),
        ("write", ("2-after",)),
        ("step", "after"),
        ("remove",),
    ]


def test_an_end_by_until_of_a_last_cycle_removes_the_record():
    events: list = []
    scenario = Scenario(steps=(Cycle("stop", (Step("a", "a"), Step("a", "b"))),))

    run_scenario(scenario, {"a": _logged(events, {"b": ["stop"]})}, LoggingRecord(events), top_of(scenario))

    assert events == [
        ("write", ("0-cycle", "0-a")),
        ("step", "a"),
        ("write", ("0-cycle", "1-b")),
        ("step", "b"),
        ("remove",),
    ]


def test_a_normal_return_with_the_stop_requested_removes_the_record(monkeypatch):
    monkeypatch.setattr(main_module.state, "stop_requested", False)
    events: list = []

    def stop(value, options):
        main_module.state.stop_requested = True
        return "ok"

    scenario = Scenario(steps=(Step("a", "x"),))
    run_scenario(scenario, {"a": stop}, LoggingRecord(events), top_of(scenario))

    assert events == [("write", ("0-x",)), ("remove",)]


_ENDS = [HaltError, EscalationError, PipelineStopError, RunStoppedError, RuntimeError]


@pytest.mark.parametrize("error", _ENDS)
def test_an_end_by_an_exception_leaves_the_record_at_the_step_that_raised(error):
    events: list = []
    scenario = Scenario(steps=(Step("a", "x"), Step("a", "y"), Step("a", "z")))
    step = _logged(events, {"y": [error("the second step ends the run")]})

    with pytest.raises(error):
        run_scenario(scenario, {"a": step}, LoggingRecord(events), top_of(scenario))

    assert events == [
        ("write", ("0-x",)),
        ("step", "x"),
        ("write", ("1-y",)),
        ("step", "y"),
    ]


@pytest.mark.parametrize("error", _ENDS)
def test_the_record_file_keeps_the_position_after_an_end_by_an_exception(tmp_path, error):
    record = RunRecord(tmp_path, "s", (), "ROADMAP.md")
    scenario = Scenario(
        steps=(Step("a", "x"), Cycle("stop", (Step("a", "a"), Step("a", "b"))))
    )
    step = _logged([], {"b": [error("the cycle's second member ends the run")]})

    with pytest.raises(error):
        run_scenario(scenario, {"a": step}, record, top_of(scenario))

    assert json.loads(record.path.read_text(encoding="utf-8")) == {
        "position": ["1-cycle", "1-b"]
    }


def test_the_top_of_a_scenario_whose_first_item_is_a_cycle_names_its_first_member():
    events: list = []
    scenario = Scenario(steps=(Cycle("stop", (Step("a", "a"), Step("a", "b"))),))

    assert top_of(scenario) == StartPoint(0, 0)

    run_scenario(scenario, {"a": _logged(events, {"a": ["stop"]})}, LoggingRecord(events), top_of(scenario))

    assert events[0] == ("write", ("0-cycle", "0-a"))


def test_the_top_of_a_scenario_whose_first_item_is_a_plain_step_names_no_member():
    assert top_of(Scenario(steps=(Step("a", "x"),))) == StartPoint(0, None)


_RESUMED = Scenario(steps=(Step("a", "x"), Cycle("stop", (Step("a", "walk"), Step("a", "close")))))


@pytest.mark.parametrize(
    "position, start",
    [
        (["0-x"], StartPoint(0, None)),
        (["1-cycle", "0-walk"], StartPoint(1, 0)),
        (["1-cycle", "1-close"], StartPoint(1, 1)),
    ],
)
def test_a_position_resolves_to_its_step_or_cycle_member(position, start):
    assert resolve_position(_RESUMED, position) == start


def test_a_position_of_a_later_plain_step_resolves_to_its_index():
    scenario = Scenario(steps=(Step("a", "x"), Step("a", "y")))

    assert resolve_position(scenario, ["1-y"]) == StartPoint(1, None)


@pytest.mark.parametrize(
    "position, missing",
    [
        (["0-y"], "0-y"),
        (["2-x"], "2-x"),
        (["0-x", "0-walk"], "0-x/0-walk"),
        (["1-cycle"], "1-cycle"),
        (["1-cycle", "0-walk", "0-walk"], "1-cycle/0-walk/0-walk"),
        (["1-cycle", "1-walk"], "1-cycle/1-walk"),
        (["1-cycle", "2-walk"], "1-cycle/2-walk"),
        (["01-cycle", "0-walk"], "01-cycle/0-walk"),
        (["\u00b2-x"], "\u00b2-x"),
        ([], "an empty position"),
    ],
    ids=[
        "other-value", "index-gone", "too-deep-for-a-step", "no-member", "too-deep-for-a-cycle",
        "other-member-value", "member-index-gone", "padded-index", "superscript-index", "empty",
    ],
)
def test_a_position_the_scenario_does_not_hold_is_a_miss_naming_it_whole(position, missing):
    with pytest.raises(PositionMiss) as miss:
        resolve_position(_RESUMED, position)

    assert str(miss.value) == missing


def test_a_restart_at_a_cycle_member_runs_it_again_and_the_next_pass_begins_at_the_first():
    events: list = []
    step = _logged(events, {"close": ["ok", "stop"]})

    run_scenario(_RESUMED, {"a": step}, LoggingRecord(events), StartPoint(1, 1))

    assert events == [
        ("write", ("1-cycle", "1-close")),
        ("step", "close"),
        ("write", ("1-cycle", "0-walk")),
        ("step", "walk"),
        ("write", ("1-cycle", "1-close")),
        ("step", "close"),
        ("remove",),
    ]


def test_a_restart_at_a_later_step_writes_absolute_places_and_runs_nothing_before_it():
    events: list = []
    scenario = Scenario(steps=tuple(Step("a", value) for value in "wxyz"))

    run_scenario(scenario, {"a": _logged(events)}, LoggingRecord(events), StartPoint(2, None))

    assert events == [
        ("write", ("2-y",)),
        ("step", "y"),
        ("write", ("3-z",)),
        ("step", "z"),
        ("remove",),
    ]
