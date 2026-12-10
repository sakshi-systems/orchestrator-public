"""Configuration loading, validation and a person's run settings semantics."""

import json
from pathlib import Path

import pytest

from orchestrator import common_settings as common_settings_module
from orchestrator.common_settings import CONFIGS_DIR, USAGE_KEYS, load_common_settings, shipped_config
from orchestrator.config import RUN_KEYS, load_config, role_runtimes
from orchestrator.roles import AgentRole
from tests.fakes import common_settings, orchestrator_config


def test_role_runtimes_gives_every_role_the_runs_runtime():
    """The effective-runtime record is keyed by the four roles, each entry naming the run's runtime."""
    assert role_runtimes("codex") == {
        role.value: {"runtime": "codex"} for role in AgentRole
    }
    assert list(role_runtimes("claude")) == [role.value for role in AgentRole]
    assert role_runtimes("claude")["planner"] == {"runtime": "claude"}


def _write_config(tmp_path, monkeypatch, extra=None):
    data = dict(extra) if extra else {}
    config_path = tmp_path / "orchestrator.json"
    config_path.write_text(json.dumps(data))
    monkeypatch.setenv("ORCHESTRATOR_CONFIG", str(config_path))
    return config_path


# ---------------------------------------------------------------------------
# the base: the state root, an absent default base and a named path
# ---------------------------------------------------------------------------


def _point_home_at(monkeypatch, home):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))


def test_absent_keys_take_their_defaults(tmp_path, monkeypatch):
    """An empty base supplies nothing, so each of the four keys takes its default."""
    _write_config(tmp_path, monkeypatch, {})
    config = load_config(None, None, {})
    common = load_common_settings()
    assert config.max_iterations == shipped_config("script")["max_iterations"]
    assert common.usage_threshold_5h == 90.0
    assert isinstance(common.usage_threshold_5h, float)
    assert common.usage_threshold_weekly == 95.0
    assert isinstance(common.usage_threshold_weekly, float)
    assert config.enable_phase_sessions is shipped_config("script")["enable_phase_sessions"]


def test_absent_keys_read_the_shipped_configs(tmp_path, monkeypatch):
    """The common settings' absent keys take the shipped common config's values, the
    script engine's the shipped script config's."""
    _write_config(tmp_path, monkeypatch, {})
    config = load_config(None, None, {})
    common = load_common_settings()
    assert config.max_iterations == shipped_config("script")["max_iterations"]
    assert common.usage_threshold_5h == shipped_config("common")["usage_threshold_5h"]
    assert common.usage_threshold_weekly == shipped_config("common")["usage_threshold_weekly"]
    assert config.enable_phase_sessions == shipped_config("script")["enable_phase_sessions"]


def test_a_config_built_from_the_shipped_file_is_the_load_with_no_file():
    """The tests' own config, built from the shipped file, equals what a load with no file returns."""
    config = load_config(None, None, {})
    assert orchestrator_config() == config
    assert config.max_iterations == 3
    assert config.enable_phase_sessions is False


def test_absent_default_base_is_no_base(tmp_path, monkeypatch):
    """With no ORCHESTRATOR_CONFIG and no file under a temporary home, the common settings take the shipped config's values."""
    home = tmp_path / "home"
    home.mkdir()
    _point_home_at(monkeypatch, home)
    monkeypatch.delenv("ORCHESTRATOR_CONFIG", raising=False)

    common = load_common_settings()

    assert common == common_settings()
    assert common.hermes_instances == {}
    assert common.telegram_bot_token is None
    assert common.telegram_chat_id is None
    assert common.telegram_alerts == []
    assert common.usage_threshold_5h == 90.0
    assert common.usage_threshold_weekly == 95.0


def test_the_shipped_common_config_holds_the_documented_values():
    """The shipped values are those of the keys table in docs/shared-services/settings.md."""
    assert shipped_config("common") == {
        "hermes_instances": {},
        "telegram_bot_token": None,
        "telegram_chat_id": None,
        "telegram_alerts": [],
        "usage_threshold_5h": 90,
        "usage_threshold_weekly": 95,
        "usage_interval_seconds": 300,
    }


def test_the_common_config_resolves_beside_its_module():
    """The shipped config lives in the package's own configs/ folder."""
    assert CONFIGS_DIR == Path(common_settings_module.__file__).parent / "configs"
    assert (CONFIGS_DIR / "common.json").is_file()


def test_a_base_key_replaces_the_shipped_key_whole(tmp_path, monkeypatch):
    """A key of the base replaces the shipped key whole, never merged into it; a key the
    base does not name keeps the shipped value."""
    tmp_configs = tmp_path / "configs"
    tmp_configs.mkdir()
    (tmp_configs / "common.json").write_text(json.dumps({
        "hermes_instances": {"shipped": {"server": "127.0.0.1", "port": 8001, "key_file": "/k/shipped"}},
        "telegram_bot_token": None,
        "telegram_chat_id": None,
        "telegram_alerts": [],
        "usage_threshold_5h": 90,
        "usage_threshold_weekly": 95,
        "usage_interval_seconds": 300,
    }))
    monkeypatch.setattr(common_settings_module, "CONFIGS_DIR", tmp_configs)
    instances = {"base": {"server": "127.0.0.1", "port": 8002, "key_file": "/k/base"}}
    _write_config(tmp_path, monkeypatch, {"hermes_instances": instances, "usage_threshold_5h": 85})

    common = load_common_settings()

    assert common.hermes_instances == instances
    assert common.usage_threshold_5h == 85.0
    assert common.usage_threshold_weekly == 95.0


def test_a_file_at_the_state_root_path_is_read(tmp_path, monkeypatch):
    """The default base is read from the temporary home's state root, resolved when load_common_settings runs."""
    home = tmp_path / "home"
    base = home / ".local" / "state" / "orchestrator" / "orchestrator.json"
    base.parent.mkdir(parents=True)
    base.write_text(json.dumps({
        "telegram_bot_token": "token",
        "telegram_chat_id": "chat",
        "hermes_instances": {"main": {"server": "127.0.0.1", "port": 8801, "key_file": "/stand/keys/main"}},
    }))
    _point_home_at(monkeypatch, home)
    monkeypatch.delenv("ORCHESTRATOR_CONFIG", raising=False)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _write_run_settings(project_dir, "alice", {"max_iterations": 6})

    common = load_common_settings(project_dir, "alice")

    assert load_config(project_dir, "alice", common.hermes_instances).max_iterations == 6
    assert common.telegram_bot_token == "token"
    assert common.telegram_chat_id == "chat"
    assert common.hermes_instances == {"main": {"server": "127.0.0.1", "port": 8801, "key_file": "/stand/keys/main"}}


def test_the_base_s_telegram_alerts_load_as_given(tmp_path, monkeypatch):
    """The base's telegram_alerts list loads as the base holds it; a base without the key gives []."""
    _write_config(tmp_path, monkeypatch, {"telegram_alerts": ["task-fail", "stop", "done"]})

    common = load_common_settings()

    assert common.telegram_alerts == ["task-fail", "stop", "done"]

    _write_config(tmp_path, monkeypatch, {})

    assert load_common_settings().telegram_alerts == []


def test_an_explicit_path_with_no_file_exits_naming_it(tmp_path, monkeypatch):
    """ORCHESTRATOR_CONFIG naming a path where no file exists exits at the start naming that path."""
    missing = tmp_path / "elsewhere" / "orchestrator.json"
    monkeypatch.setenv("ORCHESTRATOR_CONFIG", str(missing))

    with pytest.raises(SystemExit) as exc:
        load_common_settings()

    assert str(exc.value) == f"Config file not found: {missing}"


def test_a_base_that_is_a_json_array_exits_naming_its_path(tmp_path, monkeypatch):
    """A base that parses but is not a JSON object is refused naming its path."""
    base_path = tmp_path / "orchestrator.json"
    base_path.write_text("[1, 2, 3]")
    monkeypatch.setenv("ORCHESTRATOR_CONFIG", str(base_path))

    with pytest.raises(SystemExit) as exc:
        load_common_settings()

    assert str(base_path) in str(exc.value)


def test_a_base_that_is_not_valid_json_exits_naming_its_path(tmp_path, monkeypatch):
    """A base whose text does not parse is refused naming its path."""
    base_path = tmp_path / "orchestrator.json"
    base_path.write_text("{not valid json")
    monkeypatch.setenv("ORCHESTRATOR_CONFIG", str(base_path))

    with pytest.raises(SystemExit) as exc:
        load_common_settings()

    assert str(base_path) in str(exc.value)


def test_load_config_absent_roadmap_path_is_the_shipped_roadmap(tmp_path, monkeypatch):
    """Should read the shipped ROADMAP.md when the key is absent."""
    _write_config(tmp_path, monkeypatch)
    config = load_config(None, None, {})
    assert config.roadmap_path == "ROADMAP.md"


def test_load_config_roadmap_path_passes_through(tmp_path, monkeypatch):
    """Should pass an explicit relative roadmap_path value through verbatim."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _write_run_settings(project_dir, "alice", {"roadmap_path": "roadmaps/alice.md"})
    config = load_config(project_dir, "alice", {})
    assert config.roadmap_path == "roadmaps/alice.md"


def test_load_config_roadmap_path_my_is_refused(tmp_path, monkeypatch):
    """Should refuse the literal 'my', which is no roadmap of the set."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    settings_path = _write_run_settings(project_dir, "alice", {"roadmap_path": "my"})
    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})
    assert str(exc.value) == (
        f"Invalid 'roadmap_path' in {settings_path}: 'my' (must be ROADMAP.md or roadmaps/<name>.md)"
    )


@pytest.mark.parametrize(
    "value",
    [
        "",
        "ROADMAP_TESTS.md",
        "./ROADMAP_TESTS.md",
        "roadmaps/alice-tests.md",
        "roadmaps/a/b.md",
        "alice.md",
        False,
        5,
        None,
    ],
)
def test_load_config_roadmap_path_outside_the_set_is_refused(tmp_path, monkeypatch, value):
    """Should refuse a value that is no main roadmap of the set, naming it as written."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    settings_path = _write_run_settings(project_dir, "alice", {"roadmap_path": value})
    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})
    assert str(exc.value) == (
        f"Invalid 'roadmap_path' in {settings_path}: {value!r} (must be ROADMAP.md or roadmaps/<name>.md)"
    )


def test_load_config_roadmap_path_is_kept_normalized(tmp_path, monkeypatch):
    """Should accept './ROADMAP.md' and load it as 'ROADMAP.md'."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _write_run_settings(project_dir, "alice", {"roadmap_path": "./ROADMAP.md"})
    config = load_config(project_dir, "alice", {})
    assert config.roadmap_path == "ROADMAP.md"


def test_load_config_roadmap_path_absolute_raises_system_exit(tmp_path, monkeypatch):
    """Should raise SystemExit naming the offending value when roadmap_path is absolute."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _write_run_settings(project_dir, "alice", {"roadmap_path": "/etc/passwd"})
    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})
    assert "/etc/passwd" in str(exc.value)


def test_load_config_roadmap_path_dotdot_raises_system_exit(tmp_path, monkeypatch):
    """Should raise SystemExit naming the offending value when roadmap_path contains a '..' segment."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _write_run_settings(project_dir, "alice", {"roadmap_path": "../evil.md"})
    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})
    assert "../evil.md" in str(exc.value)


def _write_run_settings(project_dir, slug, data):
    """Write the person's run settings file for `slug` under the project's .ai-factory."""
    settings_dir = project_dir / ".ai-factory" / "run-settings"
    settings_dir.mkdir(parents=True, exist_ok=True)
    settings_path = settings_dir / f"{slug}.json"
    settings_path.write_text(json.dumps(data))
    return settings_path


def test_a_missing_person_s_file_gives_the_base_and_the_defaults(tmp_path, monkeypatch):
    """No run-settings file for the slug: the load equals the no-argument load."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    assert load_config(project_dir, "alice", {}) == load_config(None, None, {})


def test_the_person_s_file_wins_over_the_base_and_the_defaults(tmp_path, monkeypatch):
    """A key of the person's file replaces the default; the defaults supply the rest, and the base stays its own."""
    _write_config(tmp_path, monkeypatch, {"telegram_chat_id": "12345", "usage_threshold_5h": 91})
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _write_run_settings(project_dir, "alice", {"max_iterations": 7})

    config = load_config(project_dir, "alice", {})
    common = load_common_settings(project_dir, "alice")

    assert config.max_iterations == 7
    assert config.enable_phase_sessions is False
    assert common.telegram_chat_id == "12345"
    assert common.usage_threshold_5h == 91.0
    assert common.usage_threshold_weekly == 95.0


def test_the_person_s_file_of_another_slug_is_never_read(tmp_path, monkeypatch):
    """Only the file named by the slug handed to load_config is read; another person's file never enters."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _write_run_settings(project_dir, "bob", {"max_iterations": 9})

    config = load_config(project_dir, "alice", {})

    assert config.max_iterations == 3


def test_a_one_key_person_s_file_leaves_the_rest_at_their_defaults(tmp_path, monkeypatch):
    """A one-key person's file loads and every key it omits takes its default."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _write_run_settings(project_dir, "alice", {"max_iterations": 9})

    config = load_config(project_dir, "alice", {})

    assert config.max_iterations == 9
    assert config.enable_phase_sessions is False


def test_the_person_s_file_roadmap_path_absolute_raises_system_exit(tmp_path, monkeypatch):
    """Should raise SystemExit naming the offending value when the person's roadmap_path is absolute."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _write_run_settings(project_dir, "alice", {"roadmap_path": "/abs"})

    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})
    assert "/abs" in str(exc.value)


def test_the_person_s_file_roadmap_path_dotdot_raises_system_exit(tmp_path, monkeypatch):
    """Should raise SystemExit naming the offending value when the person's roadmap_path contains '..'."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _write_run_settings(project_dir, "alice", {"roadmap_path": "../x"})

    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})
    assert "../x" in str(exc.value)


def test_a_person_s_file_that_is_not_valid_json_exits_naming_it(tmp_path, monkeypatch):
    """Should raise SystemExit naming the person's file when its JSON is malformed."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    settings_path = _write_run_settings(project_dir, "alice", {})
    settings_path.write_text("{not valid json")

    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})
    assert str(settings_path) in str(exc.value)


def test_a_person_s_file_that_is_not_an_object_exits_naming_it(tmp_path, monkeypatch):
    """Should raise SystemExit naming the person's file when its JSON parses but isn't an object."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    settings_path = _write_run_settings(project_dir, "alice", {})
    settings_path.write_text("[1, 2, 3]")

    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})
    assert str(settings_path) in str(exc.value)


# ---------------------------------------------------------------------------
# the person's file: what it may hold and what it refuses
# ---------------------------------------------------------------------------


def test_run_keys_is_the_list_of_keys_a_person_s_file_holds():
    """RUN_KEYS names every value that shapes a run, once, in the configuration's own order."""
    assert RUN_KEYS == (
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


def _over_shipped(key, block):
    """The agent block a person's `block` gives once it lies over the shipped one."""
    return {role: {**entry, **block.get(role, {})} for role, entry in shipped_config("script")[key].items()}


def test_every_run_key_is_accepted_from_the_person_s_file(tmp_path, monkeypatch):
    """One person's file holding all of RUN_KEYS loads, and each value lands on the run;
    the thresholds the base holds land on the common settings."""
    _write_config(tmp_path, monkeypatch, {"usage_threshold_5h": 81, "usage_threshold_weekly": 86})
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    settings = {
        "max_iterations": 5,
        "plan_review_iterations": 2,
        "planning": False,
        "enable_phase_sessions": True,
        "roadmap_path": "roadmaps/alice.md",
        "runtime": "codex",
        "roles": {"planner": {"runtime": "codex"}},
        "claude_agents": {"planner": {"model": "m1", "effort": "high"}},
        "codex_agents": {"implementer": {"model": "m2", "effort": "low"}},
    }
    assert set(settings) == set(RUN_KEYS)
    _write_run_settings(project_dir, "alice", settings)

    config = load_config(project_dir, "alice", {})

    assert config.max_iterations == 5
    assert config.plan_review_iterations == 2
    assert config.planning is False
    common = load_common_settings(project_dir, "alice")
    assert common.usage_threshold_5h == 81.0
    assert common.usage_threshold_weekly == 86.0
    assert config.enable_phase_sessions is True
    assert config.roadmap_path == "roadmaps/alice.md"
    assert config.runtime == "codex"
    assert config.roles == {"planner": {"runtime": "codex"}}
    assert config.claude_agents == _over_shipped("claude_agents", settings["claude_agents"])
    assert config.codex_agents == _over_shipped("codex_agents", settings["codex_agents"])


def test_heads_in_the_person_s_file_exits_naming_the_scenario_engine_s_file(tmp_path, monkeypatch):
    """A `heads` key in the person's file exits naming that file and the scenario engine's file."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    heads = {"builder": {"repository": str(tmp_path / "repo"), "owner": "alice", "folder": "01"}}
    person_path = _write_run_settings(project_dir, "alice", {"heads": heads})

    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})

    scenario_file = project_dir / ".ai-factory" / "scenario-settings" / "alice.json"
    assert str(exc.value) == (
        f"Invalid 'heads' in {person_path} "
        f"(a head is a role of the scenario engine; it belongs in 'roles' of {scenario_file})"
    )


def test_heads_in_the_base_exits_naming_the_scenario_engine_s_file(tmp_path, monkeypatch):
    """A `heads` key in the base exits naming the base and the scenario engine's file."""
    base_path = _write_config(tmp_path, monkeypatch, {"heads": {}})
    project_dir = tmp_path / "project"
    project_dir.mkdir()

    with pytest.raises(SystemExit) as exc:
        load_common_settings(project_dir, "alice")

    scenario_file = project_dir / ".ai-factory" / "scenario-settings" / "alice.json"
    assert str(exc.value) == (
        f"Invalid 'heads' in {base_path} "
        f"(a head is a role of the scenario engine; it belongs in 'roles' of {scenario_file})"
    )


def test_an_unknown_key_in_the_person_s_file_is_refused_naming_file_and_key(tmp_path, monkeypatch):
    """A note key the run does not know exits at the start naming the person's file and the key."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    person_path = _write_run_settings(project_dir, "alice", {"notes": "keep the base tidy"})

    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})

    message = str(exc.value)
    assert message == f"Invalid 'notes' in {person_path} (unknown key)"
    assert "keep the base tidy" not in message


def test_a_misspelled_credential_key_is_refused_without_printing_its_value(tmp_path, monkeypatch):
    """A misspelled credential key takes the unknown-key refusal; the token never prints."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    token = "1234567890:AAF-a-secret-token"
    person_path = _write_run_settings(project_dir, "alice", {"telegram_bot_tokn": token})

    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})

    message = str(exc.value)
    assert message == f"Invalid 'telegram_bot_tokn' in {person_path} (unknown key)"
    assert token not in message


@pytest.mark.parametrize(
    "key, reason",
    [
        ("telegram_bot_token", "the machine's credentials, which the base file holds"),
        ("telegram_chat_id", "the machine's credentials, which the base file holds"),
        ("telegram_alerts", "the machine's list of event types, which the base file holds"),
    ],
)
def test_the_person_s_file_refuses_the_telegram_credentials(tmp_path, monkeypatch, key, reason):
    """The machine's notification keys never enter a committed file; the refusal names file and key."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    person_path = _write_run_settings(project_dir, "alice", {key: "secret"})

    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})

    message = str(exc.value)
    assert message == f"Invalid '{key}' in {person_path} ({reason})"
    assert "secret" not in message


@pytest.mark.parametrize("key", USAGE_KEYS)
def test_the_person_s_file_refuses_a_usage_key_naming_the_base(tmp_path, monkeypatch, key):
    """A usage key, a threshold or the interval, is the machine's: the person's file
    holding one exits naming the file, the key and the base, never printing the value."""
    base_path = _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    person_path = _write_run_settings(project_dir, "alice", {key: "secret"})

    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})

    message = str(exc.value)
    assert message == f"Invalid '{key}' in {person_path} (it belongs in {base_path})"
    assert "secret" not in message


def test_task_reviewer_in_the_person_s_file_keeps_its_retirement_message(tmp_path, monkeypatch):
    """task_reviewer keeps its retirement message naming the person's file, before the unknown-key refusal."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    person_path = _write_run_settings(project_dir, "alice", {"notes": "x", "task_reviewer": "run"})

    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})

    assert str(exc.value) == (
        f"Invalid 'task_reviewer' in {person_path}: "
        "the setting is retired; name who reviews a task as the runtime of 'roles.code_reviewer'"
    )


def test_a_legacy_project_config_file_exits_naming_itself_and_the_person_s_file(tmp_path, monkeypatch):
    """A .ai-factory/orchestrator.json is a startup error naming itself and the person's file; never read."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    legacy_path = project_dir / ".ai-factory" / "orchestrator.json"
    legacy_path.parent.mkdir(parents=True, exist_ok=True)
    legacy_path.write_text("{not even json")
    _write_run_settings(project_dir, "alice", {"notes": "x"})

    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})

    assert str(exc.value) == (
        f"Config file is no longer read: {legacy_path}\n"
        f"Move its values into {project_dir / '.ai-factory' / 'run-settings' / 'alice.json'} and delete it."
    )


def test_a_legacy_project_config_file_exits_even_where_no_slug_is_known(tmp_path, monkeypatch):
    """Without a slug the same exit names the run-settings path in its general form."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    legacy_path = project_dir / ".ai-factory" / "orchestrator.json"
    legacy_path.parent.mkdir(parents=True, exist_ok=True)
    legacy_path.write_text("{}")

    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, None, {})

    assert str(exc.value) == (
        f"Config file is no longer read: {legacy_path}\n"
        f"Move its values into {project_dir / '.ai-factory' / 'run-settings' / '<slug>.json'} and delete it."
    )


# ---------------------------------------------------------------------------
# the base: it refuses what shapes a run and holds the machine's keys alone
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("key", RUN_KEYS)
def test_a_run_key_in_the_base_exits_naming_the_key_the_base_and_the_person_s_file(
    tmp_path, monkeypatch, key,
):
    """Each key that shapes a run, found in the base, is a startup error naming the key,
    the base's path and the person's file the key belongs in; `roles`, which both
    engines' files hold, names both files."""
    base_path = _write_config(tmp_path, monkeypatch, {key: 1})
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    person_file = project_dir / ".ai-factory" / "run-settings" / "alice.json"
    scenario_file = project_dir / ".ai-factory" / "scenario-settings" / "alice.json"

    with pytest.raises(SystemExit) as exc:
        load_common_settings(project_dir, "alice")

    if key == "roles":
        expected = f"Invalid 'roles' in {base_path} (it belongs in {person_file} or {scenario_file})"
    else:
        expected = (
            f"Invalid '{key}' in {base_path} "
            f"(a value that shapes a run; it belongs in {person_file})"
        )
    assert str(exc.value) == expected


def test_a_run_key_in_the_base_exits_where_no_project_is_known(tmp_path, monkeypatch):
    """Without a project directory the same exit names the person's file in its
    project-relative form, `<slug>` standing in for the slug."""
    base_path = _write_config(tmp_path, monkeypatch, {"runtime": "codex"})

    with pytest.raises(SystemExit) as exc:
        load_common_settings()

    assert str(exc.value) == (
        f"Invalid 'runtime' in {base_path} "
        "(a value that shapes a run; it belongs in .ai-factory/run-settings/<slug>.json)"
    )


def test_a_run_key_in_the_base_exits_even_where_the_person_s_file_supplies_the_key(
    tmp_path, monkeypatch,
):
    """The base's refusal is a startup error: a valid value in the person's file
    does not let the base keep the key."""
    base_path = _write_config(tmp_path, monkeypatch, {"max_iterations": 0})
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    person_file = _write_run_settings(project_dir, "alice", {"max_iterations": 5})

    with pytest.raises(SystemExit) as exc:
        load_common_settings(project_dir, "alice")

    message = str(exc.value)
    assert message == (
        f"Invalid 'max_iterations' in {base_path} "
        f"(a value that shapes a run; it belongs in {person_file})"
    )


def test_a_base_key_that_no_settings_file_holds_exits_naming_the_key_and_the_base(tmp_path, monkeypatch):
    """A misspelled key is a startup error naming the key and the base, and never its
    value, which may be a credential."""
    base_path = _write_config(tmp_path, monkeypatch, {"telegram_chatid": "-1001234567890"})

    with pytest.raises(SystemExit) as exc:
        load_common_settings()

    message = str(exc.value)
    assert message == f"Invalid 'telegram_chatid' in {base_path} (unknown key)"
    assert "-1001234567890" not in message


# ---------------------------------------------------------------------------
# runtime: strict selector, validated on the merged value
# ---------------------------------------------------------------------------


def test_load_config_runtime_absent_defaults_to_claude(tmp_path, monkeypatch):
    """Should default runtime to 'claude' when neither the base nor the person's file names it."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _write_run_settings(project_dir, "alice", {"max_iterations": 4})

    assert load_config(None, None, {}).runtime == shipped_config("script")["runtime"]
    assert load_config(project_dir, "alice", {}).runtime == shipped_config("script")["runtime"]


@pytest.mark.parametrize("person", ["claude", "codex"])
def test_load_config_runtime_from_the_person_s_file_loads(tmp_path, monkeypatch, person):
    """Should load the runtime the person's file names, both selectors alike."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _write_run_settings(project_dir, "alice", {"runtime": person})

    assert load_config(project_dir, "alice", {}).runtime == person


@pytest.mark.parametrize("value", ["", None, 1, True, ["claude"], {"x": 1}, "Claude", " claude", "gpt"])
def test_load_config_runtime_invalid_raises_system_exit(tmp_path, monkeypatch, value):
    """Should raise SystemExit naming the key and the offending value for anything but 'claude'/'codex'."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _write_run_settings(project_dir, "alice", {"runtime": value})
    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})
    assert "runtime" in str(exc.value)
    assert repr(value) in str(exc.value)


@pytest.fixture(params=["claude_agents", "codex_agents"])
def agent_key(request):
    return request.param


@pytest.fixture(params=[role.value for role in AgentRole])
def agent_role(request):
    return request.param


def test_load_config_absent_agent_blocks_are_the_shipped_ones(tmp_path, monkeypatch):
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    shipped = shipped_config("script")
    for config in (load_config(None, None, {}), load_config(project_dir, "alice", {})):
        assert config.claude_agents == shipped["claude_agents"]
        assert config.codex_agents == shipped["codex_agents"]

    _write_run_settings(project_dir, "alice", {"max_iterations": 4})
    config = load_config(project_dir, "alice", {})
    assert config.claude_agents == shipped["claude_agents"]
    assert config.codex_agents == shipped["codex_agents"]


def test_configs_built_from_the_shipped_file_do_not_share_agent_blocks():
    first = orchestrator_config()
    second = orchestrator_config()
    role = AgentRole.IMPLEMENTER.value
    first.claude_agents[role]["model"] = "custom-claude"
    first.codex_agents[role] = {"model": "custom-codex"}
    assert second.claude_agents == shipped_config("script")["claude_agents"]
    assert second.codex_agents == shipped_config("script")["codex_agents"]


@pytest.mark.parametrize("settings", [
    {},
    {"model": " custom-model "},
    {"effort": "custom-effort"},
    {"model": "future-model", "effort": "future-effort"},
    {"model": " ", "effort": "\t"},
])
def test_load_config_agent_settings_pass_through(tmp_path, monkeypatch, agent_key, agent_role, settings):
    block = {agent_role: settings}
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    _write_run_settings(project_dir, "alice", {agent_key: block})
    assert getattr(load_config(project_dir, "alice", {}), agent_key) == _over_shipped(agent_key, block)


def test_load_config_preserves_both_agent_blocks(tmp_path, monkeypatch):
    claude = {role.value: {"model": f"claude-{role.value}"} for role in AgentRole}
    codex = {role.value: {"effort": f"codex-{role.value}"} for role in AgentRole}
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    _write_run_settings(project_dir, "alice", {"claude_agents": claude, "codex_agents": codex})
    config = load_config(project_dir, "alice", {})
    assert config.claude_agents == _over_shipped("claude_agents", claude)
    assert config.codex_agents == _over_shipped("codex_agents", codex)


def _assert_invalid_agent_block(tmp_path, monkeypatch, agent_key, block, value, role=None, field=None):
    # Select the other runtime to ensure unused blocks are still validated.
    runtime = "codex" if agent_key == "claude_agents" else "claude"
    base_path = _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    supplying_path = _write_run_settings(project_dir, "alice", {"runtime": runtime, agent_key: block})

    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})
    message = str(exc.value)
    assert agent_key in message
    assert repr(value) in message
    assert str(supplying_path) in message
    assert str(base_path) not in message
    if role is not None:
        assert repr(role) in message
    if field is not None:
        assert repr(field) in message


@pytest.mark.parametrize("value", [None, [], ["model"], "", "scalar", 0, 1.5, True, False])
def test_load_config_rejects_non_object_agent_blocks(tmp_path, monkeypatch, agent_key, value):
    _assert_invalid_agent_block(tmp_path, monkeypatch, agent_key, value, value)


@pytest.mark.parametrize("value", [None, [], ["model"], "", "scalar", 0, 1.5, True, False])
def test_load_config_rejects_non_object_roles(tmp_path, monkeypatch, agent_key, agent_role, value):
    _assert_invalid_agent_block(
        tmp_path, monkeypatch, agent_key, {agent_role: value}, value, role=agent_role,
    )


def test_load_config_rejects_unknown_roles(tmp_path, monkeypatch, agent_key):
    role = "unknown_role"
    settings = {"model": "custom"}
    _assert_invalid_agent_block(
        tmp_path, monkeypatch, agent_key, {role: settings}, settings, role=role,
    )


def test_load_config_rejects_unknown_role_fields(tmp_path, monkeypatch, agent_key, agent_role):
    settings = {"model": "custom", "effort": "high", "modle": "typo"}
    _assert_invalid_agent_block(
        tmp_path, monkeypatch, agent_key, {agent_role: settings}, "typo",
        role=agent_role, field="modle",
    )


@pytest.mark.parametrize("field", ["model", "effort"])
@pytest.mark.parametrize("value", ["", None, [], ["high"], {}, {"name": "high"}, 0, 1.5, True, False])
def test_load_config_rejects_empty_or_non_string_agent_fields(
    tmp_path, monkeypatch, agent_key, agent_role, field, value,
):
    _assert_invalid_agent_block(
        tmp_path, monkeypatch, agent_key, {agent_role: {field: value}}, value,
        role=agent_role, field=field,
    )


@pytest.mark.parametrize("given", [{}, {AgentRole.IMPLEMENTER.value: {"effort": "person-effort"}}])
def test_the_person_s_agent_block_lies_over_the_shipped_one(tmp_path, monkeypatch, agent_key, given):
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    _write_run_settings(project_dir, "alice", {agent_key: given})

    assert getattr(load_config(project_dir, "alice", {}), agent_key) == _over_shipped(agent_key, given)


def test_the_agent_blocks_merge_by_role_and_by_field(tmp_path, monkeypatch):
    """A role the file leaves out keeps its shipped entry, a role holding one field keeps
    the shipped value of the other, and the roles stay in the shipped order."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    _write_run_settings(project_dir, "alice", {
        "claude_agents": {"implementer": {"model": "x"}},
        "codex_agents": {},
    })
    shipped = shipped_config("script")

    config = load_config(project_dir, "alice", {})

    assert config.claude_agents == {
        "planner": {"model": "opus", "effort": "high"},
        "plan_reviewer": {"model": "opus", "effort": "high"},
        "implementer": {"model": "x", "effort": "high"},
        "code_reviewer": {"model": "opus", "effort": "high"},
    }
    assert config.codex_agents == shipped["codex_agents"]
    assert list(config.claude_agents) == list(shipped["claude_agents"])
    assert list(config.codex_agents) == list(shipped["codex_agents"])


def test_a_key_of_the_person_s_file_replaces_the_shipped_key_whole(tmp_path, monkeypatch):
    """Outside the agent blocks a key is never merged into the shipped one."""
    tmp_configs = tmp_path / "configs"
    tmp_configs.mkdir()
    shipped = {**shipped_config("script"), "roles": {"planner": {"runtime": "codex"}}}
    (tmp_configs / "script.json").write_text(json.dumps(shipped))
    monkeypatch.setattr(common_settings_module, "CONFIGS_DIR", tmp_configs)
    project_dir = tmp_path / "project"
    roles = {"implementer": {"runtime": "codex"}}
    _write_run_settings(project_dir, "alice", {"roles": roles})

    assert load_config(project_dir, "alice", {}).roles == roles


def test_the_script_config_resolves_beside_its_module_with_the_documented_values():
    """The shipped values are those of the tables in docs/script-engine/settings.md."""
    assert (CONFIGS_DIR / "script.json").is_file()
    claude = {"model": "opus", "effort": "high"}
    codex = {"model": "gpt-6.1-sol", "effort": "high"}
    assert shipped_config("script") == {
        "roadmap_path": "ROADMAP.md",
        "runtime": "claude",
        "roles": {},
        "max_iterations": 3,
        "plan_review_iterations": 3,
        "planning": True,
        "enable_phase_sessions": False,
        "claude_agents": {
            "planner": claude,
            "plan_reviewer": claude,
            "implementer": {"model": "sonnet", "effort": "high"},
            "code_reviewer": claude,
        },
        "codex_agents": {role.value: codex for role in AgentRole},
    }


def test_the_scenario_config_resolves_beside_its_module_with_the_documented_values():
    """The shipped values are those of the tables in docs/scenario-engine/settings.md."""
    assert (CONFIGS_DIR / "scenario.json").is_file()
    opus = {"runtime": "claude", "model": "opus", "effort": "high"}
    assert shipped_config("scenario") == {
        "roles": {
            "planner": opus,
            "plan-reviewer": opus,
            "implementer": {"runtime": "claude", "model": "sonnet", "effort": "high"},
            "code-reviewer": opus,
        },
    }


# ---------------------------------------------------------------------------
# roles: a role names another local runtime
# ---------------------------------------------------------------------------

_ALL_ROLES = {role.value: {"runtime": "codex"} for role in AgentRole}


def test_load_config_absent_roles_is_empty(tmp_path, monkeypatch):
    """The shipped config names no role, so every role takes the run's runtime."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    _write_run_settings(project_dir, "alice", {"max_iterations": 4})
    config = load_config(project_dir, "alice", {})
    assert config.roles == {}
    assert role_runtimes(config.runtime, config.roles) == {
        role.value: {"runtime": "claude"} for role in AgentRole
    }


@pytest.mark.parametrize("roles", [
    {"implementer": {"runtime": "codex"}},
    {"code_reviewer": {"runtime": "codex"}, "planner": {"runtime": "claude"}},
    dict(_ALL_ROLES),
    {},
])
def test_load_config_roles_pass_through(tmp_path, monkeypatch, roles):
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    _write_run_settings(project_dir, "alice", {"roles": roles})

    assert load_config(project_dir, "alice", {}).roles == roles


def test_role_runtimes_reads_roles_over_the_default():
    roles = {"implementer": {"runtime": "codex"}, "code_reviewer": {"runtime": "claude"}}

    assert role_runtimes("claude", roles) == {
        "planner": {"runtime": "claude"},
        "plan_reviewer": {"runtime": "claude"},
        "implementer": {"runtime": "codex"},
        "code_reviewer": {"runtime": "claude"},
    }
    assert role_runtimes("codex", roles)["planner"] == {"runtime": "codex"}
    assert role_runtimes("codex", roles)["implementer"] == {"runtime": "codex"}


# ---------------------------------------------------------------------------
# A head as a role's runtime

_HEAD_ENTRY = {"runtime": "head", "head": {
    "repository": "/repos/the-project", "owner": "max", "folder": "r-d",
}}


@pytest.mark.parametrize("role", ["planner", "plan_reviewer", "implementer", "code_reviewer"])
def test_load_config_accepts_a_head_for_every_role_a_head_takes(tmp_path, monkeypatch, role):
    roles = {role: {"runtime": "head", "head": dict(_HEAD_ENTRY["head"])}}
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    _write_run_settings(project_dir, "alice", {"roles": roles})

    config = load_config(project_dir, "alice", {})

    assert config.roles == roles
    assert role_runtimes("claude", config.roles)[role] == roles[role]


@pytest.mark.parametrize("head", [
    {"repository": "/repos/p", "owner": "max"},  # a missing field
    {"repository": "/repos/p", "owner": "max", "folder": "r-d", "extra": 1},  # an extra field
    {"repository": "", "owner": "max", "folder": "r-d"},  # an empty field
    {"repository": "repos/p", "owner": "max", "folder": "r-d"},  # a relative repository
    {"repository": "/repos/p", "owner": "..", "folder": "r-d"},
    {"repository": "/repos/p", "owner": "", "folder": "r-d"},
    {"repository": "/repos/p", "owner": "a/b", "folder": "r-d"},
    {"repository": "/repos/p", "owner": "max\x00", "folder": "r-d"},
    {"repository": "/repos/p", "owner": "max", "folder": "."},
    {"repository": "/repos/p\x00", "owner": "max", "folder": "r-d"},  # a NUL in the repository
    {"repository": "/repos/p\ud800", "owner": "max", "folder": "r-d"},  # not encodable
])
def test_load_config_refuses_a_defective_head_address(tmp_path, monkeypatch, head):
    _assert_invalid_roles(
        tmp_path, monkeypatch,
        {"planner": {"runtime": "head", "head": head}}, field="head",
    )


def test_a_repository_that_is_not_path_text_is_refused_with_its_own_wording(tmp_path, monkeypatch):
    message = _assert_invalid_roles(
        tmp_path, monkeypatch,
        {"planner": {"runtime": "head", "head": dict(_HEAD_ENTRY["head"], repository="/repos/p\x00")}},
        role="planner", field="head",
    )
    assert "repository must be a path the filesystem can name" in message


def test_is_path_text_answers_for_an_ordinary_path_a_nul_and_a_surrogate():
    from orchestrator.locator import is_path_text

    assert is_path_text("/repos/the-project")
    assert not is_path_text("/repos/p\x00")
    assert not is_path_text("/repos/p\ud800")


def test_a_head_entry_holding_unknown_fields_is_refused(tmp_path, monkeypatch):
    _assert_invalid_roles(
        tmp_path, monkeypatch,
        {"planner": {"runtime": "head", "head": dict(_HEAD_ENTRY["head"]), "instance": "main"}},
        field="instance",
    )


def test_the_person_s_head_role_loads(tmp_path, monkeypatch):
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    replacement = {"planner": {"runtime": "head", "head": dict(_HEAD_ENTRY["head"])}}
    _write_run_settings(project_dir, "alice", {"roles": replacement})

    assert load_config(project_dir, "alice", {}).roles == replacement


def _assert_invalid_roles(tmp_path, monkeypatch, roles, value=..., role=None, field=None, wording=None):
    base_path = _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    supplying_path = _write_run_settings(project_dir, "alice", {"roles": roles})

    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})
    message = str(exc.value)
    assert "roles" in message
    if value is not ...:
        assert repr(value) in message
    assert str(supplying_path) in message
    assert str(base_path) not in message
    if role is not None:
        assert repr(role) in message
    if field is not None:
        assert repr(field) in message
    if wording is not None:
        assert wording in message
    return message


@pytest.mark.parametrize("value", [None, [], ["runtime"], "", "scalar", 0, 1.5, True, False])
def test_load_config_rejects_non_object_roles_key(tmp_path, monkeypatch, value):
    _assert_invalid_roles(tmp_path, monkeypatch, value, value)


@pytest.mark.parametrize("value", [None, [], ["runtime"], "", "scalar", 0, 1.5, True, False])
def test_load_config_rejects_non_object_role_values(tmp_path, monkeypatch, agent_role, value):
    _assert_invalid_roles(tmp_path, monkeypatch, {agent_role: value}, value, role=agent_role)


def test_load_config_rejects_unknown_role_names(tmp_path, monkeypatch):
    _assert_invalid_roles(
        tmp_path, monkeypatch,
        {"planner_reviewer": {"runtime": "claude"}}, {"runtime": "claude"}, role="planner_reviewer",
    )


@pytest.mark.parametrize("entry", [{}, {"runtime": None}, {"runtime": 1}, {"runtime": ""}])
def test_load_config_rejects_missing_or_non_string_runtimes(tmp_path, monkeypatch, agent_role, entry):
    runtime = entry.get("runtime")
    _assert_invalid_roles(
        tmp_path, monkeypatch, {agent_role: entry}, runtime, role=agent_role, field="runtime",
    )


@pytest.mark.parametrize("runtime", ["gpt", "CLAUDE", " claude", "claude/codex"])
def test_load_config_rejects_unknown_runtimes(tmp_path, monkeypatch, agent_role, runtime):
    _assert_invalid_roles(
        tmp_path, monkeypatch,
        {agent_role: {"runtime": runtime}}, runtime, role=agent_role, field="runtime",
    )


@pytest.mark.parametrize("entry", [
    {"runtime": "claude", "effort": "high"},
    {"runtime": "codex", "instance": "main"},
    {"instance": "main"},
])
def test_load_config_rejects_fields_other_than_runtime(tmp_path, monkeypatch, agent_role, entry):
    name = next(key for key in entry if key != "runtime")
    _assert_invalid_roles(
        tmp_path, monkeypatch,
        {agent_role: entry}, entry[name], role=agent_role, field=name,
    )


def test_load_config_accepts_hermes_for_the_implementer(tmp_path, monkeypatch):
    """The implementer names him like any other role; whether the project's .ai-factory
    can hold his branch is the composition root's startup check, not the file's."""
    roles = {"implementer": {"runtime": "hermes", "instance": "main"}}
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    _write_run_settings(project_dir, "alice", {"roles": roles})

    config = load_config(project_dir, "alice", _INSTANCES)
    assert config.roles == roles
    assert role_runtimes("claude", config.roles)["implementer"] == {"runtime": "hermes", "instance": "main"}


# ---------------------------------------------------------------------------
# hermes_instances: the machine's map of the instances a role can name
# ---------------------------------------------------------------------------

_INSTANCES = {
    "main": {"server": "127.0.0.1", "port": 8801, "key_file": "/stand/keys/main"},
    "second": {"server": "localhost", "port": 8802, "key_file": "/stand/keys/second"},
}


def test_load_common_settings_absent_hermes_instances_is_empty(tmp_path, monkeypatch):
    _write_config(tmp_path, monkeypatch)

    assert load_common_settings().hermes_instances == {}


def test_load_common_settings_hermes_instances_pass_through(tmp_path, monkeypatch):
    _write_config(tmp_path, monkeypatch, {"hermes_instances": _INSTANCES})

    assert load_common_settings().hermes_instances == _INSTANCES


def test_the_person_s_file_carrying_hermes_instances_is_refused(tmp_path, monkeypatch):
    """The person's file never carries the instance map; the refusal names it, the key and the base."""
    base_path = _write_config(tmp_path, monkeypatch, {"hermes_instances": _INSTANCES})
    project_dir = tmp_path / "project"
    value = {"intruder": dict(_INSTANCES["main"])}
    person_path = _write_run_settings(project_dir, "alice", {"hermes_instances": value})

    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})

    message = str(exc.value)
    assert message == (
        f"Invalid 'hermes_instances' in {person_path} "
        "(the base file alone holds the instance map)"
    )
    assert "intruder" not in message
    assert str(base_path) not in message


@pytest.mark.parametrize("instances", [
    None, [], ["main"], "", "scalar", 0, True,
    {"": dict(_INSTANCES["main"])},
    {"main": None}, {"main": []}, {"main": "127.0.0.1"},
    {"main": {}}, {"main": {"server": "127.0.0.1", "port": 8801}},
    {"main": {"server": "127.0.0.1", "port": 8801, "key_file": "/k", "extra": 1}},
    {"main": {"server": "", "port": 8801, "key_file": "/k"}},
    {"main": {"server": "127.0.0.1", "port": 8801, "key_file": ""}},
    {"main": {"server": 1, "port": 8801, "key_file": "/k"}},
    {"main": {"server": "127.0.0.1", "port": 8801, "key_file": 5}},
    {"main": {"server": "127.0.0.1", "port": True, "key_file": "/k"}},
    {"main": {"server": "127.0.0.1", "port": 0, "key_file": "/k"}},
    {"main": {"server": "127.0.0.1", "port": 65536, "key_file": "/k"}},
    {"main": {"server": "127.0.0.1", "port": 1.5, "key_file": "/k"}},
    {"main": {"server": "127.0.0.1", "port": "8801", "key_file": "/k"}},
])
def test_load_common_settings_rejects_malformed_instance_maps(tmp_path, monkeypatch, instances):
    _write_config(tmp_path, monkeypatch, {"hermes_instances": instances})

    with pytest.raises(SystemExit) as exc:
        load_common_settings()

    assert "hermes_instances" in str(exc.value)


def test_instance_map_errors_name_the_value_and_the_file(tmp_path, monkeypatch):
    path = _write_config(tmp_path, monkeypatch, {
        "hermes_instances": {"main": {"server": "s", "port": 0, "key_file": "/k"}},
    })

    with pytest.raises(SystemExit) as exc:
        load_common_settings()

    message = str(exc.value)
    assert "hermes_instances" in message
    assert "'main'" in message and "'port'" in message and "0" in message
    assert str(path) in message


@pytest.mark.parametrize("port", [1, 65535])
def test_load_common_settings_accepts_the_port_bounds(tmp_path, monkeypatch, port):
    _write_config(tmp_path, monkeypatch, {"hermes_instances": {"main": {"server": "s", "port": port, "key_file": "/k"}}})

    assert load_common_settings().hermes_instances["main"]["port"] == port


# ---------------------------------------------------------------------------
# roles on Hermes
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("agent_role", ["planner", "plan_reviewer", "implementer", "code_reviewer"])
def test_load_config_accepts_hermes_for_every_role(tmp_path, monkeypatch, agent_role):
    roles = {agent_role: {"runtime": "hermes", "instance": "main"}}
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    _write_run_settings(project_dir, "alice", {"roles": roles})

    config = load_config(project_dir, "alice", _INSTANCES)
    assert config.roles == roles
    assert role_runtimes("claude", config.roles)[agent_role] == {"runtime": "hermes", "instance": "main"}


@pytest.mark.parametrize("entry", [
    {"runtime": "hermes"},
    {"runtime": "hermes", "instance": None},
    {"runtime": "hermes", "instance": 5},
    {"runtime": "hermes", "instance": ""},
])
def test_load_config_rejects_hermes_without_a_usable_instance(tmp_path, monkeypatch, entry):
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    _write_run_settings(project_dir, "alice", {"roles": {"planner": entry}})

    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", _INSTANCES)

    message = str(exc.value)
    assert "roles" in message and "'planner'" in message and "instance" in message


def test_load_config_rejects_an_instance_the_map_does_not_hold(tmp_path, monkeypatch):
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    _write_run_settings(
        project_dir, "alice", {"roles": {"planner": {"runtime": "hermes", "instance": "elsewhere"}}},
    )

    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", _INSTANCES)

    message = str(exc.value)
    assert "'planner'" in message
    assert "'elsewhere'" in message
    assert "hermes_instances" in message


def test_the_person_s_file_may_name_a_hermes_instance_the_base_holds(tmp_path, monkeypatch):
    """A person's run settings may name a Hermes instance for a role; the base holds the map."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    roles = {"planner": {"runtime": "hermes", "instance": "main"}}
    _write_run_settings(project_dir, "alice", {"roles": roles})

    assert load_config(project_dir, "alice", _INSTANCES).roles == roles


def test_the_person_s_file_refuses_an_instance_the_base_does_not_hold(tmp_path, monkeypatch):
    base_path = _write_config(tmp_path, monkeypatch, {"hermes_instances": {"main": dict(_INSTANCES["main"])}})
    project_dir = tmp_path / "project"
    person_path = _write_run_settings(
        project_dir, "alice", {"roles": {"planner": {"runtime": "hermes", "instance": "intruder"}}},
    )

    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {"main": dict(_INSTANCES["main"])})

    message = str(exc.value)
    assert "'planner'" in message and "'intruder'" in message
    assert "hermes_instances" in message
    assert str(person_path) in message
    assert str(base_path) not in message


@pytest.mark.parametrize("entry", [
    {"runtime": "hermes", "instance": "main", "effort": "high"},
    {"runtime": "hermes", "instance": "main", "model": "x"},
])
def test_load_config_rejects_any_other_key_of_a_hermes_value(tmp_path, monkeypatch, entry):
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    _write_run_settings(project_dir, "alice", {"roles": {"planner": entry}})

    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", _INSTANCES)

    message = str(exc.value)
    assert "unknown field" in message


@pytest.mark.parametrize("runtime", ["claude", "codex"])
def test_load_config_rejects_instance_in_a_local_runtime_value(tmp_path, monkeypatch, runtime):
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    _write_run_settings(project_dir, "alice", {"roles": {"planner": {"runtime": runtime, "instance": "main"}}})

    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})

    assert "unknown field" in str(exc.value)


# ---------------------------------------------------------------------------
# diagnostics name the file that supplies the effective value
# ---------------------------------------------------------------------------

PERSON_SUPPLIES_CASES = [
    ("roadmap_path", {"roadmap_path": "../x"}, "../x"),
    ("runtime", {"runtime": "gpt"}, "gpt"),
    ("max_iterations", {"max_iterations": 0}, 0),
    ("plan_review_iterations", {"plan_review_iterations": "two"}, "two"),
]


@pytest.mark.parametrize("key,person_data,value", PERSON_SUPPLIES_CASES)
def test_load_config_diagnostic_names_the_person_s_file_when_it_supplies(
    tmp_path, monkeypatch, key, person_data, value
):
    """Should name the person's file — the only file a run key can come from — when it holds the bad key."""
    base_path = _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    person_path = _write_run_settings(project_dir, "alice", person_data)

    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})

    message = str(exc.value)
    assert key in message
    assert repr(value) in message
    assert str(person_path) in message
    assert str(base_path) not in message


# ---------------------------------------------------------------------------
# max_iterations: positive at startup
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("value", [0, -1, -10])
def test_load_config_max_iterations_non_positive_raises_system_exit(tmp_path, monkeypatch, value):
    """Should raise SystemExit naming key, value and requirement when max_iterations is below 1."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _write_run_settings(project_dir, "alice", {"max_iterations": value})
    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})
    message = str(exc.value)
    assert "max_iterations" in message
    assert repr(value) in message
    assert "must be a positive integer" in message


# ---------------------------------------------------------------------------
# the startup keys are validated on the value as read, never converted
# ---------------------------------------------------------------------------


def _assert_key_rejected(tmp_path, monkeypatch, key, value, requirement):
    """The diagnostic carries the key, the value's repr, the requirement and the person's file."""
    base_path = _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    person_path = _write_run_settings(project_dir, "alice", {key: value})

    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})

    assert str(exc.value) == f"Invalid '{key}' in {person_path}: {value!r} ({requirement})"
    assert str(base_path) not in str(exc.value)


@pytest.mark.parametrize("value", [True, False, 2.9, 3.0, None, "invalid", "3"])
def test_load_config_max_iterations_type_violations_raise_system_exit(tmp_path, monkeypatch, value):
    """Should reject a boolean, a float whole or not, a string, a quoted number or null."""
    _assert_key_rejected(tmp_path, monkeypatch, "max_iterations", value, "must be a positive integer")


@pytest.mark.parametrize("key", ["usage_threshold_5h", "usage_threshold_weekly"])
@pytest.mark.parametrize("value", [True, False, None, "90", "invalid", float("nan"), float("inf"), float("-inf")])
def test_a_threshold_type_violation_in_the_base_raises_system_exit(tmp_path, monkeypatch, key, value):
    """Should reject a boolean, null, a string, a quoted number and the NaN/Infinity literals."""
    base_path = _write_config(tmp_path, monkeypatch, {key: value})

    with pytest.raises(SystemExit) as exc:
        load_common_settings()

    assert str(exc.value) == f"Invalid '{key}' in {base_path}: {value!r} (must be a finite number)"


@pytest.mark.parametrize("value", [0, -5, True, False, None, "300", "invalid", float("nan"), float("inf")])
def test_an_interval_violation_in_the_base_raises_system_exit(tmp_path, monkeypatch, value):
    """Should reject zero, a negative number, a boolean, null, a string and a non-finite
    number, naming the key, the value and the base."""
    base_path = _write_config(tmp_path, monkeypatch, {"usage_interval_seconds": value})

    with pytest.raises(SystemExit) as exc:
        load_common_settings()

    assert str(exc.value) == (
        f"Invalid 'usage_interval_seconds' in {base_path}: {value!r} (must be a finite number above 0)"
    )


def test_an_interval_too_large_for_a_float_is_refused_as_infinite(tmp_path, monkeypatch):
    """JSON holds `1e400`, which reads as an infinite float and is refused."""
    base_path = _write_config(tmp_path, monkeypatch)
    base_path.write_text('{"usage_interval_seconds": 1e400}')

    with pytest.raises(SystemExit) as exc:
        load_common_settings()

    assert str(exc.value) == (
        f"Invalid 'usage_interval_seconds' in {base_path}: inf (must be a finite number above 0)"
    )


@pytest.mark.parametrize("value", ["false", "true", 0, 1, None, []])
def test_load_config_enable_phase_sessions_type_violations_raise_system_exit(tmp_path, monkeypatch, value):
    """Should reject a string, a number, null and a list — 'false' must not read as True."""
    _assert_key_rejected(tmp_path, monkeypatch, "enable_phase_sessions", value, "must be a boolean")


@pytest.mark.parametrize("key", ["usage_threshold_5h", "usage_threshold_weekly"])
@pytest.mark.parametrize("value", [90, 92.5])
def test_a_base_threshold_int_and_fractional_load_as_float(tmp_path, monkeypatch, key, value):
    """Should load an integer threshold stored as a float, and a fractional one as it is."""
    _write_config(tmp_path, monkeypatch, {key: value})
    threshold = getattr(load_common_settings(), key)
    assert threshold == value
    assert isinstance(threshold, float)


def test_a_base_interval_int_loads_as_float_and_replaces_the_shipped_one(tmp_path, monkeypatch):
    """A base interval of 60 loads as 60.0 and replaces the shipped 300."""
    _write_config(tmp_path, monkeypatch, {"usage_interval_seconds": 60})
    interval = load_common_settings().usage_interval_seconds
    assert interval == 60.0
    assert isinstance(interval, float)


@pytest.mark.parametrize("value", [True, False])
def test_load_config_enable_phase_sessions_bools_load_as_read(tmp_path, monkeypatch, value):
    """Should keep a JSON boolean phase-session value exactly as it is read."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _write_run_settings(project_dir, "alice", {"enable_phase_sessions": value})
    assert load_config(project_dir, "alice", {}).enable_phase_sessions is value


# ---------------------------------------------------------------------------
# plan_review_iterations: non-negative int or absent
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("value", [True, False, -1, 1.5, "2", None])
def test_load_config_plan_review_iterations_invalid_raises_system_exit(tmp_path, monkeypatch, value):
    """Should raise SystemExit naming key and value for a bool, negative, float, string or null."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _write_run_settings(project_dir, "alice", {"plan_review_iterations": value})
    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})
    message = str(exc.value)
    assert "plan_review_iterations" in message
    assert repr(value) in message


@pytest.mark.parametrize("value", [0, 2])
def test_load_config_plan_review_iterations_non_negative_int_is_valid(tmp_path, monkeypatch, value):
    """Should accept zero and a positive int, zero included."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _write_run_settings(project_dir, "alice", {"plan_review_iterations": value})
    assert load_config(project_dir, "alice", {}).plan_review_iterations == value


def test_load_config_plan_review_iterations_absent_is_the_shipped_three(tmp_path, monkeypatch):
    """Should read the shipped 3 when the key is absent, whatever max_iterations holds."""
    _write_config(tmp_path, monkeypatch)
    assert load_config(None, None, {}).plan_review_iterations == 3

    project_dir = tmp_path / "project"
    _write_run_settings(project_dir, "alice", {"max_iterations": 4})
    config = load_config(project_dir, "alice", {})
    assert config.max_iterations == 4
    assert config.plan_review_iterations == 3


# planning: a JSON boolean, absent true


@pytest.mark.parametrize("value", ["false", 0, 1, None, []])
def test_load_config_planning_type_violations_raise_system_exit(tmp_path, monkeypatch, value):
    """Should reject a string, a number, null and a list naming the key and the person's file."""
    _assert_key_rejected(tmp_path, monkeypatch, "planning", value, "must be a boolean")


@pytest.mark.parametrize("value", [True, False])
def test_load_config_planning_bools_load_as_read(tmp_path, monkeypatch, value):
    """Should hold true and false as given."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _write_run_settings(project_dir, "alice", {"planning": value})
    assert load_config(project_dir, "alice", {}).planning is value


def test_load_config_planning_absent_is_true(tmp_path, monkeypatch):
    """Should read the shipped true when the key is absent from both files."""
    _write_config(tmp_path, monkeypatch)
    assert load_config(None, None, {}).planning is shipped_config("script")["planning"]
