"""Where a Claude session was saved: the config directory, session ids and
the transcript's recorded working directory.

Every test runs against a temporary configuration directory through
CLAUDE_CONFIG_DIR; the real ~/.claude is never read and the claude CLI is
never invoked.
"""

import json
from pathlib import Path

import pytest

from orchestrator.claude_cli import (
    claude_config_dir,
    is_session_id,
    session_start_directory,
)

SESSION_ID = "3f2b8a10-9c4d-4e5f-8a7b-1c2d3e4f5a6b"
OTHER_SESSION_ID = "7a1c9e20-5d3b-4f8a-b2c6-9e0d1a2b3c4f"


def _use_config_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    config = tmp_path / "claude-config"
    config.mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    return config


def _write_transcript(config: Path, project_key: str, session_id: str,
                      lines: list[str]) -> Path:
    project = config / "projects" / project_key
    project.mkdir(parents=True, exist_ok=True)
    transcript = project / f"{session_id}.jsonl"
    transcript.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return transcript


def test_session_id_canonical_is_true() -> None:
    assert SESSION_ID == "3f2b8a10-9c4d-4e5f-8a7b-1c2d3e4f5a6b"
    assert is_session_id(SESSION_ID) is True


@pytest.mark.parametrize(
    "value",
    [
        "3F2B8A10-9C4D-4E5F-8A7B-1C2D3E4F5A6B",  # uppercase
        "not-a-session-id",
    ],
)
def test_session_id_non_canonical_is_false(value: str) -> None:
    assert is_session_id(value) is False


def test_config_dir_env_set(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "somewhere"))
    assert claude_config_dir() == Path(str(tmp_path / "somewhere"))


def test_start_directory_reads_cwd_from_unrelated_project_dir(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    config = _use_config_dir(monkeypatch, tmp_path)
    saved = tmp_path / "work" / "orchestrator"
    _write_transcript(
        config,
        "Users-jane-somewhere-else-entirely",
        SESSION_ID,
        # built with json.dumps, so a temporary root holding a quote, a
        # backslash or any other character JSON escapes changes nothing
        [json.dumps({"type": "user", "cwd": str(saved)}), '{"type": "result"}'],
    )
    assert session_start_directory(SESSION_ID) == saved


def test_start_directory_no_transcript_for_the_id_is_none(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    config = _use_config_dir(monkeypatch, tmp_path)
    _write_transcript(
        config,
        "-home-jane-other",
        OTHER_SESSION_ID,
        ['{"type": "user", "cwd": "/other/session/dir"}'],
    )
    assert session_start_directory(SESSION_ID) is None


def test_start_directory_two_transcripts_is_none(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    config = _use_config_dir(monkeypatch, tmp_path)
    _write_transcript(
        config,
        "-home-jane-one",
        SESSION_ID,
        ['{"type": "user", "cwd": "/first/project/dir"}'],
    )
    _write_transcript(
        config,
        "-home-jane-two",
        SESSION_ID,
        ['{"type": "user", "cwd": "/second/project/dir"}'],
    )
    assert session_start_directory(SESSION_ID) is None
