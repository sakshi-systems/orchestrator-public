"""The outcome exceptions: the vocabulary every layer raises and catches to signal how a run ends."""

from __future__ import annotations


class HaltError(Exception):
    """An operational halt that is not a task failure — 🟡.

    The message's first line becomes the HALTED notification's whole detail,
    so it is the run's own words: short, and holding no more than a name or a
    number beside them. A path, a quoted line, an agent's or a program's text
    and captured output go on a later line; the console prints the message in
    full.
    """


class RateLimitError(HaltError):
    """Raised when the agent runtime reports exhausted usage quota."""


class NetworkError(HaltError):
    """Raised when a recognized transient infrastructure failure persists
    through the runtime adapter's bounded retries, or halts at once because the
    call may not be repeated."""


class EmptyAnswerError(HaltError):
    """Raised when an agent ends its turn with an empty answer where the run
    writes the artifact from that answer."""


class IterationCommitNotMadeError(HaltError):
    """Raised when the iteration's commit on the run's ref could not be made,
    so no reviewing role can be handed the iteration's state."""


class HeadNotReachedError(HaltError):
    """Raised when a head could not be reached — Sakshi did not answer that he
    holds the head, the answer command is missing, or the courier could not
    deliver the call's message to it."""


class RunDataRefusal(Exception):
    """Raised when a command over a run's data refuses what it was asked for.

    A deliberate sibling of the halt, never a HaltError subclass: a halt ends
    a run, a refusal answers a command — printed as its first line on standard
    error with exit status 1, and nothing on standard output. The behaviour is
    docs/shared-services/run-data.md; the values live in
    docs/shared-services/reference/run-data.md.
    """


class UsageRefusal(Exception):
    """Raised when a call of the command line is malformed.

    A deliberate sibling of the halt, never a HaltError subclass: a halt ends
    a run, a refusal answers a command. Its first line is printed on standard
    error, the exit status is 1, and nothing goes to standard output. It is
    raised before any configuration loads, so nothing is run. The behaviour is
    docs/scenario-engine/reference.md, in its sections "The command" and
    "Refusals".
    """


class SurfaceRefusal(Exception):
    """Raised when a project's surface version is refused: the project holds no
    `.ai-factory`, its surface file cannot be read or is not in the form, or its
    value is newer than the install's.

    A deliberate sibling of the halt, never a HaltError subclass: a halt ends
    a run, a refusal answers a command. Its message is exactly one line
    carrying everything the person needs; it is printed on standard error with
    exit status 1, and nothing goes to standard output. The behaviour is
    docs/command-line.md, in its section "A project at the install's surface".
    """


class MeasureRefusal(Exception):
    """Raised when a measure between two refs refuses what it was asked for: a
    ref git does not resolve, a path git refuses or that neither ref holds, a
    file's name in a commit that leads out of the directory it is laid into, or
    a tool that is missing or answers in an unknown form.

    A deliberate sibling of the halt, never a HaltError subclass: a halt ends
    a run, a refusal answers a command. Its message is exactly one line; it is
    printed on standard error with exit status 1, and nothing goes to standard
    output. The behaviour is docs/shared-services/measures.md; the values are
    in docs/shared-services/reference/measures.md.
    """


def measure_refusal(opening: str, said: str) -> MeasureRefusal:
    """The refusal in one line, also where a ref or a name it tells holds a line
    break."""
    return MeasureRefusal(" ".join(f"{opening}: {said}".splitlines()))


class TreeHeldRefusal(Exception):
    """Raised when a `run` finds a tree it commits into held by another run.

    A deliberate sibling of the halt, never a HaltError subclass: a halt ends
    a run, a refusal answers a command. Its message is exactly one line naming
    the tree; it is printed on standard error, with exit status 1 from a direct
    `run` and status 3 from the launcher. The behaviour is
    docs/launcher/reference.md, in its section "Project lock".
    """


class TreeLockRefusal(Exception):
    """Raised when a tree a `run` commits into cannot be locked for any reason
    but another run holding it: one in no repository or whose git does not
    answer among them.

    It is raised too for a received lock descriptor that is not open, whose
    line names the number in place of a tree.

    A deliberate sibling of the halt, never a HaltError subclass: a halt ends
    a run, a refusal answers a command. Its message is exactly one line naming
    the tree and what git or the system said; it is printed on standard error,
    with exit status 1 from a direct `run` and status 2 from the launcher. The
    behaviour is docs/launcher/reference.md, in its section "Project lock".
    """


class ScenarioRefusal(Exception):
    """Raised when a scenario name cannot be resolved or its file is refused at load.

    A deliberate sibling of the halt, never a HaltError subclass: a halt ends
    a run, a refusal answers a command. Its first line names what is refused:
    for a refusal at load, the scenario file and the key it concerns; for a
    refusal of a name, the name and, for a name that resolves to no file, both
    places it looked. The command prints that line on standard error and
    exits with status 1, before any step starts. The behaviour is
    docs/scenario-engine/scenario-engine.md; the values live in
    docs/scenario-engine/reference.md.
    """


class RunStoppedError(Exception):
    """Raised when a requested stop ends a scenario at a boundary between steps,
    after the scenario loop has reported the stop, so no later step starts.

    A person's stop ends the scenario with no frame and no report of the
    outcome chain's own. `_with_caffeinate` (orchestrator/runtime.py) has
    already printed `>>> Ran for … before stopping.` before the chain exits.
    A deliberate sibling of the halt, never a HaltError subclass: a halt sends
    a notification of its own. The behaviour is
    docs/scenario-engine/scenario-engine.md.
    """


class PipelineStopError(Exception):
    """Raised to request a graceful halt of the pipeline."""


class EscalationError(Exception):
    """Raised when an agent cannot produce its mandated output without a
    decision outside its authority. What escalation is lives in
    docs/concepts/outcomes.md, section "Escalation".

    A deliberate sibling of PipelineStopError, never a HaltError subclass:
    the base class a stop raises decides the outcome the stop reports.
    """
