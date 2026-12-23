"""The places of a scenario run and the one order over them.

A place is a sequence of strings, its segments. A step's segment is
`<index>-<value>`, the segment of a cycle's pass is digits alone and the segment
of an `on` branch is the outcome's word. A step's segment is made and read here,
and this is the one order over places."""

from __future__ import annotations

from collections.abc import Sequence


def segment(index: int, value: str) -> str:
    """The segment of the step at `index` whose value is `value`."""
    return f"{index}-{value}"


def segment_value(segment: str) -> str:
    """The value of a step's segment, which may itself hold hyphens."""
    return segment.partition("-")[2]


def _number(segment: str) -> int | None:
    """The number of a step's or a pass's segment, `None` for an outcome's
    word."""
    head = segment.partition("-")[0]
    return int(head) if head.isascii() and head.isdigit() else None


def is_outcome(segment: str) -> bool:
    """Whether `segment` is an outcome's word."""
    return _number(segment) is None


def place_key(place: Sequence[str]) -> tuple[tuple[int, int, str], ...]:
    """The key `place` is ordered by: the segments of steps and passes compare
    by their numbers, an outcome's word stands after every one of them at its
    depth, two outcomes compare by their text, and a place stands before
    everything under it."""
    numbered = ((_number(part), part) for part in place)
    return tuple((1, 0, part) if number is None else (0, number, "") for number, part in numbered)
