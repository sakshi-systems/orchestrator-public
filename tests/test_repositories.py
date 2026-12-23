"""The run's tree found from the tree on disk, against real git."""

from pathlib import Path

import pytest

from orchestrator.errors import HaltError
from orchestrator.ports import Repository
from orchestrator.repositories import find_run_tree, require_clean_tree, task_bases
from tests.conftest import git_in


def _project(tmp_path: Path, name: str) -> Path:
    """A project repository at a base commit, no `.ai-factory` yet."""
    project = tmp_path / name
    project.mkdir()
    (project / "code.txt").write_text("base\n", encoding="utf-8")
    git_in(project, "init", "-q", "-b", "main", ".")
    git_in(project, "add", "-A")
    git_in(project, "commit", "-q", "-m", "the base")
    return project


def _shared_repository(tmp_path: Path) -> Path:
    """A repository built to hold several projects' artifact folders."""
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "README.md").write_text("shared\n", encoding="utf-8")
    git_in(shared, "init", "-q", "-b", "main", ".")
    git_in(shared, "add", "-A")
    git_in(shared, "commit", "-q", "-m", "the base")
    return shared


def test_a_link_finds_the_repository_ai_factory_leads_to(tmp_path):
    project = _project(tmp_path, "project")
    shared = _shared_repository(tmp_path)
    folder = shared / "ai-factory" / "project-a"
    folder.mkdir(parents=True)
    (folder / "plans").mkdir()
    (folder / "plans" / "01-slug.md").write_text("# Plan\n", encoding="utf-8")
    project.joinpath(".ai-factory").symlink_to(folder)

    tree = find_run_tree(project)

    assert len(tree) == 2
    project_repository, other = tree
    assert project_repository == Repository(directory=project, folder=None)
    assert other == Repository(directory=project / ".ai-factory",
                               folder="ai-factory/project-a/")
    assert project_repository.label == "the project's repository"
    assert other.label == (
        "the repository holding `.ai-factory`, its folder `ai-factory/project-a/`"
    )
    assert project_repository.stage == ("add", "-A")
    assert other.stage == ("add", "-A", ".")
    # The other repository's index is shared with the other projects it
    # holds, so the two repositories never take one scope.
    assert project_repository.scope == ()
    assert other.scope == ("--", ".")
    assert project_repository.scope != other.scope
    assert project_repository.named("01-slug") == "01-slug"
    assert other.named("01-slug") == "ai-factory/project-a/01-slug"


def test_a_link_into_an_ignored_folder_leaves_the_project_s_repository_alone(
        tmp_path):
    project = _project(tmp_path, "project")
    shared = _shared_repository(tmp_path)
    (shared / ".gitignore").write_text("ai-factory/\n", encoding="utf-8")
    git_in(shared, "add", "-A")
    git_in(shared, "commit", "-q", "-m", "the ignore file")
    folder = shared / "ai-factory" / "project-a"
    folder.mkdir(parents=True)
    (folder / "notes.md").write_text("untracked\n", encoding="utf-8")
    project.joinpath(".ai-factory").symlink_to(folder)

    assert find_run_tree(project) == (Repository(directory=project, folder=None),)


def test_an_ai_factory_repository_of_its_own_is_found_with_an_empty_folder(
        tmp_path):
    project = _project(tmp_path, "project")
    factory = project / ".ai-factory"
    factory.mkdir()
    git_in(factory, "init", "-q", "-b", "main", ".")

    tree = find_run_tree(project)

    assert len(tree) == 2
    other = tree[1]
    assert other == Repository(directory=factory, folder="")
    assert other.label == "the repository holding `.ai-factory`, which is its root"
    assert other.stage == ("add", "-A", ".")
    assert other.scope == ("--", ".")
    # The repository is the project's alone, so its names are the project's
    # repository's.
    assert other.named("01-slug") == "01-slug"


def test_each_base_belongs_to_its_own_repository(tmp_path):
    project = _project(tmp_path, "project")
    shared = _shared_repository(tmp_path)
    (shared / "more.txt").write_text("more\n", encoding="utf-8")
    git_in(shared, "add", "-A")
    git_in(shared, "commit", "-q", "-m", "a second commit")
    folder = shared / "ai-factory" / "project-a"
    folder.mkdir(parents=True)
    project.joinpath(".ai-factory").symlink_to(folder)

    tree = find_run_tree(project)

    assert len(tree) == 2
    project_head = git_in(project, "rev-parse", "HEAD").strip()
    shared_head = git_in(shared, "rev-parse", "HEAD").strip()
    assert project_head != shared_head
    assert task_bases(tree) == (project_head, shared_head)


def test_the_tree_s_check_counts_untracked_files_and_passes_over_ignored_ones(tmp_path):
    project = _project(tmp_path, "project")
    (project / ".gitignore").write_text("ignored.txt\n", encoding="utf-8")
    git_in(project, "add", "-A")
    git_in(project, "commit", "-q", "-m", "the ignore file")
    git_in(project, "config", "status.showUntrackedFiles", "no")
    tree = (Repository(directory=project, folder=None),)
    (project / "ignored.txt").write_text("passed over\n", encoding="utf-8")
    require_clean_tree(tree)

    (project / "new.txt").write_text("counted\n", encoding="utf-8")

    with pytest.raises(HaltError) as halt:
        require_clean_tree(tree)
    assert "new.txt" in str(halt.value)
    assert "ignored.txt" not in str(halt.value)


def _linked_project(tmp_path: Path) -> tuple[Path, Path]:
    """A project whose `.ai-factory` links into a folder of a shared
    repository, everything committed in both, so both start clean."""
    project = _project(tmp_path, "project")
    shared = _shared_repository(tmp_path)
    folder = shared / "ai-factory" / "project-a"
    folder.mkdir(parents=True)
    (folder / "notes.md").write_text("base\n", encoding="utf-8")
    git_in(shared, "add", "-A")
    git_in(shared, "commit", "-q", "-m", "the project's folder")
    project.joinpath(".ai-factory").symlink_to(folder)
    git_in(project, "add", "-A")
    git_in(project, "commit", "-q", "-m", "the link")
    require_clean_tree(find_run_tree(project))
    return project, shared


def test_a_change_outside_the_project_s_folder_leaves_the_tree_clean(tmp_path):
    project, shared = _linked_project(tmp_path)
    (shared / "README.md").write_text("another project's change\n", encoding="utf-8")

    require_clean_tree(find_run_tree(project))


def test_every_unclean_repository_is_named_in_the_tree_s_order(tmp_path):
    project, shared = _linked_project(tmp_path)
    (project / "code.txt").write_text("half done\n", encoding="utf-8")
    (shared / "ai-factory" / "project-a" / "notes.md").write_text("changed\n", encoding="utf-8")
    tree = find_run_tree(project)

    with pytest.raises(HaltError) as halt:
        require_clean_tree(tree)

    assert str(halt.value).splitlines() == [
        "A task's first start needs a clean tree",
        tree[0].label,
        " M code.txt",
        tree[1].label,
        " M ai-factory/project-a/notes.md",
    ]
