"""The trim of a scenario task's rounds back to a place of the run: the places
it takes off each word, the files it removes, what it leaves of the task's
record, and the plan's file it lays again from a deposit or removes."""

import json

from orchestrator.roadmap import parse_roadmap
from orchestrator.run_data import locate_task, trim_rounds
from orchestrator.run_record import RunRecord

BASES = ["0" * 40]
TASK_PLACE = ["0-cycle", "1", "0-next-task"]


def _planning(number, step, outer=1):
    return ["0-cycle", str(outer), "1-task", "1-planning", "0-cycle", str(number), step]


def _build(number, step):
    return ["0-cycle", "1", "1-task", "2-build", "0-cycle", str(number), step]


def _planner(number, outer=1):
    return _planning(number, "0-planner", outer)


def _plan_reviewer(number):
    return _planning(number, "1-plan-reviewer")


def _implementer(number):
    return _build(number, "0-implementer")


def _reviewer(number):
    return _build(number, "1-code-reviewer")


def _project(tmp_path, rounds, title="Beta"):
    """A project whose roadmap holds task 1.2, with the task's record holding
    `rounds`. Returns the project, the stem of the task's files and the run's
    record."""
    project = tmp_path / "project"
    factory = project / ".ai-factory"
    (factory / "plans" / "dana").mkdir(parents=True)
    (factory / "roadmaps").mkdir()
    (factory / "roadmaps" / "dana.md").write_text(f"- [ ] **1.2 — {title}** — open\n", encoding="utf-8")
    [task] = parse_roadmap(factory / "roadmaps" / "dana.md").tasks
    stem = f"01-{task.slug}"
    held = {
        "bases": BASES,
        "engine": "scenario",
        "elapsed": "17",
        "escalation": "code-reviewer: Which door? (review.md)",
        "rounds": rounds,
    }
    (factory / "plans" / "dana" / f"{stem}.json").write_text(json.dumps(held), encoding="utf-8")
    return project, stem, RunRecord(project, "implement", ("dana",))


def _trim(project, record, target, task_place=TASK_PLACE):
    [task] = parse_roadmap(project / ".ai-factory" / "roadmaps" / "dana.md").tasks
    group = locate_task(project, "roadmaps/dana.md", task)
    trim_rounds(project, "roadmaps/dana.md", group, target=target, record=record, task_place=task_place)


def _lay(project, dirname, name, text):
    path = project / ".ai-factory" / dirname / "dana" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _deposit(record, place, text):
    path = record.deposit_path(place)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _files(project, dirname):
    return {
        path.name: path.read_text(encoding="utf-8")
        for path in (project / ".ai-factory" / dirname / "dana").glob("*")
    }


def _record(project, stem):
    return json.loads((project / ".ai-factory" / "plans" / "dana" / f"{stem}.json").read_text(encoding="utf-8"))


def _plan(project, stem):
    return project / ".ai-factory" / "plans" / "dana" / f"{stem}.md"


def test_a_word_is_cut_from_its_last_place_and_stops_at_the_first_before_the_target(tmp_path):
    # The first entry stands after the target, behind a place before it.
    project, stem, record = _project(
        tmp_path, {"review": [_reviewer(3), _reviewer(1), _reviewer(2), _reviewer(3)]},
    )
    for number in range(1, 5):
        _lay(project, "reviews", f"{stem}-review-{number}.md", f"review {number}\n")

    _trim(project, record, _reviewer(2))

    assert _record(project, stem)["rounds"] == {"review": [_reviewer(3), _reviewer(1)]}
    assert _files(project, "reviews") == {
        f"{stem}-review-1.md": "review 1\n",
        f"{stem}-review-2.md": "review 2\n",
    }


def test_a_stray_file_past_the_count_goes_though_the_record_never_named_it(tmp_path):
    project, stem, record = _project(tmp_path, {"review": [_reviewer(1)]})
    _lay(project, "reviews", f"{stem}-review-1.md", "review 1\n")
    _lay(project, "reviews", f"{stem}-review-7.md", "stray\n")
    _lay(project, "plan-reviews", f"{stem}-plan-review-1.md", "stray\n")

    _trim(project, record, _reviewer(2))

    assert _files(project, "reviews") == {f"{stem}-review-1.md": "review 1\n"}
    assert _files(project, "plan-reviews") == {}


def test_a_word_left_with_no_place_leaves_the_record_and_its_files(tmp_path):
    project, stem, record = _project(
        tmp_path,
        {"plan": [_planner(1)], "plan-review": [_plan_reviewer(1)], "implement": [_implementer(1)]},
    )
    _lay(project, "plans", f"{stem}.md", "plan\n")
    _lay(project, "plan-reviews", f"{stem}-plan-review-1.md", "plan review\n")
    _lay(project, "reviews", f"{stem}-implementer-1.md", "answer\n")

    _trim(project, record, _planner(1))

    assert _record(project, stem)["rounds"] == {}
    assert not _plan(project, stem).exists()
    assert _files(project, "plan-reviews") == {}
    assert _files(project, "reviews") == {}


def test_the_escalation_goes_and_the_rest_of_the_record_stays(tmp_path):
    project, stem, record = _project(
        tmp_path, {"plan-review": [_plan_reviewer(1)], "review": [_reviewer(1)]},
    )

    _trim(project, record, _implementer(1))

    assert _record(project, stem) == {
        "bases": BASES,
        "engine": "scenario",
        "elapsed": "17",
        "rounds": {"plan-review": [_plan_reviewer(1)]},
    }


def test_the_plan_s_file_takes_the_deposit_of_the_last_plan_place_left(tmp_path):
    project, stem, record = _project(tmp_path, {"plan": [_planner(1), _planner(2)]})
    _lay(project, "plans", f"{stem}.md", "the later plan\n")
    _deposit(record, _planner(1), "the earlier plan\n")
    _deposit(record, _planner(2), "the later plan\n")

    _trim(project, record, _planner(2))

    assert _plan(project, stem).read_text(encoding="utf-8") == "the earlier plan\n"
    assert _record(project, stem)["rounds"] == {"plan": [_planner(1)]}


def test_a_plan_whose_name_reads_as_a_round_s_stands_after_the_trim(tmp_path):
    project, stem, record = _project(tmp_path, {"plan": [_planner(1)]}, title="Fix after review 3")
    _lay(project, "plans", f"{stem}.md", "stale\n")
    _deposit(record, _planner(1), "the plan\n")

    _trim(project, record, _implementer(1))

    assert _plan(project, stem).read_text(encoding="utf-8") == "the plan\n"
    assert _record(project, stem)["rounds"] == {"plan": [_planner(1)]}


def test_a_plan_place_under_another_parent_takes_the_file_and_the_word(tmp_path):
    older, current = _planner(1, outer=1), _planner(1, outer=2)
    project, stem, record = _project(tmp_path, {"plan": [older, current]})
    _lay(project, "plans", f"{stem}.md", "the current plan\n")
    _deposit(record, older, "the older plan\n")

    _trim(project, record, current, task_place=["0-cycle", "2", "0-next-task"])

    assert not _plan(project, stem).exists()
    assert _record(project, stem)["rounds"] == {}


def test_a_place_standing_twice_loses_only_the_last(tmp_path):
    project, stem, record = _project(
        tmp_path, {"review": [_reviewer(2), _reviewer(1), _reviewer(2)]},
    )
    for number in range(1, 4):
        _lay(project, "reviews", f"{stem}-review-{number}.md", f"review {number}\n")

    _trim(project, record, _reviewer(2))

    assert _record(project, stem)["rounds"] == {"review": [_reviewer(2), _reviewer(1)]}
    assert _files(project, "reviews") == {
        f"{stem}-review-1.md": "review 1\n",
        f"{stem}-review-2.md": "review 2\n",
    }
