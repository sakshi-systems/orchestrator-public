"""Orchestrator configuration — a person's run settings laid at startup over the
shipped script config, which holds the defaults; the code holds none. The
machine's base is the common settings, loaded apart."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from .common_settings import (
    AGENT_RUNTIMES,
    RUN_KEYS,
    USAGE_THRESHOLD_KEYS,
    heads_refusal,
    run_settings_file,
    settings_file_of,
    shipped_config,
    validate_player_shape,
)
from .ports import AgentRole
from .roadmap import is_tests_roadmap, roadmap_path_refusal, validate_roadmap_path


@dataclass
class OrchestratorConfig:
    max_iterations: int
    enable_phase_sessions: bool
    roadmap_path: str
    runtime: str
    claude_agents: dict[str, dict[str, str]]
    codex_agents: dict[str, dict[str, str]]
    plan_review_iterations: int
    planning: bool
    roles: dict[str, dict[str, str]]


_ALL_ROLES = tuple(AgentRole)


def role_runtimes(
    runtime: str,
    roles: Mapping[str, Mapping[str, str]] | None = None,
    wanted: tuple[AgentRole, ...] = _ALL_ROLES,
) -> dict[str, dict[str, str]]:
    """The effective runtime of each role the run has, as a record keyed by role.

    The record holds the roles `wanted` — the roles the run has. A role the
    `roles` object names takes that runtime; every role it leaves out takes
    the run's `runtime`. Each entry names the role's runtime — the shape the
    sidecar's `runtime` record holds.
    """
    block = roles if roles is not None else {}
    return {
        role.value: dict(block.get(role.value, {"runtime": runtime}))
        for role in wanted
    }


def _validate_agent_block(key: str, block: object, path: Path) -> dict[str, dict[str, str]]:
    """Validate a runtime block without adding defaults or changing values."""
    if not isinstance(block, dict):
        raise SystemExit(f"Invalid '{key}' in {path}: {block!r} (must be an object)")

    roles = {role.value for role in AgentRole}
    for role, settings in block.items():
        if role not in roles:
            raise SystemExit(f"Invalid '{key}' role {role!r} in {path}: {settings!r} (unknown role)")
        if not isinstance(settings, dict):
            raise SystemExit(f"Invalid '{key}' role {role!r} in {path}: {settings!r} (must be an object)")
        for name, value in settings.items():
            if name not in ("model", "effort"):
                raise SystemExit(
                    f"Invalid '{key}' role {role!r} field {name!r} in {path}: {value!r} (unknown field)"
                )
            if not isinstance(value, str) or not value:
                raise SystemExit(
                    f"Invalid '{key}' role {role!r} field {name!r} in {path}: {value!r} (must be a non-empty string)"
                )
    return block


def _validate_roles(block: object, path: Path, hermes_instances: Mapping[str, object]) -> dict[str, dict[str, str]]:
    """Validate the effective `roles` object without adding defaults or changing values."""
    if not isinstance(block, dict):
        raise SystemExit(f"Invalid 'roles' in {path}: {block!r} (must be an object)")

    roles = {role.value for role in AgentRole}
    for role, value in block.items():
        if role not in roles:
            raise SystemExit(f"Invalid 'roles' role {role!r} in {path}: {value!r} (unknown role)")
        if not isinstance(value, dict):
            raise SystemExit(f"Invalid 'roles' role {role!r} in {path}: {value!r} (must be an object)")
        for name, field_value in value.items():
            runtime = value.get("runtime")
            if runtime == "hermes":
                allowed = {"runtime", "instance"}
            elif runtime == "head":
                allowed = {"runtime", "head"}
            else:
                allowed = {"runtime"}
            if name not in allowed:
                raise SystemExit(
                    f"Invalid 'roles' role {role!r} field {name!r} in {path}: {field_value!r} (unknown field)"
                )
        validate_player_shape(role, value, path, hermes_instances)
    return block


def load_config(
    project_dir: Path | None,
    user_slug: str | None,
    hermes_instances: Mapping[str, object],
) -> OrchestratorConfig:
    """Load and validate the configuration from the person's run settings.

    When `project_dir` and `user_slug` are given, the person's run settings
    `<project_dir>/.ai-factory/run-settings/<user_slug>.json` are read and laid
    over the shipped script config: a run key the file omits takes the shipped
    value, and a key it holds replaces the shipped one whole, but for
    `claude_agents` and `codex_agents`, which merge by role and by field, so each
    block of the result is complete. A missing file, or no project or slug,
    loads the shipped config alone. The file refuses any key outside `RUN_KEYS`, naming
    itself and the key; a key of the machine's base found in it names the base
    that holds it (a usage threshold names the base's path), and `heads` in it
    exits naming itself and the scenario engine's file, where a head is a role.
    A legacy `<project_dir>/.ai-factory/orchestrator.json` that exists exits
    naming itself and the person's file, and is never read.

    `hermes_instances` is the instance map the common settings hold; a role of the
    file that names an instance must name one of them.
    """
    if project_dir is not None:
        legacy_path = project_dir / ".ai-factory" / "orchestrator.json"
        if legacy_path.exists():
            raise SystemExit(
                f"Config file is no longer read: {legacy_path}\n"
                f"Move its values into {run_settings_file(project_dir, user_slug)} and delete it."
            )

    person = {}
    person_path = run_settings_file(project_dir, user_slug)
    if project_dir is not None and user_slug and person_path.exists():
        try:
            person = json.loads(person_path.read_text())
        except json.JSONDecodeError as e:
            raise SystemExit(f"Config file is not valid JSON: {person_path}\n{e}")
        if not isinstance(person, dict):
            raise SystemExit(f"Config file is not valid JSON: {person_path}\nExpected a JSON object, got {type(person).__name__}")

    if "task_reviewer" in person:
        raise SystemExit(
            f"Invalid 'task_reviewer' in {person_path}: "
            "the setting is retired; name who reviews a task as the runtime of 'roles.code_reviewer'"
        )
    # Every refusal in this loop names the file and the key alone — never the
    # value, for a misspelled credential key lands here too and its secret must
    # not print.
    for key in person:
        if key == "hermes_instances":
            raise SystemExit(
                f"Invalid 'hermes_instances' in {person_path} "
                "(the base file alone holds the instance map)"
            )
        if key in ("telegram_bot_token", "telegram_chat_id"):
            raise SystemExit(
                f"Invalid '{key}' in {person_path} "
                "(the machine's credentials, which the base file holds)"
            )
        if key == "telegram_alerts":
            raise SystemExit(
                f"Invalid 'telegram_alerts' in {person_path} "
                "(the machine's list of event types, which the base file holds)"
            )
        if key == "heads":
            raise heads_refusal(person_path, project_dir, user_slug)
        if key in USAGE_THRESHOLD_KEYS:
            raise SystemExit(
                f"Invalid '{key}' in {person_path} "
                f"(it belongs in {settings_file_of(key, project_dir, user_slug)})"
            )
        if key not in RUN_KEYS:
            raise SystemExit(f"Invalid '{key}' in {person_path} (unknown key)")
    # A block is checked as written before it is merged, so the merge only ever
    # walks objects of known roles.
    agent_keys = ("claude_agents", "codex_agents")
    for key in agent_keys:
        if key in person:
            _validate_agent_block(key, person[key], person_path)

    shipped = shipped_config("script")
    data = {**shipped, **person}
    for key in agent_keys:
        data[key] = {role: {**entry, **person.get(key, {}).get(role, {})} for role, entry in shipped[key].items()}

    # Every value that reaches validation below comes from the person's file
    # or from the shipped config, and every diagnostic names the person's file.
    roadmap_path = validate_roadmap_path(data["roadmap_path"], person_path)
    if is_tests_roadmap(roadmap_path):
        raise roadmap_path_refusal(person_path, data["roadmap_path"])

    runtime = data["runtime"]
    if not isinstance(runtime, str) or runtime not in AGENT_RUNTIMES:
        raise SystemExit(f"Invalid 'runtime' in {person_path}: {runtime!r} (must be 'claude' or 'codex')")

    roles = _validate_roles(data["roles"], person_path, hermes_instances)

    plan_review_iterations = data["plan_review_iterations"]
    if isinstance(plan_review_iterations, bool) or not isinstance(plan_review_iterations, int) or plan_review_iterations < 0:
        raise SystemExit(
            f"Invalid 'plan_review_iterations' in {person_path}: "
            f"{plan_review_iterations!r} (must be a non-negative integer)"
        )

    planning = data["planning"]
    if not isinstance(planning, bool):
        raise SystemExit(
            f"Invalid 'planning' in {person_path}: "
            f"{planning!r} (must be a boolean)"
        )

    agent_blocks = {key: _validate_agent_block(key, data[key], person_path) for key in agent_keys}

    max_iterations = data["max_iterations"]
    if isinstance(max_iterations, bool) or not isinstance(max_iterations, int) or max_iterations < 1:
        raise SystemExit(
            f"Invalid 'max_iterations' in {person_path}: "
            f"{max_iterations!r} (must be a positive integer)"
        )

    enable_phase_sessions = data["enable_phase_sessions"]
    if not isinstance(enable_phase_sessions, bool):
        raise SystemExit(
            f"Invalid 'enable_phase_sessions' in {person_path}: "
            f"{enable_phase_sessions!r} (must be a boolean)"
        )

    return OrchestratorConfig(
        max_iterations=max_iterations,
        enable_phase_sessions=enable_phase_sessions,
        roles=roles,
        roadmap_path=roadmap_path,
        runtime=runtime,
        claude_agents=agent_blocks["claude_agents"],
        codex_agents=agent_blocks["codex_agents"],
        plan_review_iterations=plan_review_iterations,
        planning=planning,
    )
