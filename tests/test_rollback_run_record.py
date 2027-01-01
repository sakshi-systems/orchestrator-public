"""A scenario task's positions and rollback, over a project with a task's record
and a run's record laid by hand: the positions listed from the places the run
has written, the refusals, the acts of a rollback and what they leave, a stop
between any two of them with the command given again, and both commands through
the command line."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from orchestrator import run_data
from orchestrator import run_record as run_record_module
from orchestrator.errors import RunDataRefusal
from orchestrator.exchange import exchange_paths
from orchestrator.iteration_ref import make_iteration_commit
from orchestrator.ports import Repository
from orchestrator.roadmap import find_task, parse_roadmap
from orchestrator.run_record import RunRecord
from orchestrator.surface import install_surface, write_surface
from tests.conftest import git_environment, git_in

REPO = Path(__file__).resolve().parents[1]

ROADMAP = """# Roadmap

## Phase 1 — doors

- [ ] **1.1 — Door** — the task the run holds
- [ ] **1.2 — Plain** — another open task
"""

STEM = "01-1-1-door"
_CALL_ID = "0123456789abcdef0123456789abcdef"

# The places of the shipped scenarios: the outer cycle's first pass takes the
# task, and the task's scenario runs in the same pass.
TASK_PLACE = ["0-cycle", "1", "0-next-task"]
_UNDER = ["0-cycle", "1", "1-task"]


def _place(*parts: str) -> list[str]:
    return [*_UNDER, *parts]


def _planning(number: int, step: str) -> list[str]:
    return _place("1-planning", "0-cycle", str(number), step)


def _build(step: str) -> list[str]:
    return _place("2-build", "0-cycle", "1", step)


START = _place("0-start-task")
PLANNER_1, PLAN_REVIEWER_1 = _planning(1, "0-planner"), _planning(1, "1-plan-reviewer")
PLANNER_2, PLAN_REVIEWER_2 = _planning(2, "0-planner"), _planning(2, "1-plan-reviewer")
PLANNER_10, PLAN_REVIEWER_10 = _planning(10, "0-planner"), _planning(10, "1-plan-reviewer")
IMPLEMENTER = _build("0-implementer")
SHARE_STATE = _build("1-share-state")
CODE_REVIEWER = _build("2-code-reviewer")
LAND = _place("3-land")
PHASE_ALERT = [*LAND, "phase-done", "0-task"]
CLOSING = [*LAND, "phase-done", "1-close-phase", "0-builder"]
LAST_ALERT = _place("4-task")

# A run that stands at the code reviewer, in the order it wrote its places.
HISTORY = [
    TASK_PLACE, START,
    PLANNER_1, PLAN_REVIEWER_1, PLANNER_2, PLAN_REVIEWER_2, PLANNER_10, PLAN_REVIEWER_10,
    IMPLEMENTER, SHARE_STATE, CODE_REVIEWER,
]


def _name(place: list[str]) -> str:
    """A place as a position names it: the path below the parent of the place
    that printed the task."""
    return "/".join(place[len(TASK_PLACE) - 1:])


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _project(tmp_path: Path) -> Path:
    """A project repository with the open task's record, the artifacts of its
    rounds and its iteration ref."""
    project = tmp_path / "project"
    factory = project / ".ai-factory"
    _write(factory / "roadmaps" / "dana.md", ROADMAP)
    write_surface(project, install_surface())

    (project / "tracked.txt").write_text("base\n", encoding="utf-8")
    git_in(project, "init", "-q", "-b", "main", ".")
    git_in(project, "config", "user.email", "test@example.com")
    git_in(project, "config", "user.name", "Test")
    git_in(project, "add", "tracked.txt")
    git_in(project, "commit", "-q", "-m", "the base")
    make_iteration_commit(
        Repository(directory=project, folder=None), f"dana/{STEM}", 1,
        git_in(project, "rev-parse", "HEAD").strip(),
    )

    _write(factory / "plans" / "dana" / f"{STEM}.md", "plan 10\n")
    for number in range(1, 4):
        _write(factory / "plan-reviews" / "dana" / f"{STEM}-plan-review-{number}.md", f"plan review {number}\n")
    _write(factory / "reviews" / "dana" / f"{STEM}-implementer-1.md", "the answer\n")
    _write(factory / "reviews" / "dana" / f"{STEM}-review-1.md", "the review\n")
    _write(factory / "plans" / "dana" / f"{STEM}.json", json.dumps({
        "bases": ["0" * 40],
        "engine": "scenario",
        "elapsed": "17",
        "escalation": f"code-reviewer: Which door? (reviews/dana/{STEM}-review-1.md)",
        "rounds": {
            "plan": [PLANNER_1, PLANNER_2, PLANNER_10],
            "plan-review": [PLAN_REVIEWER_1, PLAN_REVIEWER_2, PLAN_REVIEWER_10],
            "implement": [IMPLEMENTER],
            "review": [CODE_REVIEWER],
        },
    }))
    return project


def _lay_run(
    project: Path, places: list[list[str]], *, arguments: tuple[str, ...] = ("dana",),
    address: str = "1.1", task_place: list[str] = TASK_PLACE,
) -> RunRecord:
    """A run's record that has written a position at each of `places` in turn,
    holding the task by `address` at `task_place`, with a sent call and a
    deposit at each place."""
    record = RunRecord(project, "implement", arguments)
    deposits: dict[str, str] = {}
    for place in places:
        record.write(place, {"task": task_place}, {"task": address})
        key = "/".join(place)
        paths = exchange_paths(record.calls, key, _CALL_ID)
        _write(paths.message, "the message\n")
        _write(paths.sent, "")
        deposits[key] = f"the deposit of {key}\n"
    for key, text in deposits.items():
        _write(record.deposit_path(key.split("/")), text)
    return record


def _task_of(project: Path, address: str = "1.1"):
    return find_task(parse_roadmap(project / ".ai-factory" / "roadmaps" / "dana.md").tasks, address)


def _positions(project: Path) -> list[str]:
    task = _task_of(project)
    group = run_data.locate_task(project, "roadmaps/dana.md", task)
    return run_data.positions_of(project, "roadmaps/dana.md", "dana", task, group)


def _rollback(project: Path, position: str) -> None:
    run_data.rollback(project, roadmap="dana", task="1.1", position=position)


def _texts(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): path.read_text(encoding="utf-8")
        for path in root.rglob("*") if path.is_file()
    }


def _state(project: Path) -> tuple:
    """Everything a rollback can change: the factory's files, the files of
    every run record of the project and the iteration refs, the first two named
    relative to their roots, so two identically built projects compare
    equal."""
    runs = RunRecord(project, "implement", ()).path.parent
    refs = git_in(project, "for-each-ref", "--format=%(refname)", "refs/orchestrator-iteration/").split()
    return _texts(project / ".ai-factory"), _texts(runs), tuple(refs)


def _places_with_calls(record: RunRecord, suffix: str) -> set[str]:
    return {
        path.relative_to(record.calls).as_posix().removesuffix(suffix)
        for path in record.calls.rglob(f"*{suffix}")
    }


# ---------------------------------------------------------------------------
# The listing
# ---------------------------------------------------------------------------


def test_the_task_s_first_step_is_listed_as_start_alone(tmp_path):
    project = _project(tmp_path)
    _lay_run(project, [TASK_PLACE, START])

    assert _positions(project) == ["start"]


def test_the_places_are_listed_in_the_order_of_the_steps(tmp_path):
    project = _project(tmp_path)
    # Written in another order than the steps', so the order is the listing's own.
    written = [*HISTORY, LAND, PHASE_ALERT, CLOSING]
    _lay_run(project, [*reversed(written), LAST_ALERT])

    assert _positions(project) == [
        "start",
        "1-task/1-planning/0-cycle/1/0-planner",
        "1-task/1-planning/0-cycle/1/1-plan-reviewer",
        "1-task/1-planning/0-cycle/2/0-planner",
        "1-task/1-planning/0-cycle/2/1-plan-reviewer",
        "1-task/1-planning/0-cycle/10/0-planner",
        "1-task/1-planning/0-cycle/10/1-plan-reviewer",
        "1-task/2-build/0-cycle/1/0-implementer",
        "1-task/2-build/0-cycle/1/1-share-state",
        "1-task/2-build/0-cycle/1/2-code-reviewer",
        "1-task/3-land",
        "1-task/3-land/phase-done/0-task",
        "1-task/3-land/phase-done/1-close-phase/0-builder",
        "1-task/4-task",
    ]


def test_a_standing_target_is_the_last_listed(tmp_path):
    project = _project(tmp_path)
    _lay_run(project, HISTORY).set_target(PLAN_REVIEWER_1)

    assert _positions(project) == ["start", _name(PLANNER_1), _name(PLAN_REVIEWER_1)]


@pytest.mark.parametrize("places, target", [
    *(
        pytest.param(HISTORY[:n], None, id=f"position-{_name(HISTORY[n - 1])}")
        for n in range(2, len(HISTORY) + 1)
    ),
    *(pytest.param(HISTORY, place, id=f"target-{_name(place)}") for place in HISTORY),
])
def test_start_is_listed_first_wherever_the_position_or_the_target_stands(tmp_path, places, target):
    project = _project(tmp_path)
    record = _lay_run(project, places)
    if target is not None:
        record.set_target(target)

    assert _positions(project)[0] == "start"


@pytest.mark.parametrize("places, held", [
    pytest.param([], {}, id="no-record"),
    pytest.param([TASK_PLACE], {}, id="at-the-place-that-printed-the-task"),
    pytest.param([TASK_PLACE], {"task_place": ["0-cycle", "1", "1-task"]}, id="before-that-place"),
    pytest.param([["0-cycle", "2", "0-next-task"]], {}, id="under-another-parent"),
    pytest.param([TASK_PLACE, START], {"address": "1.2"}, id="another-task"),
])
def test_start_is_listed_alone_where_no_record_holds_the_task(tmp_path, places, held):
    project = _project(tmp_path)
    if places:
        _lay_run(project, places, **held)

    assert _positions(project) == ["start"]


def test_a_record_that_names_another_roadmap_is_not_read(tmp_path):
    project = _project(tmp_path)
    _write(RunRecord(project, "implement", ("other",)).path, "not JSON")

    assert _positions(project) == ["start"]


def test_none_is_listed_where_two_records_hold_the_task(tmp_path):
    project = _project(tmp_path)
    _lay_run(project, HISTORY)
    _lay_run(project, HISTORY, arguments=("dana", "x"))

    assert _positions(project) == []


# ---------------------------------------------------------------------------
# The refusals
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("position", ["start", _name(PLANNER_1)])
def test_two_records_are_refused_by_scenario_and_declared_values(tmp_path, position):
    project = _project(tmp_path)
    _lay_run(project, HISTORY)
    _lay_run(project, HISTORY, arguments=("dana", "x"))
    before = _state(project)

    with pytest.raises(RunDataRefusal) as refused:
        _rollback(project, position)

    assert str(refused.value) == (
        "Task '1.1' is held by more than one run's record: 'implement' (dana); 'implement' (dana, x)"
    )
    assert _state(project) == before


@pytest.mark.parametrize("position", [
    "verify", "1-task/0-start-task", _name(PLANNER_2), _name(CODE_REVIEWER),
])
def test_a_position_that_is_not_listed_is_refused(tmp_path, position):
    """A step past a standing target is one of them."""
    project = _project(tmp_path)
    _lay_run(project, HISTORY).set_target(PLAN_REVIEWER_1)
    before = _state(project)

    with pytest.raises(RunDataRefusal, match="is not one task '1.1' can take"):
        _rollback(project, position)

    assert _state(project) == before


# ---------------------------------------------------------------------------
# A rollback
# ---------------------------------------------------------------------------


_STEP_ACTS = [(RunRecord, "set_target"), (run_data, "trim_rounds"), (RunRecord, "remove_calls_from")]
_START_ACTS = [
    *_STEP_ACTS,
    (run_data, "_remove_artifacts"), (run_data, "remove_iteration_refs"), (run_data, "_delete_sidecar"),
]


def _after_each(monkeypatch: pytest.MonkeyPatch, acts: list, then) -> None:
    """Call `then` with an act's name once that act has completed."""
    for owner, name in acts:
        real = getattr(owner, name)

        def wrapped(*args, __real=real, __name=name, **kwargs):
            __real(*args, **kwargs)
            then(__name)

        monkeypatch.setattr(owner, name, wrapped)


def test_a_rollback_to_a_step_records_the_target_and_removes_what_stands_after_it(tmp_path, monkeypatch):
    project = _project(tmp_path)
    record = _lay_run(project, HISTORY)
    done: list[str] = []
    _after_each(monkeypatch, _STEP_ACTS, done.append)

    _rollback(project, _name(PLANNER_2))

    assert done == ["set_target", "trim_rounds", "remove_calls_from"]
    kept = json.loads(record.path.read_text(encoding="utf-8"))
    assert kept["target"] == PLANNER_2
    assert kept["position"] == CODE_REVIEWER
    assert set(kept["held"]) == {"/".join(place) for place in HISTORY}
    # The call of the position the record stands at is spared.
    standing = {"/".join(place) for place in (TASK_PLACE, START, PLANNER_1, PLAN_REVIEWER_1, CODE_REVIEWER)}
    assert _places_with_calls(record, f".{_CALL_ID}.message.md") == standing
    assert _places_with_calls(record, f".{_CALL_ID}.sent") == standing
    assert _places_with_calls(record, ".answer") == standing

    factory = project / ".ai-factory"
    task_record = json.loads((factory / "plans" / "dana" / f"{STEM}.json").read_text(encoding="utf-8"))
    assert task_record == {
        "bases": ["0" * 40],
        "engine": "scenario",
        "elapsed": "17",
        "rounds": {"plan": [PLANNER_1], "plan-review": [PLAN_REVIEWER_1]},
    }
    assert (factory / "plans" / "dana" / f"{STEM}.md").read_text(encoding="utf-8") == (
        f"the deposit of {'/'.join(PLANNER_1)}\n"
    )
    assert {path.name for path in (factory / "plan-reviews" / "dana").iterdir()} == {f"{STEM}-plan-review-1.md"}
    assert list((factory / "reviews" / "dana").iterdir()) == []


def test_a_rollback_to_start_takes_the_place_that_printed_the_task_and_removes_the_task_s_record_last(tmp_path, monkeypatch):
    project = _project(tmp_path)
    record = _lay_run(project, HISTORY)
    done: list[str] = []
    _after_each(monkeypatch, _START_ACTS, done.append)

    _rollback(project, "start")

    assert done == [name for _, name in _START_ACTS]
    assert json.loads(record.path.read_text(encoding="utf-8"))["target"] == TASK_PLACE
    assert _places_with_calls(record, ".answer") == {"/".join(CODE_REVIEWER)}
    files, _, refs = _state(project)
    assert set(files) == {"roadmaps/dana.md", "orchestrator-surface"}
    assert refs == ()


def test_a_rollback_to_start_with_its_target_standing_ends_as_a_first_run_does(tmp_path):
    clean = _project(tmp_path / "clean")
    _lay_run(clean, HISTORY)
    _rollback(clean, "start")
    end_state = _state(clean)

    standing = _project(tmp_path / "standing")
    record = _lay_run(standing, HISTORY)
    record.set_target(TASK_PLACE)
    assert _positions(standing) == ["start"]

    _rollback(standing, "start")

    assert record.standing_target() == TASK_PLACE
    assert _state(standing) == end_state


@pytest.mark.parametrize("position, acts, stop_at", [
    (position, acts, stop_at)
    for position, acts in ((_name(PLANNER_2), _STEP_ACTS), ("start", _START_ACTS))
    for stop_at in range(1, len(acts) + 1)
])
def test_a_stop_between_two_acts_is_finished_by_the_command_given_again(tmp_path, position, acts, stop_at):
    clean = _project(tmp_path / "clean")
    _lay_run(clean, HISTORY)
    _rollback(clean, position)
    end_state = _state(clean)

    stopped = _project(tmp_path / "stopped")
    _lay_run(stopped, HISTORY)
    done: list[str] = []

    def stop(name: str) -> None:
        done.append(name)
        if len(done) == stop_at:
            raise RuntimeError("injected stop")

    with pytest.raises(RuntimeError, match="injected stop"):
        with pytest.MonkeyPatch.context() as patched:
            _after_each(patched, acts, stop)
            _rollback(stopped, position)

    # Only after the last act of `start` is there no task left to take a position.
    if position == "start" and stop_at == len(acts):
        with pytest.raises(RunDataRefusal):
            _rollback(stopped, position)
    else:
        _rollback(stopped, position)
    assert _state(stopped) == end_state


# ---------------------------------------------------------------------------
# Through the command line
# ---------------------------------------------------------------------------


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A home of the test's own, the runs root under it where a command run as
    a subprocess looks for it."""
    directory = tmp_path / "home"
    directory.mkdir()
    monkeypatch.setattr(run_record_module, "_ROOT", directory / ".local/state/orchestrator/runs")
    _write(tmp_path / "base.json", "{}")
    return directory


def _command(home: Path, project: Path, command: str, *arguments: str) -> subprocess.CompletedProcess[bytes]:
    environment = git_environment()
    environment["HOME"] = str(home)
    environment["ORCHESTRATOR_CONFIG"] = str(home.parent / "base.json")
    return subprocess.run(
        [
            sys.executable, "-m", "orchestrator.main", command,
            "--roadmap", "dana", "--project-dir", str(project), *arguments,
        ],
        cwd=REPO, env=environment, capture_output=True,
    )


def test_show_prints_the_positions_and_rollback_takes_one(tmp_path, home):
    project = _project(tmp_path)
    record = _lay_run(project, [TASK_PLACE, START, PLANNER_1, PLAN_REVIEWER_1])

    shown = _command(home, project, "show", "1.1")
    assert shown.returncode == 0, shown.stderr.decode("utf-8")
    assert json.loads(shown.stdout)["positions"] == ["start", _name(PLANNER_1), _name(PLAN_REVIEWER_1)]

    rolled = _command(home, project, "rollback", "1.1", _name(PLANNER_1))
    assert rolled.returncode == 0, rolled.stderr.decode("utf-8")
    assert rolled.stdout == (
        b'{\n  "version": 5,\n  "position": "1-task/1-planning/0-cycle/1/0-planner"\n}\n'
    )
    assert record.standing_target() == PLANNER_1


def test_rollback_refuses_two_records_on_one_line(tmp_path, home):
    project = _project(tmp_path)
    _lay_run(project, HISTORY)
    _lay_run(project, HISTORY, arguments=("dana", "x"))

    result = _command(home, project, "rollback", "1.1", "start")

    assert result.returncode == 1
    assert result.stdout == b""
    assert len(result.stderr.decode("utf-8").splitlines()) == 1
