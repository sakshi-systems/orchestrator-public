"""The retrospective's two commands over real git: the list `start-retrospective`
gives with the path it prints, and the range, the files and the refusals of
`measure`, its copies found by a stand-in `jscpd`."""

import json
import os
import shlex
import shutil
from pathlib import Path

import pytest

from orchestrator import measure_prose as measure_prose_module
from orchestrator.commands import CommandStep
from orchestrator.errors import HaltError
from orchestrator.ports import StepCall
from orchestrator.run_data import object_text
from orchestrator.user_slug import USER_SLUG_MISSING
from tests.conftest import EMPTY_COPIES_REPORT, git_in, jscpd_stand_in

_PRUNE = "Roadmap prune"


@pytest.fixture(autouse=True)
def _no_global_git_configuration(monkeypatch):
    """The product's git and the test's read the same configuration, and a slug
    comes from the repository's own or from nothing."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


@pytest.fixture
def jscpd(tmp_path, monkeypatch):
    """A `jscpd` that finds no copy, first on the `PATH`; the value is the
    record of its last call. No language model is loaded."""
    record = jscpd_stand_in(tmp_path / "bin", EMPTY_COPIES_REPORT)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"), prepend=os.pathsep)
    monkeypatch.setattr(measure_prose_module, "page_findings", lambda pages: {})
    return record


def _write_files(directory, files):
    for name, text in files.items():
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _init(directory, email="dev@example.com"):
    directory.mkdir(parents=True, exist_ok=True)
    git_in(directory, "init", "-q", "-b", "main", ".")
    if email:
        git_in(directory, "config", "user.email", email)
        git_in(directory, "config", "user.name", "Dev")


def _keep_memory_out(project):
    """Keep the memory that lies in or beside the project out of its history."""
    (project / ".git" / "info").mkdir(exist_ok=True)
    (project / ".git" / "info" / "exclude").write_text(".ai-factory\n", encoding="utf-8")


def _committed(monkeypatch, repository, message, files, *, at):
    """Commit `files` at the time `at`, in seconds, and return the hash."""
    _write_files(repository, files)
    git_in(repository, "add", "-A")
    monkeypatch.setenv("GIT_COMMITTER_DATE", f"@{at} +0000")
    git_in(repository, "commit", "-q", "--allow-empty", "-m", message)
    return git_in(repository, "rev-parse", "HEAD").strip()


def _run(tmp_path, project, name, named=None):
    """Run the command `name`, and return its result and its deposit."""
    calls = tmp_path / "calls"
    step = CommandStep(project_dir=project, calls=calls, roadmap=None)
    place = (f"0-{name}",)
    result = step(StepCall(name, {}, place, named or {}))
    deposit = (calls / f"0-{name}.answer").read_text(encoding="utf-8")
    return result, deposit


def _measure(tmp_path, project):
    """Run `measure` over a path outside the memory, and return that path, the
    result and the deposit."""
    retro = tmp_path / "retro" / "0001"
    result, deposit = _run(tmp_path, project, "measure", {"retro": str(retro)})
    assert result.outcome == "measured"
    return retro, result, deposit


def _laid(retro, kind):
    path = Path(f"{retro}-{kind}.json")
    return json.loads(path.read_text(encoding="utf-8"))


def _closed_text(roadmaps):
    return json.dumps({"version": 5, "roadmaps": roadmaps}, ensure_ascii=False, indent=2)


def test_the_account_lists_every_part_of_the_memory(tmp_path):
    project = tmp_path / "project"
    _init(project)
    memory = project / ".ai-factory"
    _write_files(memory, {
        "roadmaps/dana.md": "# Roadmap\n\n## Phase 1 — Widgets\n\n- [x] **1.1 — Build** — done\n",
        "rescue-reports/1-1-first.md": "a report\n",
        "rescue-reports/old/2-1-second.md": "another\n",
        "chronicle/2026-01-02.md": "a day\n",
        "chronicle/2026-01-01.md": "the day before\n",
        "chronicle/notes.txt": "no entry\n",
        "architects/alice/12/0.md": "a snapshot\n",
        "architects/alice/team.json": "{}\n",
        "architects/alice/draft/0.md": "no head\n",
        "architects/bob/7/0.md": "a snapshot\n",
    })

    result, deposit = _run(tmp_path, project, "start-retrospective")

    closed = _closed_text([{"roadmap": "dana", "lines": 3, "phases": [{"phase": 1, "title": "Phase 1 — Widgets"}]}])
    assert result.outcome == "started"
    assert deposit == "\n\n".join([
        closed,
        f"The rescue reports:\n{memory}/rescue-reports/1-1-first.md\n{memory}/rescue-reports/old/2-1-second.md",
        f"The chronicle's files:\n{memory}/chronicle/2026-01-01.md\n{memory}/chronicle/2026-01-02.md",
        f"The heads' folders:\n{memory}/architects/alice/12\n{memory}/architects/bob/7",
        "started\n",
    ])
    assert not (memory / "retrospectives").exists()


def test_an_empty_memory_is_listed_as_none(tmp_path):
    project = tmp_path / "project"
    _init(project)
    (project / ".ai-factory").mkdir()

    result, deposit = _run(tmp_path, project, "start-retrospective")

    assert result.outcome == "started"
    assert deposit == "\n\n".join([
        _closed_text([]),
        "The rescue reports:\nnone",
        "The chronicle's files:\nnone",
        "The heads' folders:\nnone",
        "started\n",
    ])
    assert list((project / ".ai-factory").iterdir()) == []


@pytest.mark.parametrize(("standing", "number"), [
    ((), "0001"),
    (("0009-text.md", "0010-code.json"), "0011"),
], ids=["no-folder", "one-above-the-highest"])
def test_the_printed_path_holds_the_next_number(tmp_path, standing, number):
    project = tmp_path / "project"
    _init(project)
    folder = project / ".ai-factory" / "retrospectives" / "dev"
    (project / ".ai-factory").mkdir()
    _write_files(folder, {name: "x\n" for name in standing})

    result, _ = _run(tmp_path, project, "start-retrospective")

    assert result.printed == {"retro": str(folder / number)}


def test_no_slug_halts_the_start(tmp_path):
    project = tmp_path / "project"
    _init(project, email=None)

    with pytest.raises(HaltError) as caught:
        _run(tmp_path, project, "start-retrospective")

    assert str(caught.value) == USER_SLUG_MISSING


def test_a_measure_with_no_retro_names_the_command(tmp_path):
    with pytest.raises(HaltError) as caught:
        _run(tmp_path, tmp_path / "project", "measure")

    assert str(caught.value).splitlines()[1:] == ["measure"]


def test_the_range_begins_at_the_first_parent_s_commit_that_stood_at_the_last_prune(
    tmp_path, monkeypatch, jscpd,
):
    memories = tmp_path / "memories"
    _init(memories)
    project = tmp_path / "project"
    _init(project)
    (memories / "project").mkdir()
    (project / ".ai-factory").symlink_to(memories / "project")
    _keep_memory_out(project)

    _committed(monkeypatch, memories, _PRUNE, {"project/a.md": "1\n"}, at=1_000)
    _committed(monkeypatch, memories, _PRUNE, {"project/a.md": "2\n"}, at=3_000)
    _committed(monkeypatch, memories, _PRUNE, {"other/a.md": "1\n"}, at=8_000)
    _committed(monkeypatch, memories, f"{_PRUNE} of something", {"project/a.md": "3\n"}, at=8_500)
    _committed(monkeypatch, memories, f"A later write\n\n{_PRUNE}", {"project/a.md": "4\n"}, at=9_000)

    _committed(monkeypatch, project, "first", {"a.py": "a = 1\n"}, at=1_500)
    git_in(project, "checkout", "-q", "-b", "side")
    _committed(monkeypatch, project, "on the branch", {"b.py": "b = 1\n"}, at=2_800)
    git_in(project, "checkout", "-q", "main")
    stood = _committed(monkeypatch, project, "before the prune", {"a.py": "a = 2\n"}, at=2_000)
    monkeypatch.setenv("GIT_COMMITTER_DATE", "@5000 +0000")
    git_in(project, "merge", "-q", "--no-ff", "-m", "the merge", "side")
    head = _committed(monkeypatch, project, "after the prune", {"a.py": "a = 3\n"}, at=6_000)

    retro, _, deposit = _measure(tmp_path, project)

    code = _laid(retro, "code")
    assert (code["from"], code["to"]) == (stood, head)
    assert stood in deposit
    assert head in deposit


@pytest.mark.parametrize("pruned_at", [None, 500], ids=["no-prune", "project-younger-than-the-prune"])
def test_the_range_begins_at_the_first_commit(tmp_path, monkeypatch, jscpd, pruned_at):
    project = tmp_path / "project"
    _init(project)
    memory = project / ".ai-factory"
    _init(memory)
    message = "a write" if pruned_at is None else _PRUNE
    _committed(monkeypatch, memory, message, {"a.md": "1\n"}, at=pruned_at or 500)
    _keep_memory_out(project)
    first = _committed(monkeypatch, project, "first", {"a.py": "a = 1\n"}, at=1_000)
    head = _committed(monkeypatch, project, "second", {"a.py": "a = 2\n"}, at=2_000)

    retro, _, _ = _measure(tmp_path, project)

    code = _laid(retro, "code")
    assert (code["from"], code["to"]) == (first, head)


def test_the_memory_and_markdown_are_left_out_of_the_code(tmp_path, monkeypatch, jscpd):
    project = tmp_path / "project"
    _init(project)
    _committed(monkeypatch, project, "first", {
        "a.py": "a = 1\n",
        "notes.md": "notes\n",
        ".ai-factory/tool.py": "b = 1\n",
        "sub/.ai-factory/tool.py": "c = 1\n",
    }, at=1_000)

    retro, _, _ = _measure(tmp_path, project)

    assert [entry["path"] for entry in _laid(retro, "code")["files"]] == ["a.py"]
    assert json.loads(jscpd.read_text(encoding="utf-8"))["files"] == ["a.py"]


def test_docs_held_at_the_first_end_alone_are_measured(tmp_path, monkeypatch, jscpd):
    project = tmp_path / "project"
    _init(project)
    _committed(monkeypatch, project, "first", {"a.py": "a = 1\n", "docs/page.md": "A page.\n"}, at=1_000)
    (project / "docs" / "page.md").unlink()
    _committed(monkeypatch, project, "the page goes", {}, at=2_000)
    # No memory lies here, so no prune is told and the range is the whole history.
    (project / ".ai-factory").mkdir()

    retro, _, deposit = _measure(tmp_path, project)

    assert [entry["path"] for entry in _laid(retro, "prose")["files"]] == ["docs/page.md"]
    assert f"{retro}-code.json" in deposit
    assert f"{retro}-prose.json" in deposit


def test_docs_held_at_neither_end_are_not_measured(tmp_path, monkeypatch, jscpd):
    project = tmp_path / "project"
    _init(project)
    _committed(monkeypatch, project, "first", {"a.py": "a = 1\n"}, at=1_000)
    (project / ".ai-factory").mkdir()

    retro, _, deposit = _measure(tmp_path, project)

    assert not Path(f"{retro}-prose.json").exists()
    laid = [line for line in deposit.splitlines() if line.startswith(str(retro))]
    assert laid == [f"{retro}-code.json"]


def test_a_laid_file_is_what_the_command_line_prints(tmp_path, monkeypatch, jscpd):
    project = tmp_path / "project"
    _init(project)
    _committed(monkeypatch, project, "first", {"a.py": "a = 1\n", "docs/page.md": "A page.\n"}, at=1_000)
    (project / ".ai-factory").mkdir()

    retro, _, _ = _measure(tmp_path, project)

    for kind in ("code", "prose"):
        text = Path(f"{retro}-{kind}.json").read_bytes().decode("utf-8")
        assert text == object_text(json.loads(text)), kind
        assert text.endswith("}\n"), kind


def test_a_missing_jscpd_halts_and_lays_neither_file(tmp_path, monkeypatch):
    project = tmp_path / "project"
    _init(project)
    _committed(monkeypatch, project, "first", {"a.py": "a = 1\n", "docs/page.md": "A page.\n"}, at=1_000)
    # The memory is a repository of its own, so that its log is asked by this git.
    _keep_memory_out(project)
    _init(project / ".ai-factory")
    _committed(monkeypatch, project / ".ai-factory", "a write", {"a.md": "1\n"}, at=1_000)
    git = shutil.which("git")
    assert git is not None
    folder = tmp_path / "only-git"
    folder.mkdir()
    (folder / "git").write_text(f'#!/bin/sh\nexec {shlex.quote(git)} "$@"\n', encoding="utf-8")
    (folder / "git").chmod(0o755)
    monkeypatch.setenv("PATH", str(folder))
    retro = tmp_path / "retro" / "0001"

    with pytest.raises(HaltError) as caught:
        _run(tmp_path, project, "measure", {"retro": str(retro)})

    first, refusal = str(caught.value).splitlines()
    assert first == "The measures could not be taken"
    assert refusal.startswith("jscpd cannot be started")
    assert not Path(f"{retro}-code.json").exists()
    assert not Path(f"{retro}-prose.json").exists()
