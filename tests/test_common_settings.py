"""What the settings kinds share: the files each kind lives in and which file a key belongs in."""

from pathlib import Path

import pytest

from orchestrator.common_settings import (
    COMMON_KEYS,
    RUN_KEYS,
    base_path,
    run_settings_file,
    scenario_settings_file,
    settings_file_of,
)


def test_the_files_are_named_under_the_project_by_slug(tmp_path):
    assert run_settings_file(tmp_path, "alice") == tmp_path / ".ai-factory" / "run-settings" / "alice.json"
    assert (
        scenario_settings_file(tmp_path, "alice")
        == tmp_path / ".ai-factory" / "scenario-settings" / "alice.json"
    )


def test_a_run_that_knows_no_slug_names_the_file_by_a_placeholder(tmp_path):
    assert run_settings_file(tmp_path, None) == tmp_path / ".ai-factory" / "run-settings" / "<slug>.json"
    assert scenario_settings_file(tmp_path, "") == tmp_path / ".ai-factory" / "scenario-settings" / "<slug>.json"


def test_without_a_project_the_files_are_named_project_relative():
    assert run_settings_file(None, "alice") == Path(".ai-factory/run-settings/alice.json")
    assert scenario_settings_file(None, None) == Path(".ai-factory/scenario-settings/<slug>.json")


@pytest.mark.parametrize("key", RUN_KEYS)
def test_a_run_key_belongs_in_the_run_settings_file(tmp_path, key):
    assert settings_file_of(key, tmp_path, "alice") == run_settings_file(tmp_path, "alice")


def test_an_unknown_key_belongs_in_no_file(tmp_path):
    assert settings_file_of("teams", tmp_path, "alice") is None


def test_heads_belong_in_the_scenario_engine_s_file(tmp_path):
    assert settings_file_of("heads", tmp_path, "alice") == scenario_settings_file(tmp_path, "alice")


@pytest.mark.parametrize("key", COMMON_KEYS)
def test_a_common_key_belongs_in_the_base(tmp_path, key):
    assert settings_file_of(key, tmp_path, "alice") == base_path()
