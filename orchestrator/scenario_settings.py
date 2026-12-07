"""The scenario engine's own settings: a file of its own, `roles` alone."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from .common_settings import (
    AGENT_RUNTIMES,
    scenario_settings_file,
    settings_file_of,
    shipped_config,
    validate_player_shape,
)

_ROLE_NAME = re.compile(r"[a-z]+(-[a-z]+)*")


@dataclass
class ScenarioSettings:
    roles: dict[str, dict]


def _validate_roles(block: object, path: Path, hermes_instances: Mapping[str, object]) -> dict[str, dict]:
    """Validate the `roles` object without adding defaults or changing values."""
    if not isinstance(block, dict):
        raise SystemExit(f"Invalid 'roles' in {path}: {block!r} (must be an object)")
    for role, value in block.items():
        if not isinstance(role, str) or not _ROLE_NAME.fullmatch(role):
            raise SystemExit(
                f"Invalid 'roles' name {role!r} in {path} (must be lowercase words joined by hyphens)"
            )
        if not isinstance(value, dict):
            raise SystemExit(f"Invalid 'roles' role {role!r} in {path}: {value!r} (must be an object)")
        runtime = value.get("runtime")
        if runtime in AGENT_RUNTIMES:
            allowed = {"runtime", "model", "effort"}
        elif runtime == "hermes":
            allowed = {"runtime", "instance"}
        elif runtime == "head":
            allowed = {"runtime", "head"}
        else:
            allowed = {"runtime"}
        for name, field_value in value.items():
            if name not in allowed:
                raise SystemExit(
                    f"Invalid 'roles' role {role!r} field {name!r} in {path}: {field_value!r} (unknown field)"
                )
        validate_player_shape(role, value, path, hermes_instances)
        if runtime in AGENT_RUNTIMES:
            for name in ("model", "effort"):
                field_value = value.get(name)
                if not isinstance(field_value, str) or not field_value:
                    raise SystemExit(
                        f"Invalid 'roles' role {role!r} field {name!r} in {path}: "
                        f"{field_value!r} (must be a non-empty string)"
                    )
    return block


def load_scenario_settings(
    project_dir: Path | None,
    user_slug: str | None,
    hermes_instances: Mapping[str, object],
) -> ScenarioSettings:
    """Load and validate the scenario engine's settings file.

    The file is `<project_dir>/.ai-factory/scenario-settings/<user_slug>.json`; it is
    read only when both are given and the file exists, and otherwise the settings hold
    the roles of the shipped scenario config. A file that is not a JSON object is
    refused, naming its path. Every top-level key other than `roles` is refused naming
    the file and the key — a key of the person's run settings names the file it belongs
    in — and never prints a value.
    The file's `roles` lie over the shipped ones entry by entry: its entry for a name,
    exactly as written, replaces the shipped entry of that name whole, and the shipped
    entries it does not name stay.
    """
    shipped = shipped_config("scenario")["roles"]
    if project_dir is None or not user_slug:
        return ScenarioSettings(roles=shipped)
    path = scenario_settings_file(project_dir, user_slug)
    if not path.exists():
        return ScenarioSettings(roles=shipped)

    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        raise SystemExit(f"Config file is not valid JSON: {path}\n{e}")
    if not isinstance(data, dict):
        raise SystemExit(f"Config file is not valid JSON: {path}\nExpected a JSON object, got {type(data).__name__}")

    # `roles` is this file's own key, and a top-level `runtime` has no meaning
    # here, since each role entry carries its own runtime; both are kept out of
    # the lookup of the file a key belongs in. A key that belongs in this very
    # file (`heads`, a role of this engine, is named in `roles`) is no key of
    # its own and stays unknown.
    for key in data:
        if key == "roles":
            continue
        belongs_in = None if key == "runtime" else settings_file_of(key, project_dir, user_slug)
        if belongs_in is not None and belongs_in != path:
            raise SystemExit(f"Invalid '{key}' in {path} (it belongs in {belongs_in})")
        raise SystemExit(f"Invalid '{key}' in {path} (unknown key)")

    roles = _validate_roles(data.get("roles", {}), path, hermes_instances)
    return ScenarioSettings(roles={**shipped, **roles})
