from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

import pytest

from orchestrator.errors import ScenarioRefusal
from orchestrator.main import _SCENARIO_KINDS
from orchestrator.scenario_file import (
    Cycle,
    FilledNames,
    Scenario,
    Step,
    StepKind,
    StepOption,
    filled_names,
    leaving_outcomes,
    load_scenario,
    placed_steps,
)

KINDS = {
    "command": StepKind(
        values=("next-task", "commit"),
        options={"stop": StepOption(("early",), False)},
        outcomes=lambda step: {"no-task"},
    )
}


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "scenario.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_valid_file_loads_in_order(tmp_path):
    path = _write(
        tmp_path,
        "# the flow\nsteps:\n  - command: next-task\n  - command: commit\n",
    )
    assert load_scenario(path, KINDS) == Scenario(
        (Step("command", "next-task"), Step("command", "commit"))
    )


def test_arguments_load_in_declared_order(tmp_path):
    path = _write(
        tmp_path,
        "arguments: [head, base, mid]\nsteps:\n  - command: commit\n",
    )
    assert load_scenario(path, KINDS) == Scenario(
        steps=(Step("command", "commit"),), arguments=("head", "base", "mid")
    )


def test_cycle_loads_with_option(tmp_path):
    path = _write(
        tmp_path,
        "steps:\n  - cycle:\n      until: no-task\n      steps:\n"
        "        - {command: next-task, stop: early}\n        - {command: commit}\n",
    )
    assert load_scenario(path, KINDS) == Scenario(
        (
            Cycle(
                "no-task",
                (
                    Step("command", "next-task", {"stop": "early"}),
                    Step("command", "commit"),
                ),
            ),
        )
    )


@pytest.mark.parametrize("step", [
    Step("role", "builder", {"template": "t.md", "keeps": "plan"}),
], ids=["role-that-keeps"])
def test_the_run_s_own_kinds_declare_the_roadmap_argument(step):
    assert _SCENARIO_KINDS[step.kind].argument(step) == "roadmap"


def test_a_role_step_that_keeps_nothing_reads_no_argument():
    assert _SCENARIO_KINDS["role"].argument(Step("role", "builder", {"template": "t.md"})) is None


@pytest.mark.parametrize(("text", "refused"), [
    (
        "arguments: [roadmap]\nsteps:\n  - {role: builder, template: t.md, keeps: test-run}\n",
        ("steps[0].keeps", "'test-run'"),
    ),
    (
        "steps:\n  - {role: builder, template: t.md, keeps: review}\n",
        ("steps[0].role", "'roadmap'"),
    ),
], ids=["a-word-outside-the-four", "no-declared-roadmap"])
def test_a_role_step_s_keeps_is_refused(tmp_path, text, refused):
    with pytest.raises(ScenarioRefusal) as caught:
        load_scenario(_write(tmp_path, text), _SCENARIO_KINDS)

    assert [part in str(caught.value) for part in refused] == [True, True]


@pytest.mark.parametrize("text", [
    "arguments: [task]\nsteps:\n  - command: commit\n",
    "steps:\n  - {command: commit, name: task}\n",
], ids=["a-declared-argument", "a-step-s-name"])
def test_a_name_a_command_prints_is_refused_in_a_file_that_does_not_hold_the_command(tmp_path, text):
    with pytest.raises(ScenarioRefusal, match="'task' is a name a command prints"):
        load_scenario(_write(tmp_path, text), _SCENARIO_KINDS)


@pytest.mark.parametrize(("written", "loaded"), [
    ("[skill, '{step}', planner]", ("skill", "{step}", "planner")),
    ("[]", ()),
], ids=["in-the-file-s-order", "empty"])
def test_a_role_step_s_texts_load_as_a_tuple(tmp_path, written, loaded):
    path = _write(tmp_path, f"steps:\n  - {{role: builder, template: t.md, texts: {written}}}\n")
    (step,) = load_scenario(path, _SCENARIO_KINDS).steps
    assert step.options["texts"] == loaded


def test_a_role_step_s_texts_that_are_no_list_are_refused(tmp_path):
    path = _write(tmp_path, "steps:\n  - {role: builder, template: t.md, texts: planner}\n")
    with pytest.raises(ScenarioRefusal, match=r"steps\[0\]\.texts: a list is required, found str"):
        load_scenario(path, _SCENARIO_KINDS)


def test_a_program_step_holds_its_words_as_written(tmp_path):
    path = _write(tmp_path, 'steps:\n  - program: [tools/slicer, "two words"]\n    name: slice\n')

    assert load_scenario(path, _SCENARIO_KINDS).steps == (
        Step("program", "program", {"program": ("tools/slicer", "two words")}, "slice"),
    )


@pytest.mark.parametrize(("written", "refused"), [
    ("slicer", "steps[0].program: a list is required, found str"),
    ("[]", "steps[0].program: empty"),
    ("[slicer, 3]", "steps[0].program[1]: a string is required, found int"),
    ("[slicer, '']", "steps[0].program[1]: '' is not allowed; a non-empty string is required"),
], ids=["a-string", "an-empty-list", "a-number", "an-empty-word"])
def test_a_program_that_is_no_list_of_words_is_refused(tmp_path, written, refused):
    path = _write(tmp_path, f"steps:\n  - program: {written}\n")

    with pytest.raises(ScenarioRefusal, match=re.escape(refused)):
        load_scenario(path, _SCENARIO_KINDS)


def test_an_on_and_an_until_are_taken_by_an_outcome_the_program_step_returns(tmp_path):
    path = _write(tmp_path, """\
steps:
  - program: [slicer]
    outcomes: [found, no-more]
    on:
      no-more: [{alert: done}]
  - cycle:
      until: no-more
      steps:
        - {program: [slicer], outcomes: [found, no-more]}
  - program: [tidy]
    on:
      done: [{alert: done}]
""")

    declared, cycle, undeclared = load_scenario(path, _SCENARIO_KINDS).steps

    assert declared.options == {"program": ("slicer",), "outcomes": ("found", "no-more")}
    assert tuple(declared.on) == ("no-more",)
    assert cycle.until == "no-more"
    assert tuple(undeclared.on) == ("done",)


@pytest.mark.parametrize(("item", "refused"), [
    (
        "{program: [slicer], outcomes: [found, no-more], on: {lost: [{alert: done}]}}",
        "steps[0].on: 'lost' is not returned by the step; it returns: 'found', 'no-more'",
    ),
    (
        "{program: [slicer], outcomes: [found, no-more], on: {done: [{alert: done}]}}",
        "steps[0].on: 'done' is not returned by the step; it returns: 'found', 'no-more'",
    ),
    (
        "{cycle: {until: lost, steps: [{program: [slicer], outcomes: [found, no-more]}]}}",
        "steps[0].cycle.until: 'lost' is returned by none of its steps",
    ),
    (
        "{cycle: {until: done, steps: [{program: [slicer], outcomes: [found, no-more]}]}}",
        "steps[0].cycle.until: 'done' is returned by none of its steps",
    ),
], ids=["on-an-unknown", "on-done", "until-an-unknown", "until-done"])
def test_an_outcome_a_program_step_does_not_declare_is_refused(tmp_path, item, refused):
    path = _write(tmp_path, f"steps:\n  - {item}\n")

    with pytest.raises(ScenarioRefusal, match=re.escape(refused)):
        load_scenario(path, _SCENARIO_KINDS)


def test_an_on_is_taken_by_a_word_a_role_step_declares_and_by_an_escalation(tmp_path):
    path = _write(tmp_path, """\
steps:
  - role: architect
    template: t.md
    outcomes: [CONSENSUS, DISAGREEMENT]
    on:
      DISAGREEMENT: [{alert: done}]
      ESCALATION: [{alert: done}]
""")

    (step,) = load_scenario(path, _SCENARIO_KINDS).steps

    assert step.options["outcomes"] == ("CONSENSUS", "DISAGREEMENT")
    assert tuple(step.on) == ("DISAGREEMENT", "ESCALATION")


def test_an_on_by_a_done_a_role_step_does_not_declare_is_refused(tmp_path):
    path = _write(tmp_path, """\
steps:
  - role: architect
    template: t.md
    outcomes: [CONSENSUS, DISAGREEMENT]
    on:
      done: [{alert: done}]
""")

    with pytest.raises(ScenarioRefusal, match=re.escape(
        "steps[0].on: 'done' is not returned by the step; "
        "it returns: 'CONSENSUS', 'DISAGREEMENT', 'ESCALATION'"
    )):
        load_scenario(path, _SCENARIO_KINDS)


def test_an_until_by_a_word_a_role_step_does_not_declare_is_refused(tmp_path):
    path = _write(tmp_path, """\
steps:
  - cycle:
      until: REVIEW_PASS
      steps:
        - {role: reviewer, template: t.md}
""")

    with pytest.raises(ScenarioRefusal, match=re.escape(
        "steps[0].cycle.until: 'REVIEW_PASS' is returned by none of its steps"
    )):
        load_scenario(path, _SCENARIO_KINDS)


_OUTCOME_FORM = (
    "is not allowed; an ASCII letter with ASCII letters, digits, '-' and '_' after it is required"
)


@pytest.mark.parametrize(("written", "refused"), [
    ("found", "steps[0].outcomes: a list is required, found str"),
    ("[]", "steps[0].outcomes: empty"),
    ("[found, 1st]", f"steps[0].outcomes[1]: '1st' {_OUTCOME_FORM}"),
    ("[found, no/more]", f"steps[0].outcomes[1]: 'no/more' {_OUTCOME_FORM}"),
    ("[found, 3]", f"steps[0].outcomes[1]: 3 {_OUTCOME_FORM}"),
    (
        "[found, ESCALATION]",
        "steps[0].outcomes[1]: 'ESCALATION' is not allowed; a step may not declare it",
    ),
    (
        "[found, exhausted]",
        "steps[0].outcomes[1]: 'exhausted' is not allowed; a step may not declare it",
    ),
], ids=[
    "a-string", "an-empty-list", "a-leading-digit", "a-slash", "a-number", "ESCALATION", "exhausted",
])
def test_a_declaration_that_is_no_list_of_outcomes_is_refused(tmp_path, written, refused):
    path = _write(tmp_path, f"steps:\n  - {{program: [slicer], outcomes: {written}}}\n")

    with pytest.raises(ScenarioRefusal, match=re.escape(refused)):
        load_scenario(path, _SCENARIO_KINDS)


_ANSWERED = """\
steps:
  - command: commit
    on:
      committed:
        - alert: done
          on:
            done:
              - alert: task-fail
        - alert: task
  - cycle:
      until: REVIEW_PASS
      steps:
        - role: builder
          template: t.md
          outcomes: [REVIEW_PASS, done]
          on:
            ESCALATION:
              - alert: escalation
        - alert: done
"""


def test_on_loads_as_tuples_and_each_answering_step_is_placed_after_the_one_it_answers(tmp_path):
    scenario = load_scenario(_write(tmp_path, _ANSWERED), _SCENARIO_KINDS)

    assert scenario.steps[0].on == {
        "committed": (
            Step("alert", "done", on={"done": (Step("alert", "task-fail"),)}),
            Step("alert", "task"),
        )
    }
    assert [(where, step.value) for where, step in placed_steps(scenario.steps)] == [
        ("steps[0]", "commit"),
        ("steps[0].on.committed[0]", "done"),
        ("steps[0].on.committed[0].on.done[0]", "task-fail"),
        ("steps[0].on.committed[1]", "task"),
        ("steps[1].cycle.steps[0]", "builder"),
        ("steps[1].cycle.steps[0].on.ESCALATION[0]", "escalation"),
        ("steps[1].cycle.steps[1]", "done"),
    ]


@pytest.mark.parametrize(("on", "refused"), [
    (
        "{comitted: [{alert: done}]}",
        r"steps\[0\]\.on: 'comitted' is not returned by the step; it returns: 'committed'",
    ),
    ("{committed: []}", r"steps\[0\]\.on\.committed: empty"),
    (
        "{committed: [{cycle: {until: done, steps: [{alert: done}]}}]}",
        r"steps\[0\]\.on\.committed\[0\]\.cycle: an answering step may not be a cycle",
    ),
], ids=["an-outcome-the-step-does-not-return", "an-empty-list", "a-cycle"])
def test_an_on_that_does_not_fit_is_refused_naming_its_place(tmp_path, on, refused):
    path = _write(tmp_path, f"steps:\n  - {{command: commit, on: {on}}}\n")
    with pytest.raises(ScenarioRefusal, match=refused):
        load_scenario(path, _SCENARIO_KINDS)


def test_an_on_an_alias_puts_inside_itself_is_refused(tmp_path):
    path = _write(tmp_path, "steps:\n  - {command: commit, on: &again {committed: [{command: commit, on: *again}]}}\n")
    with pytest.raises(
        ScenarioRefusal,
        match=r"steps\[0\]\.on\.committed\[0\]\.on: an `on` may not hold itself",
    ):
        load_scenario(path, _SCENARIO_KINDS)


def _files(tmp_path: Path, **texts: str) -> tuple[Callable[[str], Path], list[str]]:
    """Write a scenario file for each name; give the resolver over them and the
    list of the names it is asked."""
    for name, written in texts.items():
        (tmp_path / f"{name}.yaml").write_text(written, encoding="utf-8")
    asked: list[str] = []

    def resolve(name: str) -> Path:
        asked.append(name)
        return tmp_path / f"{name}.yaml"

    return resolve, asked


def test_every_step_that_calls_a_name_holds_the_one_loaded_scenario(tmp_path):
    resolve, asked = _files(
        tmp_path,
        top="steps:\n  - scenario: a\n  - scenario: b\n  - scenario: a\n",
        a="steps:\n  - alert: done\n",
        b="steps:\n  - scenario: a\n",
    )
    first, second, third = load_scenario(tmp_path / "top.yaml", _SCENARIO_KINDS, resolve).steps

    assert third.call.scenario is first.call.scenario
    assert second.call.scenario.steps[0].call.scenario is first.call.scenario
    assert asked == ["a", "b"]


def test_a_refusal_inside_a_called_file_names_that_file(tmp_path):
    resolve, _ = _files(tmp_path, top="steps:\n  - scenario: a\n", a="steps:\n  - alert: nonsense\n")
    with pytest.raises(ScenarioRefusal) as refused:
        load_scenario(tmp_path / "top.yaml", _SCENARIO_KINDS, resolve)

    assert f"{tmp_path / 'a.yaml'}: steps[0].alert: 'nonsense'" in str(refused.value)
    assert "top.yaml" not in str(refused.value)


def test_the_scenario_key_is_no_kind_key_where_no_resolver_is_handed(tmp_path):
    path = _write(tmp_path, "steps:\n  - scenario: a\n")
    with pytest.raises(ScenarioRefusal, match=r"steps\[0\]\.scenario: not a kind key"):
        load_scenario(path, _SCENARIO_KINDS)


@pytest.mark.parametrize(("files", "chain"), [
    ({"a": "steps:\n  - scenario: a\n"}, "'top' -> 'a' -> 'a'"),
    (
        {"a": "steps:\n  - scenario: b\n", "b": "steps:\n  - scenario: a\n"},
        "'top' -> 'a' -> 'b' -> 'a'",
    ),
], ids=["a-file-that-calls-itself", "a-chain-of-two"])
def test_a_call_that_comes_back_is_refused_naming_the_chain(tmp_path, files, chain):
    resolve, _ = _files(tmp_path, top="steps:\n  - scenario: a\n", **files)
    with pytest.raises(ScenarioRefusal, match=re.escape(chain)):
        load_scenario(tmp_path / "top.yaml", _SCENARIO_KINDS, resolve)


_DECLARES_MODE = "arguments: [mode]\nsteps:\n  - alert: done\n"


@pytest.mark.parametrize(("step", "refused"), [
    (
        "{scenario: a, arguments: {mood: fast}}",
        r"steps\[0\]\.arguments\.mood: 'mood' is not declared by the scenario 'a'; it declares: 'mode'",
    ),
    (
        "{scenario: a, arguments: {mode: fast/slow}}",
        r"steps\[0\]\.arguments\.mode: 'fast/slow' is not a single path component",
    ),
    ("{scenario: a}", r"steps\[0\]\.scenario: the argument 'mode' of the scenario 'a'"),
    (
        "{command: commit, on: {committed: [{scenario: a}]}}",
        r"steps\[0\]\.on\.committed\[0\]\.scenario: the argument 'mode' of the scenario 'a'",
    ),
], ids=["an-undeclared-key", "no-path-component", "neither-given-nor-declared", "in-an-answering-step"])
def test_a_call_s_arguments_that_do_not_fit_are_refused_naming_their_place(tmp_path, step, refused):
    resolve, _ = _files(tmp_path, top=f"steps:\n  - {step}\n", a=_DECLARES_MODE)
    with pytest.raises(ScenarioRefusal, match=refused):
        load_scenario(tmp_path / "top.yaml", _SCENARIO_KINDS, resolve)


@pytest.mark.parametrize(("step", "written"), [
    ("{scenario: a}", {}),
    ("{scenario: a, arguments: {mode: fast}}", {"mode": "fast"}),
], ids=["taken-from-the-caller", "written-over-the-caller-s"])
def test_a_call_holds_only_the_values_its_step_wrote(tmp_path, step, written):
    resolve, _ = _files(tmp_path, top=f"arguments: [mode]\nsteps:\n  - {step}\n", a=_DECLARES_MODE)
    (call_step,) = load_scenario(tmp_path / "top.yaml", _SCENARIO_KINDS, resolve).steps
    assert call_step.call.arguments == written


@pytest.mark.parametrize(("steps", "leaving"), [
    (
        (
            Step("command", "land", on={"phase-done": (Step("command", "commit"),)}),
            Step("alert", "done"),
        ),
        {"committed", "done"},
    ),
    ((Step("command", "commit"), Step("alert", "done")), {"done"}),
    ((Step("role", "builder"), Step("alert", "done")), {"ESCALATION", "done"}),
    (
        (Cycle("committed", (Step("command", "commit"),), "passes"), Step("alert", "done")),
        {"exhausted", "done"},
    ),
    (
        (Cycle("REVIEW_PASS", (Step("role", "builder", {"outcomes": ("REVIEW_PASS", "done")}),)),),
        {"REVIEW_PASS", "ESCALATION"},
    ),
    (
        (
            Cycle("REVIEW_PASS", (
                Step(
                    "role", "builder", {"outcomes": ("REVIEW_PASS", "done")},
                    on={"ESCALATION": (Step("command", "commit"),)},
                ),
                Step("command", "commit", on={"committed": (Step("role", "fixer"),)}),
            )),
        ),
        {"REVIEW_PASS", "ESCALATION"},
    ),
], ids=[
    "the-branch-of-an-answered-middle-step",
    "an-ordinary-outcome-from-the-last-step-only",
    "an-escalation-from-a-middle-step",
    "exhausted-from-a-middle-bounded-cycle",
    "the-last-cycle-s-until-and-a-member-s-escalation",
    "what-climbs-out-of-a-member-s-branch",
])
def test_what_can_leave_a_sequence(steps, leaving):
    assert leaving_outcomes(steps, _SCENARIO_KINDS) == leaving


def test_a_call_s_on_naming_what_its_callee_cannot_leave_is_refused(tmp_path):
    resolve, _ = _files(
        tmp_path,
        top="steps:\n  - {scenario: a, on: {committed: [{alert: done}]}}\n",
        a="steps:\n  - command: commit\n  - alert: done\n",
    )
    with pytest.raises(
        ScenarioRefusal,
        match=r"steps\[0\]\.on: 'committed' is not returned by the step; it returns: 'done'",
    ):
        load_scenario(tmp_path / "top.yaml", _SCENARIO_KINDS, resolve)


def test_a_call_s_on_may_name_an_exhausted_its_callee_can_leave(tmp_path):
    resolve, _ = _files(
        tmp_path,
        top="steps:\n  - {scenario: a, on: {exhausted: [{alert: done}]}}\n",
        a="steps:\n  - cycle: {until: committed, bound: passes, steps: [{command: commit}]}\n  - alert: done\n",
    )
    (step,) = load_scenario(tmp_path / "top.yaml", _SCENARIO_KINDS, resolve).steps
    assert step.on == {"exhausted": (Step("alert", "done"),)}


def test_a_cycle_loads_where_only_a_call_member_returns_its_until(tmp_path):
    resolve, _ = _files(
        tmp_path,
        top="steps:\n  - cycle: {until: committed, steps: [{scenario: a}]}\n",
        a="steps:\n  - command: commit\n",
    )
    (cycle,) = load_scenario(tmp_path / "top.yaml", _SCENARIO_KINDS, resolve).steps
    assert cycle.until == "committed"


@pytest.mark.parametrize("until", ["exhausted", "ESCALATION"])
def test_a_cycle_whose_until_climbs_is_refused_whatever_its_steps_return(tmp_path, until):
    path = _write(tmp_path, f"steps:\n  - cycle: {{until: {until}, steps: [{{command: commit}}]}}\n")
    refused = f"steps[0].cycle.until: {until!r} ends no cycle: an `on` answers it, or it ends the run"
    with pytest.raises(ScenarioRefusal, match=re.escape(refused)):
        load_scenario(path, _SCENARIO_KINDS)


def test_the_filled_names_reach_the_callee_s_callee_and_hold_each_name_once(tmp_path):
    resolve, _ = _files(
        tmp_path,
        top=(
            "arguments: [roadmap]\nsteps:\n"
            "  - {role: builder, template: t.md, name: plan}\n"
            "  - scenario: a\n"
            "  - scenario: a\n"
            "  - {command: commit, name: after}\n"
        ),
        a=(
            "arguments: [roadmap]\nsteps:\n"
            "  - {command: next-task, name: taken}\n"
            "  - {command: commit, on: {committed: [{scenario: b}]}}\n"
        ),
        b=(
            "arguments: [roadmap]\nsteps:\n"
            "  - {command: land, name: landed}\n"
            "  - {command: commit, name: plan}\n"
        ),
    )
    scenario = load_scenario(tmp_path / "top.yaml", _SCENARIO_KINDS, resolve)

    assert filled_names(scenario) == FilledNames(
        names=("plan", "taken", "landed", "after"),
        printed=("task", "tasks", "phase"),
        runs_on=("tasks",),
    )


@pytest.mark.parametrize(("command", "filled"), [
    ("next-task", FilledNames(names=(), printed=("task", "tasks"), runs_on=("tasks",))),
    ("land", FilledNames(names=(), printed=("phase", "tasks"), runs_on=("tasks",))),
])
def test_the_filled_names_tell_a_value_of_the_callee_s_callee_that_runs_on(tmp_path, command, filled):
    resolve, _ = _files(
        tmp_path,
        top="arguments: [roadmap]\nsteps:\n  - scenario: a\n",
        a="arguments: [roadmap]\nsteps:\n  - scenario: b\n",
        b=f"arguments: [roadmap]\nsteps:\n  - command: {command}\n",
    )

    assert filled_names(load_scenario(tmp_path / "top.yaml", _SCENARIO_KINDS, resolve)) == filled


@pytest.mark.parametrize(("files", "summary"), [
    (
        {
            "top": 'arguments: [roadmap]\nsummary: "{roadmap}: {task}"\nsteps:\n  - scenario: a\n',
            "a": "arguments: [roadmap]\nsteps:\n  - command: next-task\n",
        },
        "{roadmap}: {task}",
    ),
    (
        {"top": 'arguments: [roadmap]\nsummary: "phase {phase}"\nsteps:\n  - command: land\n'},
        "phase {phase}",
    ),
    (
        {"top": "arguments: [roadmap]\nsummary: |\n  {tasks} tasks done\nsteps:\n  - command: land\n"},
        "{tasks} tasks done",
    ),
], ids=["a-value-only-a-called-scenario-prints", "a-printed-name-the-engine-has-too", "a-break-at-the-end"])
def test_a_summary_loads_as_one_line_over_the_arguments_and_the_printed_values(tmp_path, files, summary):
    resolve, _ = _files(tmp_path, **files)

    assert load_scenario(tmp_path / "top.yaml", _SCENARIO_KINDS, resolve).summary == summary


@pytest.mark.parametrize(("written", "placeholder"), [
    ("3", ""),
    ('""', ""),
    (r'"one\ntwo"', ""),
    ('"{plan}"', "{plan}"),
    ('"{project}"', "{project}"),
    ('"{nothing}"', "{nothing}"),
], ids=["a-number", "empty", "two-lines", "a-step-s-name", "an-engine-s-name", "a-name-nothing-gives"])
def test_a_summary_that_does_not_fit_is_refused_naming_the_file_and_the_key(tmp_path, written, placeholder):
    path = _write(
        tmp_path,
        "arguments: [roadmap]\nsummary: " + written + "\nsteps:\n"
        "  - {role: builder, template: t.md, name: plan}\n"
        "  - command: land\n",
    )
    with pytest.raises(ScenarioRefusal) as caught:
        load_scenario(path, _SCENARIO_KINDS)

    assert f"{path}: summary" in str(caught.value)
    assert placeholder in str(caught.value)
