"""Running a loaded scenario's steps in order.

A run begins at the start point the caller hands, the top of the scenario or
the place a kept position resolves to, and the step there runs again.

Steps run in the file's order, each through the callable handed for its kind,
with one `StepCall`: the step's value, options and place, the path of each
named deposit and the text of each printed value, and the place of the scenario
call that holds the step; the callable returns the step's outcome with the
values it printed. The place is the position written for that step, and the
call's place is empty at the top. Where a step's `on` names the outcome it
returned, its answering steps run in order, each a step like any other with a
move of its own, and what remains of the sequence holding the answered step is
then passed over: the rest of the scenario, the rest of the pass in a cycle,
the rest of the branch and then what its answered step passes over for an
answering step. The place of an answering step is that of the step it answers,
the outcome and its own index and value in the branch.

A cycle runs its steps again from the first and ends at the first of its own
steps that returns its `until`, once that step is answered where its `on` names
the outcome; the scenario then goes on. What an answering step returns is never
read for `until`. A cycle member's place holds the pass, 1 for the first and one
more each time the cycle's steps begin again from the first. A cycle may hold a
bound, a number of passes the caller hands by the bound's name: where a pass at
or past it ends with no `until`, at its last step or by an answer, the cycle
ends exhausted there.

A step that calls a scenario is run here, inside the one run, and no callable is
looked up for it: the called scenario's steps run in order by the same rules,
each placed under the calling step's place, with the argument values the call
gives them and, where the caller hands kinds by call, with the kinds of that
call. A call's cycles count their passes from 1. A position never rests on the
calling step itself: a move to it is written at the first step of the called
scenario, as deep as calls and cycles stand first. That move empties the names
and printed values that the called scenario, or one it calls in turn, fills, in
the same replacement as the position; a printed value that its kind declares as
running on is left as it stands. A call's outcome is that of the last step
that ran in the called scenario, the `until` of a cycle that ended by it, or the
outcome that climbed out of it, and the step's `on`, its cycle's `until` and its
next step read it as any step's.

An `exhausted` or an `ESCALATION` that no `on` names climbs: it leaves every
enclosing branch, cycle and called scenario. Unanswered at the top it ends the
run, with no move written, no stop asked and the record kept.

The module knows a step only by the outcome and the printed values it returns,
and knows nothing of what a step does or what a value means. The engine alone
keeps the names and the values, one set for every scenario of the run: once a
step returns, its place is held under its name, where it carries one, and under
the name of each value it printed, and each such value under its name, the last
printed winning; a step that raises sets nothing. It writes the run's position,
those names and those values, in one replacement, through the record the caller
hands, once at each boundary between steps, and removes the record at a normal
end: a step that raises ends the run with its exception and leaves the record.
It tells the values it holds to a callable the caller hands, each time they may
have changed: at the start, once a step returned, once a call emptied some and
once the record was read again. It knows nothing of what they are told for. At
each boundary between steps, once the position has moved, it asks the callable
the caller hands whether a stop is requested, and where one is the whole run ends
there, from any depth, and leaves the record. Which of the four ways the run
ended is returned as a `ScenarioEnd`.

A rollback target recorded while the run stands is taken through the record at
a move, once the position is written: at the first move after which the run
stands outside every `on` branch that holds the step it leaves and does not
hold the target, so the steps still left in such a branch run first, and at the
next move where no such branch holds that step. Where the top ends with no move
left, the target is taken before the record would be removed; a climbing end
takes none. After a take, the one at the top's end included, the record is read
again and its values are told, then a stop is asked, and then the run goes on
from the record as read: from the position it holds, with its names and values.
The behaviour is docs/scenario-engine/scenario-engine.md.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from enum import Enum
from types import MappingProxyType
from typing import Callable, NamedTuple

from .places import is_outcome, segment
from .ports import CLIMBING, EXHAUSTED, RunRecordProtocol, StepCall, StepKindProtocol
from .scenario_file import Cycle, FilledNames, Scenario, ScenarioCall, Step, filled_names


class ScenarioEnd(Enum):
    """How a run ended: run to its end, stopped on request, a cycle's bound
    spent, or at a step that escalated."""

    FINISHED = "finished"
    STOPPED = "stopped"
    EXHAUSTED = EXHAUSTED
    ESCALATED = "escalated"


class StartPoint(NamedTuple):
    """Where a run begins: the item's index and, where the item is a cycle, the
    index of its member and the pass it runs in, both `None` where it is a
    plain step; `deposits`, the place held for each name, a step's or a printed
    one, and `values`, the text of each printed value, as a kept record holds
    them, empty where the run goes on from none; `way`, the pairs of an outcome
    and an answering step's index that lead from the item's answered step down
    to the step the run begins at, empty where it begins at the item's own
    step; and `inside`, the start in the scenario called by the step those lead
    to, `None` where that step calls none. A start that leads to a calling step
    always carries `inside`. `deposits` and `values` are read from the
    outermost start only."""

    index: int
    member: int | None
    cycle_pass: int | None
    deposits: Mapping[str, Sequence[str]] = MappingProxyType({})
    values: Mapping[str, str] = MappingProxyType({})
    way: tuple[tuple[str, int], ...] = ()
    inside: StartPoint | None = None


class PositionMiss(Exception):
    """A position no step of the scenario holds; its text is the missing place."""


def _member_position(
    under: tuple[str, ...], index: int, cycle: Cycle, member: int, cycle_pass: int,
) -> tuple[str, ...]:
    """The position of a cycle's member in the pass `cycle_pass`, the cycle
    being item `index` of the scenario that stands under `under`."""
    return (*under, segment(index, "cycle"), str(cycle_pass), segment(member, cycle.steps[member].value))


def _answer_position(
    answered: tuple[str, ...], outcome: str, index: int, answer: Step,
) -> tuple[str, ...]:
    """The position of `answer`, step `index` of those that answer `outcome` of
    the step at `answered`."""
    return (*answered, outcome, segment(index, answer.value))


def _item_value(item: Step | Cycle) -> str:
    """The value that names an item in its place."""
    return "cycle" if isinstance(item, Cycle) else item.value


def _first_of(
    items: tuple[Step | Cycle, ...], index: int, under: tuple[str, ...],
) -> tuple[Step, tuple[str, ...]]:
    """The step item `index` begins with and that step's place: a cycle begins
    at the first member of its first pass."""
    item = items[index]
    if isinstance(item, Cycle):
        return item.steps[0], _member_position(under, index, item, 0, 1)
    return item, (*under, segment(index, item.value))


def _start_position(
    scenario: Scenario, start: StartPoint, under: tuple[str, ...] = (),
) -> tuple[str, ...]:
    """The position of the step `start` names in `scenario`, which stands under
    `under`, its `way` and its `inside` included."""
    item = scenario.steps[start.index]
    if isinstance(item, Cycle):
        step = item.steps[start.member]
        position = _member_position(under, start.index, item, start.member, start.cycle_pass)
    else:
        step = item
        position = (*under, segment(start.index, item.value))
    for outcome, index in start.way:
        step = step.on[outcome][index]
        position = _answer_position(position, outcome, index, step)
    if start.inside is not None:
        position = _start_position(step.call.scenario, start.inside, position)
    return position


def _move_position(step: Step, place: tuple[str, ...]) -> tuple[str, ...]:
    """The position a move to `step`, which stands at `place`, is written at:
    its place, or, for a step that calls, the first step inside the call."""
    if step.call is None:
        return place
    callee = step.call.scenario
    return _start_position(callee, top_of(callee), place)


def _takes_target(left: tuple[str, ...], written: tuple[str, ...], target: Sequence[str]) -> bool:
    """Whether the move from `left` to `written` takes `target`: no `on` branch
    that holds `left` and does not hold `target` holds `written` too."""
    branches = (left[:end] for end, part in enumerate(left, 1) if is_outcome(part))
    return all(
        written[:len(branch)] != branch or tuple(target[:len(branch)]) == branch
        for branch in branches
    )


def top_of(scenario: Scenario) -> StartPoint:
    """The start point of a run that goes on from no position."""
    item = scenario.steps[0]
    if isinstance(item, Cycle):
        step, start = item.steps[0], StartPoint(0, 0, 1)
    else:
        step, start = item, StartPoint(0, None, None)
    if step.call is None:
        return start
    return start._replace(inside=top_of(step.call.scenario))


def _resolve_from(
    step: Step, rest: Sequence[str],
) -> tuple[tuple[tuple[str, int], ...], StartPoint | None] | None:
    """The `way` and the `inside` the segments `rest` take down from `step`;
    `None` where the steps hold no such place."""
    if not rest:
        return None if step.call is not None else ((), None)
    if len(rest) >= 2:
        outcome, place = rest[0], rest[1]
        for index, answer in enumerate(step.on.get(outcome, ())):
            if place == segment(index, answer.value):
                below = _resolve_from(answer, rest[2:])
                if below is None:
                    return None
                way, inside = below
                return ((outcome, index), *way), inside
    if step.call is None:
        return None
    inside = _resolve_items(step.call.scenario.steps, rest)
    return None if inside is None else ((), inside)


def _resolve_items(
    items: tuple[Step | Cycle, ...], position: Sequence[str],
) -> StartPoint | None:
    """The start point of `position` among `items`; `None` where no step holds
    it."""
    for index, item in enumerate(items):
        if not position or position[0] != segment(index, _item_value(item)):
            continue
        if isinstance(item, Cycle):
            if len(position) >= 3 and re.fullmatch(r"[1-9][0-9]*", position[1]):
                for member, step in enumerate(item.steps):
                    if position[2] == segment(member, step.value):
                        below = _resolve_from(step, position[3:])
                        if below is not None:
                            way, inside = below
                            return StartPoint(index, member, int(position[1]), way=way, inside=inside)
        else:
            below = _resolve_from(item, position[1:])
            if below is not None:
                way, inside = below
                return StartPoint(index, None, None, way=way, inside=inside)
    return None


def resolve_position(scenario: Scenario, position: Sequence[str]) -> StartPoint:
    """The start point of `position`, each place held by index and value at
    once, down through any mix of branch, call and cycle; a position no step
    holds, one that rests on a calling step included, raises `PositionMiss`."""
    start = _resolve_items(scenario.steps, position)
    if start is None:
        raise PositionMiss("/".join(position) if position else "an empty position")
    return start


class RunCall(NamedTuple):
    """One call of a run: the called scenario's name and the value of each
    argument it declares, as name and value pairs in declared order."""

    name: str
    arguments: tuple[tuple[str, str], ...]


def call_of(call: ScenarioCall, arguments: Mapping[str, str]) -> RunCall:
    """The call `call` makes where the calling scenario's argument values are
    `arguments`: each argument the called scenario declares takes the value the
    step wrote, or else the caller's of the same name. An argument with neither
    raises `KeyError`."""
    return RunCall(call.name, tuple(
        (name, call.arguments[name] if name in call.arguments else arguments[name])
        for name in call.scenario.arguments
    ))


class Holding:
    """What a run holds between its steps: the place of each named deposit and
    of each printed name, and the text of each printed value, one set for every
    scenario the run can reach, and the record they are written to. Every write
    of the run's position goes through it, with both beside the position in one
    replacement, and `position` is the one it wrote last, empty before the
    first. `tell_values` is told the values held each time a step's return or a
    call's emptying may have changed them; those it is built with are the
    caller's to tell."""

    def __init__(
        self,
        scenario: Scenario,
        record: RunRecordProtocol,
        deposits: Mapping[str, Sequence[str]],
        values: Mapping[str, str],
        tell_values: Callable[[Mapping[str, str]], None],
    ) -> None:
        self._record = record
        self._tell_values = tell_values
        filled = filled_names(scenario)
        self._names = filled.names
        self._printed_names = filled.printed
        self._deposits = dict(deposits)
        self._values = dict(values)
        self.position: tuple[str, ...] = ()

    def named(self) -> dict[str, str]:
        """What a call is handed by name: the path of each named deposit, empty
        where no place is held for it, and the text of each printed name, empty
        where none was printed."""
        named = {
            name: str(self._record.deposit_path(self._deposits[name])) if name in self._deposits else ""
            for name in self._names
        }
        named.update({name: self._values.get(name, "") for name in self._printed_names})
        return named

    def take(self, step: Step, place: tuple[str, ...], printed: Mapping[str, str]) -> None:
        """Keep what a returned step leaves: its place under its name, where it
        carries one, and under the name of each value it printed, and those
        values; then tell the values held. So a value the last step printed is
        told though no move follows it."""
        if step.name is not None:
            self._deposits[step.name] = place
        for name in printed:
            self._deposits[name] = place
        self._values.update(printed)
        self._tell_values(self._values)

    def empty(self, filled: FilledNames) -> None:
        """Hold no place for any name of `filled`, printed ones included, and no
        text for its printed names, but for the printed names that run on, whose
        place and text stay as they are; then tell the values held. Nothing is
        written until the next write."""
        for name in filled.emptied:
            self._deposits.pop(name, None)
            self._values.pop(name, None)
        self._tell_values(self._values)

    def write(self, position: tuple[str, ...]) -> None:
        """Write `position` with the deposits and the values held."""
        self._record.write(position, self._deposits, self._values)
        self.position = position


class _Context(NamedTuple):
    """What the runners pass along: the kinds and the argument values of the
    scenario being run, what is the run's own, and `under`, the place that
    scenario stands under, empty for the top one."""

    kinds: Mapping[str, StepKindProtocol]
    arguments: Mapping[str, str]
    holding: Holding
    record: RunRecordProtocol
    bounds: Mapping[str, int]
    stop_requested: Callable[[], bool]
    kinds_by_call: Mapping[RunCall, Mapping[str, StepKindProtocol]] | None
    under: tuple[str, ...] = ()


class _StopRequested(Exception):
    """A stop requested at a move, which ends the run from any depth."""


class _TargetTaken(Exception):
    """A rollback target taken at a move, which ends the current walk from any
    depth."""


class _StepRun(NamedTuple):
    """What running a step came to: the outcome it returned, whether its `on`
    answered it, and the outcome of the last step that ran, its branch
    included."""

    outcome: str
    answered: bool
    last: str


def _move(step: Step, place: tuple[str, ...], context: _Context) -> None:
    """Move the run on to `step`, which stands at `place`, then take a standing
    rollback target where this move is one that takes it, and otherwise ask for
    a stop. A move to a step that calls empties what the call fills, the values
    that run on aside, in the same write as the position."""
    if step.call is not None:
        context.holding.empty(filled_names(step.call.scenario))
    left = context.holding.position
    written = _move_position(step, place)
    context.holding.write(written)
    target = context.record.standing_target()
    if target is not None and _takes_target(left, written, target):
        context.record.take_target()
        raise _TargetTaken
    if context.stop_requested():
        raise _StopRequested


def _run_call(
    call: ScenarioCall, place: tuple[str, ...], inside: StartPoint | None, context: _Context,
) -> str:
    """Run the scenario `call` names under `place`, from `inside` or, where that
    is `None`, from its top, with the call's argument values and kinds."""
    made = call_of(call, context.arguments)
    kinds = context.kinds if context.kinds_by_call is None else context.kinds_by_call[made]
    entered = context._replace(kinds=kinds, arguments=dict(made.arguments), under=place)
    start = top_of(call.scenario) if inside is None else inside
    return _run_items(call.scenario, start, entered)


def _run_step(
    step: Step,
    place: tuple[str, ...],
    way: tuple[tuple[str, int], ...],
    inside: StartPoint | None,
    context: _Context,
) -> _StepRun:
    """Run `step` and, where its `on` names the outcome it returns, the steps
    that answer it. With an empty `way` a step that calls runs the called
    scenario, from `inside` where the run goes on inside it, and any other is
    called through its kind's callable, what it left being kept before any
    answering step runs; a step that raises keeps nothing. With a `way`, the run
    goes on inside the step's branch: the step is not run, the outcome it
    returned is the one `way` names, and `inside` belongs to the step `way`
    leads to."""
    if way:
        outcome = way[0][0]
    else:
        if step.call is not None:
            outcome = _run_call(step.call, place, inside, context)
        else:
            result = context.kinds[step.kind](
                StepCall(step.value, step.options, place, context.holding.named(), context.under)
            )
            context.holding.take(step, place, result.printed)
            outcome = result.outcome
        if outcome not in step.on:
            return _StepRun(outcome, False, outcome)
    return _StepRun(outcome, True, _run_branch(step, place, outcome, way, inside, context))


def _run_branch(
    step: Step,
    place: tuple[str, ...],
    outcome: str,
    way: tuple[tuple[str, int], ...],
    inside: StartPoint | None,
    context: _Context,
) -> str:
    """Run in order the steps that answer `outcome` of `step`, which stands at
    `place`, making the move to each before it runs. With a `way`, the run goes
    on inside this branch: it begins at the step `way` names, with no move to
    it, the position being written already. An answering step that was answered
    ends the branch with what its own branch ended with, passing over the rest;
    one whose unanswered outcome climbs ends it climbing; otherwise the branch
    ends with its last step's outcome. The `on` holding these steps is never
    asked about what they return."""
    answers = step.on[outcome]
    first = way[0][1] if way else 0
    for index in range(first, len(answers)):
        answer = answers[index]
        answer_place = _answer_position(place, outcome, index, answer)
        resumed = bool(way) and index == first
        if not resumed:
            _move(answer, answer_place, context)
        ran = _run_step(
            answer, answer_place,
            way[1:] if resumed else (), inside if resumed else None, context,
        )
        if ran.answered or ran.last in CLIMBING:
            break
    return ran.last


def _run_cycle(
    index: int,
    cycle: Cycle,
    first_member: int,
    first_pass: int,
    way: tuple[tuple[str, int], ...],
    inside: StartPoint | None,
    context: _Context,
) -> str:
    """Repeat the cycle's steps, from `first_member` in the pass `first_pass`,
    until one returns the cycle's `until`, making each move to a next member;
    `way` and `inside` lead into the first member run. The move out of the cycle
    is the caller's. A pass ends after the last step, or after a step that was
    answered.

    A climbing outcome of the last step that ran, the member's own unanswered
    one or one out of its branch, comes first: it leaves the cycle, winning over
    `until` and over a spent bound. One that the member's `on` answered with an
    ordinary ending only ends the pass. Then the member's own outcome, answered
    or not, is held against `until`. Then a pass at or past the cycle's bound
    ends the cycle with `exhausted`; no move is made, so the position stays at
    the last step that ran."""
    member, cycle_pass = first_member, first_pass
    place = _member_position(context.under, index, cycle, member, cycle_pass)
    while True:
        ran = _run_step(cycle.steps[member], place, way, inside, context)
        way, inside = (), None
        if ran.last in CLIMBING:
            return ran.last
        if ran.outcome == cycle.until:
            return cycle.until
        if ran.answered or member == len(cycle.steps) - 1:
            if cycle.bound is not None and cycle_pass >= context.bounds[cycle.bound]:
                return EXHAUSTED
            member, cycle_pass = 0, cycle_pass + 1
        else:
            member += 1
        place = _member_position(context.under, index, cycle, member, cycle_pass)
        _move(cycle.steps[member], place, context)


def _run_items(scenario: Scenario, start: StartPoint, context: _Context) -> str:
    """Run the items of `scenario`, which stands under the context's `under`,
    from `start` in order: a step once, with the steps that answer it, a cycle
    until it ends. The start's member, pass, `way` and `inside` apply to its
    first item only. Returns the outcome the sequence ended with. An answered
    plain step ends it with what its branch ended with, and an outcome in
    `CLIMBING` ends it from any item; a cycle ended by its `until` lets it go
    on."""
    items = scenario.steps
    for index in range(start.index, len(items)):
        item = items[index]
        resumed = index == start.index
        way = start.way if resumed else ()
        inside = start.inside if resumed else None
        if isinstance(item, Cycle):
            first_member, first_pass = (start.member, start.cycle_pass) if resumed else (0, 1)
            outcome = _run_cycle(
                index, item, first_member, first_pass, way, inside, context,
            )
            if outcome in CLIMBING:
                break
        else:
            ran = _run_step(item, (*context.under, segment(index, item.value)), way, inside, context)
            outcome = ran.last
            if ran.answered or outcome in CLIMBING:
                break
        if index + 1 < len(items):
            _move(*_first_of(items, index + 1, context.under), context)
    return outcome


def run_scenario(
    scenario: Scenario,
    kinds: Mapping[str, StepKindProtocol],
    record: RunRecordProtocol,
    start: StartPoint,
    stop_requested: Callable[[], bool],
    bounds: Mapping[str, int] = MappingProxyType({}),
    arguments: Mapping[str, str] = MappingProxyType({}),
    kinds_by_call: Mapping[RunCall, Mapping[str, StepKindProtocol]] | None = None,
    tell_values: Callable[[Mapping[str, str]], None] = lambda values: None,
) -> ScenarioEnd:
    """Run `scenario` from `start`, the scenarios it calls included. `bounds`
    holds the number of passes of each bound a cycle names, `arguments` the
    values of the scenario's declared arguments. The top's steps run through
    `kinds`; a call's steps run through its own entry of `kinds_by_call`, and
    through `kinds` where no such mapping is handed. Returns how the run ended.

    The start's position is written before the first step run, which for a kept
    position is the one the record already holds, and every later one as the
    move on from the step before; a run that reaches its end with no rollback
    target standing removes the record. Every write carries the names and the
    printed values beside the position, in one replacement: the first those
    `start` holds, and each later one what is held at that move, the steps run
    since having set and the calls entered having emptied. A run begun at a kept
    position empties nothing. The engine is their only writer.

    A rollback target that stands is taken at the first move after which the run
    stands outside every `on` branch that holds the step it leaves and does not
    hold the target, or at the next move where no such branch holds that step.
    Where the top ends with no move left, it is taken before the record would be
    removed; a climbing end takes none and leaves it standing. After a take the
    record is read again and its values are told, then a stop is asked, and then
    the run goes on from the record as read, as a run begun at that position
    does: with the names and the values it holds. A position no step of
    `scenario` holds raises `PositionMiss`, the target already taken and the stop
    already asked.

    `tell_values` is told the printed values the run holds each time they may
    have changed: those `start` holds before the first write, those held once a
    step returned or a call emptied some, and those the record holds after a
    take. The mapping is the engine's own and goes on changing, so the callable
    copies what it keeps.

    `stop_requested` is asked after each move and never before the first step or
    after the last, except after a take: it is asked once there, at the top's
    end too, before anything runs again. At a stop, from any depth, the run ends
    as `STOPPED`: the position stays written and the record is not removed.

    An unanswered `exhausted` or `ESCALATION` that climbs out of the top ends
    the run as `EXHAUSTED` or `ESCALATED`: no move is written, no stop is asked,
    the position stays at the last step that ran and the record is not removed.
    Every other end at which no target stands removes the record and returns
    `FINISHED`.
    """
    tell_values(start.values)
    while True:
        holding = Holding(scenario, record, start.deposits, start.values, tell_values)
        context = _Context(kinds, arguments, holding, record, bounds, stop_requested, kinds_by_call)
        holding.write(_start_position(scenario, start))
        try:
            outcome = _run_items(scenario, start, context)
        except _StopRequested:
            return ScenarioEnd.STOPPED
        except _TargetTaken:
            pass
        else:
            if outcome in CLIMBING:
                return ScenarioEnd.EXHAUSTED if outcome == EXHAUSTED else ScenarioEnd.ESCALATED
            if record.standing_target() is None:
                record.remove()
                return ScenarioEnd.FINISHED
            record.take_target()
        position, deposits, values = record.read()
        tell_values(values)
        if stop_requested():
            return ScenarioEnd.STOPPED
        start = resolve_position(scenario, position)._replace(deposits=deposits, values=values)
