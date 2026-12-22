from __future__ import annotations

from pathlib import Path

import pytest

from orchestrator.errors import ScenarioRefusal
from orchestrator.main import _SCENARIO_KINDS
from orchestrator.scenario_file import (
    Cycle,
    Scenario,
    Step,
    StepKind,
    StepOption,
    load_scenario,
)

KINDS = {
    "walk": StepKind(
        values=("implement", "test"),
        options={"stop": StepOption(("closure-owed",), False)},
        outcomes=lambda step: {"no-task"},
    )
}

# A mapping of the test's own whose `close` reads the declared `roadmap`; its
# `walk` is KINDS's and reads none, so it may stand first in a cycle row meant
# to reach a later member.
_READING_KINDS = {
    **KINDS,
    "close": StepKind(
        values=None,
        options={"peer": StepOption(None, True)},
        outcomes=lambda step: {"done"},
        argument="roadmap",
    ),
}


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "scenario.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def _refused(tmp_path: Path, text: str, kinds=KINDS) -> str:
    path = _write(tmp_path, text)
    with pytest.raises(ScenarioRefusal) as info:
        load_scenario(path, kinds)
    first = str(info.value).splitlines()[0]
    assert str(path) in first
    return first


def test_valid_file_loads_in_order(tmp_path):
    path = _write(
        tmp_path,
        "# the flow\nsteps:\n  - walk: implement\n  - walk: test\n",
    )
    assert load_scenario(path, KINDS) == Scenario(
        (Step("walk", "implement"), Step("walk", "test"))
    )


def test_duplicate_top_level_key(tmp_path):
    first = _refused(
        tmp_path, "steps:\n  - walk: test\nsteps:\n  - walk: test\n"
    )
    assert "steps" in first
    assert "line 3" in first


def test_duplicate_key_inside_a_step(tmp_path):
    first = _refused(
        tmp_path, "steps:\n  - walk: implement\n    walk: test\n"
    )
    assert "walk" in first
    assert "line 3" in first


def test_unknown_top_level_key(tmp_path):
    first = _refused(tmp_path, "steps:\n  - walk: test\nextra: 1\n")
    assert "extra" in first
    assert "`steps` and `arguments`" in first


def test_arguments_load_in_declared_order(tmp_path):
    path = _write(
        tmp_path,
        "arguments: [head, base, mid]\nsteps:\n  - walk: test\n",
    )
    assert load_scenario(path, KINDS) == Scenario(
        steps=(Step("walk", "test"),), arguments=("head", "base", "mid")
    )


def test_no_arguments_key_gives_an_empty_tuple(tmp_path):
    path = _write(tmp_path, "steps:\n  - walk: test\n")
    assert load_scenario(path, KINDS).arguments == ()


@pytest.mark.parametrize(
    "declaration, concern",
    [
        ("base", "arguments: a list is required, found str"),
        ("[1]", "arguments[0]: a string is required, found int"),
        ("[Base]", "is not allowed; lowercase letters only are required"),
        ("[base_x]", "is not allowed; lowercase letters only are required"),
        ("[phase]", "arguments[0]: 'phase' is an engine placeholder name"),
        ("[base, base]", "arguments[1]: 'base' is declared twice"),
    ],
)
def test_arguments_refusals(tmp_path, declaration, concern):
    first = _refused(
        tmp_path, f"arguments: {declaration}\nsteps:\n  - walk: test\n"
    )
    assert concern in first


def test_unknown_step_key(tmp_path):
    first = _refused(tmp_path, "steps:\n  - run: test\n")
    assert "steps[0].run: not a kind key" in first


@pytest.mark.parametrize("word", ["on", "no"])
def test_boolean_looking_values_stay_strings(tmp_path, word):
    first = _refused(tmp_path, f"steps:\n  - walk: {word}\n")
    assert f"'{word}'" in first


@pytest.mark.parametrize("value", ["true", "1"])
def test_wrong_type_is_refused(tmp_path, value):
    first = _refused(tmp_path, f"steps:\n  - walk: {value}\n")
    assert "steps[0].walk" in first
    assert "string is required" in first


@pytest.mark.parametrize(
    "text",
    ["", "# only a comment\n", "null\n", "steps: []\n---\nsteps: []\n", "steps: [\n"],
    ids=["empty", "comments", "null", "two-documents", "syntax-error"],
)
def test_not_one_document(tmp_path, text):
    assert "not one YAML document" in _refused(tmp_path, text)


@pytest.mark.parametrize(
    ("text", "concern"),
    [
        ("- walk: test\n", "top level"),
        ("{}\n", "steps"),
        ("steps:\n", "steps"),
        ("steps: []\n", "steps"),
        ("steps:\n  - implement\n", "steps[0]"),
        ("steps:\n  - walk: test\n    other: test\n", "steps[0].other: not read by 'walk'"),
    ],
    ids=[
        "list-top-level",
        "missing-steps",
        "null-steps",
        "empty-steps",
        "step-not-mapping",
        "step-two-keys",
    ],
)
def test_bad_shape(tmp_path, text, concern):
    assert concern in _refused(tmp_path, text)


def test_cycle_loads_with_option(tmp_path):
    path = _write(
        tmp_path,
        "steps:\n  - cycle:\n      until: no-task\n      steps:\n"
        "        - {walk: implement, stop: closure-owed}\n        - {walk: test}\n",
    )
    assert load_scenario(path, KINDS) == Scenario(
        (
            Cycle(
                "no-task",
                (
                    Step("walk", "implement", {"stop": "closure-owed"}),
                    Step("walk", "test"),
                ),
            ),
        )
    )


@pytest.mark.parametrize(
    ("text", "where"),
    [
        (
            "steps:\n  - cycle: {until: closure-owed, steps: [{walk: test}]}\n",
            "steps[0].cycle.until",
        ),
        (
            "steps:\n  - cycle: {until: no-task, steps: [{cycle: {until: no-task, steps: [{walk: test}]}}]}\n",
            "steps[0].cycle.steps[0].cycle",
        ),
        ("steps:\n  - {walk: implement, stop: other}\n", "steps[0].stop"),
        ("steps:\n  - {walk: implement, peer: x}\n", "steps[0].peer"),
        # A cycle with no step to return its `until` repeats with no signal,
        # and the runner of a cycle does not guard against it: the loader's
        # refusal is the only guard.
        ("steps:\n  - cycle: {until: no-task, steps: []}\n", "steps[0].cycle.steps: empty"),
    ],
    ids=["until-returned-by-none", "nested-cycle", "stop-value", "unread-key", "empty-cycle-steps"],
)
def test_refusals_name_the_key(tmp_path, text, where):
    assert where in _refused(tmp_path, text)


def test_until_is_checked_against_the_walks_own_outcomes(tmp_path):
    path = _write(
        tmp_path,
        "steps:\n  - cycle: {until: closure-owed, steps: [{walk: test, stop: closure-owed}]}\n",
    )
    with pytest.raises(ScenarioRefusal) as info:
        load_scenario(path, _SCENARIO_KINDS)
    first = str(info.value).splitlines()[0]
    assert "steps[0].cycle.until" in first


def test_until_closure_owed_loads_over_the_implement_walk(tmp_path):
    path = _write(
        tmp_path,
        "arguments: [roadmap]\n"
        "steps:\n  - cycle: {until: closure-owed, steps: [{walk: implement, stop: closure-owed}]}\n",
    )
    assert load_scenario(path, _SCENARIO_KINDS).steps == (
        Cycle("closure-owed", (Step("walk", "implement", {"stop": "closure-owed"}),)),
    )


@pytest.mark.parametrize(
    ("kinds", "text", "where"),
    [
        (_SCENARIO_KINDS, "steps:\n  - walk: test\n", "steps[0].walk"),
        (
            _SCENARIO_KINDS,
            "steps:\n  - close: builder\n    peer: razor\n",
            "steps[0].close",
        ),
        (
            _READING_KINDS,
            "steps:\n  - cycle: {until: no-task, steps: [{walk: test}, {close: builder, peer: razor}]}\n",
            "steps[0].cycle.steps[1].close",
        ),
    ],
    ids=["top-level-walk", "top-level-close", "cycle-member-close"],
)
def test_a_step_whose_kind_reads_an_undeclared_argument_is_refused_naming_the_step(
    tmp_path, kinds, text, where
):
    first = _refused(tmp_path, text, kinds)
    assert f"{where}: the argument 'roadmap' is not declared" in first


@pytest.mark.parametrize("kind", ["walk", "close"])
def test_the_run_s_own_kinds_declare_the_roadmap_argument(kind):
    assert _SCENARIO_KINDS[kind].argument == "roadmap"


def test_a_kind_that_reads_no_argument_declares_none():
    assert KINDS["walk"].argument is None


def test_a_step_s_own_refusal_stands_before_the_undeclared_argument(tmp_path):
    first = _refused(tmp_path, "steps:\n  - walk: deploy\n", _SCENARIO_KINDS)
    assert "'deploy' is not allowed" in first
    assert "'roadmap'" not in first
