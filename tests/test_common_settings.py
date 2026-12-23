"""What the settings kinds share: the files each kind lives in and which file a key belongs in."""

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


@pytest.mark.parametrize("key", RUN_KEYS)
def test_a_run_key_belongs_in_the_run_settings_file(tmp_path, key):
    assert settings_file_of(key, tmp_path, "alice") == run_settings_file(tmp_path, "alice")


@pytest.mark.parametrize("key", COMMON_KEYS)
def test_a_common_key_belongs_in_the_base(tmp_path, key):
    assert settings_file_of(key, tmp_path, "alice") == base_path()
