"""The keeping of a role's answer as a round of the run's task: the number it
takes, the place it comes from, the file and the record it leaves, the time it
adds to the task's, the escalation it writes and clears, and the halts of the
check made before the player is called."""

import json

import pytest

from orchestrator import task_rounds
from orchestrator.errors import HaltError
from orchestrator.roadmap import parse_roadmap
from orchestrator.run_data import locate_task
from orchestrator.task_rounds import RoundKeeper, keep_round, task_group

NAMED = {"task": "1.2"}
BASES = ["0" * 40]
FIRST = ["0-cycle", "1", "0-reviewer"]
SECOND = ["0-cycle", "2", "0-reviewer"]
THIRD = ["0-cycle", "3", "0-reviewer"]
ESCALATING = "## Escalation\n\nWhich door?\n\nESCALATION\n"


def _project(tmp_path, record=None):
    """A project whose roadmap holds task 1.2, with the task's record. Returns
    the project and the stem of the task's files."""
    project = tmp_path / "project"
    factory = project / ".ai-factory"
    (factory / "plans").mkdir(parents=True)
    (factory / "ROADMAP.md").write_text("- [ ] **1.2 — Beta** — open\n", encoding="utf-8")
    [task] = parse_roadmap(factory / "ROADMAP.md").tasks
    stem = f"01-{task.slug}"
    held = {"bases": BASES, "engine": "scenario"} if record is None else record
    (factory / "plans" / f"{stem}.json").write_text(json.dumps(held), encoding="utf-8")
    return project, stem


def _keeper(project):
    return RoundKeeper(project_dir=project, roadmap="ROADMAP.md")


def _keep(project, place, text, word="review", seconds=0, role="reviewer"):
    _keeper(project).keep(NAMED, word=word, place=tuple(place), text=text, seconds=seconds, role=role)


def _keep_test_run(project, place, text):
    [task] = parse_roadmap(project / ".ai-factory" / "ROADMAP.md").tasks
    group = locate_task(project, "ROADMAP.md", task)
    keep_round(
        project, "ROADMAP.md", group, word="test-run", place=tuple(place), text=text, seconds=0, role=None,
    )


def _record(project, stem):
    return json.loads((project / ".ai-factory" / "plans" / f"{stem}.json").read_text(encoding="utf-8"))


def _reviews(project):
    return {
        path.name: path.read_text(encoding="utf-8")
        for path in (project / ".ai-factory" / "reviews").glob("*")
    }


def test_another_place_is_the_next_round_and_the_first_file_stands(tmp_path):
    project, stem = _project(tmp_path)

    _keep(project, FIRST, "first\n")
    assert _reviews(project) == {f"{stem}-review-1.md": "first\n"}

    _keep(project, SECOND, "second\n")

    assert _reviews(project) == {f"{stem}-review-1.md": "first\n", f"{stem}-review-2.md": "second\n"}
    assert _record(project, stem)["rounds"] == {"review": [FIRST, SECOND]}


def test_the_place_of_the_last_round_replaces_it_and_appends_none(tmp_path):
    project, stem = _project(tmp_path)
    _keep(project, FIRST, "first\n")
    _keep(project, SECOND, "second\n")

    _keep(project, SECOND, "second, again\n")

    assert _reviews(project) == {
        f"{stem}-review-1.md": "first\n",
        f"{stem}-review-2.md": "second, again\n",
    }
    assert _record(project, stem)["rounds"] == {"review": [FIRST, SECOND]}


def test_a_new_run_s_place_counts_on_from_the_rounds_the_record_holds(tmp_path):
    project, stem = _project(
        tmp_path, {"bases": BASES, "engine": "scenario", "rounds": {"review": [FIRST, SECOND]}},
    )

    _keep(project, FIRST, "third\n")

    assert _reviews(project) == {f"{stem}-review-3.md": "third\n"}
    assert _record(project, stem)["rounds"] == {"review": [FIRST, SECOND, FIRST]}


def test_the_number_comes_from_the_record_and_not_from_the_disk(tmp_path):
    project, stem = _project(tmp_path)
    reviews = project / ".ai-factory" / "reviews"
    reviews.mkdir()
    (reviews / f"{stem}-review-7.md").write_text("stray\n", encoding="utf-8")

    _keep(project, THIRD, "first\n")

    assert _reviews(project) == {f"{stem}-review-1.md": "first\n", f"{stem}-review-7.md": "stray\n"}


def test_the_plan_keeps_every_place_and_its_file_stays_one(tmp_path):
    project, stem = _project(tmp_path)
    plans = project / ".ai-factory" / "plans"

    _keep(project, FIRST, "first plan\n", word="plan")
    _keep(project, SECOND, "second plan\n", word="plan")

    assert sorted(path.name for path in plans.glob("*")) == [f"{stem}.json", f"{stem}.md"]
    assert (plans / f"{stem}.md").read_text(encoding="utf-8") == "second plan\n"
    assert _record(project, stem)["rounds"] == {"plan": [FIRST, SECOND]}

    _keep(project, SECOND, "second plan, again\n", word="plan")

    assert sorted(path.name for path in plans.glob("*")) == [f"{stem}.json", f"{stem}.md"]
    assert (plans / f"{stem}.md").read_text(encoding="utf-8") == "second plan, again\n"
    assert _record(project, stem)["rounds"] == {"plan": [FIRST, SECOND]}


def test_the_file_holds_the_answer_and_the_rest_of_the_record_stays(tmp_path):
    project, stem = _project(
        tmp_path, {"bases": BASES, "engine": "scenario", "rounds": {"plan-review": [FIRST]}},
    )
    answer = "Ответ — ünchanged\n\n  indented\n\nREVIEW_PASS\n"

    _keep(project, SECOND, answer)

    assert (project / ".ai-factory" / "reviews" / f"{stem}-review-1.md").read_bytes() == answer.encode("utf-8")
    assert _record(project, stem) == {
        "bases": BASES,
        "engine": "scenario",
        "rounds": {"plan-review": [FIRST], "review": [SECOND]},
        "elapsed": "0",
    }


@pytest.mark.parametrize(("before", "after"), [
    ({}, "3"),
    ({"elapsed": "17"}, "20"),
], ids=["no-time-yet", "a-time-held"])
def test_the_time_is_added_in_the_one_write_that_records_the_round(tmp_path, monkeypatch, before, after):
    project, stem = _project(tmp_path, {"bases": BASES, "engine": "scenario", **before})
    write = task_rounds._replace_sessions
    writes = []

    def noting(plan_path, record):
        writes.append((plan_path, record))
        write(plan_path, record)

    monkeypatch.setattr("orchestrator.task_rounds._replace_sessions", noting)

    _keep(project, FIRST, "first\n", seconds=2.6)

    plan_path = project / ".ai-factory" / "plans" / f"{stem}.md"
    assert writes == [
        (plan_path, {"bases": BASES, "engine": "scenario", "rounds": {"review": [FIRST]}, "elapsed": after}),
    ]
    assert _record(project, stem)["elapsed"] == after


def test_an_escalating_answer_writes_the_escalation_with_the_role_and_the_file(tmp_path):
    project, stem = _project(
        tmp_path, {"bases": BASES, "engine": "scenario", "rounds": {"plan-review": [FIRST]}},
    )

    _keep(project, SECOND, ESCALATING, role="code-reviewer")

    path = project / ".ai-factory" / "reviews" / f"{stem}-review-1.md"
    assert _record(project, stem) == {
        "bases": BASES,
        "engine": "scenario",
        "rounds": {"plan-review": [FIRST], "review": [SECOND]},
        "elapsed": "0",
        "escalation": f"code-reviewer: Which door? ({path})",
    }


def test_the_next_answer_clears_the_escalation(tmp_path):
    project, stem = _project(tmp_path)
    _keep(project, FIRST, ESCALATING)

    _keep(project, SECOND, "second\n")

    assert "escalation" not in _record(project, stem)


@pytest.mark.parametrize("output", [
    "1 passed\n",
    "1 failed\nESCALATION\n",
], ids=["ordinary-output", "output-with-the-marker"])
def test_a_test_run_clears_the_escalation(tmp_path, output):
    project, stem = _project(tmp_path)
    _keep(project, FIRST, ESCALATING)

    _keep_test_run(project, SECOND, output)

    assert "escalation" not in _record(project, stem)


def test_check_with_no_record_halts_naming_the_task(tmp_path):
    project, stem = _project(tmp_path)
    (project / ".ai-factory" / "plans" / f"{stem}.json").unlink()

    with pytest.raises(HaltError) as halt:
        _keeper(project).check(NAMED, "review")

    assert str(halt.value).splitlines() == [
        "A role's answer has no task record to be kept in", "1.2", "Start the run with --from-start",
    ]


def test_a_command_s_task_with_no_record_halts_naming_the_way_out(tmp_path):
    project, stem = _project(tmp_path)
    (project / ".ai-factory" / "plans" / f"{stem}.json").unlink()
    [task] = parse_roadmap(project / ".ai-factory" / "ROADMAP.md").tasks

    with pytest.raises(HaltError) as halt:
        task_group(project, "ROADMAP.md", task, "share-state")

    assert str(halt.value).splitlines() == [
        "A command's task has no record", "share-state", "1.2", "Start the run with --from-start",
    ]


def test_check_at_a_record_with_no_engine_halts_as_the_script_engine_s(tmp_path):
    project, stem = _project(tmp_path, {"bases": BASES})

    with pytest.raises(HaltError) as halt:
        _keeper(project).check(NAMED, "review")

    assert str(halt.value).splitlines() == [
        "A task is held by the script engine",
        str(project / ".ai-factory" / "plans" / f"{stem}.json"),
        "Roll the task back to `start` to free it.",
        "Where the task is done, start the run with --from-start instead.",
    ]
