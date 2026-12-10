"""The outcome exceptions: the vocabulary every layer raises and catches to signal how a run ends."""

from __future__ import annotations


class HaltError(Exception):
    """An operational halt that is not a task failure — 🟡.

    Every subclass and every raise site opens the message with a fixed
    clause naming what happened; anything variable — a path, a quoted
    line, an agent's own text, captured output — goes on a later line.
    The first line becomes the HALTED notification's whole detail, while
    the console keeps printing the message in full.
    """


class RateLimitError(HaltError):
    """Raised when the agent runtime reports exhausted usage quota."""


class NetworkError(HaltError):
    """Raised when a recognized transient infrastructure failure persists
    through the runtime adapter's bounded retries."""


class EmptyAnswerError(HaltError):
    """Raised when an agent ends its turn with an empty answer where the run
    writes the artifact from that answer."""


class BaseNotOnRemoteError(HaltError):
    """Raised when the commit a hosted role would read the project at is not
    on the repository's remote, so the role's own clone cannot reach it."""


class OriginNotFetchedError(HaltError):
    """Raised when the repository's remote could not be fetched, so nothing can
    be said of what its branches hold."""


class LeftoverBranchNotRemovedError(HaltError):
    """Raised when a branch an earlier attempt of the task may have pushed to
    the remote could not be removed, since keeping it would let the task's
    first call build on it silently."""


class BranchNotFetchedError(HaltError):
    """Raised when the implementer's branch could not be fetched from the
    remote, so none of his work can be laid as the run's tree."""


class BranchNotFromBaseError(HaltError):
    """Raised when the implementer's branch does not descend from the commit
    the run is at, so laying its tip could silently revert the base."""


class IterationCommitNotMadeError(HaltError):
    """Raised when the iteration's commit on the run's ref could not be made,
    so no reviewing role can be handed the iteration's state."""


class IterationRefNotPushedError(HaltError):
    """Raised when the iteration's ref could not be pushed to origin, so a
    reviewing role off the machine cannot read the iteration's state."""


class HeadNotReachedError(HaltError):
    """Raised when a head could not be reached — its address could not be read,
    or the courier could not deliver the call's message to it."""


class ClosureLeftUndisposedError(HaltError):
    """Raised when a phase's closure is answered but some of the phase's
    deferred observations still have no disposition, so the run cannot go on
    past the phase.

    The first line is the fixed clause; the phase and each undisposed entry id
    go on later lines.
    """


class RunDataRefusal(Exception):
    """Raised when a command over a run's data refuses what it was asked for.

    A deliberate sibling of the halt, never a HaltError subclass: a halt ends
    a run, a refusal answers a command — printed as its first line on standard
    error with exit status 1, and nothing on standard output. The behaviour is
    docs/features/run-data.md; the values live in docs/reference/run-data.md.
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


class ScenarioRefusal(Exception):
    """Raised when a scenario name cannot be resolved or its file is refused at load.

    A deliberate sibling of the halt, never a HaltError subclass: a halt ends
    a run, a refusal answers a command. Its first line names what is refused:
    for a refusal at load, the scenario file and the key it concerns; for a
    refusal of a name, the name and, for a name that resolves to no file, both
    places it looked. The command prints that line on standard error and
    exits with status 1, before any step starts. The behaviour is
    docs/features/scenario-engine.md; the values live in
    docs/reference/scenario-engine.md.
    """


class RunStoppedError(Exception):
    """Raised when a walk step returns after the person's stop, so the scenario
    ends there and no later step starts.

    A person's stop ends the scenario with no frame and no report of the
    outcome chain's own. `_with_caffeinate` (orchestrator/runtime.py) has
    already printed `>>> Ran for … before stopping.` before the chain exits.
    The loop (the dynamic loop in orchestrator/pipeline.py) reports the stop
    when it reaches its end after its `while` loop; at its empty-queue early
    return it reports none. A deliberate sibling of the halt, never a
    HaltError subclass: a halt sends a notification of its own. The behaviour
    is docs/features/scenario-engine.md.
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
