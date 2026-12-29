from __future__ import annotations

from pathlib import Path

import pytest

from orchestrator.errors import HaltError
from orchestrator.exchange import answer_copy
from orchestrator.ports import StepResult
from orchestrator.scenario_file import Cycle, Scenario, ScenarioCall, Step
from orchestrator.scenario_run import (
    PositionMiss,
    RunCall,
    ScenarioEnd,
    StartPoint,
    resolve_position,
    run_scenario,
    top_of,
)


class StepFailed(Exception):
    pass


_CALLS = Path("/calls")


class LoggingRecord:
    """A run record that logs its writes, takes and removal into a list the steps
    may share, keeps a copy of the names and of the printed values each write
    carried, and holds the rollback target a test scripts with `set_target`."""

    def __init__(self, events: list | None = None) -> None:
        self.events = [] if events is None else events
        self.written: list[dict] = []
        self.written_values: list[dict] = []
        self._target: tuple[list[str], dict, dict] | None = None
        self._taken: tuple[list[str], dict, dict] | None = None

    def read(self) -> tuple[list[str], dict, dict] | None:
        return self._taken

    def set_target(self, place, deposits=None, values=None) -> None:
        """Record `place` as the rollback target, a take of which leaves
        `deposits` and `values` to be read."""
        self._target = (list(place), dict(deposits or {}), dict(values or {}))

    def standing_target(self) -> list[str] | None:
        return None if self._target is None else list(self._target[0])

    def take_target(self) -> None:
        if self._target is None:
            return
        self.events.append(("take",))
        self._taken, self._target = self._target, None

    def write(self, position, deposits, values) -> None:
        self.events.append(("write", tuple(position)))
        self.written.append(dict(deposits))
        self.written_values.append(dict(values))

    def deposit_path(self, place) -> Path:
        return answer_copy(_CALLS, "/".join(place))

    def remove(self) -> None:
        self.events.append(("remove",))


def _logged(events: list, outcomes: dict[str, list] | None = None):
    """A step callable logging its value into `events`. A value named in
    `outcomes` takes the next of its list, an exception being raised; any other
    value returns "ok"."""

    def run(call):
        events.append(("step", call.value))
        if outcomes is None or call.value not in outcomes:
            return StepResult("ok")
        outcome = outcomes[call.value].pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return StepResult(outcome)

    return run


def test_steps_run_in_order_once_with_their_values():
    calls: list[tuple[str, str]] = []

    def record(name: str):
        def run(call):
            calls.append((name, call.value))
            return StepResult("ok")

        return run

    kinds = {"a": record("a"), "b": record("b")}
    scenario = Scenario(steps=(Step("a", "x"), Step("b", "y"), Step("a", "z")))

    run_scenario(scenario, kinds, LoggingRecord(), top_of(scenario), lambda: False)

    assert calls == [("a", "x"), ("b", "y"), ("a", "z")]


def test_cycle_repeats_its_steps_until_one_returns_until_then_the_scenario_goes_on():
    calls: list[str] = []
    b_passes = 0

    def a(call):
        calls.append(call.value)
        return StepResult("again")

    def b(call):
        nonlocal b_passes
        b_passes += 1
        calls.append(call.value)
        return StepResult("stop" if b_passes == 2 else "again")

    scenario = Scenario(
        steps=(Cycle("stop", (Step("a", "a"), Step("b", "b"))), Step("a", "after"))
    )

    run_scenario(scenario, {"a": a, "b": b}, LoggingRecord(), top_of(scenario), lambda: False)

    assert calls == ["a", "b", "a", "b", "after"]


def test_exception_inside_a_cycle_ends_the_scenario():
    calls: list[str] = []
    failure = StepFailed("in the cycle")

    def ok(call):
        calls.append(call.value)
        return StepResult("again")

    def fail(call):
        calls.append(call.value)
        raise failure

    scenario = Scenario(
        steps=(Cycle("stop", (Step("a", "a"), Step("b", "b"))), Step("a", "after"))
    )

    with pytest.raises(StepFailed) as raised:
        run_scenario(scenario, {"a": ok, "b": fail}, LoggingRecord(), top_of(scenario), lambda: False)

    assert raised.value is failure
    assert calls == ["a", "b"]


def test_the_first_place_is_written_before_the_first_step_and_each_later_one_as_the_move_on():
    events: list = []
    scenario = Scenario(steps=(Step("a", "x"), Step("a", "y"), Step("a", "z")))

    run_scenario(scenario, {"a": _logged(events)}, LoggingRecord(events), top_of(scenario), lambda: False)

    assert events == [
        ("write", ("0-x",)),
        ("step", "x"),
        ("write", ("1-y",)),
        ("step", "y"),
        ("write", ("2-z",)),
        ("step", "z"),
        ("remove",),
    ]


def test_an_end_by_until_of_a_last_cycle_removes_the_record():
    events: list = []
    scenario = Scenario(steps=(Cycle("stop", (Step("a", "a"), Step("a", "b"))),))

    run_scenario(scenario, {"a": _logged(events, {"b": ["stop"]})}, LoggingRecord(events), top_of(scenario), lambda: False)

    assert events == [
        ("write", ("0-cycle", "1", "0-a")),
        ("step", "a"),
        ("write", ("0-cycle", "1", "1-b")),
        ("step", "b"),
        ("remove",),
    ]


_ENDS = [HaltError, RuntimeError]


@pytest.mark.parametrize("error", _ENDS)
def test_an_end_by_an_exception_leaves_the_record_at_the_step_that_raised(error):
    events: list = []
    scenario = Scenario(steps=(Step("a", "x"), Step("a", "y"), Step("a", "z")))
    step = _logged(events, {"y": [error("the second step ends the run")]})

    with pytest.raises(error):
        run_scenario(scenario, {"a": step}, LoggingRecord(events), top_of(scenario), lambda: False)

    assert events == [
        ("write", ("0-x",)),
        ("step", "x"),
        ("write", ("1-y",)),
        ("step", "y"),
    ]


_RESUMED = Scenario(steps=(Step("a", "x"), Cycle("stop", (Step("a", "walk"), Step("a", "close")))))


def test_a_restart_at_a_cycle_member_runs_it_again_and_the_next_pass_begins_at_the_first():
    events: list = []
    logged = _logged(events, {"close": ["ok", "stop"]})
    places: list[tuple[str, ...]] = []

    def step(call):
        places.append(call.place)
        return logged(call)

    run_scenario(_RESUMED, {"a": step}, LoggingRecord(events), StartPoint(1, 1, 2), lambda: False)

    assert events == [
        ("write", ("1-cycle", "2", "1-close")),
        ("step", "close"),
        ("write", ("1-cycle", "3", "0-walk")),
        ("step", "walk"),
        ("write", ("1-cycle", "3", "1-close")),
        ("step", "close"),
        ("remove",),
    ]
    assert places == [event[1] for event in events if event[0] == "write"]


@pytest.mark.parametrize(("scenario", "first", "moved"), [
    (
        Scenario(steps=(Cycle("stop", (Step("a", "x"), Step("a", "y"))),)),
        ("0-cycle", "1", "0-x"),
        ("0-cycle", "1", "1-y"),
    ),
    (Scenario(steps=(Step("a", "x"), Step("a", "y"))), ("0-x",), ("1-y",)),
], ids=["inside-a-cycle", "between-top-level-items"])
def test_a_stop_requested_during_a_step_ends_the_run_after_the_move_and_before_the_next_step(scenario, first, moved):
    events: list = []
    stop: list[bool] = []

    def step(call):
        events.append(("step", call.value))
        stop.append(True)
        return StepResult("ok")

    end = run_scenario(scenario, {"a": step}, LoggingRecord(events), top_of(scenario), lambda: bool(stop))

    assert end is ScenarioEnd.STOPPED
    assert events == [("write", first), ("step", "x"), ("write", moved)]


def test_a_stop_requested_during_the_last_step_leaves_a_finished_run():
    events: list = []
    stop: list[bool] = []
    scenario = Scenario(steps=(Step("a", "x"),))

    def step(call):
        stop.append(True)
        return StepResult("ok")

    end = run_scenario(scenario, {"a": step}, LoggingRecord(events), top_of(scenario), lambda: bool(stop))

    assert end is ScenarioEnd.FINISHED
    assert events == [("write", ("0-x",)), ("remove",)]


def test_the_names_a_start_holds_are_written_first_and_reach_the_step_as_paths():
    named: list = []
    record = LoggingRecord()
    scenario = Scenario(steps=(Step("a", "x", name="first"), Step("a", "y"), Step("a", "z", name="later")))

    def step(call):
        named.append(dict(call.named))
        return StepResult("ok")

    run_scenario(scenario, {"a": step}, record, StartPoint(1, None, None, {"first": ["0-x"]}), lambda: False)

    assert record.written[0] == {"first": ["0-x"]}
    assert named[0] == {"first": str(record.deposit_path(["0-x"])), "later": ""}


def test_a_step_that_raises_sets_no_name_and_what_the_name_held_stays():
    record = LoggingRecord()
    scenario = Scenario(steps=(Step("a", "x"), Step("a", "y", name="kept"), Step("a", "z", name="fresh")))
    start = StartPoint(0, None, None, {"kept": ["before"]})

    with pytest.raises(StepFailed):
        run_scenario(scenario, {"a": _logged([], {"y": [StepFailed("y")]})}, record, start, lambda: False)

    assert record.written == [{"kept": ["before"]}, {"kept": ["before"]}]


def test_the_step_after_a_cycle_gets_the_deposit_of_the_pass_that_ended_it():
    named: list = []
    record = LoggingRecord()
    scenario = Scenario(steps=(
        Cycle("stop", (Step("a", "walk"), Step("a", "close", name="verdict"))),
        Step("a", "after"),
    ))
    logged = _logged([], {"close": ["ok", "stop"]})

    def step(call):
        if call.value == "after":
            named.append(call.named["verdict"])
        return logged(call)

    run_scenario(scenario, {"a": step}, record, top_of(scenario), lambda: False)

    last = ("0-cycle", "2", "1-close")
    assert record.written[-1] == {"verdict": last}
    assert named == [str(record.deposit_path(last))]


def test_a_printed_value_is_empty_until_printed_then_reaches_the_next_step_and_the_move():
    named: list = []
    record = LoggingRecord()
    scenario = Scenario(steps=(
        Step("a", "take", prints=("task",)),
        Step("a", "take-again", prints=("task",)),
        Step("a", "last"),
    ))
    printed = {"take": {"task": "1.1"}, "take-again": {"task": "1.2"}}

    def step(call):
        named.append(call.named["task"])
        return StepResult("ok", printed.get(call.value, {}))

    run_scenario(scenario, {"a": step}, record, top_of(scenario), lambda: False)

    assert named == ["", "1.1", "1.2"]
    assert record.written == [{}, {"task": ("0-take",)}, {"task": ("1-take-again",)}]
    assert record.written_values == [{}, {"task": "1.1"}, {"task": "1.2"}]


def test_the_values_a_start_holds_are_written_first_and_reach_the_step():
    named: list = []
    record = LoggingRecord()
    scenario = Scenario(steps=(Step("a", "take", prints=("task",)), Step("a", "use")))

    def step(call):
        named.append(dict(call.named))
        return StepResult("ok")

    start = StartPoint(1, None, None, values={"task": "1.1"})
    run_scenario(scenario, {"a": step}, record, start, lambda: False)

    assert record.written_values[0] == {"task": "1.1"}
    assert named == [{"task": "1.1"}]


_BOUNDED = Scenario(steps=(Cycle("stop", (Step("a", "a"), Step("a", "b")), bound="b"), Step("a", "after")))


def test_a_cycle_that_spends_its_bound_ends_exhausted_at_its_last_step_and_keeps_the_record():
    events: list = []
    stop: list[bool] = []
    logged = _logged(events)

    def step(call):
        if call.place == ("0-cycle", "2", "1-b"):
            stop.append(True)
        return logged(call)

    end = run_scenario(
        _BOUNDED, {"a": step}, LoggingRecord(events), top_of(_BOUNDED), lambda: bool(stop), {"b": 2},
    )

    assert end is ScenarioEnd.EXHAUSTED
    assert events == [
        ("write", ("0-cycle", "1", "0-a")),
        ("step", "a"),
        ("write", ("0-cycle", "1", "1-b")),
        ("step", "b"),
        ("write", ("0-cycle", "2", "0-a")),
        ("step", "a"),
        ("write", ("0-cycle", "2", "1-b")),
        ("step", "b"),
    ]


def test_a_last_pass_that_returns_until_has_converged():
    events: list = []
    step = _logged(events, {"b": ["ok", "stop"]})

    end = run_scenario(_BOUNDED, {"a": step}, LoggingRecord(events), top_of(_BOUNDED), lambda: False, {"b": 2})

    assert end is ScenarioEnd.FINISHED
    assert events[-3:] == [("write", ("1-after",)), ("step", "after"), ("remove",)]


@pytest.mark.parametrize(("bound", "steps"), [
    (2, ["b"]),
    (3, ["b", "a", "b"]),
], ids=["the-same-bound", "a-raised-bound"])
def test_a_restart_goes_on_from_the_kept_pass(bound, steps):
    events: list = []

    end = run_scenario(
        _BOUNDED, {"a": _logged(events)}, LoggingRecord(events), StartPoint(0, 1, 2), lambda: False, {"b": bound},
    )

    assert end is ScenarioEnd.EXHAUSTED
    assert [event[1] for event in events if event[0] == "step"] == steps
    assert ("remove",) not in events


def _asked(events: list):
    """A stop check that logs into `events` that it was asked."""

    def stop_requested() -> bool:
        events.append(("asked",))
        return False

    return stop_requested


@pytest.mark.parametrize("steps", [
    (Step("a", "x"), Step("a", "y")),
    (Step("a", "x"),),
], ids=["followed-by-an-item", "the-last-item"])
def test_an_escalating_plain_step_ends_the_run_there_and_keeps_the_record(steps):
    events: list = []
    scenario = Scenario(steps=steps)
    step = _logged(events, {"x": ["ESCALATION"]})

    end = run_scenario(scenario, {"a": step}, LoggingRecord(events), top_of(scenario), _asked(events))

    assert end is ScenarioEnd.ESCALATED
    assert events == [("write", ("0-x",)), ("step", "x")]


def test_an_escalating_member_ends_the_run_inside_its_pass_and_keeps_the_record():
    events: list = []
    step = _logged(events, {"a": ["ESCALATION"]})

    end = run_scenario(_BOUNDED, {"a": step}, LoggingRecord(events), top_of(_BOUNDED), _asked(events), {"b": 2})

    assert end is ScenarioEnd.ESCALATED
    assert events == [("write", ("0-cycle", "1", "0-a")), ("step", "a")]


def test_an_escalation_at_the_bounds_last_step_wins_over_the_spent_bound():
    events: list = []
    step = _logged(events, {"b": ["ESCALATION"]})

    end = run_scenario(_BOUNDED, {"a": step}, LoggingRecord(events), top_of(_BOUNDED), _asked(events), {"b": 1})

    assert end is ScenarioEnd.ESCALATED
    assert events == [
        ("write", ("0-cycle", "1", "0-a")),
        ("step", "a"),
        ("write", ("0-cycle", "1", "1-b")),
        ("asked",),
        ("step", "b"),
    ]


def _answered(value: str, *answers: Step, outcome: str = "yes") -> Step:
    """A step of kind `a` whose `outcome` the steps `answers` answer."""
    return Step("a", value, on={outcome: answers})


def test_an_answered_step_runs_its_branch_passes_over_the_later_items_and_removes_the_record():
    events: list = []
    scenario = Scenario(steps=(_answered("x", Step("a", "p"), Step("a", "q")), Step("a", "later")))
    step = _logged(events, {"x": ["yes"]})

    end = run_scenario(scenario, {"a": step}, LoggingRecord(events), top_of(scenario), _asked(events))

    assert end is ScenarioEnd.FINISHED
    assert events == [
        ("write", ("0-x",)),
        ("step", "x"),
        ("write", ("0-x", "yes", "0-p")),
        ("asked",),
        ("step", "p"),
        ("write", ("0-x", "yes", "1-q")),
        ("asked",),
        ("step", "q"),
        ("remove",),
    ]


def test_a_stop_requested_during_an_answered_step_ends_the_run_after_the_move_into_its_branch():
    events: list = []
    stop: list[bool] = []
    scenario = Scenario(steps=(_answered("x", Step("a", "p")),))

    def step(call):
        events.append(("step", call.value))
        stop.append(True)
        return StepResult("yes")

    end = run_scenario(scenario, {"a": step}, LoggingRecord(events), top_of(scenario), lambda: bool(stop))

    assert end is ScenarioEnd.STOPPED
    assert events == [("write", ("0-x",)), ("step", "x"), ("write", ("0-x", "yes", "0-p"))]


def test_an_answer_in_a_cycle_passes_over_the_rest_of_the_pass():
    events: list = []
    scenario = Scenario(steps=(Cycle("stop", (_answered("x", Step("a", "p")), Step("a", "y"))),))
    step = _logged(events, {"x": ["yes", "ok"], "y": ["stop"]})

    end = run_scenario(scenario, {"a": step}, LoggingRecord(events), top_of(scenario), _asked(events))

    assert end is ScenarioEnd.FINISHED
    assert events == [
        ("write", ("0-cycle", "1", "0-x")),
        ("step", "x"),
        ("write", ("0-cycle", "1", "0-x", "yes", "0-p")),
        ("asked",),
        ("step", "p"),
        ("write", ("0-cycle", "2", "0-x")),
        ("asked",),
        ("step", "x"),
        ("write", ("0-cycle", "2", "1-y")),
        ("asked",),
        ("step", "y"),
        ("remove",),
    ]


def test_an_answered_until_runs_its_branch_and_then_the_cycle_has_ended():
    events: list = []
    scenario = Scenario(steps=(
        Cycle("yes", (_answered("x", Step("a", "p")), Step("a", "y"))),
        Step("a", "after"),
    ))
    step = _logged(events, {"x": ["yes"]})

    end = run_scenario(scenario, {"a": step}, LoggingRecord(events), top_of(scenario), lambda: False)

    assert end is ScenarioEnd.FINISHED
    assert events == [
        ("write", ("0-cycle", "1", "0-x")),
        ("step", "x"),
        ("write", ("0-cycle", "1", "0-x", "yes", "0-p")),
        ("step", "p"),
        ("write", ("1-after",)),
        ("step", "after"),
        ("remove",),
    ]


def test_an_answering_step_that_returns_until_does_not_end_the_cycle():
    events: list = []
    scenario = Scenario(steps=(Cycle("stop", (_answered("x", Step("a", "p")), Step("a", "y"))),))
    step = _logged(events, {"x": ["yes", "ok"], "p": ["stop"], "y": ["stop"]})

    end = run_scenario(scenario, {"a": step}, LoggingRecord(events), top_of(scenario), lambda: False)

    assert end is ScenarioEnd.FINISHED
    assert [event[1] for event in events if event[0] == "step"] == ["x", "p", "x", "y"]


def test_a_pass_an_answer_ends_counts_at_the_bound_and_the_position_stays_at_the_last_step_run():
    events: list = []
    scenario = Scenario(steps=(
        Cycle("stop", (_answered("x", Step("a", "p")), Step("a", "y")), bound="b"),
    ))
    step = _logged(events, {"x": ["yes", "yes"]})

    end = run_scenario(
        scenario, {"a": step}, LoggingRecord(events), top_of(scenario), _asked(events), {"b": 2},
    )

    assert end is ScenarioEnd.EXHAUSTED
    assert events == [
        ("write", ("0-cycle", "1", "0-x")),
        ("step", "x"),
        ("write", ("0-cycle", "1", "0-x", "yes", "0-p")),
        ("asked",),
        ("step", "p"),
        ("write", ("0-cycle", "2", "0-x")),
        ("asked",),
        ("step", "x"),
        ("write", ("0-cycle", "2", "0-x", "yes", "0-p")),
        ("asked",),
        ("step", "p"),
    ]


def test_the_on_holding_an_answering_step_does_not_answer_its_escalation():
    events: list = []
    scenario = Scenario(steps=(_answered("x", Step("a", "p"), outcome="ESCALATION"),))
    step = _logged(events, {"x": ["ESCALATION"], "p": ["ESCALATION"]})

    end = run_scenario(scenario, {"a": step}, LoggingRecord(events), top_of(scenario), lambda: False)

    assert end is ScenarioEnd.ESCALATED
    assert events == [
        ("write", ("0-x",)),
        ("step", "x"),
        ("write", ("0-x", "ESCALATION", "0-p")),
        ("step", "p"),
    ]


def test_a_climb_out_of_the_branch_of_an_answered_until_leaves_the_cycle():
    events: list = []
    scenario = Scenario(steps=(
        Cycle("yes", (_answered("x", Step("a", "p")),)),
        Step("a", "after"),
    ))
    step = _logged(events, {"x": ["yes"], "p": ["ESCALATION"]})

    end = run_scenario(scenario, {"a": step}, LoggingRecord(events), top_of(scenario), lambda: False)

    assert end is ScenarioEnd.ESCALATED
    assert events == [
        ("write", ("0-cycle", "1", "0-x")),
        ("step", "x"),
        ("write", ("0-cycle", "1", "0-x", "yes", "0-p")),
        ("step", "p"),
    ]


def test_an_answered_escalation_of_a_member_only_ends_the_pass():
    events: list = []
    scenario = Scenario(steps=(
        Cycle("stop", (_answered("x", Step("a", "p"), outcome="ESCALATION"), Step("a", "rest"))),
        Step("a", "after"),
    ))
    step = _logged(events, {"x": ["ESCALATION", "stop"]})

    end = run_scenario(scenario, {"a": step}, LoggingRecord(events), top_of(scenario), lambda: False)

    assert end is ScenarioEnd.FINISHED
    assert events == [
        ("write", ("0-cycle", "1", "0-x")),
        ("step", "x"),
        ("write", ("0-cycle", "1", "0-x", "ESCALATION", "0-p")),
        ("step", "p"),
        ("write", ("0-cycle", "2", "0-x")),
        ("step", "x"),
        ("write", ("1-after",)),
        ("step", "after"),
        ("remove",),
    ]


def test_the_move_into_a_branch_carries_what_the_answered_step_left():
    named: list = []
    record = LoggingRecord()
    answered = Step("a", "x", name="first", prints=("task",), on={"yes": (Step("a", "p"),)})
    scenario = Scenario(steps=(answered,))

    def step(call):
        if call.value == "x":
            return StepResult("yes", {"task": "1.1"})
        named.append(dict(call.named))
        return StepResult("ok")

    run_scenario(scenario, {"a": step}, record, top_of(scenario), lambda: False)

    assert record.written[1] == {"first": ("0-x",), "task": ("0-x",)}
    assert record.written_values[1] == {"task": "1.1"}
    assert named == [{"first": str(record.deposit_path(("0-x",))), "task": "1.1"}]


_NESTED = _answered(
    "x",
    Step("a", "p"),
    _answered("inner", Step("a", "deep"), Step("a", "deeper"), outcome="no"),
)
_BRANCHED = Scenario(steps=(_NESTED, Cycle("stop", (Step("a", "m"), _NESTED))))


@pytest.mark.parametrize(("position", "start"), [
    (("0-x",), StartPoint(0, None, None)),
    (("1-cycle", "2", "1-x"), StartPoint(1, 1, 2)),
    (("0-x", "yes", "0-p"), StartPoint(0, None, None, way=(("yes", 0),))),
    (("0-x", "yes", "1-inner", "no", "1-deeper"), StartPoint(0, None, None, way=(("yes", 1), ("no", 1)))),
    (("1-cycle", "3", "1-x", "yes", "1-inner", "no", "0-deep"), StartPoint(1, 1, 3, way=(("yes", 1), ("no", 0)))),
], ids=["a-top-level-step", "a-member", "a-branch", "a-nested-branch", "a-branch-in-a-cycle"])
def test_a_position_resolves_to_its_start_point(position, start):
    assert resolve_position(_BRANCHED, position) == start


@pytest.mark.parametrize("position", [
    ("0-x", "no", "0-p"),
    ("0-x", "yes", "1-p"),
    ("0-x", "yes", "0-q"),
    ("0-x", "yes"),
    ("1-cycle", "1", "1-x", "yes"),
], ids=["an-outcome-not-in-on", "a-wrong-index", "a-wrong-value", "ends-at-the-outcome", "ends-there-in-a-cycle"])
def test_a_position_no_branch_holds_is_missed(position):
    with pytest.raises(PositionMiss):
        resolve_position(_BRANCHED, position)


def test_a_run_resumed_inside_a_branch_finishes_it_and_passes_over_what_it_passes_over():
    events: list = []
    inner = _answered("inner", Step("a", "first"), Step("a", "second"), Step("a", "third"), outcome="no")
    member = _answered("x", inner, Step("a", "outer-rest"))
    scenario = Scenario(steps=(
        Cycle("stop", (member, Step("a", "pass-rest")), bound="b"),
        Step("a", "after"),
    ))
    at_second = ("0-cycle", "2", "0-x", "yes", "0-inner", "no", "1-second")
    step = _logged(events, {"x": ["stop"]})

    end = run_scenario(
        scenario, {"a": step}, LoggingRecord(events),
        resolve_position(scenario, at_second), _asked(events), {"b": 5},
    )

    assert end is ScenarioEnd.FINISHED
    assert events == [
        ("write", at_second),
        ("step", "second"),
        ("write", ("0-cycle", "2", "0-x", "yes", "0-inner", "no", "2-third")),
        ("asked",),
        ("step", "third"),
        ("write", ("0-cycle", "3", "0-x")),
        ("asked",),
        ("step", "x"),
        ("write", ("1-after",)),
        ("asked",),
        ("step", "after"),
        ("remove",),
    ]


def _call_step(
    name: str, scenario: Scenario, arguments: dict[str, str] | None = None,
    on: dict[str, tuple[Step, ...]] | None = None,
) -> Step:
    """A step calling `scenario` by `name`."""
    call = ScenarioCall(name, Path(f"/scenarios/{name}.yaml"), scenario, arguments or {})
    return Step("scenario", name, call=call, on=on or {})


def _scripted(events: list, seen: list, results: dict[str, list[StepResult]] | None = None):
    """A step callable logging its value into `events` and what it is handed by
    name into `seen`. A value named in `results` takes the next of its list; any
    other value returns "ok"."""

    def run(call):
        events.append(("step", call.value))
        seen.append((call.value, dict(call.named)))
        if results is None or call.value not in results:
            return StepResult("ok")
        return results[call.value].pop(0)

    return run


def _path(*place: str) -> str:
    """The text a step is handed for the deposit left at `place`."""
    return str(LoggingRecord().deposit_path(place))


_FILLING = Scenario(steps=(Step("a", "look"), Step("a", "make", name="plan", prints=("task",))))
_MADE = StepResult("ok", {"task": "1.1"})


@pytest.mark.parametrize(("scenario", "results", "events"), [
    (
        Scenario(steps=(_call_step("c", _FILLING), _call_step("c", _FILLING))),
        {"make": [_MADE, _MADE]},
        [
            ("write", ("0-c", "0-look")),
            ("step", "look"),
            ("write", ("0-c", "1-make")),
            ("step", "make"),
            ("write", ("1-c", "0-look")),
            ("step", "look"),
            ("write", ("1-c", "1-make")),
            ("step", "make"),
            ("remove",),
        ],
    ),
    (
        Scenario(steps=(Cycle("stop", (_call_step("c", _FILLING),)),)),
        {"make": [_MADE, StepResult("stop", {"task": "1.2"})]},
        [
            ("write", ("0-cycle", "1", "0-c", "0-look")),
            ("step", "look"),
            ("write", ("0-cycle", "1", "0-c", "1-make")),
            ("step", "make"),
            ("write", ("0-cycle", "2", "0-c", "0-look")),
            ("step", "look"),
            ("write", ("0-cycle", "2", "0-c", "1-make")),
            ("step", "make"),
            ("remove",),
        ],
    ),
], ids=["from-the-step-before", "from-the-next-pass"])
def test_a_second_call_reads_nothing_of_the_first(scenario, results, events):
    logged: list = []
    seen: list = []
    record = LoggingRecord(logged)

    end = run_scenario(scenario, {"a": _scripted(logged, seen, results)}, record, top_of(scenario), lambda: False)

    assert end is ScenarioEnd.FINISHED
    assert logged == events
    assert record.written == [{}, {}, {}, {}]
    assert record.written_values == [{}, {}, {}, {}]
    assert [named for value, named in seen if value == "look"] == [{"plan": "", "task": ""}] * 2


def test_a_second_call_finds_a_value_that_runs_on_as_the_first_left_it():
    events: list = []
    seen: list = []
    record = LoggingRecord(events)
    callee = Scenario(steps=(
        Step("a", "look"),
        Step("a", "make", prints=("phase", "count"), runs_on=("count",)),
    ))
    scenario = Scenario(steps=(Cycle("stop", (_call_step("c", callee),)), Step("a", "after")))
    results = {"make": [
        StepResult("ok", {"phase": "7", "count": "1"}),
        StepResult("stop", {"phase": "8", "count": "2"}),
    ]}

    run_scenario(scenario, {"a": _scripted(events, seen, results)}, record, top_of(scenario), lambda: False)

    assert [named for value, named in seen if value == "look"] == [
        {"phase": "", "count": ""}, {"phase": "", "count": "1"},
    ]
    assert seen[-1] == ("after", {"phase": "8", "count": "2"})
    first = ("0-cycle", "1", "0-c", "1-make")
    second = ("0-cycle", "2", "0-c", "1-make")
    assert record.written == [
        {}, {}, {"count": first}, {"count": first}, {"phase": second, "count": second},
    ]
    assert record.written_values == [
        {}, {}, {"count": "1"}, {"count": "1"}, {"phase": "8", "count": "2"},
    ]


def test_a_call_from_a_branch_reads_nothing_of_an_earlier_one():
    logged: list = []
    seen: list = []
    record = LoggingRecord(logged)
    scenario = Scenario(steps=(_call_step("c", _FILLING), _answered("x", _call_step("c", _FILLING))))
    results = {"make": [_MADE, _MADE], "x": [StepResult("yes")]}

    run_scenario(scenario, {"a": _scripted(logged, seen, results)}, record, top_of(scenario), lambda: False)

    assert logged == [
        ("write", ("0-c", "0-look")),
        ("step", "look"),
        ("write", ("0-c", "1-make")),
        ("step", "make"),
        ("write", ("1-x",)),
        ("step", "x"),
        ("write", ("1-x", "yes", "0-c", "0-look")),
        ("step", "look"),
        ("write", ("1-x", "yes", "0-c", "1-make")),
        ("step", "make"),
        ("remove",),
    ]
    assert record.written == [{}, {}, {"plan": ("0-c", "1-make"), "task": ("0-c", "1-make")}, {}, {}]
    assert record.written_values == [{}, {}, {"task": "1.1"}, {}, {}]
    assert [named for value, named in seen if value == "look"] == [{"plan": "", "task": ""}] * 2


def test_what_an_earlier_call_left_reaches_a_later_one_that_does_not_fill_it():
    events: list = []
    seen: list = []
    record = LoggingRecord(events)
    planning = Scenario(steps=(Step("a", "make", name="plan", prints=("task",)),))
    build = Scenario(steps=(Step("a", "build"),))
    scenario = Scenario(steps=(_call_step("planning", planning), _call_step("build", build)))

    run_scenario(scenario, {"a": _scripted(events, seen, {"make": [_MADE]})}, record, top_of(scenario), lambda: False)

    assert events == [
        ("write", ("0-planning", "0-make")),
        ("step", "make"),
        ("write", ("1-build", "0-build")),
        ("step", "build"),
        ("remove",),
    ]
    made = ("0-planning", "0-make")
    assert record.written == [{}, {"plan": made, "task": made}]
    assert record.written_values == [{}, {"task": "1.1"}]
    assert seen[-1] == ("build", {"plan": _path("0-planning", "0-make"), "task": "1.1"})


def test_a_name_a_call_emptied_and_did_not_fill_reads_empty_for_the_caller():
    events: list = []
    seen: list = []
    record = LoggingRecord(events)
    sub = Scenario(steps=(
        _answered("first", Step("a", "p")),
        Step("a", "never", name="verdict", prints=("task",)),
    ))
    scenario = Scenario(steps=(
        Step("a", "own", name="verdict", prints=("task",)),
        _call_step("sub", sub),
        Step("a", "after"),
    ))
    results = {"own": [_MADE], "first": [StepResult("yes")]}

    run_scenario(scenario, {"a": _scripted(events, seen, results)}, record, top_of(scenario), lambda: False)

    assert events == [
        ("write", ("0-own",)),
        ("step", "own"),
        ("write", ("1-sub", "0-first")),
        ("step", "first"),
        ("write", ("1-sub", "0-first", "yes", "0-p")),
        ("step", "p"),
        ("write", ("2-after",)),
        ("step", "after"),
        ("remove",),
    ]
    assert record.written == [{}, {}, {}, {}]
    assert record.written_values == [{}, {}, {}, {}]
    assert seen[-1] == ("after", {"verdict": "", "task": ""})


def test_a_callee_sees_what_its_caller_holds_and_the_last_left_wins():
    events: list = []
    seen: list = []
    record = LoggingRecord(events)
    sub = Scenario(steps=(Step("a", "read"), Step("a", "again", name="plan", prints=("task",))))
    scenario = Scenario(steps=(
        Step("a", "own", name="spec", prints=("phase",)),
        Step("a", "old", name="plan", prints=("task",)),
        _call_step("sub", sub),
        Step("a", "after"),
    ))
    results = {
        "own": [StepResult("ok", {"phase": "7"})],
        "old": [_MADE],
        "again": [StepResult("ok", {"task": "1.2"})],
    }

    run_scenario(scenario, {"a": _scripted(events, seen, results)}, record, top_of(scenario), lambda: False)

    named = dict(seen)
    assert named["read"] == {"spec": _path("0-own"), "plan": "", "phase": "7", "task": ""}
    assert named["after"] == {
        "spec": _path("0-own"), "plan": _path("2-sub", "1-again"), "phase": "7", "task": "1.2",
    }
    again = ("2-sub", "1-again")
    assert record.written[-1] == {"spec": ("0-own",), "phase": ("0-own",), "plan": again, "task": again}


_USING = Scenario(steps=(Step("a", "make", name="plan", prints=("task",)), Step("a", "use")))


@pytest.mark.parametrize(("scenario", "position", "outcome", "after"), [
    (
        Scenario(steps=(_call_step("sub", _USING), Step("a", "after"))),
        ("0-sub", "1-use"),
        "ok",
        [("write", ("1-after",)), ("step", "after")],
    ),
    (
        Scenario(steps=(Cycle("stop", (_call_step("sub", _USING),)), Step("a", "after"))),
        ("0-cycle", "2", "0-sub", "1-use"),
        "stop",
        [("write", ("1-after",)), ("step", "after")],
    ),
    (
        Scenario(steps=(
            _call_step("sub", _USING, on={"stop": (Step("a", "answer"),)}), Step("a", "after"),
        )),
        ("0-sub", "1-use"),
        "stop",
        [("write", ("0-sub", "stop", "0-answer")), ("step", "answer")],
    ),
], ids=["the-next-step", "the-until", "the-on"])
def test_a_restart_inside_a_call_empties_nothing_and_goes_on_with_the_caller(scenario, position, outcome, after):
    events: list = []
    seen: list = []
    record = LoggingRecord(events)
    made = ("0-sub", "0-make")
    start = resolve_position(scenario, position)._replace(deposits={"plan": made}, values={"task": "1.1"})

    end = run_scenario(
        scenario, {"a": _scripted(events, seen, {"use": [StepResult(outcome)]})}, record, start, lambda: False,
    )

    assert end is ScenarioEnd.FINISHED
    assert events == [("write", position), ("step", "use"), *after, ("remove",)]
    assert record.written == [{"plan": made}] * 2
    assert record.written_values == [{"task": "1.1"}] * 2
    assert seen[0] == ("use", {"plan": _path(*made), "task": "1.1"})


def test_the_calls_of_one_scenario_run_through_the_kinds_of_their_values():
    events: list = []

    def through(label: str):
        def run(call):
            events.append((label, call.value))
            return StepResult("ok")

        return run

    sub = Scenario(steps=(Step("a", "x"),), arguments=("roadmap", "topic"))
    scenario = Scenario(
        steps=(
            _call_step("sub", sub, {"topic": "one"}),
            _call_step("sub", sub, {"topic": "two", "roadmap": "other"}),
            Step("a", "own"),
        ),
        arguments=("roadmap",),
    )
    kinds_by_call = {
        RunCall("sub", (("roadmap", "main"), ("topic", "one"))): {"a": through("first")},
        RunCall("sub", (("roadmap", "other"), ("topic", "two"))): {"a": through("second")},
    }

    run_scenario(
        scenario, {"a": through("top")}, LoggingRecord(events), top_of(scenario), lambda: False,
        arguments={"roadmap": "main"}, kinds_by_call=kinds_by_call,
    )

    assert events == [
        ("write", ("0-sub", "0-x")),
        ("first", "x"),
        ("write", ("1-sub", "0-x")),
        ("second", "x"),
        ("write", ("2-own",)),
        ("top", "own"),
        ("remove",),
    ]


@pytest.mark.parametrize(("sub", "outcome", "results", "first"), [
    (
        Scenario(steps=(Cycle("stop", (Step("a", "try"),), bound="b"),)),
        "exhausted",
        {},
        ("0-sub", "0-cycle", "1", "0-try"),
    ),
    (
        Scenario(steps=(Step("a", "try"), Step("a", "never"))),
        "ESCALATION",
        {"try": ["ESCALATION"]},
        ("0-sub", "0-try"),
    ),
], ids=["exhausted", "escalation"])
def test_an_answered_climbing_outcome_of_a_call_moves_on_into_the_answer(sub, outcome, results, first):
    events: list = []
    scenario = Scenario(steps=(
        _call_step("sub", sub, on={outcome: (Step("a", "rescue"),)}), Step("a", "after"),
    ))

    end = run_scenario(
        scenario, {"a": _logged(events, results)}, LoggingRecord(events), top_of(scenario), _asked(events), {"b": 1},
    )

    assert end is ScenarioEnd.FINISHED
    assert events == [
        ("write", first),
        ("step", "try"),
        ("write", ("0-sub", outcome, "0-rescue")),
        ("asked",),
        ("step", "rescue"),
        ("remove",),
    ]


def _climbing_call(outcome: str) -> tuple[Scenario, dict[str, list], tuple[str, ...], ScenarioEnd]:
    """A scenario whose step `ask` ends it with `outcome`, the scripted outcomes
    that make it so, the place of `ask` two calls down and the end an unanswered
    climb brings."""
    if outcome == "exhausted":
        inner = Scenario(steps=(Cycle("stop", (Step("a", "ask"),), bound="b"), Step("a", "inner-next")))
        return inner, {}, ("0-middle", "0-inner", "0-cycle", "1", "0-ask"), ScenarioEnd.EXHAUSTED
    inner = Scenario(steps=(Step("a", "ask"), Step("a", "inner-next")))
    return inner, {"ask": ["ESCALATION"]}, ("0-middle", "0-inner", "0-ask"), ScenarioEnd.ESCALATED


@pytest.mark.parametrize("outcome", ["exhausted", "ESCALATION"])
def test_a_climb_out_of_an_inner_call_is_answered_by_an_outer_caller(outcome):
    events: list = []
    inner, results, asked_at, _ = _climbing_call(outcome)
    middle = Scenario(steps=(_call_step("inner", inner), Step("a", "middle-next")))
    scenario = Scenario(steps=(
        _call_step("middle", middle, on={outcome: (Step("a", "answer"),)}), Step("a", "after"),
    ))

    end = run_scenario(
        scenario, {"a": _logged(events, results)}, LoggingRecord(events), top_of(scenario),
        lambda: False, {"b": 1},
    )

    assert end is ScenarioEnd.FINISHED
    assert events == [
        ("write", asked_at),
        ("step", "ask"),
        ("write", ("0-middle", outcome, "0-answer")),
        ("step", "answer"),
        ("remove",),
    ]


@pytest.mark.parametrize("outcome", ["exhausted", "ESCALATION"])
def test_a_climb_nothing_answers_ends_the_run_and_keeps_the_record(outcome):
    events: list = []
    inner, results, asked_at, expected = _climbing_call(outcome)
    middle = Scenario(steps=(_call_step("inner", inner), Step("a", "middle-next")))
    scenario = Scenario(steps=(_call_step("middle", middle), Step("a", "after")))

    end = run_scenario(
        scenario, {"a": _logged(events, results)}, LoggingRecord(events), top_of(scenario),
        _asked(events), {"b": 1},
    )

    assert end is expected
    assert events == [("write", asked_at), ("step", "ask")]


@pytest.mark.parametrize(("scenario", "events", "deposits"), [
    (
        Scenario(steps=(
            Step("a", "own", name="plan", prints=("task",)),
            _call_step("sub", Scenario(steps=(Step("a", "make", name="plan", prints=("task",)),))),
            Step("a", "after"),
        )),
        [("write", ("0-own",)), ("step", "own"), ("write", ("1-sub", "0-make"))],
        {},
    ),
    (
        Scenario(steps=(
            _call_step("sub", Scenario(steps=(Step("a", "own"), Step("a", "second")))),
            Step("a", "after"),
        )),
        [("write", ("0-sub", "0-own")), ("step", "own"), ("write", ("0-sub", "1-second"))],
        {"task": ("0-sub", "0-own")},
    ),
], ids=["after-the-move-into-a-call", "inside-a-call"])
def test_a_stop_around_a_call_ends_the_whole_run(scenario, events, deposits):
    logged: list = []
    stop: list[bool] = []
    record = LoggingRecord(logged)

    def step(call):
        logged.append(("step", call.value))
        stop.append(True)
        return _MADE

    end = run_scenario(scenario, {"a": step}, record, top_of(scenario), lambda: bool(stop))

    assert end is ScenarioEnd.STOPPED
    assert logged == events
    assert record.written[-1] == deposits


_CALLEE = Scenario(steps=(Step("a", "s"), Cycle("ok", (Step("a", "m"),))))
_CALLING = Scenario(steps=(
    _call_step("sub", _CALLEE, on={"yes": (Step("a", "p"),)}),
    _answered("x", _call_step("sub", _CALLEE)),
))


@pytest.mark.parametrize(("position", "start"), [
    (("0-sub", "0-s"), StartPoint(0, None, None, inside=StartPoint(0, None, None))),
    (("0-sub", "1-cycle", "2", "0-m"), StartPoint(0, None, None, inside=StartPoint(1, 0, 2))),
    (("0-sub", "yes", "0-p"), StartPoint(0, None, None, way=(("yes", 0),))),
    (
        ("1-x", "yes", "0-sub", "0-s"),
        StartPoint(1, None, None, way=(("yes", 0),), inside=StartPoint(0, None, None)),
    ),
], ids=["into-a-call", "a-cycle-in-a-call", "a-branch-of-a-call-step", "a-call-in-a-branch"])
def test_a_position_through_a_call_resolves_and_is_written_back(position, start):
    events: list = []

    assert resolve_position(_CALLING, position) == start
    run_scenario(_CALLING, {"a": _logged(events)}, LoggingRecord(events), start, lambda: False)
    assert events[0] == ("write", position)


@pytest.mark.parametrize("position", [
    ("0-sub",),
    ("1-x", "yes", "0-sub"),
    ("0-sub", "yes"),
    ("0-sub", "1-cycle", "1"),
    ("0-sub", "0-m"),
], ids=["on-the-call", "on-a-call-in-a-branch", "an-outcome-alone", "no-member", "not-in-the-callee"])
def test_a_position_no_call_holds_is_missed(position):
    with pytest.raises(PositionMiss):
        resolve_position(_CALLING, position)


def test_a_run_resumed_in_the_branch_of_a_member_that_returned_until_ends_the_cycle_after_it():
    events: list = []
    scenario = Scenario(steps=(
        Cycle("yes", (_answered("x", Step("a", "p"), Step("a", "q")), Step("a", "y"))),
        Step("a", "after"),
    ))
    at_p = ("0-cycle", "2", "0-x", "yes", "0-p")

    end = run_scenario(
        scenario, {"a": _logged(events)}, LoggingRecord(events), resolve_position(scenario, at_p), lambda: False,
    )

    assert end is ScenarioEnd.FINISHED
    assert events == [
        ("write", at_p),
        ("step", "p"),
        ("write", ("0-cycle", "2", "0-x", "yes", "1-q")),
        ("step", "q"),
        ("write", ("1-after",)),
        ("step", "after"),
        ("remove",),
    ]


def _placed(seen: list, results: dict[str, list[str]] | None = None):
    """A step callable noting each call's value and `under` into `seen`. A value
    named in `results` takes the next of its list; any other value returns
    "ok"."""

    def run(call):
        seen.append((call.value, call.under))
        if results is None or call.value not in results:
            return StepResult("ok")
        return StepResult(results[call.value].pop(0))

    return run


_ONE = Scenario(steps=(Step("a", "in"),))
_WITH_CYCLE = Scenario(steps=(Step("a", "in"), Cycle("ok", (Step("a", "member"),))))
_ANSWERED_CALL = _call_step("c", _ONE, on={"ok": (Step("a", "answer"),)})


@pytest.mark.parametrize(("scenario", "results", "handed"), [
    (
        Scenario(steps=(Step("a", "top"), Cycle("ok", (Step("a", "member"),)))),
        {},
        [("top", ()), ("member", ())],
    ),
    (
        Scenario(steps=(_call_step("c", _WITH_CYCLE),)),
        {},
        [("in", ("0-c",)), ("member", ("0-c",))],
    ),
    (
        Scenario(steps=(
            _call_step("mid", Scenario(steps=(Step("a", "between"), _call_step("c", _WITH_CYCLE)))),
        )),
        {},
        [("between", ("0-mid",)), ("in", ("0-mid", "1-c")), ("member", ("0-mid", "1-c"))],
    ),
    (
        Scenario(steps=(_ANSWERED_CALL,)),
        {},
        [("in", ("0-c",)), ("answer", ())],
    ),
    (
        Scenario(steps=(_call_step("mid", Scenario(steps=(_ANSWERED_CALL,))),)),
        {},
        [("in", ("0-mid", "0-c")), ("answer", ("0-mid",))],
    ),
    (
        Scenario(steps=(Cycle("stop", (_call_step("c", _ONE),)),)),
        {"in": ["ok", "stop"]},
        [("in", ("0-cycle", "1", "0-c")), ("in", ("0-cycle", "2", "0-c"))],
    ),
], ids=[
    "at-the-top", "inside-a-call", "a-nested-call", "answering-a-call-step",
    "answering-a-call-step-inside-a-call", "a-call-in-an-outer-cycle",
])
def test_a_step_is_handed_the_place_of_the_call_that_holds_it(scenario, results, handed):
    seen: list = []

    run_scenario(scenario, {"a": _placed(seen, results)}, LoggingRecord(), top_of(scenario), lambda: False)

    assert seen == handed


def test_a_restart_inside_a_call_hands_the_place_the_first_run_did():
    scenario = Scenario(steps=(_call_step("c", _WITH_CYCLE),))
    first: list = []
    again: list = []

    run_scenario(scenario, {"a": _placed(first)}, LoggingRecord(), top_of(scenario), lambda: False)
    run_scenario(
        scenario, {"a": _placed(again)}, LoggingRecord(),
        resolve_position(scenario, ("0-c", "1-cycle", "1", "0-member")), lambda: False,
    )

    assert first == [("in", ("0-c",)), ("member", ("0-c",))]
    assert again == [("member", ("0-c",))]


def _targeting(record: LoggingRecord, step, value: str, place, deposits=None, values=None):
    """A step callable running `step` that records `place` as the rollback target
    during the first run of the step whose value is `value`."""
    recorded: list[bool] = []

    def run(call):
        if call.value == value and not recorded:
            recorded.append(True)
            record.set_target(place, deposits, values)
        return step(call)

    return run


def test_a_target_recorded_in_an_answering_branch_waits_for_the_steps_left_in_it():
    events: list = []
    record = LoggingRecord(events)
    rescue = Scenario(steps=(Step("a", "head"), Step("a", "commit")))
    scenario = Scenario(steps=(
        Step("a", "work"),
        Cycle("stop", (_answered("x", _call_step("rescue", rescue)),)),
    ))
    step = _targeting(record, _logged(events, {"x": ["yes", "stop"]}), "head", ("0-work",))

    end = run_scenario(scenario, {"a": step}, record, top_of(scenario), lambda: False)

    assert end is ScenarioEnd.FINISHED
    assert events == [
        ("write", ("0-work",)),
        ("step", "work"),
        ("write", ("1-cycle", "1", "0-x")),
        ("step", "x"),
        ("write", ("1-cycle", "1", "0-x", "yes", "0-rescue", "0-head")),
        ("step", "head"),
        ("write", ("1-cycle", "1", "0-x", "yes", "0-rescue", "1-commit")),
        ("step", "commit"),
        ("write", ("1-cycle", "2", "0-x")),
        ("take",),
        ("write", ("0-work",)),
        ("step", "work"),
        ("write", ("1-cycle", "1", "0-x")),
        ("step", "x"),
        ("remove",),
    ]


def test_a_target_inside_the_branch_is_taken_at_the_next_move():
    events: list = []
    record = LoggingRecord(events)
    scenario = Scenario(steps=(_answered("x", Step("a", "p"), Step("a", "q"), Step("a", "r")),))
    at_p = ("0-x", "yes", "0-p")
    at_q = ("0-x", "yes", "1-q")
    at_r = ("0-x", "yes", "2-r")
    step = _targeting(record, _logged(events, {"x": ["yes"]}), "q", at_p)

    end = run_scenario(scenario, {"a": step}, record, top_of(scenario), lambda: False)

    assert end is ScenarioEnd.FINISHED
    assert events == [
        ("write", ("0-x",)),
        ("step", "x"),
        ("write", at_p),
        ("step", "p"),
        ("write", at_q),
        ("step", "q"),
        ("write", at_r),
        ("take",),
        ("write", at_p),
        ("step", "p"),
        ("write", at_q),
        ("step", "q"),
        ("write", at_r),
        ("step", "r"),
        ("remove",),
    ]


def test_a_target_recorded_by_a_step_in_no_branch_is_taken_at_the_next_move():
    events: list = []
    record = LoggingRecord(events)
    scenario = Scenario(steps=(Step("a", "x"), Step("a", "y"), Step("a", "z")))
    step = _targeting(record, _logged(events), "y", ("0-x",))

    end = run_scenario(scenario, {"a": step}, record, top_of(scenario), lambda: False)

    assert end is ScenarioEnd.FINISHED
    assert events == [
        ("write", ("0-x",)),
        ("step", "x"),
        ("write", ("1-y",)),
        ("step", "y"),
        ("write", ("2-z",)),
        ("take",),
        ("write", ("0-x",)),
        ("step", "x"),
        ("write", ("1-y",)),
        ("step", "y"),
        ("write", ("2-z",)),
        ("step", "z"),
        ("remove",),
    ]


def test_a_target_standing_at_the_tops_end_is_taken_before_the_record_goes():
    events: list = []
    record = LoggingRecord(events)
    scenario = Scenario(steps=(Step("a", "x"), Step("a", "y")))
    step = _targeting(record, _logged(events), "y", ("0-x",))

    end = run_scenario(scenario, {"a": step}, record, top_of(scenario), lambda: False)

    assert end is ScenarioEnd.FINISHED
    assert events == [
        ("write", ("0-x",)),
        ("step", "x"),
        ("write", ("1-y",)),
        ("step", "y"),
        ("take",),
        ("write", ("0-x",)),
        ("step", "x"),
        ("write", ("1-y",)),
        ("step", "y"),
        ("remove",),
    ]


def test_a_climbing_end_takes_no_target_and_leaves_it_standing():
    events: list = []
    record = LoggingRecord(events)
    scenario = Scenario(steps=(Step("a", "x"), Step("a", "y")))
    step = _targeting(record, _logged(events, {"y": ["ESCALATION"]}), "y", ("0-x",))

    end = run_scenario(scenario, {"a": step}, record, top_of(scenario), lambda: False)

    assert end is ScenarioEnd.ESCALATED
    assert events == [("write", ("0-x",)), ("step", "x"), ("write", ("1-y",)), ("step", "y")]
    assert record.standing_target() == ["0-x"]


@pytest.mark.parametrize(("steps", "moved"), [
    ((Step("a", "x"), Step("a", "y"), Step("a", "z")), [("write", ("2-z",))]),
    ((Step("a", "x"), Step("a", "y")), []),
], ids=["at-a-move", "at-the-tops-end"])
def test_a_stop_is_asked_after_a_take_and_ends_the_run_there(steps, moved):
    events: list = []
    record = LoggingRecord(events)
    stop: list[bool] = []
    scenario = Scenario(steps=steps)
    targeted = _targeting(record, _logged(events), "y", ("0-x",))

    def step(call):
        if call.value == "y":
            stop.append(True)
        return targeted(call)

    def stop_requested() -> bool:
        events.append(("asked",))
        return bool(stop)

    end = run_scenario(scenario, {"a": step}, record, top_of(scenario), stop_requested)

    assert end is ScenarioEnd.STOPPED
    assert events == [
        ("write", ("0-x",)),
        ("step", "x"),
        ("write", ("1-y",)),
        ("asked",),
        ("step", "y"),
        *moved,
        ("take",),
        ("asked",),
    ]


def test_the_run_goes_on_with_the_names_and_values_the_record_holds_after_a_take():
    events: list = []
    seen: list = []
    record = LoggingRecord(events)
    scenario = Scenario(steps=(
        Step("a", "make", name="plan", prints=("task",)),
        Step("a", "use"),
        Step("a", "y"),
        Step("a", "z"),
    ))
    deposits = {"plan": ("0-earlier",)}
    values = {"task": "0.9"}
    step = _targeting(
        record, _scripted(events, seen, {"make": [_MADE]}), "y", ("1-use",), deposits, values,
    )

    end = run_scenario(scenario, {"a": step}, record, top_of(scenario), lambda: False)

    assert end is ScenarioEnd.FINISHED
    assert events == [
        ("write", ("0-make",)),
        ("step", "make"),
        ("write", ("1-use",)),
        ("step", "use"),
        ("write", ("2-y",)),
        ("step", "y"),
        ("write", ("3-z",)),
        ("take",),
        ("write", ("1-use",)),
        ("step", "use"),
        ("write", ("2-y",)),
        ("step", "y"),
        ("write", ("3-z",)),
        ("step", "z"),
        ("remove",),
    ]
    assert record.written_values[3] == {"task": "1.1"}
    assert record.written[4:6] == [deposits] * 2
    assert record.written_values[4:6] == [values] * 2
    assert [named for value, named in seen if value == "use"] == [
        {"plan": _path("0-make"), "task": "1.1"},
        {"plan": _path("0-earlier"), "task": "0.9"},
    ]


def test_a_taken_target_no_step_holds_is_missed():
    events: list = []
    record = LoggingRecord(events)
    scenario = Scenario(steps=(Step("a", "x"), Step("a", "y"), Step("a", "z")))
    step = _targeting(record, _logged(events), "y", ("5-gone",))

    with pytest.raises(PositionMiss) as missed:
        run_scenario(scenario, {"a": step}, record, top_of(scenario), lambda: False)

    assert str(missed.value) == "5-gone"
    assert events[-2:] == [("write", ("2-z",)), ("take",)]


def _holding(held: dict):
    """The callable that is told the values: `held` is what the root holds at any
    moment, one object all through the run, so a note of it must be a copy."""

    def tell(values):
        held.clear()
        held.update(values)

    return tell


def test_the_root_holds_the_values_of_the_start_and_drops_those_a_call_empties():
    held: dict = {}
    found: list = []
    scenario = Scenario(steps=(Step("a", "x"), _call_step("c", _FILLING)))
    start = StartPoint(0, None, None, values={"task": "0.9"})

    def step(call):
        found.append((call.value, dict(held)))
        return _MADE if call.value == "make" else StepResult("ok")

    end = run_scenario(
        scenario, {"a": step}, LoggingRecord(), start, lambda: False, tell_values=_holding(held),
    )

    assert end is ScenarioEnd.FINISHED
    assert found == [("x", {"task": "0.9"}), ("look", {}), ("make", {})]
    assert held == {"task": "1.1"}


def test_the_root_holds_what_the_last_step_of_a_spent_cycle_printed():
    held: dict = {}
    record = LoggingRecord()
    scenario = Scenario(steps=(
        Cycle("stop", (Step("a", "a"), Step("a", "b", prints=("task",))), bound="b"),
    ))

    end = run_scenario(
        scenario, {"a": _scripted([], [], {"b": [_MADE]})}, record, top_of(scenario), lambda: False, {"b": 1},
        tell_values=_holding(held),
    )

    assert end is ScenarioEnd.EXHAUSTED
    assert held == {"task": "1.1"}
    # No move follows the last step, so the record never had the value.
    assert record.written_values[-1] == {}


def test_a_stop_at_the_move_that_took_a_target_finds_the_values_of_the_record():
    held: dict = {}
    asked: list = []
    stop: list[bool] = []
    record = LoggingRecord()
    scenario = Scenario(steps=(Step("a", "x", prints=("task",)), Step("a", "y"), Step("a", "z")))
    targeted = _targeting(record, _scripted([], [], {"x": [_MADE]}), "y", ("0-x",), values={"task": "0.9"})

    def step(call):
        if call.value == "y":
            stop.append(True)
        return targeted(call)

    def stop_requested() -> bool:
        asked.append(dict(held))
        return bool(stop)

    end = run_scenario(
        scenario, {"a": step}, record, top_of(scenario), stop_requested, tell_values=_holding(held),
    )

    assert end is ScenarioEnd.STOPPED
    assert asked == [{"task": "1.1"}, {"task": "0.9"}]
