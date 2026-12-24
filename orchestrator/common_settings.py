"""What the settings kinds share: the runtimes an agent may take, the keys a
person's run settings hold, the check of a role's player and the names of the
files each kind lives in — and the common settings themselves, the machine's
base and its loader."""

from __future__ import annotations

import ipaddress
import json
import math
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from foundation.locator import is_path_text, is_single_component

CONFIGS_DIR = Path(__file__).parent / "configs"

AGENT_RUNTIMES = ("claude", "codex")

# The keys a person's run settings file may hold — every value that shapes a
# run. Every other key found in the file is refused, so the file is the one
# home of these values and holds nothing else; the base refuses each of them,
# for none of them is the machine's to set.
RUN_KEYS = (
    "max_iterations",
    "plan_review_iterations",
    "planning",
    "enable_phase_sessions",
    "roadmap_path",
    "runtime",
    "roles",
    "claude_agents",
    "codex_agents",
)

# The usage thresholds, each a finite number the base holds.
USAGE_THRESHOLD_KEYS = ("usage_threshold_5h", "usage_threshold_weekly")

# The seconds between the usage watcher's readings, a finite number above 0.
USAGE_INTERVAL_KEY = "usage_interval_seconds"

# Every usage key: the thresholds and the interval, all of them the base's.
USAGE_KEYS = (*USAGE_THRESHOLD_KEYS, USAGE_INTERVAL_KEY)

# What the machine's base holds, and all it holds: the instances a role may
# name, the notification credentials, the event types, the skills folder, the
# usage thresholds and the interval between the watcher's readings.
# Every other key found in it is refused: `heads` and the run keys naming the
# file or files they belong in, and any other key as unknown.
COMMON_KEYS = (
    "hermes_instances",
    "telegram_bot_token",
    "telegram_chat_id",
    "telegram_alerts",
    "skills_folder",
    *USAGE_KEYS,
)


@dataclass
class CommonSettings:
    """The machine's base: the Hermes instances a role may name, the notification settings, the skills folder, the usage thresholds and the interval between the usage watcher's readings."""

    hermes_instances: dict[str, dict[str, object]]
    telegram_bot_token: str | None
    telegram_chat_id: str | None
    telegram_alerts: list[str]
    skills_folder: Path
    usage_threshold_5h: float
    usage_threshold_weekly: float
    usage_interval_seconds: float


def shipped_config(kind: str) -> dict:
    """Read the config shipped for one kind of settings, beside the package's `prompts/` and `scenarios/`."""
    return json.loads((CONFIGS_DIR / f"{kind}.json").read_text())


def base_path() -> Path:
    """The machine's base file: the path `ORCHESTRATOR_CONFIG` names, else the state root's own.

    The default is `~/.local/state/orchestrator/orchestrator.json`, resolved from
    `Path.home()` at call time. Whether the file exists is not checked here.
    """
    if "ORCHESTRATOR_CONFIG" in os.environ:
        return Path(os.environ["ORCHESTRATOR_CONFIG"])
    return Path.home() / ".local" / "state" / "orchestrator" / "orchestrator.json"


def _validate_head_address(head: object, prefix: str) -> None:
    """Validate a head's `{repository, owner, folder}` address under the caller's diagnostic prefix."""
    if not isinstance(head, dict) or set(head) != {"repository", "owner", "folder"}:
        raise SystemExit(f"{prefix}: {head!r} (must hold exactly 'repository', 'owner' and 'folder')")
    for field in ("repository", "owner", "folder"):
        if not isinstance(head[field], str) or not head[field]:
            raise SystemExit(f"{prefix}: {field} must be a nonempty string")
    if not Path(head["repository"]).is_absolute():
        raise SystemExit(f"{prefix}: repository must be an absolute path")
    if not is_path_text(head["repository"]):
        raise SystemExit(f"{prefix}: repository must be a path the filesystem can name")
    for field in ("owner", "folder"):
        if not is_single_component(head[field]):
            raise SystemExit(f"{prefix}: {field} must be a single path component")


def validate_player_shape(
    role: str,
    value: Mapping[str, object],
    path: Path,
    hermes_instances: Mapping[str, object],
) -> None:
    """Validate who plays a role: its `runtime` and the address or instance the runtime names.

    The entry's own fields are the caller's to check before calling.
    """
    runtime = value.get("runtime")
    if not isinstance(runtime, str) or not runtime:
        raise SystemExit(
            f"Invalid 'roles' role {role!r} field 'runtime' in {path}: {runtime!r} (must be a non-empty string)"
        )
    if runtime == "head":
        _validate_head_address(value.get("head"), f"Invalid 'roles' role {role!r} field 'head' in {path}")
        return
    if runtime == "hermes":
        instance = value.get("instance")
        if not isinstance(instance, str) or not instance:
            raise SystemExit(
                f"Invalid 'roles' role {role!r} field 'instance' in {path}: {instance!r} (must be a non-empty string)"
            )
        if instance not in hermes_instances:
            raise SystemExit(
                f"Invalid 'roles' role {role!r} in {path}: {instance!r} (not a name 'hermes_instances' holds)"
            )
        return
    if runtime not in AGENT_RUNTIMES:
        raise SystemExit(
            f"Invalid 'roles' role {role!r} field 'runtime' in {path}: {runtime!r} (must be 'claude' or 'codex')"
        )


def _settings_file(directory_name: str, project_dir: Path | None, user_slug: str | None) -> Path:
    slug = user_slug if user_slug else "<slug>"
    directory = Path(".ai-factory") / directory_name
    if project_dir is not None:
        directory = project_dir / directory
    return directory / f"{slug}.json"


def run_settings_file(project_dir: Path | None, user_slug: str | None) -> Path:
    """The person's run settings file, as the startup messages name it.

    `<slug>` stands in where the run knows no slug, and without a project
    directory the path is named in its project-relative form.
    """
    return _settings_file("run-settings", project_dir, user_slug)


def scenario_settings_file(project_dir: Path | None, user_slug: str | None) -> Path:
    """The scenario engine's settings file, named the way `run_settings_file` names its own."""
    return _settings_file("scenario-settings", project_dir, user_slug)


def settings_file_of(key: str, project_dir: Path | None, user_slug: str | None) -> Path | None:
    """The settings file a key belongs in, or `None` for a key no settings file holds.

    This is the one place that names which file a key belongs in: the person's
    run settings for a key of `RUN_KEYS`, the machine's base for a key of
    `COMMON_KEYS`, and the scenario engine's file for `heads`, since a head is
    a role of the scenario engine.
    """
    if key in RUN_KEYS:
        return run_settings_file(project_dir, user_slug)
    if key in COMMON_KEYS:
        return base_path()
    if key == "heads":
        return scenario_settings_file(project_dir, user_slug)
    return None


def heads_refusal(found_in: Path, project_dir: Path | None, user_slug: str | None) -> SystemExit:
    """The refusal of a `heads` key found in `found_in`, naming the scenario engine's file."""
    return SystemExit(
        f"Invalid 'heads' in {found_in} (a head is a role of the scenario engine; "
        f"it belongs in 'roles' of {settings_file_of('heads', project_dir, user_slug)})"
    )


_HERMES_INSTANCE_FIELDS = ("server", "port", "key_file")


def _is_this_machine(server: str) -> bool:
    """Whether `server` is `localhost` or an IPv4 loopback address, read from its text alone.

    IPv6 is refused because the Hermes adapter writes `http://{server}:{port}` with no brackets.
    """
    if server == "localhost":
        return True
    try:
        return ipaddress.IPv4Address(server).is_loopback
    except ValueError:
        return False


def _validate_hermes_instances(block: object, path: Path) -> dict[str, dict[str, object]]:
    """Validate the machine's instance map; the key material is never read here."""
    if not isinstance(block, dict):
        raise SystemExit(f"Invalid 'hermes_instances' in {path}: {block!r} (must be an object)")
    for name, entry in block.items():
        if not isinstance(name, str) or not name:
            raise SystemExit(
                f"Invalid 'hermes_instances' name {name!r} in {path}: {entry!r} (must be a non-empty string)"
            )
        if not isinstance(entry, dict) or set(entry) != set(_HERMES_INSTANCE_FIELDS):
            raise SystemExit(
                f"Invalid 'hermes_instances' instance {name!r} in {path}: {entry!r} "
                "(must hold exactly 'server', 'port' and 'key_file')"
            )
        for field_name in ("server", "key_file"):
            if not isinstance(entry[field_name], str) or not entry[field_name]:
                raise SystemExit(
                    f"Invalid 'hermes_instances' instance {name!r} field {field_name!r} in {path}: "
                    f"{entry[field_name]!r} (must be a non-empty string)"
                )
        value = entry["server"]
        if not _is_this_machine(value):
            raise SystemExit(
                f"Invalid 'hermes_instances' instance {name!r} field 'server' in {path}: "
                f"{value!r} (must be this machine: 'localhost' or an IPv4 loopback address)"
            )
        port = entry["port"]
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise SystemExit(
                f"Invalid 'hermes_instances' instance {name!r} field 'port' in {path}: "
                f"{port!r} (must be an integer from 1 to 65535)"
            )
    return block


def _validate_skills_folder(value: object, path: Path) -> Path:
    """The folder `skills_folder` names, a leading `~` or `~/` being the home directory.

    Whether the folder exists is not asked.
    """
    refusal = (
        f"Invalid 'skills_folder' in {path}: {value!r} "
        "(must be a string, a path the filesystem can name, and absolute once a leading '~' is expanded)"
    )
    if not isinstance(value, str) or not is_path_text(value):
        raise SystemExit(refusal)
    if value == "~" or value.startswith("~/"):
        folder = Path.home().joinpath(*Path(value).parts[1:])
    else:
        folder = Path(value)
    if not folder.is_absolute():
        raise SystemExit(refusal)
    return folder


def load_common_settings(project_dir: Path | None = None, user_slug: str | None = None) -> CommonSettings:
    """Load and validate the machine's base.

    The base is `~/.local/state/orchestrator/orchestrator.json`, resolved from `Path.home()`
    at call time, unless `ORCHESTRATOR_CONFIG` names another path. A path the environment
    variable names must hold a file — a missing one exits naming it — while the default
    path's absence means no base and every key takes the shipped common config's value.
    The base lies over that config, and a key of the base replaces the shipped key whole.
    A base that is not valid JSON, or not a JSON object, exits naming its path. The base holds `hermes_instances`,
    the Telegram credentials, `telegram_alerts`, `skills_folder` and the usage thresholds
    `usage_threshold_5h`, `usage_threshold_weekly` and `usage_interval_seconds`, and nothing else: a key of `RUN_KEYS`
    found in it exits naming the key, the base and the person's file the key belongs in —
    for `roles`, which both engines' files hold, naming that file and the scenario
    engine's — `heads` found in it exits naming the base and the scenario engine's file,
    and any other key exits as unknown, naming the key and the base and never its value.
    A threshold is a finite number, read as a float; the interval is a finite number
    above 0, read as a float. The skills folder is a string the filesystem can name as
    a path, absolute once a leading `~` is expanded to the home directory; it is read
    as a path and need not exist.

    `project_dir` and `user_slug` only name the person's files in a refusal; nothing of
    either is read.
    """
    path = base_path()
    if "ORCHESTRATOR_CONFIG" in os.environ and not path.exists():
        raise SystemExit(f"Config file not found: {path}")

    if path.exists():
        try:
            base = json.loads(path.read_text())
        except json.JSONDecodeError as e:
            raise SystemExit(f"Config file is not valid JSON: {path}\n{e}")
        if not isinstance(base, dict):
            raise SystemExit(f"Config file is not valid JSON: {path}\nExpected a JSON object, got {type(base).__name__}")
    else:
        base = {}

    # The base holds the machine's keys alone, and any other key in it is a
    # startup error, so no value that shapes a run can come from the base and
    # a misspelled key does not pass in silence. No refusal prints the value:
    # a misspelled credential key holds a credential.
    for key in base:
        if key == "heads":
            raise heads_refusal(path, project_dir, user_slug)
        if key == "roles":
            raise SystemExit(
                f"Invalid 'roles' in {path} (it belongs in {run_settings_file(project_dir, user_slug)} "
                f"or {scenario_settings_file(project_dir, user_slug)})"
            )
        if key in RUN_KEYS:
            raise SystemExit(
                f"Invalid '{key}' in {path} "
                f"(a value that shapes a run; it belongs in {run_settings_file(project_dir, user_slug)})"
            )
        if key not in COMMON_KEYS:
            raise SystemExit(f"Invalid '{key}' in {path} (unknown key)")

    data = {**shipped_config("common"), **base}

    thresholds = {}
    for key in USAGE_THRESHOLD_KEYS:
        threshold = data[key]
        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not math.isfinite(threshold):
            raise SystemExit(f"Invalid '{key}' in {path}: {threshold!r} (must be a finite number)")
        thresholds[key] = float(threshold)

    interval = data[USAGE_INTERVAL_KEY]
    if (
        isinstance(interval, bool)
        or not isinstance(interval, (int, float))
        or not math.isfinite(interval)
        or interval <= 0
    ):
        raise SystemExit(
            f"Invalid '{USAGE_INTERVAL_KEY}' in {path}: {interval!r} (must be a finite number above 0)"
        )

    return CommonSettings(
        hermes_instances=_validate_hermes_instances(data["hermes_instances"], path),
        telegram_bot_token=data.get("telegram_bot_token") or None,
        telegram_chat_id=data.get("telegram_chat_id") or None,
        telegram_alerts=data.get("telegram_alerts") or [],
        skills_folder=_validate_skills_folder(data["skills_folder"], path),
        usage_threshold_5h=thresholds["usage_threshold_5h"],
        usage_threshold_weekly=thresholds["usage_threshold_weekly"],
        usage_interval_seconds=float(interval),
    )
