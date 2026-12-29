"""How a step whose scenario declares its outcomes ends, for a program's step
and a role's alike. How the word is found and what a halt says are each step's
own.

The behaviour is docs/scenario-engine/reference.md, in its sections
"Role answers" and "Program steps".
"""

from __future__ import annotations

from collections.abc import Collection, Mapping

from .ports import DONE


def declared_outcomes(options: Mapping[str, str | tuple[str, ...]]) -> tuple[str, ...]:
    """The outcomes a step with these options declares, `done` alone where it
    declares none."""
    return tuple(options.get("outcomes", (DONE,)))


def outcome_of(outcomes: Collection[str], said: str | None) -> str | None:
    """The outcome of a step that declares `outcomes`: `said` where it is one of
    them, otherwise `done` where that is one of them. `None` means that the step
    ends in no outcome it declares and the run halts. `said` is the word the step
    found, `None` or a word outside `outcomes` where it found none."""
    if said in outcomes:
        return said
    return DONE if DONE in outcomes else None
