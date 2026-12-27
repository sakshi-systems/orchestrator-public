"""Ports and kinds: the agent-runtime port, which takes a role by name, the verify port with the verify-kind type, the scenario engine's run-record port, its role-sessions port and its round-keeper port."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from types import MappingProxyType
from typing import Callable, NamedTuple, Protocol


class RoleSetting(NamedTuple):
    """The model and effort resolved for one semantic role."""

    model: str
    effort: str


def resolve_role_settings(agents: Mapping[str, Mapping[str, str]]) -> dict[str, RoleSetting]:
    """Resolve the names the calling engine's block holds, in the block's order."""
    return {
        name: RoleSetting(model=setting["model"], effort=setting["effort"])
        for name, setting in agents.items()
    }


class AgentBackendProtocol(Protocol):
    """Carry out the role's turn in `cwd` and return (invocation output, session identity).

    Invocation faults propagate. The instructions every player shares cross on
    every call, and an adapter whose player's answer is read from its turn adds
    the shared execution instructions to them. The backend decides whether a
    continuation needs the instructions. No native tool names or model/effort
    parameters cross this boundary.
    """

    def run(
        self,
        *,
        role: str,
        prompt: str,
        cwd: str,
        instructions: str,
        session_id: str | None = None,
        exchange: str,
    ) -> tuple[str, str]: ...


class Repository(NamedTuple):
    """One repository the run works on: where the run's git calls for it run,
    and what is taken from it. `folder` is `None` where the repository is
    taken whole, and otherwise names the one folder taken from it, whichever
    repository holds that folder: the `git rev-parse --show-prefix` text of
    `.ai-factory`, trailing slash included and empty where `.ai-factory` is a
    repository of its own. In the run's tree the project's repository is taken
    whole and the other by its folder. The project's memory taken alone always
    has a folder, also where it lies in the project's repository.

    Everything a consumer needs of the difference is yielded here, so no
    consumer branches on `folder`."""

    directory: Path
    folder: str | None

    @property
    def label(self) -> str:
        """The text a message names the repository by: one taken whole is named
        as the project's, and one taken by its folder as holding `.ai-factory`
        — the folder it resolves to named, and where that folder is the
        repository's own root, the root named. The project's repository carries
        the second label where only the memory is taken from it."""
        if self.folder is None:
            return "the project's repository"
        if not self.folder:
            return "the repository holding `.ai-factory`, which is its root"
        return f"the repository holding `.ai-factory`, its folder `{self.folder}`"

    @property
    def stage(self) -> tuple[str, ...]:
        """The arguments of the call that stages the repository: everything
        where the repository is taken whole, and only the folder otherwise."""
        if self.folder is None:
            return ("add", "-A")
        return ("add", "-A", ".")

    @property
    def scope(self) -> tuple[str, ...]:
        """The pathspec a check of the index and a commit over it take: the
        whole index where the repository is taken whole, and only the folder
        otherwise, since the index may hold staged changes that are not the
        folder's: another project's, or the product's own."""
        if self.folder is None:
            return ()
        return ("--", ".")

    def named(self, name: str) -> str:
        """The task's name in the repository: `name` alone where the repository
        is taken whole, and otherwise — one repository holding several
        projects' folders — the folder before it, so two projects never share
        a name."""
        if self.folder is None:
            return name
        return f"{self.folder}{name}"


class IterationState(NamedTuple):
    """The iteration's state as a commit on the task's ref in one repository
    of the run's tree: the repository it was made in, the base commit the
    task began on there, the iteration's commit and the ref's full name in
    that repository."""

    repository: Repository
    base: str
    commit: str
    ref: str


class PlannerProtocol(Protocol):
    """The plan stage's port: write the task's plan file at `plan_path`.

    `session_id` is `None` where the implementation holds none.
    """

    session_id: str | None

    def plan(self, task_title: str, task_description: str, plan_path: Path, plan_review_path: Path | None = None, roadmap_path: Path | None = None, line_number: int | None = None) -> None: ...


class VerifierProtocol(Protocol):
    """Given the plan and output path, write the verify artifact and report pass or fail by its completion signal."""

    def verify(self, plan_path: Path, out_path: Path, prev_out_path: Path | None, implementer_answer_path: Path | None, iteration_states: tuple[IterationState, ...]) -> bool: ...


# The outcome of a scenario step that ends with no token.
DONE = "done"
# The outcome of a step that looked for an open task and found none.
NO_TASK = "no-task"
# The name a run holds the task's address under; also the outcome of the command
# that took a task.
TASK = "task"
# The outcome of a step whose answer stops on a decision outside its role's authority.
ESCALATION = "ESCALATION"
# The outcome of a cycle that reached its bound without its `until`.
EXHAUSTED = "exhausted"
# The outcomes that, where no `on` names them, end every enclosing cycle and scenario.
CLIMBING = frozenset({EXHAUSTED, ESCALATION})


class StepCall(NamedTuple):
    """What a step kind is called with: the step's value, options and place —
    the position the engine wrote for that step — and `named`, which maps every
    name the steps of every scenario the run can reach carry to its deposit's
    path as text, empty where no place is recorded, and every name those steps
    print to its text, empty where none is kept. `under` is the place of the
    scenario call that holds the step, empty for the steps of the top
    scenario."""

    value: str
    options: Mapping[str, str | tuple[str, ...]]
    place: tuple[str, ...]
    named: Mapping[str, str]
    under: tuple[str, ...] = ()


class StepResult(NamedTuple):
    """What a step ends with: its outcome and the values it printed beside it,
    a name to its text."""

    outcome: str
    printed: Mapping[str, str] = MappingProxyType({})


class StepKindProtocol(Protocol):
    """The port of one step kind of a scenario: run one step with its call, and
    return the outcome the step ended in with the values it printed."""

    def __call__(self, call: StepCall) -> StepResult: ...


class RunRecordProtocol(Protocol):
    """The scenario engine's port to the run's record: write the position, the
    path of places from the top scenario down, together with the place of each
    named deposit and of each printed name and the text of each printed value,
    read the three back, `None` where no record is kept, give the path of the
    deposit left at a place, and remove the record at a normal end. It also
    gives the recorded rollback target, `None` where none is recorded, and
    takes the run back to it: the engine decides when, the record makes the
    move."""

    def read(self) -> tuple[list[str], dict[str, list[str]], dict[str, str]] | None: ...

    def write(self, position: Sequence[str], deposits: Mapping[str, Sequence[str]], values: Mapping[str, str]) -> None: ...

    def deposit_path(self, place: Sequence[str]) -> Path: ...

    def remove(self) -> None: ...

    def standing_target(self) -> list[str] | None: ...

    def take_target(self) -> None: ...


class RoleSession(NamedTuple):
    """The session a role goes on in: `identity`, the string the player
    returned; `player`, who played the turn, the string `backend_key` gives;
    and `turn`, the place of the role's last turn."""

    identity: str
    player: str
    turn: tuple[str, ...]


class RoleSessionsProtocol(Protocol):
    """The port to the sessions the run's record keeps, by the place of a
    scenario call, empty for the top scenario, and a role's name: give the
    role's session there, `None` where none is kept, keep one, replacing the
    entry that stood, and remove the role's entry."""

    def session(self, place: Sequence[str], role: str) -> RoleSession | None: ...

    def keep_session(self, place: Sequence[str], role: str, session: RoleSession) -> None: ...

    def remove_session(self, place: Sequence[str], role: str) -> None: ...


class RoundKeeperProtocol(Protocol):
    """The port that keeps a role's answer as a round of the task the run
    holds, the task found from the call's `named`. `check` is made before the
    player is called and halts where the task has no record to keep a round
    in; `keep` is made after the answer and keeps `text` as the round of the
    step `word` that the step at `place` left. `seconds` is the time the
    player's call took, added, rounded to whole seconds, to the task record's
    `elapsed` together with the round. `role` is the role as the scenario names
    it: an answer that escalates is recorded under it as the task's escalation,
    which any other answer clears."""

    def check(self, named: Mapping[str, str], word: str) -> None: ...

    def keep(
        self, named: Mapping[str, str], *, word: str, place: Sequence[str], text: str, seconds: float,
        role: str,
    ) -> None: ...


class VerifyKind(NamedTuple):
    """Everything that depends on the verify choice (review vs. test run)."""
    step: str
    fail_tag: str
    output_dirname: str
    output_suffix: str  # artifact tail with an {n} placeholder, e.g. "-review-{n}.md"
    pass_signal: str
    running_header: str
    pass_line: str  # template with a {path} placeholder
    fail_line: str  # template with a {path} placeholder
    max_iterations_message: str  # template with {n}, {path}, {content} placeholders
    make_verifier: Callable[[VerifierProtocol, Path], VerifierProtocol]  # (reviewer, project_dir) -> verifier
