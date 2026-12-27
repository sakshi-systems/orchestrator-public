"""Sakshi's settings file: what loads, what refuses, and the file named
in every refusal."""

import json
import pathlib
from pathlib import Path

import pytest

from sakshi.sakshi_settings import (
    SETTINGS_NAME,
    GitHubAppSettings,
    HandSettings,
    HookEntry,
    HookEvent,
    RoleSettings,
    TicketProject,
    load_sakshi_settings,
)

RUNTIMES = ("claude", "codex", "hermes")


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
    settings = load_sakshi_settings(tmp_path / SETTINGS_NAME, RUNTIMES)
    assert settings.repositories == {}
    assert settings.hooks == [
        HookEntry(HookEvent.SESSION_START, "sakshi script start"),
        HookEntry(HookEvent.STOP, "sakshi script buffer"),
        HookEntry(HookEvent.STOP, "sakshi script compaction"),
    ]


def test_a_file_that_cannot_be_looked_for_is_refused(tmp_path) -> None:
    # below a file, since root may enter every directory
    (tmp_path / "file").write_text("", encoding="utf-8")
    path = tmp_path / "file" / "state" / SETTINGS_NAME
    with pytest.raises(SystemExit) as raised:
        load_sakshi_settings(path, RUNTIMES)
    assert str(path) in str(raised.value)


def test_full_settings_load_as_read(tmp_path) -> None:
    settings = load_sakshi_settings(
        _settings_file(tmp_path, _settings()), RUNTIMES)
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
    source = "https://github.com/sakshi-systems/razor.git"
    settings = load_sakshi_settings(
        _settings_file(tmp_path, _role(source=source)), RUNTIMES)
    role = settings.repositories["owner/name"].team.roles["architect"]
    assert role.source == source


def _looping_resolve(monkeypatch) -> None:
    def looping(self, strict=False):
        raise RuntimeError("Symlink loop from '/srv/x'")

    monkeypatch.setattr(pathlib.Path, "resolve", looping)


def test_an_unsourced_role_is_not_resolved(
        tmp_path, monkeypatch) -> None:
    _looping_resolve(monkeypatch)
    settings = load_sakshi_settings(
        _settings_file(tmp_path, _settings()), RUNTIMES)
    role = settings.repositories["owner/name"].team.roles["architect"]
    assert role.seed == Path("/srv/seeds/architect")
    assert role.source is None


def test_two_roles_on_one_seed_path_name_one_source(tmp_path) -> None:
    data = _settings()
    team = data["repositories"]["owner/name"]["team"]
    team["roles"]["razor"] = dict(team["roles"]["architect"])
    team["roles"]["razor"]["head"] = "02"
    team["roles"]["razor"]["user"] = "review_razor"
    settings = load_sakshi_settings(_settings_file(tmp_path, data), RUNTIMES)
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
        load_sakshi_settings(path, RUNTIMES)
    message = str(raised.value)
    assert str(path) in message
    assert "'repositories.owner/name.team.roles.razor.source'" in message
    assert "'repositories.owner/name.team.roles.architect'" in message
    assert "names a second source" in message
    assert str(seeds_dir / "role") not in message


def _project(checkout="/srv/checkouts/name", roadmap="ROADMAP") -> dict:
    return {"checkout": checkout, "roadmap": roadmap}


def test_tickets_load_in_the_file_s_order(tmp_path) -> None:
    # no repository and no workspace root, and neither path exists
    settings = load_sakshi_settings(_settings_file(tmp_path, {"tickets": [
        _project("/srv/checkouts/two", "ROADMAP"),
        _project("/srv/checkouts/one", "someone"),
    ]}), RUNTIMES)
    assert settings.tickets == [
        TicketProject(checkout=Path("/srv/checkouts/two"), roadmap="ROADMAP"),
        TicketProject(checkout=Path("/srv/checkouts/one"), roadmap="someone"),
    ]
    assert settings.repositories == {}
    assert settings.workspace_root is None


def test_no_tickets_key_is_no_project(tmp_path) -> None:
    settings = load_sakshi_settings(
        _settings_file(tmp_path, _settings()), RUNTIMES)
    assert settings.tickets == []


def test_no_hooks_key_loads_the_shipped_list(tmp_path) -> None:
    settings = load_sakshi_settings(_settings_file(tmp_path, {}), RUNTIMES)
    assert settings.hooks == [
        HookEntry(HookEvent.SESSION_START, "sakshi script start"),
        HookEntry(HookEvent.STOP, "sakshi script buffer"),
        HookEntry(HookEvent.STOP, "sakshi script compaction"),
    ]
    assert settings.hooks[0].event is HookEvent.SESSION_START
    assert settings.hooks[1].event is HookEvent.STOP


def test_explicit_hooks_replace_the_shipped_list_in_order(tmp_path) -> None:
    record_words = 'sakshi script user-words "/my projects" /work'
    settings = load_sakshi_settings(_settings_file(tmp_path, {"hooks": [
        {"event": "Stop", "command": "  custom-stop  "},
        {"event": "UserPromptSubmit", "command": record_words},
        {"event": "SessionStart", "command": "  custom-start  "},
    ]}), RUNTIMES)
    assert settings.hooks == [
        HookEntry(HookEvent.STOP, "  custom-stop  "),
        HookEntry(HookEvent.USER_PROMPT_SUBMIT, record_words),
        HookEntry(HookEvent.SESSION_START, "  custom-start  "),
    ]
    assert settings.hooks[1].event is HookEvent.USER_PROMPT_SUBMIT


def test_an_empty_hooks_list_disables_hooks(tmp_path) -> None:
    settings = load_sakshi_settings(
        _settings_file(tmp_path, {"hooks": []}), RUNTIMES)
    assert settings.hooks == []


@pytest.mark.parametrize(("value", "key"), [
    (None, "hooks"),
    (["private-command"], "hooks[0]"),
    ([{"event": "UnknownEvent", "command": "private-command"}], "hooks[0].event"),
    ([{"event": [], "command": "private-command"}], "hooks[0].event"),
    ([{"command": "private-command"}], "hooks[0].event"),
    ([{"event": "Stop"}], "hooks[0].command"),
    ([{"event": "Stop", "command": ""}], "hooks[0].command"),
    ([{"event": "Stop", "command": ["private-command"]}], "hooks[0].command"),
    ([{"event": "Stop", "command": "first"},
      {"event": "Stop", "command": "second", "extra": "private-command"}],
     "hooks[1].extra"),
])
def test_a_bad_hooks_entry_is_refused(tmp_path, value, key) -> None:
    path = _settings_file(tmp_path, {"hooks": value})
    with pytest.raises(SystemExit) as raised:
        load_sakshi_settings(path, RUNTIMES)
    message = str(raised.value)
    assert str(path) in message
    assert f"'{key}'" in message
    assert "private-command" not in message


@pytest.mark.parametrize(("entries", "needles"), [
    pytest.param([_project(), {"roadmap": "ROADMAP"}],
                 ("Missing 'tickets[1].checkout'",),
                 id="checkout-missing"),
    pytest.param([{"checkout": "/srv/checkouts/name"}],
                 ("Missing 'tickets[0].roadmap'",),
                 id="roadmap-missing"),
    pytest.param([_project(roadmap="")],
                 ("'tickets[0].roadmap'", "must be one path component"),
                 id="roadmap-empty"),
    pytest.param([_project(), _project("/srv/checkouts/other", "..")],
                 ("'tickets[1].roadmap'", "must be one path component"),
                 id="roadmap-parent"),
])
def test_a_bad_tickets_entry_is_refused(tmp_path, entries, needles) -> None:
    path = _settings_file(tmp_path, {"tickets": entries})
    with pytest.raises(SystemExit) as raised:
        load_sakshi_settings(path, RUNTIMES)
    message = str(raised.value)
    assert str(path) in message
    for needle in needles:
        assert needle in message


def _spelled_twice(tmp_path) -> tuple[Path, str]:
    directory = tmp_path / "checkout"
    directory.mkdir()
    return directory, str(directory / ".." / "checkout")


def _linked_twice(tmp_path) -> tuple[Path, str]:
    directory = tmp_path / "checkout"
    directory.mkdir()
    link = tmp_path / "link"
    link.symlink_to(directory, target_is_directory=True)
    return directory, str(link)


@pytest.mark.parametrize("lay_two", [_spelled_twice, _linked_twice])
def test_two_checkouts_on_one_directory_refuse(tmp_path, lay_two) -> None:
    directory, again = lay_two(tmp_path)
    path = _settings_file(tmp_path, {"tickets": [
        _project(str(directory)), _project(again, "someone")]})
    with pytest.raises(SystemExit) as raised:
        load_sakshi_settings(path, RUNTIMES)
    message = str(raised.value)
    assert str(path) in message
    assert "'tickets[1].checkout'" in message
    assert "names the same directory as 'tickets[0].checkout'" in message
    assert str(directory) not in message
    assert again not in message


def test_the_retired_retrospectives_key_is_refused(tmp_path) -> None:
    repository = "/srv/checkouts/name"
    path = _settings_file(tmp_path, {"retrospectives": [repository]})
    with pytest.raises(SystemExit) as raised:
        load_sakshi_settings(path, RUNTIMES)
    message = str(raised.value)
    assert message == f"Invalid 'retrospectives' in {path} (unknown key)"
    assert repository not in message


def test_a_checkout_that_cannot_be_resolved_is_refused(
        tmp_path, monkeypatch) -> None:
    _looping_resolve(monkeypatch)
    path = _settings_file(tmp_path, {"tickets": [_project()]})
    with pytest.raises(SystemExit) as raised:
        load_sakshi_settings(path, RUNTIMES)
    message = str(raised.value)
    assert str(path) in message
    assert "'tickets[0].checkout'" in message
    assert "must be a path that can be resolved" in message


def _github_app(**changes) -> dict:
    return {"id": 4242, "key": "/nowhere/app.pem", "owner": "Some_Owner-1",
            **changes}


def _github_app_without(name: str) -> dict:
    entry = _github_app()
    del entry[name]
    return entry


def test_a_github_app_loads_as_written(tmp_path) -> None:
    # no project and no repository, and the key's file is not there
    settings = load_sakshi_settings(_settings_file(
        tmp_path, {"github_app": _github_app()}), RUNTIMES)
    assert settings.github_app == GitHubAppSettings(
        id=4242, key=Path("/nowhere/app.pem"), owner="Some_Owner-1")
    assert not settings.github_app.key.exists()
    assert settings.tickets == []
    assert settings.repositories == {}


def test_no_github_app_key_is_no_app(tmp_path) -> None:
    settings = load_sakshi_settings(
        _settings_file(tmp_path, _settings()), RUNTIMES)
    assert settings.github_app is None


_APP_ID_FORM = "must be a whole number above 0"
_APP_KEY_FORM = "must be an absolute path"
_APP_OWNER_FORM = "must be one or more letters, digits, '-' and '_'"


@pytest.mark.parametrize(("entry", "needles"), [
    pytest.param(_github_app_without("id"),
                 ("Missing 'github_app.id'",), id="id-missing"),
    pytest.param(_github_app_without("key"),
                 ("Missing 'github_app.key'",), id="key-missing"),
    pytest.param(_github_app_without("owner"),
                 ("Missing 'github_app.owner'",), id="owner-missing"),
    pytest.param(_github_app(id=0),
                 ("'github_app.id'", _APP_ID_FORM), id="id-zero"),
    pytest.param(_github_app(id=-1),
                 ("'github_app.id'", _APP_ID_FORM), id="id-negative"),
    pytest.param(_github_app(id=True),
                 ("'github_app.id'", _APP_ID_FORM), id="id-true"),
    pytest.param(_github_app(id=1.0),
                 ("'github_app.id'", _APP_ID_FORM), id="id-float"),
    pytest.param(_github_app(id="4242"),
                 ("'github_app.id'", _APP_ID_FORM), id="id-string"),
    pytest.param(_github_app(key="relative/app.pem"),
                 ("'github_app.key'", _APP_KEY_FORM), id="key-relative"),
    pytest.param(_github_app(key=7),
                 ("'github_app.key'", _APP_KEY_FORM), id="key-number"),
    pytest.param(_github_app(owner=""),
                 ("'github_app.owner'", _APP_OWNER_FORM), id="owner-empty"),
    pytest.param(_github_app(owner="some owner"),
                 ("'github_app.owner'", _APP_OWNER_FORM), id="owner-space"),
    pytest.param(_github_app(owner="some/owner"),
                 ("'github_app.owner'", _APP_OWNER_FORM), id="owner-slash"),
    pytest.param(_github_app(owner="some.owner"),
                 ("'github_app.owner'", _APP_OWNER_FORM), id="owner-dot"),
    pytest.param(_github_app(owner="s\u00f3meowner"),
                 ("'github_app.owner'", _APP_OWNER_FORM),
                 id="owner-not-ascii"),
    pytest.param(_github_app(owner="someowner\n"),
                 ("'github_app.owner'", _APP_OWNER_FORM),
                 id="owner-trailing-newline"),
    pytest.param(_github_app(owner=7),
                 ("'github_app.owner'", _APP_OWNER_FORM), id="owner-number"),
])
def test_a_bad_github_app_is_refused(tmp_path, entry, needles) -> None:
    path = _settings_file(tmp_path, {"github_app": entry})
    with pytest.raises(SystemExit) as raised:
        load_sakshi_settings(path, RUNTIMES)
    message = str(raised.value)
    assert str(path) in message
    for needle in needles:
        assert needle in message


def _hand(**changes) -> dict:
    return {"runtime": "codex", "model": "a-model", "effort": "minimal",
            **changes}


def _hand_without(name: str, **changes) -> dict:
    entry = _hand(**changes)
    del entry[name]
    return entry


def test_a_hand_loads_as_written(tmp_path) -> None:
    # an effort is whatever the runtime takes
    settings = load_sakshi_settings(
        _settings_file(tmp_path, {"hand": _hand()}), RUNTIMES)
    assert settings.hand == HandSettings(
        runtime="codex", model="a-model", effort="minimal")


def test_no_hand_key_is_no_hand(tmp_path) -> None:
    settings = load_sakshi_settings(
        _settings_file(tmp_path, _settings()), RUNTIMES)
    assert settings.hand is None
    absent = load_sakshi_settings(tmp_path / "absent" / SETTINGS_NAME,
                                  RUNTIMES)
    assert absent.hand is None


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
        pytest.param(lambda: {"tickets": SENTINEL},
                     ("'tickets'", "must be a list"),
                     id="tickets-string"),
        pytest.param(lambda: {"tickets": [_project(), SENTINEL]},
                     ("'tickets[1]'", "must be an object"),
                     id="tickets-entry-string"),
        pytest.param(lambda: {"tickets": [
            {**_project(), "extra": SENTINEL}]},
            ("'tickets[0].extra'", "unknown key"),
            id="unknown-tickets-key"),
        pytest.param(lambda: {"tickets": [
            _project(), _project(f"relative/{SENTINEL}")]},
            ("'tickets[1].checkout'", "must be an absolute path"),
            id="tickets-relative-checkout"),
        pytest.param(lambda: {"tickets": [_project(roadmap=[SENTINEL])]},
                     ("'tickets[0].roadmap'", "must be one path component"),
                     id="tickets-roadmap-list"),
        pytest.param(lambda: {"tickets": [
            _project(), _project("/srv/checkouts/other", f"{SENTINEL}/x")]},
            ("'tickets[1].roadmap'", "must be one path component"),
            id="tickets-roadmap-separator"),
        pytest.param(lambda: {"retrospectives": SENTINEL},
                     ("'retrospectives'", "unknown key"),
                     id="retired-retrospectives-key"),
        pytest.param(lambda: {"github_app": SENTINEL},
                     ("'github_app'", "must be an object"),
                     id="github-app-string"),
        pytest.param(lambda: {"github_app": _github_app(extra=SENTINEL)},
                     ("'github_app.extra'", "unknown key"),
                     id="unknown-github-app-key"),
        pytest.param(lambda: {"github_app": _github_app(id=SENTINEL)},
                     ("'github_app.id'", _APP_ID_FORM),
                     id="github-app-id-string"),
        pytest.param(lambda: {"github_app": _github_app(
            key=f"relative/{SENTINEL}")},
            ("'github_app.key'", _APP_KEY_FORM),
            id="github-app-relative-key"),
        pytest.param(lambda: {"github_app": _github_app(
            owner=f"{SENTINEL}/x")},
            ("'github_app.owner'", _APP_OWNER_FORM),
            id="github-app-owner-separator"),
        pytest.param(lambda: {"hand": SENTINEL},
                     ("'hand'", "must be an object"),
                     id="hand-string"),
        pytest.param(lambda: {"hand": _hand(extra=SENTINEL)},
                     ("'hand.extra'", "unknown key"),
                     id="unknown-hand-key"),
        pytest.param(lambda: {"hand": _hand_without(
            "runtime", model=SENTINEL, effort=SENTINEL)},
            ("Missing 'hand.runtime'",),
            id="hand-runtime-missing"),
        pytest.param(lambda: {"hand": _hand_without(
            "model", effort=SENTINEL)},
            ("Missing 'hand.model'",),
            id="hand-model-missing"),
        pytest.param(lambda: {"hand": _hand_without(
            "effort", model=SENTINEL)},
            ("Missing 'hand.effort'",),
            id="hand-effort-missing"),
        pytest.param(lambda: {"hand": _hand(runtime=SENTINEL)},
                     ("'hand.runtime'",
                      "must be one of: claude, codex, hermes"),
                     id="hand-runtime-unknown"),
        pytest.param(lambda: {"hand": _hand(runtime=[SENTINEL])},
                     ("'hand.runtime'", "must be one of"),
                     id="hand-runtime-list"),
        pytest.param(lambda: {"hand": _hand(model="", effort=SENTINEL)},
                     ("'hand.model'", "must be a non-empty string"),
                     id="hand-model-empty"),
        pytest.param(lambda: {"hand": _hand(model=[SENTINEL])},
                     ("'hand.model'", "must be a non-empty string"),
                     id="hand-model-list"),
        pytest.param(lambda: {"hand": _hand(model=SENTINEL, effort="")},
                     ("'hand.effort'", "must be a non-empty string"),
                     id="hand-effort-empty"),
        pytest.param(lambda: {"hand": _hand(effort=[SENTINEL])},
                     ("'hand.effort'", "must be a non-empty string"),
                     id="hand-effort-list"),
    ]


@pytest.mark.parametrize(("build", "needles"), _sentinel_payloads())
def test_no_refusal_names_a_value_the_file_holds(tmp_path, build,
                                                 needles) -> None:
    path = _settings_file(tmp_path, build())
    with pytest.raises(SystemExit) as raised:
        load_sakshi_settings(path, RUNTIMES)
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
        load_sakshi_settings(_settings_file(tmp_path, data), RUNTIMES)
    message = str(raised.value)
    assert "'environment'" in message
    assert "parent session's messaging or identity" in message
