"""The scenario engine's settings file: where it is read, what it refuses and how `roles` loads."""

import json

import pytest

from orchestrator.common_settings import COMMON_KEYS, base_path, run_settings_file, shipped_config
from orchestrator.scenario_settings import ScenarioSettings, load_scenario_settings
from tests.fakes import scenario_settings

HEAD = {"repository": "/repos/the-project", "owner": "alice", "folder": "01"}
HERMES = {"hermes-1": {"server": "s", "port": 1, "key_file": "k"}}


def _write_scenario_settings(project_dir, slug, data):
    path = project_dir / ".ai-factory" / "scenario-settings" / f"{slug}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data))
    return path


def _load(project_dir, slug="alice", hermes=None):
    return load_scenario_settings(project_dir, slug, HERMES if hermes is None else hermes)


def _refusal(project_dir, data, slug="alice", hermes=None):
    path = _write_scenario_settings(project_dir, slug, data)
    with pytest.raises(SystemExit) as exc:
        _load(project_dir, slug, hermes)
    return path, str(exc.value)


# where it reads


def test_it_reads_the_file_of_the_slug(tmp_path):
    _write_scenario_settings(tmp_path, "alice", {"roles": {"builder": {"runtime": "codex", "model": "m", "effort": "e"}}})
    assert _load(tmp_path).roles == {
        **shipped_config("scenario")["roles"],
        "builder": {"runtime": "codex", "model": "m", "effort": "e"},
    }


def test_a_file_under_another_slug_is_not_read(tmp_path):
    _write_scenario_settings(tmp_path, "bob", {"teams": 1})
    assert _load(tmp_path, "alice") == ScenarioSettings(roles=shipped_config("scenario")["roles"])


def test_a_missing_file_no_slug_or_no_project_give_the_shipped_roles(tmp_path):
    shipped = ScenarioSettings(roles=shipped_config("scenario")["roles"])
    assert _load(tmp_path) == shipped
    _write_scenario_settings(tmp_path, "alice", {"roles": {"builder": {"runtime": "head", "head": HEAD}}})
    assert load_scenario_settings(tmp_path, None, {}) == shipped
    assert load_scenario_settings(tmp_path, "", {}) == shipped
    assert load_scenario_settings(None, "alice", {}) == shipped


def test_a_file_without_roles_gives_the_shipped_roles(tmp_path):
    _write_scenario_settings(tmp_path, "alice", {})
    assert _load(tmp_path).roles == shipped_config("scenario")["roles"]


def test_a_persons_entry_replaces_the_shipped_entry_of_its_name_whole(tmp_path):
    implementer = {"runtime": "codex", "model": "m", "effort": "e"}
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


# file format


def test_invalid_json_is_refused_naming_the_path(tmp_path):
    path, message = _refusal(tmp_path, "{not json")
    assert message.startswith(f"Config file is not valid JSON: {path}\n")


def test_a_top_level_that_is_not_an_object_is_refused(tmp_path):
    path, message = _refusal(tmp_path, "[1]")
    assert message == f"Config file is not valid JSON: {path}\nExpected a JSON object, got list"


# top-level keys


def test_roles_that_is_not_an_object_is_refused(tmp_path):
    path, message = _refusal(tmp_path, {"roles": ["builder"]})
    assert message == f"Invalid 'roles' in {path}: ['builder'] (must be an object)"


def test_a_top_level_runtime_is_an_unknown_key(tmp_path):
    path, message = _refusal(tmp_path, {"runtime": "claude"})
    assert message == f"Invalid 'runtime' in {path} (unknown key)"


def test_a_run_key_is_refused_naming_the_run_settings_file(tmp_path):
    path, message = _refusal(tmp_path, {"max_iterations": 3})
    assert message == f"Invalid 'max_iterations' in {path} (it belongs in {run_settings_file(tmp_path, 'alice')})"


@pytest.mark.parametrize("key", COMMON_KEYS)
def test_a_common_key_is_refused_naming_the_base(tmp_path, key):
    path, message = _refusal(tmp_path, {key: {}})
    assert message == f"Invalid '{key}' in {path} (it belongs in {base_path()})"


@pytest.mark.parametrize("key", ["teams", "bounds", "heads"])
def test_other_keys_are_unknown(tmp_path, key):
    path, message = _refusal(tmp_path, {key: {}})
    assert message == f"Invalid '{key}' in {path} (unknown key)"


@pytest.mark.parametrize("key", ["max_iterations", "runtime", "teams"])
def test_no_refusal_of_a_key_prints_its_value(tmp_path, key):
    _, message = _refusal(tmp_path, {key: "sk-secret-value"})
    assert "sk-secret-value" not in message


# names and entries


@pytest.mark.parametrize("name", ["Planner", "code_reviewer", "-x", "a--b", "", "builder\n"])
def test_a_bad_role_name_is_refused(tmp_path, name):
    path, message = _refusal(tmp_path, {"roles": {name: {"runtime": "head", "head": HEAD}}})
    assert message == f"Invalid 'roles' name {name!r} in {path} (must be lowercase words joined by hyphens)"


def test_good_role_names_load(tmp_path):
    roles = {
        "code-reviewer": {"runtime": "head", "head": HEAD},
        "builder": {"runtime": "head", "head": HEAD},
    }
    _write_scenario_settings(tmp_path, "alice", {"roles": roles})
    assert _load(tmp_path) == scenario_settings(roles)


def test_an_entry_that_is_not_an_object_is_refused(tmp_path):
    path, message = _refusal(tmp_path, {"roles": {"builder": "codex"}})
    assert message == f"Invalid 'roles' role 'builder' in {path}: 'codex' (must be an object)"


# fields


@pytest.mark.parametrize(
    "entry, field",
    [
        ({"runtime": "claude", "model": "m", "effort": "e", "session": "s"}, "session"),
        ({"runtime": "hermes", "instance": "hermes-1", "model": "m"}, "model"),
        ({"runtime": "head", "head": HEAD, "instance": "hermes-1"}, "instance"),
    ],
)
def test_an_unknown_field_is_refused_for_each_runtime(tmp_path, entry, field):
    path, message = _refusal(tmp_path, {"roles": {"builder": entry}})
    assert message == (
        f"Invalid 'roles' role 'builder' field {field!r} in {path}: {entry[field]!r} (unknown field)"
    )


@pytest.mark.parametrize("runtime", ["claude", "codex"])
@pytest.mark.parametrize("bad", [None, "missing", "", 1])
@pytest.mark.parametrize("field", ["model", "effort"])
def test_a_model_or_effort_must_be_a_non_empty_string(tmp_path, runtime, bad, field):
    entry = {"runtime": runtime, "model": "m", "effort": "e"}
    if bad == "missing":
        del entry[field]
        shown = None
    else:
        entry[field] = bad
        shown = bad
    path, message = _refusal(tmp_path, {"roles": {"builder": entry}})
    assert message == (
        f"Invalid 'roles' role 'builder' field {field!r} in {path}: {shown!r} (must be a non-empty string)"
    )


# runtime texts


@pytest.mark.parametrize("entry", [{}, {"runtime": None}, {"runtime": 1}, {"runtime": ""}])
def test_a_missing_or_non_string_runtime_is_refused(tmp_path, entry):
    path, message = _refusal(tmp_path, {"roles": {"builder": entry}})
    shown = entry.get("runtime")
    assert message == (
        f"Invalid 'roles' role 'builder' field 'runtime' in {path}: {shown!r} (must be a non-empty string)"
    )


@pytest.mark.parametrize("runtime", ["gpt", "CLAUDE"])
def test_an_unknown_runtime_is_refused(tmp_path, runtime):
    path, message = _refusal(tmp_path, {"roles": {"builder": {"runtime": runtime}}})
    assert message == (
        f"Invalid 'roles' role 'builder' field 'runtime' in {path}: {runtime!r} (must be 'claude' or 'codex')"
    )


# hermes and head


def test_a_hermes_instance_the_base_does_not_hold_is_refused(tmp_path):
    path, message = _refusal(tmp_path, {"roles": {"builder": {"runtime": "hermes", "instance": "nope"}}})
    assert message == (
        f"Invalid 'roles' role 'builder' in {path}: 'nope' (not a name 'hermes_instances' holds)"
    )


def test_a_bad_head_address_is_refused(tmp_path):
    bad = {"repository": "relative", "owner": "alice", "folder": "01"}
    _, message = _refusal(tmp_path, {"roles": {"builder": {"runtime": "head", "head": bad}}})
    assert message.endswith("repository must be an absolute path")


# loading as given


def test_one_entry_of_each_runtime_loads_exactly_as_written(tmp_path):
    roles = {
        "a-claude": {"runtime": "claude", "model": "opus", "effort": "HIGH"},
        "b-codex": {"runtime": "codex", "model": "m", "effort": "low"},
        "c-hermes": {"runtime": "hermes", "instance": "hermes-1"},
        "d-head": {"runtime": "head", "head": HEAD},
    }
    _write_scenario_settings(tmp_path, "alice", {"roles": roles})
    assert _load(tmp_path) == scenario_settings(roles)
