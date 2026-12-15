"""Running a loaded scenario's steps in order.

A run begins at the start point the caller hands, the top of the scenario or
the place a kept position resolves to, and the step there runs again.

Steps run in the file's order, each through the callable the caller hands for
its kind, with the step's value and options; the callable returns the step's
outcome. A cycle runs its steps again from the first and ends at the first step
that returns its `until`, before the later steps of that pass; the scenario
then goes on. The module knows a step only by the outcome it returns and knows
nothing of what a step does. It writes the run's position through the record the
caller hands, once at each boundary between steps, and removes the record at a
normal end: a step that raises ends the scenario with its exception and leaves
the record. The behaviour is docs/scenario-engine/scenario-engine.md.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import NamedTuple

from .ports import RunRecordProtocol, StepKindProtocol
from .scenario_file import Cycle, Scenario, Step


class StartPoint(NamedTuple):
    """Where a run begins: the top-level item's index and, where the item is a
    cycle, the index of its member; `None` where it is a plain step."""

    index: int
    member: int | None


class PositionMiss(Exception):
    """A position no step of the scenario holds; its text is the missing place."""


def _place(index: int, value: str) -> str:
    """The text of one place of a position."""
    return f"{index}-{value}"


def _member_position(index: int, cycle: Cycle, member: int) -> list[str]:
    """The position of a cycle's member, the cycle being item `index`."""
    return [_place(index, "cycle"), _place(member, cycle.steps[member].value)]


def _position_of(items: tuple[Step | Cycle, ...], index: int) -> list[str]:
    """The position at the start of item `index`: a cycle starts at its first
    member."""
    item = items[index]
    if isinstance(item, Cycle):
        return _member_position(index, item, 0)
    return [_place(index, _item_value(item))]


def _item_value(item: Step | Cycle) -> str:
    """The value that names a top-level item in its place."""
    return "cycle" if isinstance(item, Cycle) else item.value


def top_of(scenario: Scenario) -> StartPoint:
    """The start point of a run that goes on from no position."""
    return StartPoint(0, 0 if isinstance(scenario.steps[0], Cycle) else None)


def resolve_position(scenario: Scenario, position: Sequence[str]) -> StartPoint:
    """The start point of `position`, each place held by index and value at
    once; a position no step of the scenario holds raises `PositionMiss`."""
    for index, item in enumerate(scenario.steps):
        if not position or position[0] != _place(index, _item_value(item)):
            continue
        if isinstance(item, Cycle):
            if len(position) == 2:
                for member, step in enumerate(item.steps):
                    if position[1] == _place(member, step.value):
                        return StartPoint(index, member)
        elif len(position) == 1:
            return StartPoint(index, None)
    raise PositionMiss("/".join(position) if position else "an empty position")


def _run_step(step: Step, kinds: Mapping[str, StepKindProtocol]) -> str:
    """Run one step through its kind's callable and return its outcome."""
    return kinds[step.kind](step.value, step.options)


def _run_cycle(
    index: int,
    cycle: Cycle,
    first_member: int,
    kinds: Mapping[str, StepKindProtocol],
    record: RunRecordProtocol,
) -> None:
    """Repeat the cycle's steps, from `first_member` in the first pass, until
    one returns the cycle's `until`, writing each move to a next member. The
    move out of the cycle is the caller's."""
    member = first_member
    while _run_step(cycle.steps[member], kinds) != cycle.until:
        member = (member + 1) % len(cycle.steps)
        record.write(_member_position(index, cycle, member))


def run_scenario(
    scenario: Scenario,
    kinds: Mapping[str, StepKindProtocol],
    record: RunRecordProtocol,
    start: StartPoint,
) -> None:
    """Run the items of `scenario` from `start` in order: a step once, a cycle
    until it ends.

    The start's position is written before the first step run, which for a kept
    position is the one the record already holds, and every later one as the
    move on from the step before; moving on from the last item removes the
    record.
    """
    items = scenario.steps
    first = items[start.index]
    if isinstance(first, Cycle):
        record.write(_member_position(start.index, first, start.member))
    else:
        record.write([_place(start.index, first.value)])
    for index in range(start.index, len(items)):
        item = items[index]
        if isinstance(item, Cycle):
            first_member = start.member if index == start.index else 0
            _run_cycle(index, item, first_member, kinds, record)
        else:
            _run_step(item, kinds)
        if index + 1 < len(items):
            record.write(_position_of(items, index + 1))
    record.remove()
