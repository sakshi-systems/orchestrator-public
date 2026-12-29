"""The `commit` command over the project's memory and the deposit its step
leaves, against real git, the task `next-task` takes from a roadmap, the
phase `next-phase` finds in it, the record `start-task` opens or leaves as it
stands, the state of a task `share-state` puts on the task's ref, the commit and
outcome `land` ends a task with, the count of landed tasks that `next-task` and
`land` print, and the outcome and deposit `run-test-command` leaves, with the
round it keeps."""

import json

import pytest

from orchestrator.commands import CommandStep
from orchestrator.errors import HaltError
from orchestrator.iteration_ref import share_iteration_state
from orchestrator.ports import StepCall
from orchestrator.protocol import TEST_PASS
from orchestrator.repositories import find_run_tree, project_memory
from orchestrator.roadmap import parse_roadmap
from orchestrator.run_record import RunRecord
from tests.conftest import git_in
from tests.test_iteration_ref import _linked_project


def _repository(directory):
    """A repository at a base commit of everything in `directory`, with a bare
    origin of its own that holds it."""
    git_in(directory, "init", "-q", "-b", "main", ".")
    git_in(directory, "config", "user.email", "test@example.com")
    git_in(directory, "config", "user.name", "Test")
    git_in(directory, "add", "-A")
    git_in(directory, "commit", "-q", "-m", "the base")
    origin = directory.parent / f"{directory.name}-origin.git"
    git_in(directory.parent, "init", "--bare", "-b", "main", str(origin))
    git_in(directory, "remote", "add", "origin", str(origin))
    git_in(directory, "push", "-q", "origin", "HEAD:refs/heads/main")


def _project_with_memory_folder(tmp_path):
    """A project whose memory is a folder of its own repository."""
    project = tmp_path / "project"
    (project / ".ai-factory").mkdir(parents=True)
    (project / "code.txt").write_text("base\n")
    (project / ".ai-factory" / "notes.md").write_text("base\n")
    _repository(project)
    return project


def _head(directory):
    return git_in(directory, "rev-parse", "HEAD").strip()


def _commit(project, calls, place=("0-commit",)):
    step = CommandStep(project_dir=project, calls=calls, roadmap=None)
    return step(StepCall("commit", {}, place, {})).outcome


def test_a_staged_product_change_stays_out_of_the_memory_s_commit(tmp_path):
    project = _project_with_memory_folder(tmp_path)
    (project / "code.txt").write_text("half done\n")
    (project / ".ai-factory" / "notes.md").write_text("left by a head\n")
    git_in(project, "add", "code.txt")

    outcome = _commit(project, tmp_path / "calls")

    assert outcome == "committed"
    assert git_in(project, "log", "-1", "--format=%s") == "The project's memory\n"
    assert git_in(project, "show", "--name-only", "--format=", "HEAD").split() == [".ai-factory/notes.md"]
    assert git_in(project, "status", "--porcelain") == "M  code.txt\n"


def test_a_change_of_the_product_alone_commits_nothing(tmp_path):
    project = _project_with_memory_folder(tmp_path)
    (project / "code.txt").write_text("half done\n")
    git_in(project, "add", "code.txt")
    head = _head(project)

    outcome = _commit(project, tmp_path / "calls")

    assert outcome == "committed"
    assert _head(project) == head
    assert git_in(project, "status", "--porcelain") == "M  code.txt\n"


def test_a_memory_the_project_ignores_commits_nothing(tmp_path):
    project = tmp_path / "project"
    (project / ".ai-factory").mkdir(parents=True)
    (project / "code.txt").write_text("base\n")
    (project / ".gitignore").write_text(".ai-factory/\n")
    (project / ".ai-factory" / "notes.md").write_text("left by a head\n")
    _repository(project)
    head = _head(project)

    outcome = _commit(project, tmp_path / "calls")

    assert outcome == "committed"
    assert _head(project) == head


def test_the_deposit_lies_where_the_record_names_it_and_ends_in_the_token(tmp_path):
    project = tmp_path / "project"
    factory = project / ".ai-factory"
    factory.mkdir(parents=True)
    (factory / "notes.md").write_text("base\n")
    _repository(factory)  # a repository of its own, so its folder is empty
    (factory / "notes.md").write_text("left by a head\n")
    record = RunRecord(project, "scenario", ())
    place = ("0-cycle", "2", "1-commit")
    head = _head(factory)

    outcome = _commit(project, record.calls, place)

    lines = record.deposit_path(place).read_text(encoding="utf-8").splitlines()
    assert lines[-1] == outcome
    assert project_memory(project)[0].label in "\n".join(lines[:-1])
    assert _head(factory) != head
    assert git_in(factory, "status", "--porcelain") == ""


def _next_task(tmp_path, roadmap, held=""):
    """What `next-task` gives over `roadmap` in a run that holds the count
    `held`, the empty text where it holds none."""
    project = tmp_path / "project"
    (project / ".ai-factory").mkdir(parents=True)
    (project / ".ai-factory" / "ROADMAP.md").write_text(roadmap, encoding="utf-8")
    step = CommandStep(project_dir=project, calls=tmp_path / "calls", roadmap="ROADMAP.md")
    return step(StepCall("next-task", {}, ("0-next-task",), {"tasks": held}))


@pytest.mark.parametrize(("open_line", "address"), [
    ("- [ ] **1.2 — Beta** — open", "1.2"),
    ("- [ ] **A flat task** — open", "A flat task"),
], ids=["numbered", "flat"])
def test_next_task_prints_the_address_of_the_first_open_task(tmp_path, open_line, address):
    roadmap = f"- [x] **1.1 — Alpha** — done\n{open_line}\n- [ ] **1.3 — Gamma** — open\n"

    result = _next_task(tmp_path, roadmap)

    assert (result.outcome, result.printed) == ("task", {"task": address, "tasks": "0"})


def test_next_task_takes_no_task_past_the_stop_marker(tmp_path):
    roadmap = "- [x] **1.1 — Alpha** — done\n\n---STOP---\n\n- [ ] **1.2 — Beta** — open\n"

    result = _next_task(tmp_path, roadmap)

    assert (result.outcome, result.printed) == ("no-task", {"tasks": "0"})


@pytest.mark.parametrize(("roadmap", "outcome", "printed"), [
    ("- [x] **1.1 — Alpha** — done\n- [ ] **1.2 — Beta** — open\n", "task", {"task": "1.2", "tasks": "3"}),
    ("- [x] **1.1 — Alpha** — done\n- [x] **1.2 — Beta** — done\n", "no-task", {"tasks": "3"}),
], ids=["an-open-task", "all-done"])
def test_next_task_prints_the_count_the_run_holds_as_it_stands(tmp_path, roadmap, outcome, printed):
    result = _next_task(tmp_path, roadmap, held="3")

    assert (result.outcome, result.printed) == (outcome, printed)


def _next_phase(tmp_path, roadmap):
    project = tmp_path / "project"
    (project / ".ai-factory").mkdir(parents=True)
    (project / ".ai-factory" / "ROADMAP.md").write_text(roadmap, encoding="utf-8")
    step = CommandStep(project_dir=project, calls=tmp_path / "calls", roadmap="ROADMAP.md")
    return step(StepCall("next-phase", {}, ("0-next-phase",), {}))


@pytest.mark.parametrize(("roadmap", "outcome", "number"), [
    (
        "### Phase 7 — First\n\n- [ ] **7.1 — Alpha** — open\n",
        "phase", 7,
    ),
    (
        "### Phase 7 — First\n\n- [x] **7.1 — Alpha** — done\n\n### Phase 8 — Second\n",
        "phase", 8,
    ),
    (
        "### Phase 7 — First\n\n- [x] **7.1 — Alpha** — done\n\n"
        "### Phase 8 — Second\n\n- [x] **8.1 — Beta** — done\n",
        "no-phase", None,
    ),
    (
        "### Phase 7 — First\n\n- [x] **7.1 — Alpha** — done\n\n---STOP---\n\n### Phase 8 — Second\n",
        "no-phase", None,
    ),
    (
        "### Phase 7 — First\n\n---STOP---\n\n- [ ] **7.1 — Alpha** — open\n",
        "no-phase", None,
    ),
    (
        "### Phase 7 — First\n\n## A direction\n\n- [x] **A flat task** — done\n\n"
        "### Phase 8 — Second\n\n- [x] **8.1 — Beta** — done\n",
        "phase", 7,
    ),
    (
        "### Phase 7 — First\n\n- [x] **7.1 — Alpha** — done\n\n"
        "### Phase 8 — Second\n\n- [ ] **8.1 — Beta** — open\n",
        "phase", 8,
    ),
    (
        "- [ ] **A flat task** — open\n\n## A direction\n\n- [ ] **Another flat task** — open\n",
        "no-phase", None,
    ),
], ids=[
    "open-task", "empty-behind-finished", "all-done", "empty-past-stop", "tasks-past-stop",
    "direction-heading-between", "no-marker-last-waits", "no-phase-heading",
])
def test_next_phase_says_whether_a_phase_waits(tmp_path, roadmap, outcome, number):
    result = _next_phase(tmp_path, roadmap)

    assert (result.outcome, result.printed) == (outcome, {})
    if number is not None:
        assert f"Phase {number}" in _deposit(tmp_path / "calls")


STARTABLE = "- [ ] **1.2 — Beta** — open\n\n---STOP---\n\n- [ ] **1.3 — Gamma** — open\n"


def _startable_project(tmp_path):
    """A project holding a roadmap, all of it committed, so its tree is clean."""
    project = tmp_path / "project"
    (project / ".ai-factory").mkdir(parents=True)
    (project / "code.txt").write_text("base\n")
    (project / ".ai-factory" / "ROADMAP.md").write_text(STARTABLE, encoding="utf-8")
    _repository(project)
    return project


def _start(project, calls, named):
    step = CommandStep(project_dir=project, calls=calls, roadmap="ROADMAP.md")
    return step(StepCall("start-task", {}, ("0-start-task",), named))


def _records(project):
    return sorted((project / ".ai-factory" / "plans").glob("*"))


def test_a_first_start_on_a_clean_tree_opens_a_record_of_the_bases_and_the_engine(tmp_path):
    project = _startable_project(tmp_path)

    result = _start(project, tmp_path / "calls", {"task": "1.2"})

    assert (result.outcome, result.printed) == ("started", {})
    [record] = _records(project)
    assert record.name.startswith("01-") and record.suffix == ".json"
    assert json.loads(record.read_text(encoding="utf-8")) == {"bases": [_head(project)], "engine": "scenario"}


def test_a_first_start_on_a_changed_tree_halts_and_leaves_no_record(tmp_path):
    project = _startable_project(tmp_path)
    (project / "code.txt").write_text("half done\n")

    with pytest.raises(HaltError) as halt:
        _start(project, tmp_path / "calls", {"task": "1.2"})

    assert str(halt.value).splitlines()[0] == "A task's first start needs a clean tree"
    assert _records(project) == []


def test_a_first_start_commits_a_head_s_write_and_records_its_base_and_the_engine(tmp_path):
    project = _startable_project(tmp_path)
    before = _head(project)
    (project / ".ai-factory" / "buffer.md").write_text("left by a head\n")

    result = _start(project, tmp_path / "calls", {"task": "1.2"})

    assert result.outcome == "started"
    assert _head(project) != before
    assert git_in(project, "log", "-1", "--format=%s") == "The project's memory\n"
    assert git_in(project, "show", "--name-only", "--format=", "HEAD").split() == [".ai-factory/buffer.md"]
    [record] = _records(project)
    assert json.loads(record.read_text(encoding="utf-8")) == {"bases": [_head(project)], "engine": "scenario"}


def test_a_resume_over_a_product_diff_leaves_the_record_as_it_was(tmp_path):
    project = _startable_project(tmp_path)
    _start(project, tmp_path / "calls", {"task": "1.2"})
    [record] = _records(project)
    git_in(project, "add", "-A")
    git_in(project, "commit", "-q", "-m", "the record")
    before = record.read_bytes()
    (project / "code.txt").write_text("half done\n")

    result = _start(project, tmp_path / "calls", {"task": "1.2"})

    assert result.outcome == "started"
    assert _records(project) == [record]
    assert record.read_bytes() == before
    assert json.loads(before)["engine"] == "scenario"
    assert _deposit(tmp_path / "calls").startswith("The task was resumed: ")


def _assert_held_by_the_script_engine(halt, record):
    first, *rest = str(halt.value).splitlines()
    assert first == "A task is held by the script engine"
    assert str(record) in rest
    assert any("Roll the task back to `start`" in line for line in rest)


def test_start_task_halts_at_an_unfinished_record_that_names_no_engine(tmp_path):
    project = _startable_project(tmp_path)
    _start(project, tmp_path / "calls", {"task": "1.2"})
    [record] = _records(project)
    record.write_text(json.dumps({"bases": [_head(project)]}), encoding="utf-8")
    before = record.read_bytes()
    head = _head(project)

    with pytest.raises(HaltError) as halt:
        _start(project, tmp_path / "calls", {"task": "1.2"})

    _assert_held_by_the_script_engine(halt, record)
    assert _records(project) == [record]
    assert record.read_bytes() == before
    assert _head(project) == head


@pytest.mark.parametrize(("named", "shown"), [
    ({}, ["(none)"]),
    ({"task": ""}, ["(none)"]),
    ({"task": "9.9"}, ["9.9", "No task '9.9' in the roadmap"]),
], ids=["absent", "empty", "unknown"])
def test_start_task_without_a_task_of_the_roadmap_halts_naming_the_command(tmp_path, named, shown):
    project = _startable_project(tmp_path)

    with pytest.raises(HaltError) as halt:
        _start(project, tmp_path / "calls", named)

    assert str(halt.value).splitlines() == [
        "A step needs a task the roadmap holds", "start-task", *shown,
    ]


def test_a_task_past_the_stop_marker_is_started(tmp_path):
    project = _startable_project(tmp_path)

    result = _start(project, tmp_path / "calls", {"task": "1.3"})

    assert result.outcome == "started"
    assert len(_records(project)) == 1


def _linked_task(tmp_path):
    """A project of two repositories holding one open task, its record with the
    two bases, and a product change. Returns the project, the shared
    repository, the bases and the record's path."""
    project, shared, shared_base, _shared_origin = _linked_project(tmp_path)
    factory = project / ".ai-factory"
    (factory / "ROADMAP.md").write_text("- [ ] **1.2 — Beta** — open\n", encoding="utf-8")
    [task] = parse_roadmap(factory / "ROADMAP.md").tasks
    bases = [_head(project), shared_base]
    record = factory / "plans" / f"02-{task.slug}.json"
    record.write_text(json.dumps({"bases": bases, "engine": "scenario"}), encoding="utf-8")
    (project / "code.txt").write_text("the task's work\n")
    return project, shared, bases, record


def test_share_state_puts_the_task_s_state_on_its_ref_in_each_repository(tmp_path):
    project, shared, bases, record = _linked_task(tmp_path)
    (shared / "ai" / "p2" / "staged").write_text("another project's staged change\n")
    git_in(shared, "add", "ai/p2/staged")
    (shared / "ai" / "p2" / "unstaged").write_text("another project's untracked file\n")
    step = CommandStep(project_dir=project, calls=tmp_path / "calls", roadmap="ROADMAP.md")

    result = step(StepCall("share-state", {}, ("0-share-state",), {"task": "1.2"}))

    assert (result.outcome, result.printed) == ("shared", {})
    refs = [
        f"refs/orchestrator-iteration/{record.stem}",
        f"refs/orchestrator-iteration/ai/p1/{record.stem}",
    ]
    commits = []
    for directory, ref, base in zip((project, shared), refs, bases):
        commit = git_in(directory, "rev-parse", ref).strip()
        commits.append(commit)
        assert git_in(directory, "rev-list", "--parents", "-n", "1", commit).split() == [commit, base]
        assert git_in(directory, "log", "-1", "--format=%s", commit) == f"{record.stem}\n"
    assert git_in(project, "show", f"{commits[0]}:code.txt") == "the task's work\n"
    shared_paths = git_in(shared, "ls-tree", "-r", "--name-only", commits[1]).splitlines()
    assert f"ai/p1/plans/{record.name}" in shared_paths
    assert not any(path.startswith("ai/p2/") for path in shared_paths)
    status = git_in(shared, "status", "--porcelain").splitlines()
    assert "A  ai/p2/staged" in status
    assert "?? ai/p2/unstaged" in status  # the folder alone was staged

    deposit = (tmp_path / "calls").rglob("*")
    [text] = [path.read_text(encoding="utf-8") for path in deposit if path.is_file()]
    lines = text.splitlines()
    assert lines[-1] == "shared"
    repositories = find_run_tree(project)
    assert [line for line in lines[:-1] if line] == [
        f"{repository.label}: the base is `{base}`, the iteration's commit is `{commit}` on the ref `{ref}`."
        for repository, base, commit, ref in zip(repositories, bases, commits, refs)
    ]


def test_share_state_halts_at_a_record_that_names_no_engine_and_stages_nothing(tmp_path):
    project, shared, bases, record = _linked_task(tmp_path)
    record.write_text(json.dumps({"bases": bases}), encoding="utf-8")
    step = CommandStep(project_dir=project, calls=tmp_path / "calls", roadmap="ROADMAP.md")

    with pytest.raises(HaltError) as halt:
        step(StepCall("share-state", {}, ("0-share-state",), {"task": "1.2"}))

    _assert_held_by_the_script_engine(halt, record)
    for directory in (project, shared):
        assert git_in(directory, "diff", "--cached", "--name-only") == ""
        assert git_in(directory, "for-each-ref", "refs/orchestrator-iteration/") == ""


def test_the_shared_state_of_a_numbered_iteration_carries_its_number(tmp_path):
    project, _shared, bases, record = _linked_task(tmp_path)

    states = share_iteration_state(
        project, find_run_tree(project), record.with_suffix(".md"), 2, tuple(bases),
    )

    subjects = [
        git_in(state.repository.directory, "log", "-1", "--format=%s", state.commit) for state in states
    ]
    assert subjects == [f"{record.stem}: iteration 2\n"] * 2


def _landable_project(tmp_path, roadmap, elapsed=None):
    """A project holding the roadmap and the record of task 1.2, committed, with
    a product change standing in its tree. The record holds `elapsed` where it
    is given."""
    project = tmp_path / "project"
    (project / ".ai-factory" / "plans").mkdir(parents=True)
    (project / "code.txt").write_text("base\n")
    (project / ".ai-factory" / "ROADMAP.md").write_text(roadmap, encoding="utf-8")
    [task] = [task for task in parse_roadmap(project / ".ai-factory" / "ROADMAP.md", keep_after_breakpoint=True).tasks
              if task.number == "1.2"]
    record = project / ".ai-factory" / "plans" / f"01-{task.slug}.json"
    held = {"bases": ["0" * 40], "engine": "scenario"}
    if elapsed is not None:
        held["elapsed"] = elapsed
    record.write_text(json.dumps(held), encoding="utf-8")
    _repository(project)
    (project / "code.txt").write_text("done\n")
    return project, task, record


def _land(project, calls, held=""):
    """What `land` gives for task 1.2 in a run that holds the count `held`, the
    empty text where it holds none."""
    step = CommandStep(project_dir=project, calls=calls, roadmap="ROADMAP.md")
    return step(StepCall("land", {}, ("0-land",), {"task": "1.2", "tasks": held}))


LAST_OF_PHASE = "## Phase 7 — Work\n\n- [x] **1.1 — Alpha** — done\n- [ ] **1.2 — Beta** — open\n"


def test_land_commits_the_mark_and_the_closed_record_with_the_task_s_work(tmp_path):
    project, task, record = _landable_project(tmp_path, LAST_OF_PHASE)

    _land(project, tmp_path / "calls")

    roadmap = git_in(project, "show", "HEAD:.ai-factory/ROADMAP.md")
    assert "- [x] **1.2 — Beta** — open" in roadmap.splitlines()
    committed = git_in(project, "show", f"HEAD:{record.relative_to(project).as_posix()}")
    assert json.loads(committed)["step"] == "done"
    assert git_in(project, "show", "HEAD:code.txt") == "done\n"
    assert git_in(project, "log", "-1", "--format=%s") == f"{task.title}\n"


@pytest.mark.parametrize(("elapsed", "line"), [
    ("125", "- [x] **1.2 — Beta** — open [2m 5s]"),
    (None, "- [x] **1.2 — Beta** — open"),
], ids=["a-time-held", "no-time"])
def test_land_stamps_the_line_with_the_record_s_time(tmp_path, elapsed, line):
    project, _, _ = _landable_project(tmp_path, LAST_OF_PHASE, elapsed)

    _land(project, tmp_path / "calls")

    roadmap = git_in(project, "show", "HEAD:.ai-factory/ROADMAP.md")
    assert line in roadmap.splitlines()


def test_a_repeated_land_changes_nothing_and_still_says_the_phase_is_done(tmp_path):
    project, _, _ = _landable_project(tmp_path, LAST_OF_PHASE)

    first = _land(project, tmp_path / "calls", held="2")
    head = _head(project)
    roadmap = (project / ".ai-factory" / "ROADMAP.md").read_bytes()
    second = _land(project, tmp_path / "calls", held="2")

    assert _head(project) == head
    assert (project / ".ai-factory" / "ROADMAP.md").read_bytes() == roadmap
    assert (first.outcome, first.printed) == ("phase-done", {"phase": "7", "tasks": "3"})
    assert (second.outcome, second.printed) == ("phase-done", {"phase": "7", "tasks": "3"})


@pytest.mark.parametrize(("held", "tasks"), [("", "1"), ("3", "4")], ids=["none-held", "a-count-held"])
@pytest.mark.parametrize(("roadmap", "outcome", "printed"), [
    (LAST_OF_PHASE, "phase-done", {"phase": "7"}),
    (LAST_OF_PHASE + "\n---STOP---\n\n- [ ] **1.3 — Gamma** — open\n", "landed", {}),
    ("- [ ] **1.2 — Beta** — open\n", "landed", {}),
], ids=["last-of-its-phase", "open-past-stop", "no-phase"])
def test_land_says_whether_the_task_was_the_last_of_its_phase(
    tmp_path, roadmap, outcome, printed, held, tasks,
):
    project, _, _ = _landable_project(tmp_path, roadmap)

    result = _land(project, tmp_path / "calls", held)

    assert (result.outcome, result.printed) == (outcome, {**printed, "tasks": tasks})


def _project_with_plan(tmp_path, plan_text=None):
    """A project whose roadmap holds task 1.2, with the task's record and, where
    a text is given, the plan beside it. Returns the project and the plan's
    path."""
    project = tmp_path / "project"
    factory = project / ".ai-factory"
    (factory / "plans").mkdir(parents=True)
    (factory / "ROADMAP.md").write_text("- [ ] **1.2 — Beta** — open\n", encoding="utf-8")
    [task] = parse_roadmap(factory / "ROADMAP.md").tasks
    plan = factory / "plans" / f"01-{task.slug}.md"
    plan.with_suffix(".json").write_text(
        json.dumps({"bases": ["0" * 40], "engine": "scenario"}), encoding="utf-8",
    )
    if plan_text is not None:
        plan.write_text(plan_text, encoding="utf-8")
    return project, plan


def _run_tests(project, calls, place=("0-run-test-command",)):
    step = CommandStep(project_dir=project, calls=calls, roadmap="ROADMAP.md")
    return step(StepCall("run-test-command", {}, place, {"task": "1.2"}))


def _test_runs(project):
    """The files of the project's `test-runs`, a name to its text."""
    directory = project / ".ai-factory" / "test-runs"
    return {path.name: path.read_text(encoding="utf-8") for path in directory.glob("*")}


def _deposit(calls):
    [text] = [path.read_text(encoding="utf-8") for path in calls.rglob("*") if path.is_file()]
    return text


@pytest.mark.parametrize(("plan_text", "outcome", "shown"), [
    ("## Test Command\n`echo ran-$((40+2))`\n", "TEST_PASS", "ran-42"),
    ("## Test Command\n`echo ran-$((40+2)); exit 3`\n", "TEST_FAIL", "ran-42"),
    ("# Some Plan\n", "TEST_FAIL", "ERROR: No '## Test Command' section found in plan."),
], ids=["passing", "failing", "no-command"])
def test_run_test_command_ends_in_one_token_after_the_output(tmp_path, plan_text, outcome, shown):
    project, _ = _project_with_plan(tmp_path, plan_text)

    result = _run_tests(project, tmp_path / "calls")

    assert (result.outcome, result.printed) == (outcome, {})
    lines = _deposit(tmp_path / "calls").splitlines()
    assert lines[-1] == outcome
    assert [line for line in lines if line in ("TEST_PASS", "TEST_FAIL")] == [outcome]
    assert shown in lines


def test_a_repeated_run_test_command_runs_again_and_replaces_the_deposit(tmp_path):
    project, _ = _project_with_plan(
        tmp_path, "## Test Command\n`echo run >> runs.txt; echo marker-$((40+2))`\n",
    )

    _run_tests(project, tmp_path / "calls")
    _run_tests(project, tmp_path / "calls")

    assert (project / "runs.txt").read_text().splitlines() == ["run", "run"]
    assert _deposit(tmp_path / "calls").splitlines().count("marker-42") == 1
    assert len(_test_runs(project)) == 1


@pytest.mark.parametrize(("command", "passed"), [
    ("echo ran-$((40+2))", True),
    ("echo ran-$((40+2)); exit 3", False),
], ids=["passing", "failing"])
def test_run_test_command_keeps_its_output_as_a_round(tmp_path, command, passed):
    project, plan = _project_with_plan(tmp_path, f"## Test Command\n`{command}`\n")

    _run_tests(project, tmp_path / "calls")

    [(name, text)] = _test_runs(project).items()
    assert name == f"{plan.stem}-test-1.txt"
    assert "ran-42" in text.splitlines()
    assert text.endswith(TEST_PASS) is passed
    record = json.loads(plan.with_suffix(".json").read_text(encoding="utf-8"))
    assert record["rounds"] == {"test-run": [["0-run-test-command"]]}


def test_the_same_place_replaces_the_test_run_s_round_and_another_adds_one(tmp_path):
    project, plan = _project_with_plan(tmp_path, "## Test Command\n`echo run >> runs.txt; cat runs.txt`\n")
    first, second = f"{plan.stem}-test-1.txt", f"{plan.stem}-test-2.txt"

    _run_tests(project, tmp_path / "calls")
    _run_tests(project, tmp_path / "calls")

    [(name, text)] = _test_runs(project).items()
    assert name == first
    assert text.splitlines().count("run") == 2
    record = json.loads(plan.with_suffix(".json").read_text(encoding="utf-8"))
    assert record["rounds"] == {"test-run": [["0-run-test-command"]]}

    _run_tests(project, tmp_path / "calls", ("0-cycle", "2", "0-run-test-command"))

    assert sorted(_test_runs(project)) == [first, second]
    record = json.loads(plan.with_suffix(".json").read_text(encoding="utf-8"))
    assert record["rounds"] == {
        "test-run": [["0-run-test-command"], ["0-cycle", "2", "0-run-test-command"]],
    }


def test_run_test_command_with_no_plan_halts_naming_its_path(tmp_path):
    project, plan = _project_with_plan(tmp_path)

    with pytest.raises(HaltError) as halt:
        _run_tests(project, tmp_path / "calls")

    assert str(halt.value).splitlines() == ["The task's plan is not there", str(plan)]
