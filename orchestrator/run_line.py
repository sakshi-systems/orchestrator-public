"""The last lines of an alert of a scenario run: which run it is, how long it has
run and, where the scenario declares it, what came of it.

The shapes are in docs/scenario-engine/reference.md, in its section
"Alert text".
"""

from __future__ import annotations

from collections.abc import Mapping

from .runtime import _run_elapsed
from .scenario_lookup import fill_placeholders, placeholder_names


class RunLine:
    """What a scenario run says of itself in an alert's last lines: the scenario
    the run was started with, the values of its arguments in declared order, the
    time the run has taken when the line is asked for, and `summary`, the line
    that scenario declares of what came of the run, filled with its arguments
    and the values the run holds then. Where the scenario declares none, or the
    run holds no value for a name in it, the line ends at the time.

    The line is made in the Ctrl+C handler too, in the middle of whatever the
    run is doing, so making it reads no file and raises nothing."""

    def __init__(self, *, scenario: str, arguments: Mapping[str, str], summary: str | None) -> None:
        self._scenario = scenario
        self._arguments = arguments
        self._summary = summary
        self._values: Mapping[str, str] = {}

    def hold(self, values: Mapping[str, str]) -> None:
        """Hold `values`, the printed values the run holds now, in place of those
        held before. The root calls it with what a kept record holds, and the
        engine each time what it holds may have changed. They are copied, since
        the mapping is the caller's and goes on changing, and the copy is laid in
        one assignment, so a line made at any moment finds the old values or the
        new ones, never a part of either."""
        self._values = dict(values)

    def __call__(self) -> str:
        """The last two lines of an alert of the run: the scenario with its
        arguments, then the time and the summary."""
        run = ", ".join((self._scenario, *(f"{name}={value}" for name, value in self._arguments.items())))
        return f"{run}\n{self.of_task()}"

    def of_task(self) -> str:
        """The last line of an alert that names a task. The scenario and its
        arguments are left out, since the task and its roadmap say which run it
        is."""
        ran = f"Ran for {_run_elapsed()}"
        declared = self._declared()
        return ran if declared is None else f"{ran} · {declared}"

    def _declared(self) -> str | None:
        """The scenario's own line, filled, or `None` where it declares none or
        a value it names is not held."""
        if self._summary is None:
            return None
        values = {**self._values, **self._arguments}
        if any(name not in values for name in placeholder_names(self._summary)):
            return None
        return fill_placeholders(self._summary, values)
