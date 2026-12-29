from __future__ import annotations

import re
import shlex
from pathlib import Path

import pytest

from orchestrator.errors import ScenarioRefusal
from orchestrator.instructions import SHARED_PROMPTS_DIR
from orchestrator.main import _SCENARIO_KINDS, _LoadedScenario, _call_places, _load_run, _step_names
from orchestrator.role_step import ROLE_PLACEHOLDERS
from orchestrator.scenario_file import load_scenario
from orchestrator.scenario_lookup import (
    SCENARIOS_DIR,
    TEMPLATES_DIR,
    check_template,
    fill_template,
    resolve_scenario,
    resolve_text,
)

BODY = "steps:\n  - command: commit\n"


def _project_scenario(tmp_path: Path, name: str) -> Path:
    path = tmp_path / ".ai-factory" / "scenarios" / f"{name}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(BODY, encoding="utf-8")
    return path


def _role_step_names(scenario):
    """Every `role` step, in the file's order, with the names of its own file its
    template may hold."""
    return [(step, names) for step, names in _step_names(scenario) if step.kind == "role"]


def test_project_file_shadows_shipped_file(tmp_path):
    path = _project_scenario(tmp_path, "implement")
    resolved = resolve_scenario("implement", tmp_path)
    assert resolved.path == path
    assert resolved.shadows is True


def test_shipped_file_used_when_project_has_none(tmp_path):
    resolved = resolve_scenario("implement", tmp_path)
    assert resolved.path == SCENARIOS_DIR / "implement.yaml"
    assert resolved.shadows is False


def test_the_shipped_closure_template_carries_each_value_it_is_filled_with():
    values = {
        "phase": "4242",
        "roadmap": "sentinel-roadmap",
        "project": "/sentinel/project",
        "team": "repository: /sentinel/team-repo, owner: sentinel-owner, folder: sentinel-folder",
    }

    filled = fill_template(TEMPLATES_DIR / "closure.md", values)

    for name, value in values.items():
        assert value in filled, name
        assert "{" + name + "}" not in filled, name
    # A head's identity is prose, so it stands in the message unquoted; a
    # template that loses {team} runs on and never names the helper heads.
    assert "repository: /sentinel/team-repo, owner: sentinel-owner, folder: sentinel-folder" in filled
    assert "'repository:" not in filled
    assert "{peer}" not in (TEMPLATES_DIR / "closure.md").read_text(encoding="utf-8")
    assert "`architect-role-builder`" in filled
    assert "`committing`" in filled


def test_the_shipped_rescue_template_carries_each_value_it_is_filled_with():
    values = {
        "task": "Sentinel task title",
        "roadmap": "sentinel-roadmap",
        "project": "/sentinel/project",
        "team": "repository: /sentinel/team-repo, owner: sentinel-owner, folder: sentinel-folder",
    }

    filled = fill_template(TEMPLATES_DIR / "rescue.md", values)

    for name, value in values.items():
        assert value in filled, name
        assert "{" + name + "}" not in filled, name
    assert "`task-rescue`" in filled
    # A head's identity is prose, so it stands in the message unquoted.
    assert "repository: /sentinel/team-repo, owner: sentinel-owner, folder: sentinel-folder" in filled
    assert "'repository:" not in filled
    # A title with spaces reaches each command as one argument.
    commands = [shlex.split(span) for span in re.findall(r"`(orchestrator [^`]*)`", filled)]
    address = ["--project-dir", values["project"], "--roadmap", values["roadmap"], values["task"]]
    assert commands == [
        ["orchestrator", "show", *address],
        ["orchestrator", "rollback", *address, "POSITION"],
    ]


def test_each_shipped_atom_template_holds_the_names_it_works_from():
    required = {
        "brief.md": ("{step}", "{roadmap}", "{target}"),
        "reading.md": ("{brief}", "{step}"),
        "reconcile.md": ("{brief}", "{razor}", "{architect}", "{step}", "{roadmap}", "{target}"),
        "write.md": ("{decision}", "{roadmap}", "{target}", "{step}", "`committing`"),
    }
    scenario = load_scenario(SCENARIOS_DIR / "atom.yaml", _SCENARIO_KINDS)

    visited = set()
    for step, names in _role_step_names(scenario):
        template = step.options["template"]
        text = check_template(TEMPLATES_DIR / template, (*ROLE_PLACEHOLDERS, *scenario.arguments, *names))
        for name in required[template]:
            assert name in text, template
        # The closed set allows every declared argument, so the start check would
        # let through a template that names the roadmap or the target to the
        # readers.
        if template == "reading.md":
            for name in ("{roadmap}", "{target}"):
                assert name not in text, template
        visited.add(template)

    assert visited == set(required)


def test_the_shipped_prune_template_holds_the_names_it_works_from():
    scenario = load_scenario(SCENARIOS_DIR / "prune.yaml", _SCENARIO_KINDS)

    visited = set()
    for step, names in _role_step_names(scenario):
        template = step.options["template"]
        text = check_template(TEMPLATES_DIR / template, (*ROLE_PLACEHOLDERS, *scenario.arguments, *names))
        for name in ("{project}", "`roadmap-prune`", "Do not answer `ESCALATION`"):
            assert name in text, template
        visited.add(template)

    assert visited == {"prune.md"}


def test_each_shipped_ticket_template_holds_the_names_it_works_from():
    required = {
        "ticket-branch.md": ("{roadmap}", "{target}"),
        "ticket-pull-request.md": ("{roadmap}", "{target}"),
    }
    path = SCENARIOS_DIR / "ticket.yaml"
    scenario = load_scenario(path, _SCENARIO_KINDS, lambda called: SCENARIOS_DIR / f"{called}.yaml")

    visited = set()
    for step, names in _role_step_names(scenario):
        template = step.options["template"]
        text = check_template(TEMPLATES_DIR / template, (*ROLE_PLACEHOLDERS, *scenario.arguments, *names))
        for name in required[template]:
            assert name in text, template
        visited.add(template)

    assert visited == set(required)


def test_each_shipped_planning_and_build_template_holds_the_names_it_works_from():
    required = {
        "planner.md": ("{task}", "{roadmap}", "{plan}", "{planreview}"),
        "plan-review.md": ("{plan}",),
        "implementer.md": ("{task}", "{roadmap}", "{plan}", "{verdict}"),
        "reviewer.md": ("{plan}", "{answer}", "{verdict}", "{state}"),
    }
    # A caller holds these names and passes them on; alone neither file does.
    called_with = {"planning": ("task",), "build": ("task", "plan")}

    visited = set()
    for file_name, outer in called_with.items():
        scenario = load_scenario(SCENARIOS_DIR / f"{file_name}.yaml", _SCENARIO_KINDS)
        for step, names in _role_step_names(scenario):
            template = step.options["template"]
            text = check_template(
                TEMPLATES_DIR / template, (*ROLE_PLACEHOLDERS, *scenario.arguments, *names, *outer)
            )
            for name in required[template]:
                assert name in text, template
            visited.add(template)

    assert visited == set(required)


def test_the_shipped_test_hands_the_implementer_the_test_run_as_its_verdict():
    path = SCENARIOS_DIR / "test.yaml"
    scenario = load_scenario(path, _SCENARIO_KINDS, lambda called: SCENARIOS_DIR / f"{called}.yaml")

    visited = set()
    # `test` holds no role step itself: each stands in a scenario it calls, and is
    # checked with the names its callers hold at that place.
    for loaded, outer in _call_places(_LoadedScenario("test", path, scenario)):
        for step, names in _role_step_names(loaded.scenario):
            template = step.options["template"]
            text = check_template(
                TEMPLATES_DIR / template,
                (*ROLE_PLACEHOLDERS, *loaded.scenario.arguments, *names, *outer),
            )
            if loaded.name == "test-build":
                # The cycle's verdict is the test run; a template that loses the
                # name runs on and never shows the implementer what failed.
                assert "{verdict}" in text, template
            visited.add((loaded.name, template))

    assert visited == {
        ("planning", "planner.md"),
        ("planning", "plan-review.md"),
        ("test-build", "implementer.md"),
        ("close-phase", "closure.md"),
    }


def test_each_shipped_retrospective_template_holds_the_names_it_works_from():
    required = {
        "retro-reading.md": ("{project}", "{closed}", "{retro}", "`retrospective`"),
        "retro-text.md": ("{closed}", "{retro}"),
        "prune.md": ("{project}", "`roadmap-prune`"),
    }
    path = SCENARIOS_DIR / "retrospective.yaml"
    scenario = load_scenario(path, _SCENARIO_KINDS, lambda called: SCENARIOS_DIR / f"{called}.yaml")

    visited = set()
    for loaded, outer in _call_places(_LoadedScenario("retrospective", path, scenario)):
        for step, names in _role_step_names(loaded.scenario):
            template = step.options["template"]
            text = check_template(
                TEMPLATES_DIR / template,
                (*ROLE_PLACEHOLDERS, *loaded.scenario.arguments, *names, *outer),
            )
            for name in required[template]:
                assert name in text, template
            # Nothing in the scenario answers an escalation: it would end the run.
            assert "Do not answer `ESCALATION`" in text, template
            visited.add((loaded.name, template))

    assert visited == {
        ("retro-heads", "retro-reading.md"),
        ("retrospective", "retro-text.md"),
        ("prune", "prune.md"),
    }


def test_the_shipped_implement_loads_with_each_template_inside_its_steps_closed_set(tmp_path):
    # Loading checks every template at each place its scenario is called from.
    loaded = _load_run(tmp_path, "implement", ["roadmap=ROADMAP"])

    shipped = ("planner.md", "plan-review.md", "implementer.md", "reviewer.md", "closure.md", "rescue.md")
    assert loaded.templates == {name: TEMPLATES_DIR / name for name in shipped}


def test_the_projects_text_wins_over_the_shipped_prompt_of_its_name(tmp_path):
    skills = tmp_path / "skills"
    shipped = resolve_text(tmp_path, skills, "planner", "steps[0].texts[0]")
    assert shipped.path == SHARED_PROMPTS_DIR / "planner.md"
    assert shipped.text == (SHARED_PROMPTS_DIR / "planner.md").read_text(encoding="utf-8")

    own = tmp_path / ".ai-factory" / "scenarios" / "texts" / "planner.md"
    own.parent.mkdir(parents=True)
    own.write_text("Our own way.\n", encoding="utf-8")

    resolved = resolve_text(tmp_path, skills, "planner", "steps[0].texts[0]")
    assert (resolved.path, resolved.text) == (own, "Our own way.\n")


def _skill(skills: Path, name: str, content: str) -> Path:
    path = skills / name / "SKILL.md"
    path.parent.mkdir(parents=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_a_skill_is_found_and_laid_without_its_frontmatter(tmp_path):
    body = "\nDo it this way.\n\n---\n\nAnd then that.\n"
    skills = tmp_path / "skills"
    path = _skill(skills, "some-skill", "---\nname: some-skill\ndisable-model-invocation: true\n---\n" + body)

    resolved = resolve_text(tmp_path, skills, "some-skill", "steps[0].texts[0]")

    assert (resolved.path, resolved.text) == (path, body)


def test_the_shipped_prompt_wins_over_a_skill_of_its_name(tmp_path):
    skills = tmp_path / "skills"
    _skill(skills, "planner", "A skill of the same name.\n")

    resolved = resolve_text(tmp_path, skills, "planner", "steps[0].texts[0]")

    assert resolved.path == SHARED_PROMPTS_DIR / "planner.md"


def test_a_missing_text_is_refused_on_one_line_with_its_place_and_the_places_looked_in(tmp_path):
    skills = tmp_path / "skills"
    with pytest.raises(ScenarioRefusal) as info:
        resolve_text(tmp_path, skills, "nowhere", "steps[2].texts[1]")

    first = str(info.value).splitlines()[0]
    for part in (
        "steps[2].texts[1]",
        "'nowhere'",
        str(tmp_path / ".ai-factory" / "scenarios" / "texts" / "nowhere.md"),
        str(SHARED_PROMPTS_DIR / "nowhere.md"),
        str(skills / "nowhere" / "SKILL.md"),
    ):
        assert part in first, part
