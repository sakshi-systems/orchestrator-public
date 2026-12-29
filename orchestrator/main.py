"""Composition root and CLI: assemble the mode for a run and hand it to the flow."""

from __future__ import annotations

import argparse
import dataclasses
import os
import signal
import sys
import time
import uuid
from collections.abc import Mapping
from functools import partial
from pathlib import Path
from types import MappingProxyType
from typing import Callable, NamedTuple, NoReturn, Sequence

from foundation.locator import HeadAddress, HeadIdentity, LocatorFault, read_address

from .agents import SpecLayer
from .alert_step import ALERT_KINDS, AlertStep
from .claude_cli import ClaudeAgentBackend
from .codex_cli import CodexAgentBackend
from .commands import COMMANDS, RUNS_ON, CommandStep
from .common_settings import CommonSettings, load_common_settings, run_settings_file, scenario_settings_file
from .config import OrchestratorConfig, load_config, role_runtimes
from .courier import non_send_reason, send
from .errors import EscalationError, HaltError, HeadNotReachedError, MeasureRefusal, PipelineStopError, RunDataRefusal, RunStoppedError, ScenarioRefusal, SurfaceRefusal, TreeHeldRefusal, TreeLockRefusal, UsageRefusal
from .exchange import answer_command, exchange_root, remove_call
from .head_backend import HeadAgentBackend
from .hermes_api import HermesAgentBackend
from .invocation import ProofWord, write_proof
from .role_backend import RoleRoutedBackend, backend_key
from .layout import (
    _artifact_subdir,
    _external_evidence_path,
    _resolve_run_roadmap_relpath,
    _roadmap_relpath,
    _tests_sibling,
)
from .measure_code import measure_code
from .measure_prose import measure_prose
from .notify import Outcome, report
from .pipeline import IMPLEMENT_MODE, TEST_MODE, _run_dynamic_loop, _run_summary, process_task
from .places import segment_value
from .ports import DONE, ESCALATION, TASK, AgentBackendProtocol, RoleSessionsProtocol, StepKindProtocol
from .program_step import PROGRAM_PLACEHOLDERS, ProgramStep
from .protocol import _escalation_excerpt
from .role_step import ROLE_PLACEHOLDERS, RoleStep
from .roles import AgentRole
from .repositories import find_run_tree
from .run_data import closed, dispose, refuse, rollback, show, sweep
from .run_line import RunLine
from .run_record import RunRecord
from .scenario_file import Cycle, Scenario, Step, StepKind, StepOption, filled_names, load_scenario, placed_steps, refusal
from .scenario_lookup import ResolvedScenario, ResolvedText, check_arguments, check_placeholders, check_template, resolve_scenario, resolve_template, resolve_text, text_name
from .scenario_run import PositionMiss, RunCall, ScenarioEnd, call_of, resolve_position, run_scenario, top_of
from .scenario_settings import ScenarioSettings, load_scenario_settings
from .step_outcomes import declared_outcomes
from .surface import adopt
from .task_rounds import ROLE_KEPT_STEPS, RoundKeeper
from . import surface
from .runtime import _handle_sigint, _with_caffeinate
from .tree_locks import hold_trees, receive_locks
from .usage import UsageWatcher
from .user_slug import USER_SLUG_MISSING, user_slug
from . import state


# The one help text for the `task` positional of `show` and `rollback`, so the
# two cannot differ: it names a task's two forms and a flat task's title, as
# docs/shared-services/reference/run-data.md reads for `TASK`.
_TASK_HELP = "The task's N.M or a split child's N.M.k, or a flat task's title as its line gives it"
_ROADMAP_HELP = "the roadmap's name: ROADMAP, ROADMAP_TESTS or a named roadmap's slug"


def _print_run_choices(config: OrchestratorConfig) -> None:
    """Print the stages the run runs after the agent lines: planning, and the plan-review budget when planning is on."""
    print(f"Planning: {'on' if config.planning else 'off'}")
    if config.planning:
        print(f"Plan review iterations: {config.plan_review_iterations}")


def _check_heads_reachable(identities: Sequence[HeadIdentity]) -> None:
    """Check that the answer command can run, that each head's address reads fresh and
    that the courier's send condition holds for that address, refusing as `HeadNotReachedError`."""
    if not identities:
        return
    command = answer_command()
    if not (command.is_file() and os.access(command, os.X_OK)):
        raise HeadNotReachedError(
            "A head could not be reached\n"
            f"The answer command {command} does not exist or is not executable"
        )
    for identity in identities:
        address = _read_head_address(identity)  # a head's address is read fresh, before any backend is built
        reason = non_send_reason(identity, address)
        if reason is not None:
            raise HeadNotReachedError(
                "A head could not be reached\n"
                f"{identity.repository} {identity.owner} {identity.folder}\n{reason}"
            )


def _read_head_address(identity: HeadIdentity) -> HeadAddress:
    """Read a head's address fresh, refusing a locator fault as `HeadNotReachedError`."""
    try:
        return read_address(identity)
    except LocatorFault as fault:
        raise HeadNotReachedError(
            "A head could not be reached\n"
            f"{identity.repository} {identity.owner} {identity.folder}\n{fault}"
        ) from None


def _usage_watcher() -> UsageWatcher:
    """The watcher of the run's lifecycle; a registration outside one is an error, never a skipped read."""
    watcher = state.usage_watcher
    if watcher is None:
        raise RuntimeError("no usage watcher: a runtime is registered only inside a run's lifecycle")
    return watcher


def _register_head_runtime(identity: HeadIdentity) -> None:
    """Register with the usage watcher the runtime a head's address names, read fresh."""
    _usage_watcher().register(_read_head_address(identity).runtime)


def _build_players(
    players: Mapping[str, Mapping[str, str]],
    *,
    claude_agents: Mapping[str, Mapping[str, str]],
    codex_agents: Mapping[str, Mapping[str, str]],
    hermes_instances: Mapping[str, Mapping[str, object]],
    calls_root: Path,
    settings_file: Path,
) -> RoleRoutedBackend:
    """Build one backend per distinct player of the roles, checking the heads before any is built.

    Prints each role's line and registers the runtimes with the usage watcher:
    Claude and Codex by name, a head as the runtime its address names, and
    Hermes none. Claude's backend is handed the watcher's `told`, the place where
    what its turns say of the login's limits is told, and a head's backend the
    courier's send bound to the same `told`. A head's call files lie under
    `calls_root`, and its message names `settings_file`."""
    heads: dict[str, HeadIdentity] = {}
    for entry in players.values():
        if entry["runtime"] == "head":
            head = entry["head"]
            heads[backend_key(entry)] = _head_identity(head)
    _check_heads_reachable([identity for _, identity in sorted(heads.items())])
    backends: dict[str, AgentBackendProtocol] = {}
    built: set[str] = set()
    for entry in players.values():
        key = backend_key(entry)
        if key in built:
            continue
        built.add(key)
        runtime = entry["runtime"]
        if runtime == "claude":
            backends[key] = ClaudeAgentBackend(claude_agents, _usage_watcher().told)
        elif runtime == "codex":
            backends[key] = CodexAgentBackend(codex_agents)
        elif runtime == "hermes":
            settings = hermes_instances[entry["instance"]]
            backends[key] = HermesAgentBackend(settings["server"], settings["port"], settings["key_file"])
        else:
            backends[key] = HeadAgentBackend(
                heads[key], calls_root, settings_file, send=partial(send, tell_limits=_usage_watcher().told),
            )
    backend = RoleRoutedBackend(backends, players)
    for name, entry in players.items():
        if entry["runtime"] == "hermes":
            print(f"  {name}: hermes {entry['instance']}")
        elif entry["runtime"] == "head":
            head = entry["head"]
            print(f"  {name}: head {head['repository']} {head['owner']} {head['folder']}")
        else:
            settings = backend.role_settings[name]
            print(f"  {name}: {entry['runtime']} {settings.model} ({settings.effort})")
    registered: set[str] = set()
    for entry in players.values():
        key = backend_key(entry)
        if key in registered:
            continue
        registered.add(key)
        if entry["runtime"] in ("claude", "codex"):
            _usage_watcher().register(entry["runtime"])
        elif entry["runtime"] == "head":
            _register_head_runtime(heads[key])
    return backend


def _make_runtime(config: OrchestratorConfig, common: CommonSettings, project_dir: Path, roles: tuple[AgentRole, ...]) -> AgentBackendProtocol:
    """Name the run's runtime and build the script engine's players from its settings,
    a head's calls under the project's exchange root."""
    print(f"Agent runtime: {config.runtime}")
    runtimes = role_runtimes(config.runtime, config.roles, roles)
    return _build_players(
        runtimes,
        claude_agents=config.claude_agents,
        codex_agents=config.codex_agents,
        hermes_instances=common.hermes_instances,
        calls_root=exchange_root(project_dir),
        settings_file=run_settings_file(project_dir, _settings_slug(project_dir)),
    )


def _test_loop(project_dir: Path, config: OrchestratorConfig, common: CommonSettings) -> None:
    """Write tests for all pending tasks of the test roadmap, the sibling of the
    script engine's `roadmap_path`."""
    relpath = _tests_sibling(config.roadmap_path)
    roadmap_path = project_dir / ".ai-factory" / relpath
    if not roadmap_path.exists():
        print(f"ERROR: No roadmap found at {roadmap_path}")
        sys.exit(1)
    mode = TEST_MODE._replace(roadmap_relpath=relpath, artifact_subdir=_artifact_subdir(relpath))
    if not config.planning:
        # Test mode plans and reviews plans whatever the setting: the run hands
        # on the stage it runs.
        config = dataclasses.replace(config, planning=True)
    tree = find_run_tree(project_dir)
    backend = _make_runtime(config, common, project_dir, mode.roles)
    _print_run_choices(config)
    _run_dynamic_loop(
        project_dir, roadmap_path, config,
        lambda m, i, sid: process_task(project_dir, m, i, config, mode, phase_session_id=sid, backend=backend, tree=tree, alerts=common),
        mode=mode,
        alerts=common,
    )


def _implement_loop(
    project_dir: Path, config: OrchestratorConfig, common: CommonSettings, planner_prompt_name: str = "planner",
) -> None:
    """Plan + implement all pending tasks. No review."""
    relpath = config.roadmap_path
    roadmap_path = project_dir / ".ai-factory" / relpath
    if not roadmap_path.exists():
        print(f"ERROR: No roadmap found at {roadmap_path}")
        sys.exit(1)
    mode = IMPLEMENT_MODE._replace(
        planner_prompt_name=planner_prompt_name, roadmap_relpath=relpath, artifact_subdir=_artifact_subdir(relpath),
    )
    if not config.planning:
        # The planning-off assembly leaves the planner and the plan reviewer
        # out of the run's roles and runs on a budget of 0.
        mode = mode._replace(
            make_planner=lambda project_dir, backend, prompt_name: SpecLayer(project_dir),
            roles=(AgentRole.IMPLEMENTER, AgentRole.CODE_REVIEWER),
        )
        config = dataclasses.replace(config, plan_review_iterations=0)
    tree = find_run_tree(project_dir)
    backend = _make_runtime(config, common, project_dir, mode.roles)
    _print_run_choices(config)
    _run_dynamic_loop(
        project_dir, roadmap_path, config,
        lambda m, i, sid: process_task(project_dir, m, i, config, mode, phase_session_id=sid, backend=backend, tree=tree, alerts=common),
        mode=mode,
        alerts=common,
    )


def _alert_outcomes(step: Step) -> frozenset[str]:
    return frozenset({DONE})


def _role_outcomes(step: Step) -> frozenset[str]:
    return frozenset({*declared_outcomes(step.options), ESCALATION})


def _command_outcomes(step: Step) -> frozenset[str]:
    return COMMANDS[step.value].outcomes


def _program_outcomes(step: Step) -> frozenset[str]:
    return frozenset(declared_outcomes(step.options))


class _KindInputs(NamedTuple):
    """What the run holds when it builds a step kind's callable."""

    project_dir: Path
    common: CommonSettings
    templates: Mapping[str, Path]  # template name as written to resolved file
    texts: Mapping[str, ResolvedText]  # resolved name to its text
    arguments: Mapping[str, str]  # the declared values in declared order
    player: AgentBackendProtocol | None  # `None` where no role step stands
    team: Sequence[HeadIdentity]
    calls: Path
    sessions: RoleSessionsProtocol
    session_keys: Mapping[str, str]  # role whose session goes on to its player's key
    run_line: RunLine  # the started scenario's in every call


class _ScenarioKind(NamedTuple):
    """A step kind held once: the declaration the loader reads and the builder
    of the callable the executor runs."""

    step_kind: StepKind
    build: Callable[[_KindInputs], StepKindProtocol]


# The one declared argument a step kind reads, named once for the kinds'
# declarations and their builders.
_ROADMAP_ARGUMENT = "roadmap"


def _declared_roadmap(inputs: _KindInputs) -> str:
    """The file the declared ``roadmap`` argument names, resolved against the
    project."""
    relpath = _roadmap_relpath(inputs.arguments[_ROADMAP_ARGUMENT])
    return _resolve_run_roadmap_relpath(inputs.project_dir, relpath)


def _build_role(inputs: _KindInputs) -> StepKindProtocol:
    # A role step implies that the run's players were built.
    assert inputs.player is not None
    return RoleStep(
        project_dir=inputs.project_dir,
        templates=inputs.templates,
        texts=inputs.texts,
        player=inputs.player,
        team=inputs.team,
        calls=inputs.calls,
        arguments=inputs.arguments,
        sessions=inputs.sessions,
        session_keys=inputs.session_keys,
        rounds=(
            RoundKeeper(project_dir=inputs.project_dir, roadmap=_declared_roadmap(inputs))
            if _ROADMAP_ARGUMENT in inputs.arguments else None
        ),
    )


def _build_command(inputs: _KindInputs) -> StepKindProtocol:
    return CommandStep(
        project_dir=inputs.project_dir,
        calls=inputs.calls,
        roadmap=_declared_roadmap(inputs) if _ROADMAP_ARGUMENT in inputs.arguments else None,
    )


def _build_program(inputs: _KindInputs) -> StepKindProtocol:
    return ProgramStep(project_dir=inputs.project_dir, calls=inputs.calls, arguments=inputs.arguments)


def _build_alert(inputs: _KindInputs) -> StepKindProtocol:
    return AlertStep(
        common=inputs.common,
        project_dir=inputs.project_dir,
        run_line=inputs.run_line,
        roadmap=inputs.arguments.get(_ROADMAP_ARGUMENT),
    )


def _command_argument(step: Step) -> str | None:
    return _ROADMAP_ARGUMENT if COMMANDS[step.value].reads_roadmap else None


def _role_argument(step: Step) -> str | None:
    return _ROADMAP_ARGUMENT if "keeps" in step.options else None


_SCENARIO_KIND_RECORDS: dict[str, _ScenarioKind] = {
    "role": _ScenarioKind(
        step_kind=StepKind(
            values=None,
            options={
                "template": StepOption(values=None, required=True),
                "texts": StepOption(values=None, required=False, is_list=True),
                "keeps": StepOption(values=ROLE_KEPT_STEPS, required=False),
                "outcomes": StepOption(values=None, required=False, is_outcomes=True),
            },
            outcomes=_role_outcomes,
            argument=_role_argument,
            leaves_deposit=True,
        ),
        build=_build_role,
    ),
    "command": _ScenarioKind(
        step_kind=StepKind(
            values=tuple(COMMANDS),
            options={},
            outcomes=_command_outcomes,
            argument=_command_argument,
            leaves_deposit=True,
            prints={name: command.prints for name, command in COMMANDS.items() if command.prints},
            runs_on=RUNS_ON,
        ),
        build=_build_command,
    ),
    "program": _ScenarioKind(
        step_kind=StepKind(
            values=None,
            is_list=True,
            options={"outcomes": StepOption(values=None, required=False, is_outcomes=True)},
            outcomes=_program_outcomes,
            leaves_deposit=True,
        ),
        build=_build_program,
    ),
    "alert": _ScenarioKind(
        step_kind=StepKind(values=tuple(ALERT_KINDS), options={}, outcomes=_alert_outcomes),
        build=_build_alert,
    ),
}

_SCENARIO_KINDS = {key: record.step_kind for key, record in _SCENARIO_KIND_RECORDS.items()}


def _role_steps(scenario: Scenario) -> list[tuple[str, Step]]:
    """The `(where, step)` of every `role` step, inside cycles and answering
    steps too."""
    return [(where, step) for where, step in placed_steps(scenario.steps) if step.kind == "role"]


def _names_of(step: Step) -> tuple[str, ...]:
    """The names `step` gives a template or a program's word: its own and those it
    prints, or, for a step that calls, every name and printed name its call
    leaves."""
    if step.call is not None:
        filled = filled_names(step.call.scenario)
        return (*filled.names, *filled.printed)
    return (*(() if step.name is None else (step.name,)), *step.prints)


def _step_names(scenario: Scenario) -> list[tuple[Step, tuple[str, ...]]]:
    """Every step, in the file's order, with the names that can be reached at its
    place, the steps' own and those they print: those of every step before it,
    the step it answers among them, and, for a step of a cycle, a member or an
    answering step, those of every step of that cycle, its own included."""
    reached: list[tuple[Step, tuple[str, ...]]] = []
    before: list[str] = []
    for item in scenario.steps:
        steps = [step for _, step in placed_steps((item,))]
        in_cycle = (
            (*before, *(name for step in steps for name in _names_of(step)))
            if isinstance(item, Cycle)
            else None
        )
        for step in steps:
            reached.append((step, tuple(before) if in_cycle is None else in_cycle))
            before.extend(_names_of(step))
    return reached


def _held_kinds(scenario: Scenario) -> set[str]:
    """The `kind` of every step the scenario holds that a kind is built for,
    inside cycles and answering steps too; a step that calls a scenario is of no
    such kind."""
    return {step.kind for _, step in placed_steps(scenario.steps) if step.call is None}


def _check_role_steps(
    path: Path,
    steps: Sequence[tuple[str, Step]],
    roles: Mapping[str, Mapping[str, object]],
    settings_file: Path,
) -> None:
    """Refuse the first `role` step whose role `roles` does not hold; the refusal
    names the role, the step and the settings file."""
    for where, step in steps:
        role = step.value
        if role not in roles:
            raise refusal(path, f"{where}.role: role {role!r} is not held by 'roles' in {settings_file}")


def _cycle_bounds(scenario: Scenario) -> list[tuple[str, str]]:
    """The `(where, bound)` of every cycle that holds a bound, in the file's order."""
    return [
        (f"steps[{i}].cycle.bound", item.bound)
        for i, item in enumerate(scenario.steps)
        if isinstance(item, Cycle) and item.bound is not None
    ]


def _check_bounds(
    path: Path,
    scenario: Scenario,
    bounds: Mapping[str, int],
    settings_file: Path,
) -> None:
    """Refuse the first cycle whose bound `bounds` does not hold; the refusal
    names the bound, the cycle and the settings file."""
    for where, bound in _cycle_bounds(scenario):
        if bound not in bounds:
            raise refusal(path, f"{where}: bound {bound!r} is not held by 'bounds' in {settings_file}")


def _read_texts(
    project_dir: Path,
    skills_folder: Path,
    scenario: Scenario,
    arguments: Mapping[str, str],
    held: Mapping[str, ResolvedText] = MappingProxyType({}),
) -> dict[str, ResolvedText]:
    """Resolve and read every text the `role` steps name, by resolved name, in the
    order the file first names it; a file two entries name is read once, and a
    name `held` already holds is neither read again nor returned. A text that
    cannot be laid is refused with the place of its entry."""
    texts: dict[str, ResolvedText] = {}
    for where, step in _role_steps(scenario):
        for i, entry in enumerate(step.options.get("texts", ())):
            name = text_name(entry, arguments)
            if name not in texts and name not in held:
                texts[name] = resolve_text(project_dir, skills_folder, name, f"{where}.texts[{i}]")
    return texts


def _head_identity(address: Mapping[str, str]) -> HeadIdentity:
    """The identity of the head a role entry's `head` field addresses."""
    return HeadIdentity(Path(address["repository"]), address["owner"], address["folder"])


class _LoadedScenario(NamedTuple):
    """A scenario the run loads: the name it is run or called by, its file and
    what the file holds."""

    name: str
    path: Path
    scenario: Scenario


def _loaded_scenarios(top: _LoadedScenario) -> list[_LoadedScenario]:
    """The top scenario and each one it calls, directly or through another, once
    for each name, in the order first met."""
    found = {top.name: top}

    def visit(scenario: Scenario) -> None:
        for _, step in placed_steps(scenario.steps):
            if step.call is not None and step.call.name not in found:
                found[step.call.name] = _LoadedScenario(step.call.name, step.call.path, step.call.scenario)
                visit(step.call.scenario)

    visit(top.scenario)
    return list(found.values())


def _run_calls(top: RunCall, scenario: Scenario) -> dict[RunCall, Scenario]:
    """Each different call of the run, a name with its values, and the scenario
    it runs: the top first, then the calls in the order first met."""
    calls = {top: scenario}

    def visit(current: Scenario, arguments: Mapping[str, str]) -> None:
        for _, step in placed_steps(current.steps):
            if step.call is None:
                continue
            made = call_of(step.call, arguments)
            if made not in calls:
                calls[made] = step.call.scenario
                visit(step.call.scenario, dict(made.arguments))

    visit(scenario, dict(top.arguments))
    return calls


def _call_places(top: _LoadedScenario) -> list[tuple[_LoadedScenario, frozenset[str]]]:
    """Each place a scenario is called from, the top first, as the scenario and
    its outer names: what the calling step could name at its place, by this same
    rule up the chain of calls, less the names and printed names the called
    scenario, or one it calls in turn, fills, since a call empties them. A
    printed value that runs on is not taken away, since a call leaves it. The
    top has none. A scenario called from two places with the same outer names is
    listed once."""
    places: list[tuple[_LoadedScenario, frozenset[str]]] = []
    visited: set[tuple[str, frozenset[str]]] = set()

    def visit(current: _LoadedScenario, outer: frozenset[str]) -> None:
        if (current.name, outer) in visited:
            return
        visited.add((current.name, outer))
        places.append((current, outer))
        for step, names in _step_names(current.scenario):
            if step.call is None:
                continue
            left = (outer | frozenset(names)) - frozenset(filled_names(step.call.scenario).emptied)
            visit(_LoadedScenario(step.call.name, step.call.path, step.call.scenario), left)

    visit(top, frozenset())
    return places


class _LoadedRun(NamedTuple):
    """What a run holds of its scenarios once they are loaded and checked, before
    any settings are loaded."""

    scenario: Scenario  # the top's
    arguments: Mapping[str, str]  # the top's declared values in declared order
    scenarios: Sequence[_LoadedScenario]  # every scenario the run loads, the top first
    calls: Mapping[RunCall, Scenario]  # each different call, the top first
    templates: Mapping[str, Path]  # template name as written to resolved file


def _load_run(project_dir: Path, name: str, argument_texts: Sequence[str]) -> _LoadedRun:
    """Load the scenario `name` with every scenario it calls and check each: the
    templates of its role steps and the words of its program steps, at every
    place its scenario is called from; and the `--arg` values of the top.
    Refuses as `ScenarioRefusal`. A scenario with no role step reads no template.
    The line of each scenario that shadows a shipped one is printed once every
    check has passed."""
    resolved: dict[str, ResolvedScenario] = {name: resolve_scenario(name, project_dir)}

    def resolve(called: str) -> Path:
        # The loader asks once for each name, so nothing is resolved twice.
        resolved[called] = resolve_scenario(called, project_dir)
        return resolved[called].path

    scenario = load_scenario(resolved[name].path, _SCENARIO_KINDS, resolve)
    top = _LoadedScenario(name, resolved[name].path, scenario)
    scenarios = _loaded_scenarios(top)
    arguments = check_arguments(name, scenario.arguments, argument_texts)
    calls = _run_calls(RunCall(name, tuple(arguments.items())), scenario)

    templates: dict[str, Path] = {}

    def check(template_name: str, closed_set: Sequence[str]) -> None:
        if template_name not in templates:
            templates[template_name] = resolve_template(project_dir, template_name)
        check_template(templates[template_name], closed_set)

    for loaded, outer in _call_places(top):
        # Both sequences hold every step in the file's order: one gives its place,
        # the other its names.
        for (where, step), (_, step_names) in zip(
            placed_steps(loaded.scenario.steps), _step_names(loaded.scenario), strict=True
        ):
            names = (*loaded.scenario.arguments, *step_names, *outer)
            # Each step is checked against its own kind's closed set, also where
            # two steps name one file.
            if step.kind == "role":
                check(step.options["template"], (*ROLE_PLACEHOLDERS, *names))
            elif step.kind == "program":
                for i, word in enumerate(step.options["program"]):
                    try:
                        check_placeholders(word, (*PROGRAM_PLACEHOLDERS, *names), f"{where}.program[{i}]")
                    except ScenarioRefusal as exc:
                        # A step's place alone does not say which file it stands in.
                        raise refusal(loaded.path, str(exc)) from exc
    for called, found in resolved.items():
        if found.shadows:
            print(f"Scenario {called!r}: the project's {found.path} runs in place of the shipped one")
    return _LoadedRun(scenario, arguments, scenarios, calls, templates)


def _check_run(
    project_dir: Path,
    common: CommonSettings,
    loaded: _LoadedRun,
    settings: ScenarioSettings,
    settings_file: Path,
) -> dict[str, ResolvedText]:
    """Make the checks that follow the settings and return the texts of the
    role steps of every call, refusing as `ScenarioRefusal`.

    The roles a role step names and the bounds a cycle names come from the
    scenario engine's settings, and the texts a role step names are
    resolved by each call's values and read here, once for the run. All of it
    comes before any runtime is built."""
    for _, path, scenario in loaded.scenarios:
        _check_role_steps(path, _role_steps(scenario), settings.roles, settings_file)
        _check_bounds(path, scenario, settings.bounds, settings_file)
    paths = {name: path for name, path, _ in loaded.scenarios}
    texts: dict[str, ResolvedText] = {}
    for call, scenario in loaded.calls.items():
        try:
            texts.update(_read_texts(project_dir, common.skills_folder, scenario, dict(call.arguments), texts))
        except ScenarioRefusal as exc:
            # A step's place alone does not say which file it stands in.
            raise refusal(paths[call.name], str(exc)) from exc
    return texts


def _print_run_lines(loaded: _LoadedRun, texts: Mapping[str, ResolvedText], settings: ScenarioSettings) -> None:
    """Print the run's cycle bounds, templates and texts, each once, and the team
    of each scenario that holds a step a head plays."""
    for bound in dict.fromkeys(
        bound for called in loaded.scenarios for _, bound in _cycle_bounds(called.scenario)
    ):
        print(f"Cycle bound {bound!r}: {settings.bounds[bound]} passes")
    for name, template in loaded.templates.items():
        print(f"Template {name!r}: {template}")
    for name, resolved_text in texts.items():
        print(f"Text {name!r}: {resolved_text.path}")
    for called in loaded.scenarios:
        if any(settings.roles[step.value]["runtime"] == "head" for _, step in _role_steps(called.scenario)):
            team = ", ".join(settings.teams.get(called.name, [])) or "alone"
            print(f"Team of {called.name!r}: {team}")


def _scenario_loop(
    project_dir: Path,
    common: CommonSettings,
    *,
    name: str,
    loaded: _LoadedRun,
    texts: Mapping[str, ResolvedText],
    record: RunRecord,
    settings: ScenarioSettings,
    settings_file: Path,
    run_line: RunLine,
) -> None:
    """Assemble the players of the scenario `name` and of those it calls and the
    step kinds of each call, run it from where its record stands and raise the
    outcome of a run that did not finish. The values the record holds are laid
    in the run's line before anything else, so every alert of the run can say
    them."""
    # An alert may be sent before the engine begins: a head that cannot be
    # reached, a missing roadmap, a second Ctrl+C. The record may hold the values
    # of the starts before this one, so they are laid first. A record that cannot
    # be read halts here, with nothing laid.
    kept = record.read()
    if kept is not None:
        _, _, values = kept
        run_line.hold(values)
    role_steps = {called.name: _role_steps(called.scenario) for called in loaded.scenarios}
    # A team comes with a role step: the entry under the name of the scenario
    # that holds the step, and none without the step or the entry.
    teams: dict[str, list[HeadIdentity]] = {
        called: [_head_identity(settings.roles[word]["head"]) for word in settings.teams[called]]
        for called, steps in role_steps.items() if steps and called in settings.teams
    }
    # The teams' heads are reached before any step runs, each once.
    identities = list(dict.fromkeys(identity for team in teams.values() for identity in team))
    _check_heads_reachable(identities)
    # Each of them spends the login its address names.
    for identity in identities:
        _register_head_runtime(identity)
    player = None
    # The roles the steps of every scenario name, in the order they first appear.
    entries = {step.value: settings.roles[step.value] for steps in role_steps.values() for _, step in steps}
    # A head's entry holds no `session`.
    session_keys = {
        role: backend_key(entry) for role, entry in entries.items() if entry.get("session") == "scenario"
    }
    if entries:
        claude_agents, codex_agents = (
            {
                role: {"model": entry["model"], "effort": entry["effort"]}
                for role, entry in entries.items() if entry["runtime"] == runtime
            }
            for runtime in ("claude", "codex")
        )
        player = _build_players(
            entries,
            claude_agents=claude_agents,
            codex_agents=codex_agents,
            hermes_instances=common.hermes_instances,
            calls_root=record.calls,
            settings_file=settings_file,
        )
    # The kinds of every call are built before a rollback target is taken, so a
    # missing roadmap halts the run with the target still standing.
    kinds_by_call: dict[RunCall, dict[str, StepKindProtocol]] = {}
    for call, scenario in loaded.calls.items():
        inputs = _KindInputs(
            project_dir, common, loaded.templates, texts, dict(call.arguments), player,
            teams.get(call.name, []), record.calls, record, session_keys, run_line,
        )
        kinds_by_call[call] = {
            kind: _SCENARIO_KIND_RECORDS[kind].build(inputs) for kind in _held_kinds(scenario)
        }
    # A recorded rollback target is taken first, whatever position the record
    # holds, so the position resolved below is the target's.
    record.take_target()
    # A kept record says where the run goes on. A position no step holds, the
    # kept one or that of a rollback target taken inside the run, halts, naming
    # the record, which stays as it is.
    kept = record.read()
    try:
        if kept is None:
            start = top_of(loaded.scenario)
        else:
            position, deposits, values = kept
            run_line.hold(values)
            start = resolve_position(loaded.scenario, position)._replace(deposits=deposits, values=values)
        # The returned end tells a run that spent a cycle's bound, an escalated
        # run and a stopped run from a finished one: a stop requested during the
        # last step leaves a finished run.
        end = run_scenario(
            loaded.scenario, kinds_by_call[RunCall(name, tuple(loaded.arguments.items()))], record, start,
            lambda: state.stop_requested, settings.bounds, loaded.arguments, kinds_by_call, run_line.hold,
        )
    except PositionMiss as miss:
        raise HaltError(
            "The run's record names a step the scenario file no longer holds\n"
            f"{record.path}\n{miss}"
        ) from None
    if end is ScenarioEnd.EXHAUSTED:
        # The call of the step the position stands at is removed, so a restart
        # asks its head anew instead of reading the answer that stands.
        position, _, values = record.read()
        place = "/".join(position)
        remove_call(record.calls, place)
        raise PipelineStopError(
            f"A cycle spent its bound\n{name}, task {values.get(TASK) or 'none'}, at {place}\n{record.path}"
        )
    if end is ScenarioEnd.ESCALATED:
        position, _, _ = record.read()
        place = "/".join(position)
        deposit = record.deposit_path(position)
        excerpt = _escalation_excerpt(deposit.read_text(encoding="utf-8"))
        # The call's files and the step's copy are removed, so a restart asks
        # the role anew instead of reading the answer that stands and ending
        # again.
        remove_call(record.calls, place)
        deposit.unlink(missing_ok=True)
        role = segment_value(position[-1])
        raise EscalationError(f"{role} ({place}): {excerpt}")
    if end is ScenarioEnd.STOPPED:
        print("\n>>> Stop requested — halting.")
        report(common, Outcome.MANUAL_STOP, project_dir.name, None, run_line())
        raise RunStoppedError("the run's stop was requested")


def _run_lifecycle(
    project_dir: Path,
    common: CommonSettings,
    loop: Callable[[Path, CommonSettings], None],
    banner: str,
    run_line: Callable[[], str],
) -> None:
    """The run's lifecycle: reset the run's state, install the interrupt
    handler, start the usage watcher, run the loop under the keep-awake wrapper,
    end the watcher and print the closing banner with the elapsed time.

    The watcher is held in the run's state while the loop runs, so a runtime
    registers with it as the run is assembled. `run_line`, what the run says of
    itself in an alert's last lines, is laid there too, for the Ctrl+C handler."""
    state.queue_exhausted = False
    state.config = common
    state.project_dir = project_dir
    state.run_line = run_line
    state.run_started = time.monotonic()
    state.tasks_done = 0
    state.sigint_presses = 0
    signal.signal(signal.SIGINT, _handle_sigint)
    watcher = UsageWatcher(common, project_dir)
    state.usage_watcher = watcher
    watcher.start()
    try:
        time_str = _with_caffeinate(loop, project_dir, common)
    finally:
        watcher.stop()
        state.usage_watcher = None
    print(f"\n{'='*60}")
    print(f"{banner} DONE — {time_str}")
    print(f"{'='*60}")


def _run_outcome_chain(
    common: CommonSettings,
    project_dir: Path,
    run: Callable[[], None],
    run_line: Callable[[], str],
) -> bool:
    """Call `run` and map its exceptions to the run's outcomes: each of a stop,
    a halt and an escalation prints its frame, reports and exits with status 0;
    a scenario a requested stop ended at a boundary between steps
    (`RunStoppedError`) exits with status 0, prints no frame and sends no report
    of its own: `_with_caffeinate` has printed
    `>>> Ran for … before stopping.` before it, and the stop has been reported
    already;
    any other exception is reported as an error and re-raised. Each report ends
    in the line `run_line` gives. Returns True when `run` returns."""
    try:
        run()
        return True
    except PipelineStopError as e:
        print(f"\n{'='*60}")
        print(f"STOPPED — {e}")
        print(f"{'='*60}")
        msg = str(e).splitlines()[0]
        report(common, Outcome.UNCONVERGED, project_dir.name, msg, run_line())
        sys.exit(0)
    except HaltError as e:
        print(f"\n{'='*60}")
        print(f"HALTED — {e}")
        print(f"{'='*60}")
        msg = str(e).splitlines()[0]
        report(common, Outcome.HALTED, project_dir.name, msg, run_line())
        sys.exit(0)
    except EscalationError as e:
        print(f"\n{'='*60}")
        print(f"ESCALATED — {e}")
        print(f"{'='*60}")
        report(common, Outcome.ESCALATED, project_dir.name, None, run_line())
        sys.exit(0)
    except RunStoppedError:
        sys.exit(0)
    except Exception as e:
        report(
            common,
            Outcome.ERRORED,
            project_dir.name,
            f"{type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}",
            run_line(),
        )
        raise


def run_implement(project_dir: Path, config: OrchestratorConfig, common: CommonSettings) -> None:
    """Implement only — plan + implement tasks, no review pass."""
    _run_lifecycle(
        project_dir, common, lambda project_dir, common: _implement_loop(project_dir, config, common), "IMPLEMENT",
        _run_summary,
    )


def run_test(project_dir: Path, config: OrchestratorConfig, common: CommonSettings) -> None:
    """Test mode — plan + implement tests, gate on real test runner output."""
    _run_lifecycle(
        project_dir, common, lambda project_dir, common: _test_loop(project_dir, config, common), "TEST",
        _run_summary,
    )


def _settings_slug(project_dir: Path) -> str | None:
    """The slug that names the person's settings files, derived where the
    project holds a run-settings or a scenario-settings directory.

    Where `.ai-factory/run-settings/` or `.ai-factory/scenario-settings/` exists
    the person's file is looked for under the slug the git identity gives; a
    project that holds neither directory derives no slug and the run reads no
    person's file. Where a directory exists and no slug can be derived the run
    exits at its start with the shared no-slug text — a startup error, raised
    before any settings are loaded, so there are none to report a halt through.
    """
    factory = project_dir / ".ai-factory"
    if not (factory / "run-settings").is_dir() and not (factory / "scenario-settings").is_dir():
        return None
    slug = user_slug(project_dir)
    if slug is None:
        raise SystemExit(USER_SLUG_MISSING)
    return slug


def _refuse_usage(message: str) -> NoReturn:
    """Answer a usage error raised by any command's parser the way the
    commands refuse: one line on standard error, status 1 — never argparse's
    usage block."""
    raise UsageRefusal(message)


def cli() -> None:
    state.queue_exhausted = False
    parser = argparse.ArgumentParser(description="AI orchestrator — plan, implement, review from roadmap")
    subparsers = parser.add_subparsers(dest="command", help="Command to run")

    for cmd, help_text in [
        ("implement", "Plan and implement tasks"),
        ("test", "Write tests for tasks (uses test-planner prompt)"),
        ("run", "Run a declared scenario of steps"),
    ]:
        p = subparsers.add_parser(cmd, help=help_text)
        p.error = _refuse_usage
        if cmd == "run":
            p.add_argument("scenario", help="The scenario's name")
            p.add_argument(
                "--arg",
                action="append",
                default=[],
                metavar="NAME=VALUE",
                help="The value of an argument the scenario declares; given once for each declared name",
            )
            p.add_argument(
                "--from-start",
                action="store_true",
                help="Remove the kept record of the run's key and start at the top",
            )
        p.add_argument(
            "--lock-fd",
            type=int,
            action="append",
            default=[],
            metavar="FD",
            help="The descriptor of a lock the launcher already holds; given once for each",
        )
        p.add_argument("project_dir", help="Path to the project directory")
        p.add_argument("--completion-file", help="External path for terminal completion proof")
        p.add_argument("--invocation-id", help="Canonical UUID correlated with completion proof")

    # A usage error a subcommand's own parser raises — a missing or
    # malformed argument — is refused like any other refusal: one line,
    # status 1. Leftover arguments are answered after parsing, below.
    show_parser = subparsers.add_parser("show", help="Show what the orchestrator holds for a task or a phase, as JSON")
    show_parser.error = _refuse_usage
    show_parser.add_argument("--project-dir", required=True, help="Path to the project directory")
    show_parser.add_argument("--roadmap", required=True, help=_ROADMAP_HELP)
    show_parser.add_argument("task", nargs="?", help=_TASK_HELP)
    show_parser.add_argument("--phase", help="The phase's number")

    rollback_parser = subparsers.add_parser("rollback", help="Take a task back to a position show listed for it")
    rollback_parser.error = _refuse_usage
    rollback_parser.add_argument("--project-dir", required=True, help="Path to the project directory")
    rollback_parser.add_argument("--roadmap", required=True, help=_ROADMAP_HELP)
    rollback_parser.add_argument("task", help=_TASK_HELP)
    rollback_parser.add_argument("position", help="The position show lists for the task")

    sweep_parser = subparsers.add_parser("sweep", help="Remove the run's artifacts of a phase whose every task is done")
    sweep_parser.error = _refuse_usage
    sweep_parser.add_argument("--project-dir", required=True, help="Path to the project directory")
    sweep_parser.add_argument("--roadmap", required=True, help=_ROADMAP_HELP)
    sweep_parser.add_argument("--phase", help="The phase's number")

    dispose_parser = subparsers.add_parser("dispose", help="Record the dispositions of a closure's deposit read from standard input")
    dispose_parser.error = _refuse_usage
    dispose_parser.add_argument("--project-dir", required=True, help="Path to the project directory")

    closed_parser = subparsers.add_parser("closed", help="List the closed phases of every roadmap of the project, as JSON")
    closed_parser.error = _refuse_usage
    closed_parser.add_argument("--project-dir", required=True, help="Path to the project directory")

    adopt_parser = subparsers.add_parser(
        "adopt",
        help="Record the install's surface value in a project",
        description=(
            "Record the install's surface value in the project's .ai-factory/orchestrator-surface. "
            "A head runs it after migrating the project, or on a new project. "
            "It never lowers a newer value and never replaces a malformed or unreadable file."
        ),
    )
    adopt_parser.error = _refuse_usage
    adopt_parser.add_argument("project_dir", help="Path to the project directory")

    for cmd, help_text in [
        ("measure-code", "Measure the code at two refs and what changed between them, as JSON"),
        ("measure-prose", "Measure the prose of the Markdown files at two refs and what changed between them, as JSON"),
    ]:
        p = subparsers.add_parser(cmd, help=help_text)
        p.error = _refuse_usage
        p.add_argument("--project-dir", required=True, help="Path to the project directory")
        p.add_argument("--from", required=True, dest="from_ref", metavar="REF", help="The ref the change is measured from")
        p.add_argument("--to", required=True, dest="to_ref", metavar="REF", help="The ref the change is measured to")
        p.add_argument("paths", nargs="+", metavar="PATH", help="A file or a directory, relative to the repository's top")

    try:
        args, extras = parser.parse_known_args()
    except UsageRefusal as e:
        refuse(e)
    if extras:
        # What parse_args says here for the run's own commands, kept as it
        # was; a command over a run's data, adopt and the measures refuse the
        # same leftovers as one line with status 1.
        if args.command in ("show", "rollback", "sweep", "dispose", "closed", "adopt",
                            "measure-code", "measure-prose"):
            refuse(UsageRefusal(f"unrecognized arguments: {' '.join(extras)}"))
        parser.error(f"unrecognized arguments: {' '.join(extras)}")
    if args.command is None:
        refuse(UsageRefusal("A command is required: " + ", ".join(subparsers.choices)))
    project_dir = Path(args.project_dir).resolve()

    completion_file = getattr(args, "completion_file", None)
    invocation_id = getattr(args, "invocation_id", None)
    if (completion_file is None) != (invocation_id is None):
        parser.error("--completion-file and --invocation-id must be supplied together")
    completion_path = None
    if invocation_id is not None:
        try:
            if invocation_id != str(uuid.UUID(invocation_id)):
                raise ValueError("noncanonical UUID")
        except ValueError:
            parser.error("--invocation-id must be a canonical lowercase hyphenated UUID")
        try:
            completion_path = _external_evidence_path(project_dir, Path(completion_file))
        except ValueError as e:
            parser.error(str(e))

    if args.command == "adopt":
        # The command reads no configuration, settings or roadmap and writes
        # no proof: it records the install's surface value in the project.
        try:
            print(adopt(project_dir))
        except (SurfaceRefusal, OSError) as e:
            refuse(e)
        return

    if args.command in ("measure-code", "measure-prose"):
        # A measure reads nothing of a project but its git.
        try:
            if args.command == "measure-code":
                measure_code(project_dir, from_ref=args.from_ref, to_ref=args.to_ref, paths=args.paths)
            else:
                measure_prose(project_dir, from_ref=args.from_ref, to_ref=args.to_ref, paths=args.paths)
        except (MeasureRefusal, OSError) as e:
            refuse(e)
        return

    # The root's first act for every command that takes a project, adopt and the
    # measures aside (the measures read nothing of a project but its git): a
    # project a release has moved past meets this refusal before a narrower one.
    try:
        surface.check_surface(project_dir)
    except SurfaceRefusal as e:
        refuse(e)

    if args.command == "dispose":
        try:
            dispose(project_dir)
        except (RunDataRefusal, HaltError) as e:
            refuse(e)
        return

    if args.command == "closed":
        closed(project_dir)
        return

    if args.command in ("show", "rollback", "sweep"):
        # The commands answer from the run's data alone: they read no settings
        # and touch none of the run's state, handlers or loops. A rollback
        # changes the run's records and artifacts and removes the exchange
        # files of the task's calls, and a sweep removes the run's artifacts
        # of a finished phase alone.
        try:
            if args.command == "show":
                show(project_dir, roadmap=args.roadmap, task=args.task, phase=args.phase)
            elif args.command == "rollback":
                rollback(project_dir, roadmap=args.roadmap, task=args.task, position=args.position)
            else:
                sweep(project_dir, roadmap=args.roadmap, phase=args.phase)
        except (RunDataRefusal, HaltError) as e:
            refuse(e)
        return

    completed_normally = False
    escalated = False
    held_locks = None
    try:
        # A run's log is read while the run works, so each line is written out
        # when it is printed, into a file or a pipe too.
        sys.stdout.reconfigure(line_buffering=True)
        # The command holds what it is handed before it reads anything it would
        # act on. A `run` holds every tree it commits into too: by the locks it
        # is handed, or by locks it takes itself. The script engine's commands
        # take none.
        try:
            if args.command == "run" and not args.lock_fd:
                held_locks = hold_trees(project_dir)
            else:
                held_locks = receive_locks(args.lock_fd)
        except (TreeHeldRefusal, TreeLockRefusal) as e:
            refuse(e)
        if args.command == "run":
            # A refused scenario starts nothing: the load, the --arg values, the
            # templates of the role steps and the words of the program steps,
            # those of every called scenario too, are refused before any settings
            # are loaded, and no runtime is built.
            try:
                loaded = _load_run(project_dir, args.scenario, args.arg)
            except ScenarioRefusal as e:
                refuse(e)
            # The key is known now. A start from the top drops the record of its
            # key before the settings, a head or a roadmap can refuse the run, so
            # one refused there leaves nothing an older run could be gone on from.
            record = RunRecord(project_dir, args.scenario, loaded.arguments.values())
            if args.from_start:
                record.remove()
        slug = _settings_slug(project_dir)
        common = load_common_settings(project_dir, slug)

        if args.command == "run":
            # The scenario engine's own settings load on every run, so a
            # malformed file is a startup exit whether or not the scenario
            # names a role.
            scenario_settings = load_scenario_settings(project_dir, slug, common.hermes_instances)
            settings_file = scenario_settings_file(project_dir, slug)
            try:
                texts = _check_run(project_dir, common, loaded, scenario_settings, settings_file)
            except ScenarioRefusal as e:
                refuse(e)
            _print_run_lines(loaded, texts, scenario_settings)
            run_line = RunLine(scenario=args.scenario, arguments=loaded.arguments, summary=loaded.scenario.summary)
            scenario_loop = partial(
                _scenario_loop,
                name=args.scenario,
                loaded=loaded,
                texts=texts,
                record=record,
                settings=scenario_settings,
                settings_file=settings_file,
                run_line=run_line,
            )

            def run() -> None:
                nonlocal escalated
                try:
                    _run_lifecycle(project_dir, common, scenario_loop, "SCENARIO", run_line)
                except EscalationError:
                    # Noted before the outcome chain reports the end, so a report
                    # that raises does not turn the question into a failure.
                    escalated = True
                    raise
        else:
            config = load_config(project_dir, slug, common.hermes_instances)
            run_line = _run_summary
            if args.command == "test":
                run = lambda: run_test(project_dir, config, common)
            elif args.command == "implement":
                run = lambda: run_implement(project_dir, config, common)
        completed_normally = _run_outcome_chain(common, project_dir, run, run_line)
    finally:
        if completion_path is not None:
            try:
                # A scenario's end is its proof: `queue_exhausted` is set by
                # the script engine's loop alone, so a scenario never sets it.
                # It reads no stop flag: a stop that cut the scenario short has
                # raised before the run returned.
                if args.command == "run":
                    succeeded = completed_normally
                else:
                    succeeded = completed_normally and state.queue_exhausted and not state.stop_requested
                if succeeded:
                    word = ProofWord.SUCCESS
                elif escalated:
                    word = ProofWord.ESCALATION
                else:
                    word = ProofWord.FAIL
                write_proof(completion_path, invocation_id, word)
            except BaseException as e:
                # Optional evidence must preserve the run's own return or exception.
                try:
                    print(f"Could not publish completion proof: {e}", file=sys.stderr)
                except BaseException:
                    pass
                try:
                    completion_path.unlink(missing_ok=True)
                except BaseException:
                    pass
                try:
                    completion_path.with_name(completion_path.name + ".tmp").unlink(missing_ok=True)
                except BaseException:
                    pass
        # Let go after the proof, so they are held while it is written, the
        # trees first and then the invocation's directory, and closed here: a
        # lock belongs to the open file, so one left open would refuse the next
        # `run` in this process.
        if held_locks is not None:
            held_locks.close()


if __name__ == "__main__":
    cli()
