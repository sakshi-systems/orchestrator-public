"""Where a run's evidence may lie, against real git."""

import re
from pathlib import Path

import pytest

from orchestrator.layout import _external_evidence_path
from tests.conftest import git_in


def _repository(tmp_path: Path, name: str) -> Path:
    repository = tmp_path / name
    repository.mkdir()
    git_in(repository, "init", "-q", "-b", "main", ".")
    return repository


def _linked_project(tmp_path: Path) -> tuple[Path, Path, Path]:
    """A project whose `.ai-factory` leads to a folder of a shared repository."""
    project = _repository(tmp_path, "project")
    shared = _repository(tmp_path, "shared")
    folder = shared / "ai-factory" / "project-a"
    folder.mkdir(parents=True)
    project.joinpath(".ai-factory").symlink_to(folder)
    return project, shared, folder


def _refused_as_memory(folder: Path):
    return pytest.raises(
        ValueError,
        match=re.escape(f"outside the project's memory {folder.resolve()}: "))


@pytest.mark.parametrize("candidate", [
    "shared/ai-factory/project-a/evidence",
    "project/.ai-factory/evidence",
    "shared/ai-factory/project-a",
], ids=["by-the-folders-path", "through-the-link", "the-folder-itself"])
def test_a_path_inside_a_linked_memory_is_refused(tmp_path, candidate):
    project, _, folder = _linked_project(tmp_path)

    with _refused_as_memory(folder):
        _external_evidence_path(project, tmp_path / candidate)


def test_a_memory_its_repository_ignores_is_still_refused(tmp_path):
    project, shared, folder = _linked_project(tmp_path)
    shared.joinpath(".gitignore").write_text("ai-factory/\n", encoding="utf-8")

    with _refused_as_memory(folder):
        _external_evidence_path(project, folder / "evidence")


@pytest.mark.parametrize("candidate", [
    "shared/evidence",
    "shared/ai-factory/project-a-evidence",
], ids=["elsewhere-in-its-repository", "a-sibling-sharing-its-name"])
def test_a_path_beside_the_memory_passes_resolved(tmp_path, candidate):
    project, _, _ = _linked_project(tmp_path)

    destination = _external_evidence_path(project, tmp_path / candidate)

    assert destination == (tmp_path / candidate).resolve()


def test_a_project_in_a_subdirectory_keeps_the_whole_worktree_refused(tmp_path):
    project = _repository(tmp_path, "project")
    project.joinpath("sub").mkdir()

    with pytest.raises(
            ValueError,
            match=re.escape(f"outside target Git worktree {project.resolve()}: ")):
        _external_evidence_path(project / "sub", project / "evidence")


def test_a_project_without_ai_factory_takes_an_outside_path(tmp_path):
    project = _repository(tmp_path, "project")

    destination = _external_evidence_path(project, tmp_path / "evidence")

    assert destination == (tmp_path / "evidence").resolve()
    assert not project.joinpath(".ai-factory").exists()
