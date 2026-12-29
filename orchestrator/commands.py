"""The commands of a scenario and the step that runs them: a closed table of
acts the orchestrator ships, each called by its name, and the step kind's class,
which leaves the act's account and outcome token as the step's deposit and
returns the outcome with the values the act printed.

The behaviour is docs/scenario-engine/scenario-engine.md, in its section
"A command".
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from pathlib import Path
from types import MappingProxyType
from typing import NamedTuple

from foundation.whole_file import write_whole

from .artifact_layout import (
    PLANS_DIRNAME,
    TEST_RUN_STEP,
    artifact_dir,
    next_number,
    plan_name,
    sidecar_path,
)
from .errors import HaltError
from .exchange import answer_copy
from .iteration_ref import share_iteration_state
from .landing import land_task
from .layout import _artifact_subdir
from .plan_test_command import kept_text, run_plan_test_command
from .ports import NO_TASK, TASK, StepCall, StepResult
from .protocol import (
    SCENARIO_ENGINE,
    TEST_PASS,
    _read_bases,
    _read_sessions,
    _write_sessions,
    select_task_group,
)
from .prune import prune_memory
from .repositories import (
    commit_task,
    find_run_tree,
    project_memory,
    require_clean_tree,
    require_matching_bases,
    task_bases,
)
from .retrospective import measure_retrospective, start_retrospective
from .roadmap import parse_roadmap, phases_before_breakpoint
from .run_data import phase_tasks
from .task_rounds import call_task, keep_round, require_scenario_engine, task_group

COMMITTED = "committed"
STARTED = "started"
START_TASK = "start-task"
SHARED = "shared"
SHARE_STATE = "share-state"
LAND = "land"
# The outcomes of `land`, and the name it prints a finished phase's number under,
# which is also the outcome of `next-phase` where a phase waits.
LANDED = "landed"
PHASE_DONE = "phase-done"
PHASE = "phase"
NO_PHASE = "no-phase"
RUN_TEST_COMMAND = "run-test-command"
# The outcomes of `run-test-command` are `TEST_PASS` and `TEST_FAIL`.
TEST_FAIL = "TEST_FAIL"
MEMORY_MESSAGE = "The project's memory"
PRUNED = "pruned"
# The name `start-retrospective` prints its path under, and `measure`'s outcome.
RETRO = "retro"
MEASURE = "measure"
MEASURED = "measured"
# The name `next-task` and `land` print the count of tasks landed in the run under.
TASKS = "tasks"


class CommandCall(NamedTuple):
    """What a command's function is called with: the project's directory, the
    step call's `named`, the roadmap's path relative to `.ai-factory`, `None`
    where the scenario declares no roadmap, and the step's place."""

    project_dir: Path
    named: Mapping[str, str]
    roadmap: str | None
    place: tuple[str, ...]


class CommandResult(NamedTuple):
    """What a command's function returns: the outcome's token, the account of
    what it did and the values it printed, a name to its text."""

    outcome: str
    account: str
    printed: Mapping[str, str] = MappingProxyType({})


class Command(NamedTuple):
    """One entry of the table: the command's function, the outcomes it may
    return, the names it prints and whether it reads the declared roadmap."""

    run: Callable[[CommandCall], CommandResult]
    outcomes: frozenset[str]
    prints: tuple[str, ...] = ()
    reads_roadmap: bool = False


def _commit(call: CommandCall) -> CommandResult:
    """Commit and push the project's memory alone. The outcome is `committed`
    also where there was nothing to commit and where the memory lies in no
    repository."""
    memory = project_memory(call.project_dir)
    commit_task(memory, MEMORY_MESSAGE)
    if memory:
        account = f"The project's memory was committed over in {memory[0].label}."
    else:
        account = "The project's memory lies in no repository."
    return CommandResult(COMMITTED, account)


def _landed_count(call: CommandCall) -> int:
    """The count of tasks landed that the run holds, taken from what the step is
    handed alone. A run that holds none hands the empty text, which counts as
    zero. A step run again is handed what it was first handed, so a repeat
    counts nothing twice."""
    return int(call.named.get(TASKS) or 0)


def _next_task(call: CommandCall) -> CommandResult:
    """Take the first open task of the roadmap before its `---STOP---` marker
    and print its address: its number, or a flat task's title. With none open
    the outcome is `no-task`. Either outcome prints the count of tasks landed in
    the run as it stands, and `no-task` prints nothing else."""
    # A command that reads the roadmap stands only in a scenario that declares it.
    assert call.roadmap is not None
    tasks = parse_roadmap(call.project_dir / ".ai-factory" / call.roadmap).tasks
    task = next((task for task in tasks if not task.done), None)
    count = str(_landed_count(call))
    if task is None:
        return CommandResult(NO_TASK, "No task is open.", {TASKS: count})
    return CommandResult(TASK, f"The task taken: {task.title}", {TASK: task.address, TASKS: count})


def _next_phase(call: CommandCall) -> CommandResult:
    """Look for a phase that waits among those above the roadmap's `---STOP---`
    marker and name the first in the account. Nothing is printed."""
    # A command that reads the roadmap stands only in a scenario that declares it.
    assert call.roadmap is not None
    phases = phases_before_breakpoint(call.project_dir / ".ai-factory" / call.roadmap)
    phase = next((phase for phase in phases if phase.waits), None)
    if phase is None:
        return CommandResult(NO_PHASE, "No phase waits.")
    return CommandResult(PHASE, f"The first phase that waits: Phase {phase.number}")


def _bases_account(bases: tuple[str, ...] | None) -> str:
    """The line of an account that holds a task's bases."""
    if bases is None:
        return "Its record holds no bases."
    return f"Its bases: {', '.join(bases)}"


def _start_task(call: CommandCall) -> CommandResult:
    """Start the call's task or resume it. A task with an unfinished record is
    resumed: nothing is written or committed and the tree is not checked, since
    a diff may stand in it for the task itself to land. An unfinished record
    that names no engine is the script engine's and halts the run. Otherwise it
    is a first start: the project's memory is committed first, so that a head's
    write is taken and the bases name its commit, then the tree must be clean,
    and the record is opened with the task's bases and the engine's name."""
    # A command that reads the roadmap stands only in a scenario that declares it.
    assert call.roadmap is not None
    task = call_task(call.project_dir, call.roadmap, call.named, START_TASK)
    plans_dir = artifact_dir(call.project_dir, PLANS_DIRNAME, _artifact_subdir(call.roadmap))
    group = select_task_group(plans_dir, task.slug)
    if group is not None:
        require_scenario_engine(group)
        account = f"The task was resumed: {task.title}\n{_bases_account(_read_bases(group))}"
        return CommandResult(STARTED, account)
    # Ahead of the check and the bases: a head's write is committed, not a halt.
    _commit(call)
    tree = find_run_tree(call.project_dir)
    # Before anything is written: the record itself would leave the tree unclean.
    require_clean_tree(tree)
    bases = task_bases(tree)
    plans_dir.mkdir(parents=True, exist_ok=True)
    plan_path = plans_dir / plan_name(f"{next_number(plans_dir):02d}", task.slug)
    _write_sessions(plan_path, {"bases": list(bases), "engine": SCENARIO_ENGINE})
    return CommandResult(STARTED, f"The task was started: {task.title}\n{_bases_account(bases)}")


def _share_state(call: CommandCall) -> CommandResult:
    """Share the state of the call's task: commit what stands in the run's tree
    on the task's iteration ref in each repository, over the bases the task's
    record holds. The branch's history takes no commit. A record with no bases,
    or with another count of them than the tree has repositories, halts before
    anything is staged."""
    # A command that reads the roadmap stands only in a scenario that declares it.
    assert call.roadmap is not None
    task = call_task(call.project_dir, call.roadmap, call.named, SHARE_STATE)
    group = task_group(call.project_dir, call.roadmap, task, SHARE_STATE)
    # Only the bases taken at the task's start: the present HEADs would hide
    # whatever was committed since.
    bases = _read_bases(group.plan_path)
    if bases is None:
        raise HaltError(f"The task's record holds no bases\n{sidecar_path(group.plan_path)}")
    tree = find_run_tree(call.project_dir)
    require_matching_bases(bases, tree, sidecar_path(group.plan_path))
    states = share_iteration_state(call.project_dir, tree, group.plan_path, None, bases)
    account = "\n".join(
        f"{state.repository.label}: the base is `{state.base}`, "
        f"the iteration's commit is `{state.commit}` on the ref `{state.ref}`."
        for state in states
    )
    return CommandResult(SHARED, account)


def _land(call: CommandCall) -> CommandResult:
    """Land the call's task, its line stamped with the record's `elapsed` and
    left unstamped where the record holds none, and say whether it was the last
    of its phase: `phase-done`, printing the phase's number, where every task of
    the phase is done, those past `---STOP---` counted, and `landed` otherwise,
    a task under no phase included. Either outcome prints the count of tasks
    landed in the run, one more than the run holds. A repeat over a task that is
    marked already ends in the same outcome and prints the same count."""
    # A command that reads the roadmap stands only in a scenario that declares it.
    assert call.roadmap is not None
    task = call_task(call.project_dir, call.roadmap, call.named, LAND)
    group = task_group(call.project_dir, call.roadmap, task, LAND)
    elapsed = _read_sessions(group.plan_path).get("elapsed")
    land_task(
        call.project_dir,
        find_run_tree(call.project_dir),
        call.project_dir / ".ai-factory" / call.roadmap,
        task,
        group.plan_path,
        None if elapsed is None else int(elapsed),
    )
    account = f"The task landed: {task.title}"
    count = str(_landed_count(call) + 1)
    if task.phase is not None:
        # Read afresh, after the mark.
        tasks = phase_tasks(call.project_dir, call.roadmap).get(task.phase)
        if tasks and all(each.done for each in tasks):
            return CommandResult(
                PHASE_DONE,
                f"{account}\nPhase {task.phase} is done.",
                {PHASE: str(task.phase), TASKS: count},
            )
    return CommandResult(LANDED, account, {TASKS: count})


def _run_test_command(call: CommandCall) -> CommandResult:
    """Run the test command of the plan that lies beside the record of the
    call's task. The account is the run's output; a plan that names no command
    ends in `TEST_FAIL` with the error text as its account. A plan that is not
    there halts the run. The run's kept text becomes a round of the task's
    `test-run`, a failing run's and the error text too; a repeat from the same
    place replaces that round. The run's seconds are added to the task's time.
    The kept run clears the task's escalation."""
    # A command that reads the roadmap stands only in a scenario that declares it.
    assert call.roadmap is not None
    task = call_task(call.project_dir, call.roadmap, call.named, RUN_TEST_COMMAND)
    group = task_group(call.project_dir, call.roadmap, task, RUN_TEST_COMMAND)
    # A group may stand by its record alone, as a task's first start leaves it.
    if not group.plan_path.is_file():
        raise HaltError(f"The task's plan is not there\n{group.plan_path}")
    started = time.monotonic()
    run = run_plan_test_command(call.project_dir, group.plan_path)
    seconds = time.monotonic() - started
    keep_round(
        call.project_dir, call.roadmap, group, word=TEST_RUN_STEP, place=call.place, text=kept_text(run),
        seconds=seconds, role=None,
    )
    return CommandResult(TEST_PASS if run.passed else TEST_FAIL, run.output)


def _prune(call: CommandCall) -> CommandResult:
    """Prune the project's memory: every closed phase of every roadmap leaves
    it, with the rescue reports of phases that are gone, the chronicle's entries
    and every head's snapshots but the latest; the features table takes the
    commits that closed the phases and the memory is committed. The memory is
    committed first too, so that all that goes stands in the commit the drop
    history names. The account names each phase removed."""
    _commit(call)
    phases = prune_memory(call.project_dir)
    if not phases:
        return CommandResult(PRUNED, "No phase was removed.")
    return CommandResult(PRUNED, f"The phases removed: {', '.join(phases)}")


def _start_retrospective(call: CommandCall) -> CommandResult:
    """List what a retrospective reads and print the path every file of this one
    begins with, up to its number."""
    started = start_retrospective(call.project_dir)
    return CommandResult(STARTED, started.account, {RETRO: started.retro})


def _measure(call: CommandCall) -> CommandResult:
    """Lay both measures of the project under the call's `retro`, from the last
    prune to today. The account names the two commits and the files laid."""
    retro = call.named.get(RETRO, "")
    if not retro:
        raise HaltError(f"A step needs the value a retrospective's start prints\n{MEASURE}")
    measures = measure_retrospective(call.project_dir, retro)
    account = "\n".join([
        f"Measured from {measures.from_commit} to {measures.to_commit}.",
        *(str(path) for path in measures.files),
    ])
    return CommandResult(MEASURED, account)


COMMANDS: Mapping[str, Command] = {
    "commit": Command(run=_commit, outcomes=frozenset({COMMITTED})),
    "next-task": Command(
        run=_next_task, outcomes=frozenset({TASK, NO_TASK}), prints=(TASK, TASKS), reads_roadmap=True,
    ),
    "next-phase": Command(run=_next_phase, outcomes=frozenset({PHASE, NO_PHASE}), reads_roadmap=True),
    START_TASK: Command(run=_start_task, outcomes=frozenset({STARTED}), reads_roadmap=True),
    SHARE_STATE: Command(run=_share_state, outcomes=frozenset({SHARED}), reads_roadmap=True),
    LAND: Command(
        run=_land, outcomes=frozenset({LANDED, PHASE_DONE}), prints=(PHASE, TASKS), reads_roadmap=True,
    ),
    RUN_TEST_COMMAND: Command(run=_run_test_command, outcomes=frozenset({TEST_PASS, TEST_FAIL}), reads_roadmap=True),
    "prune": Command(run=_prune, outcomes=frozenset({PRUNED})),
    "start-retrospective": Command(run=_start_retrospective, outcomes=frozenset({STARTED}), prints=(RETRO,)),
    MEASURE: Command(run=_measure, outcomes=frozenset({MEASURED})),
}

# The names the commands print that run on through the run, whichever command
# prints them: a scenario's call does not empty them.
RUNS_ON = frozenset({TASKS})


class CommandStep:
    """The step kind `command`: calls the function of the command the step's
    value names, writes its account and then the outcome's token, alone on the
    last line, as the step's deposit, and returns the outcome with the values
    the command printed, which the deposit does not hold. A function that raises
    leaves no deposit."""

    def __init__(self, *, project_dir: Path, calls: Path, roadmap: str | None) -> None:
        self._project_dir = project_dir
        self._calls = calls
        self._roadmap = roadmap

    def __call__(self, call: StepCall) -> StepResult:
        result = COMMANDS[call.value].run(
            CommandCall(self._project_dir, call.named, self._roadmap, call.place),
        )
        write_whole(
            answer_copy(self._calls, "/".join(call.place)),
            f"{result.account}\n\n{result.outcome}\n",
        )
        return StepResult(result.outcome, result.printed)
