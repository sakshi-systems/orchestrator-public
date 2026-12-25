"""Sakshi's settings file: what loads, what refuses, and the file named
in every refusal."""

import json
import pathlib
from pathlib import Path

import pytest

from sakshi.sakshi_settings import (
    SETTINGS_NAME,
    RoleSettings,
    SakshiSettings,
    load_sakshi_settings,
)


def _settings() -> dict:
    return {
        "workspace_root": "/srv/sakshi",
        "environment": ["ANTHROPIC_API_KEY"],
        "telegram_bot_token": "123:abc",
        "telegram_chat_id": "42",
        "telegram_alerts": ["review-failed"],
        "repositories": {
            "owner/name": {
                "checkout": "/srv/checkouts/name",
                "team": {
                    "memory": "/srv/memory/name",
                    "deadline_seconds": 30,
                    "roles": {
                        "architect": {
                            "seed": "/srv/seeds/architect",
                            "user": "review_arch",
                            "model": "claude-3",
                            "effort": "high",
                            "head": "01",
                        }
                    },
                    "musafir": {
                        "seed": "/srv/seeds/musafir",
                        "user": "review_musafir",
                        "model": "claude-3",
                        "effort": "medium",
                        "head": "131",
                    },
                },
            }
        },
    }


def _team(**changes) -> dict:
    data = _settings()
    data["repositories"]["owner/name"]["team"].update(changes)
    return data


def _role(**changes) -> dict:
    data = _settings()
    data["repositories"]["owner/name"]["team"]["roles"]["architect"].update(
        changes)
    return data


def _settings_file(tmp_path, payload) -> Path:
    path = tmp_path / SETTINGS_NAME
    if isinstance(payload, str):
        path.write_text(payload)
    else:
        path.write_text(json.dumps(payload))
    return path


def test_an_absent_file_is_no_repository(tmp_path) -> None:
    assert SETTINGS_NAME == "sakshi.json"
    settings = load_sakshi_settings(tmp_path / SETTINGS_NAME)
    assert settings == SakshiSettings()
    assert settings.repositories == {}


def test_a_file_that_cannot_be_looked_for_is_refused(tmp_path) -> None:
    # below a file, since root may enter every directory
    (tmp_path / "file").write_text("", encoding="utf-8")
    path = tmp_path / "file" / "state" / SETTINGS_NAME
    with pytest.raises(SystemExit) as raised:
        load_sakshi_settings(path)
    assert str(path) in str(raised.value)


def test_full_settings_load_as_read(tmp_path) -> None:
    settings = load_sakshi_settings(_settings_file(tmp_path, _settings()))
    assert settings.workspace_root == Path("/srv/sakshi")
    assert settings.environment == ["ANTHROPIC_API_KEY"]
    assert settings.telegram_bot_token == "123:abc"
    assert settings.telegram_chat_id == "42"
    assert settings.telegram_alerts == ["review-failed"]
    repository = settings.repositories["owner/name"]
    assert repository.checkout == Path("/srv/checkouts/name")
    team = repository.team
    assert team.memory == Path("/srv/memory/name")
    assert team.deadline_seconds == 30.0
    assert team.roles["architect"] == RoleSettings(
        seed=Path("/srv/seeds/architect"), user="review_arch",
        model="claude-3", effort="high", head="01")
    assert team.musafir == RoleSettings(
        seed=Path("/srv/seeds/musafir"), user="review_musafir",
        model="claude-3", effort="medium", head="131")


def test_a_source_loads_and_is_kept(tmp_path) -> None:
    settings = load_sakshi_settings(_settings_file(
        tmp_path, _role(source="https://github.com/sakshi-systems/razor.git")))
    role = settings.repositories["owner/name"].team.roles["architect"]
    assert role.source == "https://github.com/sakshi-systems/razor.git"


def _looping_resolve(monkeypatch) -> None:
    def looping(self, strict=False):
        raise RuntimeError("Symlink loop from '/srv/x'")

    monkeypatch.setattr(pathlib.Path, "resolve", looping)


def test_an_unsourced_role_is_not_resolved(
        tmp_path, monkeypatch) -> None:
    _looping_resolve(monkeypatch)
    settings = load_sakshi_settings(
        _settings_file(tmp_path, _settings()))
    role = settings.repositories["owner/name"].team.roles["architect"]
    assert role.seed == Path("/srv/seeds/architect")
    assert role.source is None


def test_two_roles_on_one_seed_path_name_one_source(tmp_path) -> None:
    data = _settings()
    team = data["repositories"]["owner/name"]["team"]
    team["roles"]["razor"] = dict(team["roles"]["architect"])
    team["roles"]["razor"]["head"] = "02"
    team["roles"]["razor"]["user"] = "review_razor"
    settings = load_sakshi_settings(_settings_file(tmp_path, data))
    roles = settings.repositories["owner/name"].team.roles
    assert roles["razor"].seed == roles["architect"].seed
    assert roles["razor"].source is None


def _two_seed_roles(data: dict, first_seed: str, first_source: str | None,
                    second_seed: str, second_source: str | None) -> None:
    team = data["repositories"]["owner/name"]["team"]
    architect = team["roles"]["architect"]
    architect["seed"] = first_seed
    architect["source"] = first_source
    razor = dict(architect)
    razor["head"] = "02"
    razor["user"] = "review_razor"
    razor["seed"] = second_seed
    razor["source"] = second_source
    team["roles"]["razor"] = razor


def test_two_spellings_of_one_seed_with_two_sources_refuse(
        tmp_path) -> None:
    seeds_dir = tmp_path / "seeds"
    (seeds_dir / "role").mkdir(parents=True)
    data = _settings()
    _two_seed_roles(data, str(seeds_dir / "role"), str(tmp_path / "one.git"),
                    str(seeds_dir / ".." / "seeds" / "role"),
                    str(tmp_path / "two.git"))
    path = _settings_file(tmp_path, data)
    with pytest.raises(SystemExit) as raised:
        load_sakshi_settings(path)
    message = str(raised.value)
    assert str(path) in message
    assert "'repositories.owner/name.team.roles.razor.source'" in message
    assert "'repositories.owner/name.team.roles.architect'" in message
    assert "names a second source" in message
    assert str(seeds_dir / "role") not in message


# a value the file holds, planted at every site that once printed one
SENTINEL = "5eCreT-token-9f1a"


def _two_roles_with_sources(first: str, second: str) -> dict:
    data = _settings()
    team = data["repositories"]["owner/name"]["team"]
    team["roles"]["razor"] = dict(team["roles"]["architect"])
    team["roles"]["razor"]["head"] = "02"
    team["roles"]["razor"]["user"] = "review_razor"
    team["roles"]["architect"]["seed"] = f"/srv/seeds/{SENTINEL}"
    team["roles"]["razor"]["seed"] = f"/srv/seeds/{SENTINEL}"
    team["roles"]["architect"]["source"] = first
    team["roles"]["razor"]["source"] = second
    return data


def _sentinel_payloads():
    def unknown_in_repository():
        data = _settings()
        data["repositories"]["owner/name"]["extra"] = {"held": SENTINEL}
        return data

    def unknown_in_team():
        data = _settings()
        data["repositories"]["owner/name"]["team"]["extra"] = {
            "held": SENTINEL}
        return data

    def unknown_in_role():
        data = _settings()
        data["repositories"]["owner/name"]["team"]["roles"]["architect"][
            "extra"] = {"held": SENTINEL}
        return data

    return [
        pytest.param(lambda: f'"{SENTINEL}"',
                     ("Invalid settings", "must be an object"),
                     id="top-level-json-string"),
        pytest.param(lambda: {**_settings(), "extra": {"held": SENTINEL}},
                     ("'extra'", "unknown key"),
                     id="unknown-top-level-key"),
        pytest.param(unknown_in_repository,
                     ("'repositories.owner/name.extra'", "unknown key"),
                     id="unknown-repository-key"),
        pytest.param(unknown_in_team,
                     ("'repositories.owner/name.team.extra'", "unknown key"),
                     id="unknown-team-key"),
        pytest.param(unknown_in_role,
                     ("'repositories.owner/name.team.roles.architect.extra'",
                      "unknown key"),
                     id="unknown-role-key"),
        pytest.param(lambda: {**_settings(),
                              "telegram_bot_token": [SENTINEL]},
                     ("'telegram_bot_token'", "must be a non-empty string"),
                     id="telegram-bot-token-list"),
        pytest.param(lambda: {**_settings(),
                              "telegram_chat_id": [SENTINEL]},
                     ("'telegram_chat_id'", "must be a non-empty string"),
                     id="telegram-chat-id-list"),
        pytest.param(lambda: {**_settings(),
                              "telegram_alerts": [[SENTINEL]]},
                     ("'telegram_alerts'", "must be a string"),
                     id="telegram-alerts-entry"),
        pytest.param(lambda: {**_settings(),
                              "environment": [f"{SENTINEL}=1"]},
                     ("'environment'", "must match"),
                     id="environment-entry"),
        pytest.param(lambda: {**_settings(),
                              "workspace_root": f"relative/{SENTINEL}"},
                     ("'workspace_root'", "must be an absolute path"),
                     id="relative-path"),
        pytest.param(lambda: _team(deadline_seconds=SENTINEL),
                     ("deadline_seconds", "must be a finite number above 0"),
                     id="deadline-string"),
        pytest.param(lambda: _role(user=SENTINEL),
                     ("roles.architect.user", "must match"),
                     id="role-user-string"),
        pytest.param(lambda: _role(effort=SENTINEL),
                     ("roles.architect.effort", "must be one of"),
                     id="role-effort-string"),
        pytest.param(lambda: _role(head=SENTINEL),
                     ("roles.architect.head", "must be a string of the digits 0 to 9"),
                     id="role-head-string"),
        pytest.param(lambda: _role(model=[SENTINEL]),
                     ("roles.architect.model", "must be a non-empty string"),
                     id="role-model-list"),
        pytest.param(
            lambda: _role(source=f"https://user:{SENTINEL}@host/x y"),
            ("roles.architect.source", "must be a git address"),
            id="source-address"),
        pytest.param(lambda: _two_roles_with_sources(
            "/srv/origin.git", f"https://host/{SENTINEL}.git"),
            ("'repositories.owner/name.team.roles.razor.source'",
             "names a second source"),
            id="second-source"),
    ]


@pytest.mark.parametrize(("build", "needles"), _sentinel_payloads())
def test_no_refusal_names_a_value_the_file_holds(tmp_path, build,
                                                 needles) -> None:
    path = _settings_file(tmp_path, build())
    with pytest.raises(SystemExit) as raised:
        load_sakshi_settings(path)
    message = str(raised.value)
    assert str(path) in message
    for needle in needles:
        assert needle in message
    assert SENTINEL not in message


@pytest.mark.parametrize("name", [
    "CLAUDE_CODE_MESSAGING_SOCKET",
    "CLAUDE_CODE_MESSAGING_TOKEN",
    "CLAUDE_CODE_SESSION_ID",
    "CODEX_THREAD_ID",
    "CODEX_SESSION_ID",
    "CODEX_TOOL_CALL_ID",
])
def test_the_parent_session_s_names_are_refused_in_the_environment(
        tmp_path, name) -> None:
    data = _settings()
    data["environment"] = [name]
    with pytest.raises(SystemExit) as raised:
        load_sakshi_settings(_settings_file(tmp_path, data))
    message = str(raised.value)
    assert "'environment'" in message
    assert "parent session's messaging or identity" in message
