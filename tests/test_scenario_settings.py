"""The scenario engine's settings file: where it is read, what it refuses and how `roles`, `teams` and `bounds` load."""

import json

from orchestrator.common_settings import shipped_config
from orchestrator.scenario_settings import ScenarioSettings, load_scenario_settings

HEAD = {"repository": "/repos/the-project", "owner": "alice", "folder": "01"}
HERMES = {"hermes-1": {"server": "s", "port": 1, "key_file": "k"}}


def _write_scenario_settings(project_dir, slug, data):
    path = project_dir / ".ai-factory" / "scenario-settings" / f"{slug}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data))
    return path


def _load(project_dir, slug="alice", hermes=None):
    return load_scenario_settings(project_dir, slug, HERMES if hermes is None else hermes)


# where it reads


def test_it_reads_the_file_of_the_slug(tmp_path):
    builder = {"runtime": "codex", "model": "m", "effort": "e", "session": "scenario"}
    _write_scenario_settings(tmp_path, "alice", {"roles": {"builder": builder}})
    assert _load(tmp_path).roles == {
        **shipped_config("scenario")["roles"],
        "builder": builder,
    }


def test_a_missing_file_no_slug_or_no_project_give_the_shipped_settings(tmp_path):
    config = shipped_config("scenario")
    shipped = ScenarioSettings(roles=config["roles"], teams=config["teams"], bounds=config["bounds"])
    assert _load(tmp_path) == shipped
    _write_scenario_settings(tmp_path, "alice", {"roles": {"builder": {"runtime": "head", "head": HEAD}}})
    assert load_scenario_settings(tmp_path, None, {}) == shipped
    assert load_scenario_settings(tmp_path, "", {}) == shipped
    assert load_scenario_settings(None, "alice", {}) == shipped


def test_a_persons_entry_replaces_the_shipped_entry_of_its_name_whole(tmp_path):
    implementer = {"runtime": "codex", "model": "m", "effort": "e", "session": "attempt"}
    builder = {"runtime": "head", "head": HEAD}
    _write_scenario_settings(tmp_path, "alice", {"roles": {"implementer": implementer, "builder": builder}})
    shipped = shipped_config("scenario")["roles"]
    assert _load(tmp_path).roles == {
        "planner": shipped["planner"],
        "plan-reviewer": shipped["plan-reviewer"],
        "implementer": implementer,
        "code-reviewer": shipped["code-reviewer"],
        "builder": builder,
    }


def test_a_persons_team_replaces_the_shipped_team_of_its_call_whole(tmp_path, monkeypatch):
    head = {"runtime": "head", "head": HEAD}
    config = {"roles": {"builder": head, "razor": head}, "teams": {"rescue": ["builder"], "close-phase": ["builder"]}, "bounds": {}}
    monkeypatch.setattr("orchestrator.scenario_settings.shipped_config", lambda kind: config)
    _write_scenario_settings(tmp_path, "alice", {"teams": {"rescue": ["razor"]}})
    assert _load(tmp_path).teams == {"rescue": ["razor"], "close-phase": ["builder"]}
