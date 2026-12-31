"""Configuration loading, validation and a person's run settings semantics."""

import json
from pathlib import Path

import pytest

from orchestrator import common_settings as common_settings_module
from orchestrator.common_settings import CONFIGS_DIR, load_common_settings, shipped_config
from orchestrator.config import RUN_KEYS, load_config, role_runtimes
from orchestrator.roles import AgentRole
from tests.fakes import orchestrator_config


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


@pytest.mark.parametrize("value", [5, "", "skills/here", "~other/skills", "/skills\x00"])
def test_a_skills_folder_that_is_no_absolute_path_is_refused(tmp_path, monkeypatch, value):
    """The refusal names the key, the value, what was required and the file."""
    config_path = _write_config(tmp_path, monkeypatch, {"skills_folder": value})

    with pytest.raises(SystemExit) as info:
        load_common_settings()

    message = str(info.value)
    for part in ("'skills_folder'", repr(value), "must be", str(config_path)):
        assert part in message, part


# ---------------------------------------------------------------------------
# the base: the state root, an absent default base and a named path
# ---------------------------------------------------------------------------


def _point_home_at(monkeypatch, home):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))


def test_absent_keys_take_their_defaults(tmp_path, monkeypatch):
    """An empty base supplies nothing, so each of the four keys takes its default."""
    _write_config(tmp_path, monkeypatch, {})
    config = load_config(tmp_path, "alice", {})
    common = load_common_settings()
    assert config.max_iterations == shipped_config("script")["max_iterations"]
    assert common.usage_threshold_5h == 90.0
    assert isinstance(common.usage_threshold_5h, float)
    assert common.usage_threshold_weekly == 95.0
    assert isinstance(common.usage_threshold_weekly, float)
    assert config.enable_phase_sessions is shipped_config("script")["enable_phase_sessions"]


def test_a_config_built_from_the_shipped_file_is_the_load_with_no_file(tmp_path):
    """The tests' config equals, in full, what a load with no file returns for the slug `dana`."""
    config = load_config(tmp_path, "dana", {})
    assert orchestrator_config() == config
    assert config.max_iterations == 3
    assert config.enable_phase_sessions is False


def test_the_shipped_common_config_holds_the_documented_values():
    """The shipped values are those of the keys table in docs/shared-services/settings.md."""
    assert shipped_config("common") == {
        "hermes_instances": {},
        "telegram_bot_token": None,
        "telegram_chat_id": None,
        "telegram_alerts": [],
        "skills_folder": "~/.claude/skills",
        "usage_threshold_5h": 90,
        "usage_threshold_weekly": 95,
        "usage_interval_seconds": 300,
    }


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
        "skills_folder": "~/.claude/skills",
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


def test_load_config_absent_roadmap_path_is_the_shipped_roadmap(tmp_path, monkeypatch):
    """Should fill the shipped roadmap path with the slug handed in when the key is absent."""
    _write_config(tmp_path, monkeypatch)
    config = load_config(tmp_path, "alice", {})
    assert config.roadmap_path == "roadmaps/alice.md"


def _write_run_settings(project_dir, slug, data):
    """Write the person's run settings file for `slug` under the project's .ai-factory."""
    settings_dir = project_dir / ".ai-factory" / "run-settings"
    settings_dir.mkdir(parents=True, exist_ok=True)
    settings_path = settings_dir / f"{slug}.json"
    settings_path.write_text(json.dumps(data))
    return settings_path


def test_load_config_fills_the_slug_in_the_roadmap_path_of_the_person_s_file(tmp_path, monkeypatch):
    """Should replace `{slug}` in the person's own `roadmap_path` with the slug handed in."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    _write_run_settings(project_dir, "alice", {"roadmap_path": "roadmaps/{slug}.md"})

    assert load_config(project_dir, "alice", {}).roadmap_path == "roadmaps/alice.md"


def test_a_roadmap_path_of_roadmap_md_in_the_person_s_file_is_refused(tmp_path, monkeypatch):
    """The refusal names the key, the value, the file and the one form taken."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    person_path = _write_run_settings(project_dir, "alice", {"roadmap_path": "ROADMAP.md"})

    with pytest.raises(SystemExit) as info:
        load_config(project_dir, "alice", {})

    message = str(info.value)
    for part in ("'roadmap_path'", "'ROADMAP.md'", str(person_path), "(must be roadmaps/<name>.md)"):
        assert part in message, part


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


# ---------------------------------------------------------------------------
# runtime: strict selector, validated on the merged value
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("person", ["claude", "codex"])
def test_load_config_runtime_from_the_person_s_file_loads(tmp_path, monkeypatch, person):
    """Should load the runtime the person's file names, both selectors alike."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _write_run_settings(project_dir, "alice", {"runtime": person})

    assert load_config(project_dir, "alice", {}).runtime == person


def test_configs_built_from_the_shipped_file_do_not_share_agent_blocks():
    first = orchestrator_config()
    second = orchestrator_config()
    role = AgentRole.IMPLEMENTER.value
    first.claude_agents[role]["model"] = "custom-claude"
    first.codex_agents[role] = {"model": "custom-codex"}
    assert second.claude_agents == shipped_config("script")["claude_agents"]
    assert second.codex_agents == shipped_config("script")["codex_agents"]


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
        "roadmap_path": "roadmaps/{slug}.md",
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
            "planner": {**opus, "session": "scenario"},
            "plan-reviewer": {**opus, "session": "attempt"},
            "implementer": {"runtime": "claude", "model": "sonnet", "effort": "high", "session": "scenario"},
            "code-reviewer": {**opus, "session": "scenario"},
        },
        "teams": {},
        "bounds": {"plan-review": 3, "build": 3, "phases": 10},
    }


# ---------------------------------------------------------------------------
# roles: a role names another local runtime
# ---------------------------------------------------------------------------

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


@pytest.mark.parametrize("role", ["planner"])
def test_load_config_accepts_a_head_for_every_role_a_head_takes(tmp_path, monkeypatch, role):
    roles = {role: {"runtime": "head", "head": dict(_HEAD_ENTRY["head"])}}
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    _write_run_settings(project_dir, "alice", {"roles": roles})

    config = load_config(project_dir, "alice", {})

    assert config.roles == roles
    assert role_runtimes("claude", config.roles)[role] == roles[role]


def test_is_path_text_answers_for_an_ordinary_path_a_nul_and_a_surrogate():
    from foundation.locator import is_path_text

    assert is_path_text("/repos/the-project")
    assert not is_path_text("/repos/p\x00")
    assert not is_path_text("/repos/p\ud800")


# ---------------------------------------------------------------------------
# hermes_instances: the machine's map of the instances a role can name
# ---------------------------------------------------------------------------

_INSTANCES = {
    "main": {"server": "127.0.0.1", "port": 8801, "key_file": "/stand/keys/main"},
    "second": {"server": "localhost", "port": 8802, "key_file": "/stand/keys/second"},
}


def test_load_common_settings_hermes_instances_pass_through(tmp_path, monkeypatch):
    _write_config(tmp_path, monkeypatch, {"hermes_instances": _INSTANCES})

    assert load_common_settings().hermes_instances == _INSTANCES


@pytest.mark.parametrize("server", ["hermes.example", "192.168.1.10", "::1", "http://127.0.0.1"])
def test_a_hermes_server_that_is_not_this_machine_is_refused(tmp_path, monkeypatch, server):
    """The refusal names the instance, the file, the value and what was required."""
    config_path = _write_config(
        tmp_path, monkeypatch, {"hermes_instances": {"main": {**_INSTANCES["main"], "server": server}}}
    )

    with pytest.raises(SystemExit) as info:
        load_common_settings()

    assert str(info.value) == (
        f"Invalid 'hermes_instances' instance 'main' field 'server' in {config_path}: "
        f"{server!r} (must be this machine: 'localhost' or an IPv4 loopback address)"
    )


# ---------------------------------------------------------------------------
# roles on Hermes
# ---------------------------------------------------------------------------

def test_the_person_s_file_may_name_a_hermes_instance_the_base_holds(tmp_path, monkeypatch):
    """A person's run settings may name a Hermes instance for a role; the base holds the map."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    roles = {"planner": {"runtime": "hermes", "instance": "main"}}
    _write_run_settings(project_dir, "alice", {"roles": roles})

    assert load_config(project_dir, "alice", _INSTANCES).roles == roles


# ---------------------------------------------------------------------------
# the startup keys are validated on the value as read, never converted
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("key", ["usage_threshold_5h"])
@pytest.mark.parametrize("value", [90, 92.5])
def test_a_base_threshold_int_and_fractional_load_as_float(tmp_path, monkeypatch, key, value):
    """Should load an integer threshold stored as a float, and a fractional one as it is."""
    _write_config(tmp_path, monkeypatch, {key: value})
    threshold = getattr(load_common_settings(), key)
    assert threshold == value
    assert isinstance(threshold, float)


# planning: a JSON boolean, absent true


@pytest.mark.parametrize("value", [True, False])
def test_load_config_planning_bools_load_as_read(tmp_path, monkeypatch, value):
    """Should hold true and false as given."""
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _write_run_settings(project_dir, "alice", {"planning": value})
    assert load_config(project_dir, "alice", {}).planning is value
