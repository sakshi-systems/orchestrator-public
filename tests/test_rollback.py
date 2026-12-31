"""The `rollback` command against a real git repository: each position's
records and artifacts with the working tree left standing, the positions
`show` lists for each state, the refusals, and a crash injected after each
step with the command repeated to the same end state."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from orchestrator import run_data
from orchestrator.errors import RunDataRefusal
from orchestrator.exchange import exchange_paths, exchange_root
from orchestrator.iteration_ref import make_iteration_commit
from orchestrator.ports import Repository
from orchestrator.surface import install_surface, write_surface
from tests.conftest import git_environment, git_in

REPO = Path(__file__).resolve().parents[1]

ROADMAP = """# Roadmap

## Phase 1 — doors

- [ ] **1.1 — Door** — the task with an attempt
- [ ] **1.2 — Plain** — a task with no attempt
- [x] **1.3 — Closed** — a task whose line is checked
"""

DONE_ROADMAP_LINE = "- [x] **1.1 — Door** — the task with an attempt"

RECORD_ON = {
    "runtime": {"planner": {"runtime": "claude"}, "implementer": {"runtime": "claude"},
                "code_reviewer": {"runtime": "claude"}, "plan_reviewer": {"runtime": "claude"}},
    "planner": "plan-session",
    "implementer": "impl-session",
    "code-reviewer": "review-session",
    "plan-reviewer-1": "plan-review-session",
    "elapsed": "42",
    "step": "implemented:1",
    "escalation": "reviewer: a stop the position clears (reviews/dana/01-1-1-door-review-1.md)",
    "bases": ["the-commit-the-task-began-on"],
}

RECORD_OFF = {
    "runtime": {"implementer": {"runtime": "claude"}, "code_reviewer": {"runtime": "claude"}},
    "implementer": "impl-session",
    "code-reviewer": "review-session",
    "elapsed": "7",
    "step": "implemented:1",
    "bases": ["the-commit-the-task-began-on"],
    "escalation": "reviewer: a stop the position clears (reviews/dana/01-1-1-door-review-1.md)",
}


def _project(tmp_path: Path, *, record: dict | None = RECORD_ON, tree_change: bool = True,
             iteration: bool = True, done: bool = False) -> Path:
    """A project repository holding one task's attempt: the roadmap, a base
    commit of tracked work, the group's every artifact, a record, a change in
    the working tree and the attempt's iteration ref — the state a run leaves
    at the verification of its first iteration."""
    project = tmp_path / "project"
    factory = project / ".ai-factory"
    (factory / "plans" / "dana").mkdir(parents=True)
    (factory / "roadmaps").mkdir()
    roadmap = ROADMAP.replace("- [ ] **1.1 — Door**", DONE_ROADMAP_LINE) if done else ROADMAP
    (factory / "roadmaps" / "dana.md").write_text(roadmap, encoding="utf-8")
    write_surface(project, install_surface())

    (project / "tracked.txt").write_text("base\n")
    (project / "gone-after.txt").write_text("a file the attempt deletes\n")
    (project / "ignored-tracked.txt").write_text("tracked though ignored\n")
    (project / ".gitignore").write_text("*.log\n.env\nignored-tracked.txt\n", encoding="utf-8")
    git_in(project, "init", "-q", "-b", "main", ".")
    git_in(project, "config", "user.email", "test@example.com")
    git_in(project, "config", "user.name", "Test")
    git_in(project, "add", "tracked.txt", "gone-after.txt", ".gitignore")
    git_in(project, "add", "-f", "ignored-tracked.txt")  # tracked from the base, though ignored after
    git_in(project, "commit", "-q", "-m", "the base")

    # The attempt's artifacts, every kind one round or two.
    (factory / "plan-reviews" / "dana").mkdir(parents=True)
    (factory / "reviews" / "dana").mkdir(parents=True)
    (factory / "plans" / "dana" / "01-1-1-door.md").write_text("# Plan: 1.1 — Door\n\nThe plan.\n", encoding="utf-8")
    (factory / "plan-reviews" / "dana" / "01-1-1-door-plan-review-1.md").write_text("The plan names its steps.\n\nPLAN_REVIEW_PASS\n", encoding="utf-8")
    (factory / "plan-reviews" / "dana" / "01-1-1-door-plan-review-2.md").write_text("A second attempt's review.\n", encoding="utf-8")
    (factory / "reviews" / "dana" / "01-1-1-door-implementer-1.md").write_text("Implemented the door.\n", encoding="utf-8")
    (factory / "reviews" / "dana" / "01-1-1-door-review-1.md").write_text("No findings.\n\nREVIEW_PASS\n", encoding="utf-8")
    (factory / "plans" / "dana" / "01-1-1-door.json").write_text(json.dumps(record, indent=2), encoding="utf-8")

    if tree_change:
        # The implementer's change: a modification, a staged addition, a
        # deletion, an untracked file — a tracked file the exclude rules
        # match, changed like any tracked file — and two ignored files the
        # base lacks.
        (project / "tracked.txt").write_text("changed by the attempt\n")
        (project / "staged.txt").write_text("staged by the attempt\n")
        git_in(project, "add", "staged.txt")
        git_in(project, "rm", "-q", "gone-after.txt")
        (project / "ignored-tracked.txt").write_text("changed though ignored\n")
        (project / "untracked.txt").write_text("untracked work of the attempt\n")
        (project / "sub").mkdir()
        (project / "sub" / "work.txt").write_text("work in a new directory\n")
        (project / "debug.log").write_text("ignored, the base lacks it\n")
        (project / ".env").write_text("ignored, the base lacks it\n")

    if iteration:
        git_in(project, "add", "-A")
        make_iteration_commit(
            Repository(directory=project, folder=None), "dana/01-1-1-door", 1,
            git_in(project, "rev-parse", "HEAD").strip(),
        )
        if tree_change:
            # Work the attempt laid after its iteration commit: unstaged dirt
            # and an untracked file no index holds.
            (project / "tracked.txt").write_text("changed further after the commit\n")
            (project / "late.txt").write_text("laid after the iteration commit\n")

    (tmp_path / "base.json").write_text("{}", encoding="utf-8")
    return project


def _rollback(
    root: Path, *arguments: str, roadmap: str | None = "dana", cwd: Path = REPO,
) -> subprocess.CompletedProcess[bytes]:
    """Run the command as a client runs it, with the machine's base the tree
    carries and git's configuration files silenced, so the command reads no
    config of the machine it runs on. The required `--roadmap` is given as
    `roadmap` where the arguments name none; None leaves the option out."""
    if roadmap is not None and "--roadmap" not in arguments:
        arguments = ("--roadmap", roadmap, *arguments)
    environment = git_environment()
    environment["ORCHESTRATOR_CONFIG"] = str(root / "base.json")
    return subprocess.run(
        [sys.executable, "-m", "orchestrator.main", "rollback", *arguments],
        cwd=cwd, env=environment, capture_output=True,
    )


def _task_of(project: Path, address: str):
    from orchestrator.roadmap import find_task, parse_roadmap
    return find_task(parse_roadmap(project / ".ai-factory" / "roadmaps" / "dana.md").tasks, address)


def _positions(project: Path, address: str = "1.1", relpath: str = "roadmaps/dana.md") -> list[str]:
    task = _task_of(project, address)
    return run_data.positions_of(project, relpath, "dana", task, run_data.locate_task(project, relpath, task))


def _factory_files(project: Path) -> set[str]:
    factory = project / ".ai-factory"
    return {p.relative_to(factory).as_posix() for p in factory.rglob("*") if p.is_file()}


_CALL_ID = "0123456789abcdef0123456789abcdef"


def _lay_pending_call(project: Path, name: str):
    """Lay a call that was sent and not yet answered: its message and marker,
    no answer. Returns the call's paths."""
    paths = exchange_paths(exchange_root(project), name, _CALL_ID)
    paths.message.parent.mkdir(parents=True, exist_ok=True)
    paths.message.write_text("the message\n", encoding="utf-8")
    paths.sent.write_text("", encoding="utf-8")
    return paths


def _state_of(project: Path) -> tuple:
    """Everything a rollback can change: the factory's files, the record,
    the porcelain status, HEAD's tree, the run's refs and the exchange files.
    HEAD is read as its tree, so two identically-built repositories compare
    equal whatever their commit timestamps; the exchange files are named
    relative to the project's exchange root, which differs between them."""
    sidecar = project / ".ai-factory" / "plans" / "dana" / "01-1-1-door.json"
    record = json.loads(sidecar.read_text(encoding="utf-8")) if sidecar.exists() else None
    status = git_in(project, "status", "--porcelain")
    head_tree = git_in(project, "rev-parse", "HEAD^{tree}").strip()
    refs = git_in(project, "for-each-ref", "--format=%(refname)",
                  "refs/orchestrator-iteration/").split()
    root = exchange_root(project)
    exchanges = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    return (_factory_files(project), record, status, head_tree, tuple(refs), exchanges)


def _status_outside_factory(project: Path) -> list[str]:
    """The porcelain status lines of paths outside `.ai-factory`: the run's
    own staging of its artifacts under `.ai-factory` — which its iteration
    commit holds — is none of the rollback's concern."""
    return [
        line for line in git_in(project, "status", "--porcelain").splitlines()
        if not line.split()[-1].startswith(".ai-factory")
    ]


# ---------------------------------------------------------------------------
# positions_of, for each state
# ---------------------------------------------------------------------------


def test_a_done_task_lists_none(tmp_path):
    project = _project(tmp_path, done=True)
    assert _positions(project) == []


@pytest.mark.parametrize("step", ["implemented:1", "review_failed:1"])
def test_a_record_whose_step_shows_an_implementation_lists_verify(tmp_path, step):
    """`verify` is listed from the records alone: the record's step shows an
    implementation — the implementer finished an iteration, or the verify
    that read it failed and waits to run again. The implementer's answer is
    removed, so the step alone decides."""
    project = _project(tmp_path, record=dict(RECORD_ON, step=step))
    (project / ".ai-factory" / "reviews" / "dana" / "01-1-1-door-implementer-1.md").unlink()
    assert _positions(project) == ["start", "plan-review", "verify"]


def test_a_record_that_shows_no_implementation_lists_no_verify_whatever_the_tree_holds(tmp_path):
    """The working tree is never read: a change outside `.ai-factory`,
    however plain, is no word of where the attempt stands."""
    project = _project(tmp_path, record=dict(RECORD_ON, step="planned:1"))
    (project / ".ai-factory" / "reviews" / "dana" / "01-1-1-door-implementer-1.md").unlink()
    assert _positions(project) == ["start", "plan-review"]


def test_a_record_that_names_the_scenario_engine_lists_start_alone(tmp_path):
    """Where no run's record holds the task, `start` is listed alone: the script
    engine's positions are not read from a scenario engine's record, so the plan
    and the implementer's answer that stand beside it add none."""
    project = _project(tmp_path, record={"bases": ["the-commit-the-task-began-on"], "engine": "scenario"})
    assert _positions(project) == ["start"]


# ---------------------------------------------------------------------------
# rollback, each position's records, artifacts and tree
# ---------------------------------------------------------------------------


def test_plan_review_leaves_the_plan_and_the_tree_and_rewrites_the_record(tmp_path):
    project = _project(tmp_path)
    result = _rollback(tmp_path, "--project-dir", str(project), "1.1", "plan-review")
    assert result.returncode == 0, result.stderr.decode("utf-8")
    assert result.stdout == b'{\n  "version": 5,\n  "position": "plan-review"\n}\n'
    record = json.loads((project / ".ai-factory" / "plans" / "dana" / "01-1-1-door.json").read_text(encoding="utf-8"))
    assert record == {
        "runtime": RECORD_ON["runtime"],
        "planner": "plan-session",
        "plan-reviewer-1": "plan-review-session",
        "elapsed": "42",
        "step": "planned:1",
        "bases": RECORD_ON["bases"],
    }
    assert (project / ".ai-factory" / "plans" / "dana" / "01-1-1-door.md").exists()  # the plan stays
    assert _factory_files(project) == {
        "roadmaps/dana.md", "orchestrator-surface", "plans/dana/01-1-1-door.md", "plans/dana/01-1-1-door.json",
    }
    assert (project / "tracked.txt").read_text(encoding="utf-8") == "changed further after the commit\n"
    assert git_in(project, "for-each-ref", "--format=%(refname)",
                  "refs/orchestrator-iteration/").split() == ["refs/orchestrator-iteration/dana/01-1-1-door"]


def test_verify_keeps_the_plan_reviews_and_the_implementer_s_session(tmp_path):
    project = _project(tmp_path)
    result = _rollback(tmp_path, "--project-dir", str(project), "1.1", "verify")
    assert result.returncode == 0, result.stderr.decode("utf-8")
    assert result.stdout == b'{\n  "version": 5,\n  "position": "verify"\n}\n'
    record = json.loads((project / ".ai-factory" / "plans" / "dana" / "01-1-1-door.json").read_text(encoding="utf-8"))
    # The full record: the implementer's session stays, the code reviewer's —
    # its reviews discarded — and the escalation go.
    assert record == {
        "runtime": RECORD_ON["runtime"],
        "planner": "plan-session",
        "implementer": "impl-session",
        "plan-reviewer-1": "plan-review-session",
        "elapsed": "42",
        "step": "implemented:1",
        "bases": RECORD_ON["bases"],
    }
    assert _factory_files(project) == {
        "roadmaps/dana.md", "orchestrator-surface", "plans/dana/01-1-1-door.md", "plans/dana/01-1-1-door.json",
        "plan-reviews/dana/01-1-1-door-plan-review-1.md",
        "plan-reviews/dana/01-1-1-door-plan-review-2.md",
    }
    assert (project / "tracked.txt").read_text(encoding="utf-8") == "changed further after the commit\n"


def test_implement_returns_the_planning_off_record_to_planning(tmp_path):
    project = _project(tmp_path, record=RECORD_OFF)
    result = _rollback(tmp_path, "--project-dir", str(project), "1.1", "implement")
    assert result.returncode == 0, result.stderr.decode("utf-8")
    assert result.stdout == b'{\n  "version": 5,\n  "position": "implement"\n}\n'
    record = json.loads((project / ".ai-factory" / "plans" / "dana" / "01-1-1-door.json").read_text(encoding="utf-8"))
    assert record == {
        "runtime": RECORD_OFF["runtime"],
        "elapsed": "7",
        "step": "planning:1",
        "bases": RECORD_OFF["bases"],
    }
    assert _factory_files(project) == {
        "roadmaps/dana.md", "orchestrator-surface", "plans/dana/01-1-1-door.md", "plans/dana/01-1-1-door.json",
        "plan-reviews/dana/01-1-1-door-plan-review-1.md",
        "plan-reviews/dana/01-1-1-door-plan-review-2.md",
    }
    assert (project / "untracked.txt").exists()  # the working tree stays


def test_start_leaves_a_tracked_change_an_untracked_file_and_an_ignored_file_as_they_were(tmp_path):
    """`rollback` resets the orchestrator's own records and touches nothing
    else, the working tree and the index included: what becomes of an
    attempt's code, kept, repaired or discarded, is the head's own act with
    git, never the command's."""
    project = _project(tmp_path)
    files = ("tracked.txt", "staged.txt", "late.txt", "untracked.txt",
             "sub/work.txt", "debug.log", ".env", "ignored-tracked.txt")
    before = {name: (project / name).read_bytes() for name in files}
    before_status = _status_outside_factory(project)
    before_head = git_in(project, "rev-parse", "HEAD").strip()

    result = _rollback(tmp_path, "--project-dir", str(project), "1.1", "start")

    assert result.returncode == 0, result.stderr.decode("utf-8")
    assert result.stdout == b'{\n  "version": 5,\n  "position": "start"\n}\n'
    # A tracked change, an untracked file and an ignored file stand as they
    # were, byte for byte — the staged addition and the attempt's work in a
    # new directory no less.
    for name in files:
        assert (project / name).read_bytes() == before[name]
    assert not (project / "gone-after.txt").exists()  # the attempt's deletion stands
    assert _status_outside_factory(project) == before_status  # the index untouched too
    assert git_in(project, "rev-parse", "HEAD").strip() == before_head  # HEAD never moves
    # The attempt's own state is gone: its artifacts, its record, its refs.
    assert _factory_files(project) == {"roadmaps/dana.md", "orchestrator-surface"}
    assert git_in(project, "for-each-ref", "--format=%(refname)",
                  "refs/orchestrator-iteration/").split() == []


# ---------------------------------------------------------------------------
# A crash after each step, the command repeated to the same end state
# ---------------------------------------------------------------------------


_STEPS = {
    "plan-review": ["remove_task", "_replace_sessions", "_remove_artifacts"],
    "verify": ["remove_task", "_replace_sessions", "_remove_artifacts"],
    "implement": ["remove_task", "_replace_sessions", "_remove_artifacts"],
    "start": ["remove_task", "_remove_artifacts", "remove_iteration_refs", "_delete_sidecar"],
}

# `implement` is a position of a planning-off record alone, which holds no
# planner; every other position runs against the planning-on record.
_RECORD_OF_POSITION = {
    "plan-review": RECORD_ON,
    "verify": RECORD_ON,
    "implement": RECORD_OFF,
    "start": RECORD_ON,
}


def _crash_after(monkeypatch: pytest.MonkeyPatch, steps: list[str], count: int) -> None:
    """Raise once `count` of the named steps have completed, as a command
    that died after its `count`-th step."""
    completed = {"n": 0}
    for name in steps:
        real = getattr(run_data, name)

        def wrapped(*args, __real=real, **kwargs):
            __real(*args, **kwargs)
            completed["n"] += 1
            if completed["n"] >= count:
                raise RuntimeError("injected crash")

        monkeypatch.setattr(run_data, name, wrapped)


@pytest.mark.parametrize("position, crash_at", [
    (position, step + 1)
    for position, steps in _STEPS.items()
    for step in range(len(steps))
])
def test_a_crash_after_each_step_is_finished_by_the_repeated_command(tmp_path, monkeypatch, position, crash_at):
    record = _RECORD_OF_POSITION[position]
    call = "reviews/dana/code_reviewer-01-1-1-door-review-1"
    clean = _project(tmp_path / "clean", record=record)
    _lay_pending_call(clean, call)
    run_data.rollback(clean, roadmap="dana", task="1.1", position=position)
    end_state = _state_of(clean)

    crashed = _project(tmp_path / "crashed", record=record)
    pending = _lay_pending_call(crashed, call)
    with pytest.raises(RuntimeError, match="injected crash"):
        with pytest.MonkeyPatch.context() as mp:
            _crash_after(mp, _STEPS[position], crash_at)
            run_data.rollback(crashed, roadmap="dana", task="1.1", position=position)
    if crash_at == 1:
        # The call goes first: it is gone while the record still stands whole.
        assert not pending.message.exists()
        assert not pending.sent.exists()
        sidecar = crashed / ".ai-factory" / "plans" / "dana" / "01-1-1-door.json"
        assert json.loads(sidecar.read_text(encoding="utf-8")) == record
    # The position is still listed for the crashed project, or the crash ate
    # the last step and the state already is the end state.
    assert position in _positions(crashed) or _state_of(crashed) == end_state
    try:
        run_data.rollback(crashed, roadmap="dana", task="1.1", position=position)
    except RunDataRefusal:
        pass  # nothing of the attempt remains to take a position
    assert _state_of(crashed) == end_state


# ---------------------------------------------------------------------------
# The task's calls
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("position", list(_RECORD_OF_POSITION))
def test_a_rollback_removes_the_task_s_pending_call_and_leaves_another_task_s(tmp_path, position):
    project = _project(tmp_path, record=_RECORD_OF_POSITION[position])
    own = _lay_pending_call(project, "reviews/dana/code_reviewer-01-1-1-door-review-1")
    other = _lay_pending_call(project, "reviews/dana/code_reviewer-02-1-2-plain-review-1")

    run_data.rollback(project, roadmap="dana", task="1.1", position=position)

    assert not own.message.exists()
    assert not own.sent.exists()
    assert other.message.exists()
    assert other.sent.exists()
