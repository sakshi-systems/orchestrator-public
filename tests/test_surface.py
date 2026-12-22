"""Unit tests for the surface module: the strict form, the integer comparison,
the file's read and write, and the `adopt` command's cases."""

import io
import json
import os
import stat
import subprocess
import sys
import uuid
from types import SimpleNamespace

import pytest

from orchestrator import answer as answer_module
from orchestrator import main as main_module
from orchestrator import surface as surface_module
from orchestrator.errors import SurfaceRefusal
from orchestrator.surface import (
    INSTALL_SURFACE,
    SurfaceVersion,
    adopt,
    check_surface,
    compare_surface,
    format_surface,
    install_surface,
    parse_surface,
    surface_path,
    write_surface,
)
from tests.conftest import REAL_CHECK_SURFACE

MALFORMED = [
    b"0.21.0",
    b"0.21.0\n\n",
    b"0.21.0\r\n",
    b" 0.21.0\n",
    b"0.21.0 \n",
    b"\xef\xbb\xbf0.21.0\n",
    b"v0.21.0\n",
    b"0.21\n",
    b"0.21.0.1\n",
    b"0.21.0-rc1\n",
    b"+0.21.0\n",
    b"0.021.0\n",
    "0.2١.0\n".encode(),
    b"",
]


def _project(tmp_path):
    (tmp_path / ".ai-factory").mkdir()
    return tmp_path


def _assert_one_line(refusal):
    assert str(refusal).splitlines() == [str(refusal)]


def test_install_value_parses():
    assert str(install_surface()) == INSTALL_SURFACE


def test_comparison_is_by_integers_not_text():
    assert compare_surface(SurfaceVersion(0, 9, 0), SurfaceVersion(0, 10, 0)) == "older"
    assert compare_surface(SurfaceVersion(0, 10, 0), SurfaceVersion(0, 9, 0)) == "newer"
    assert compare_surface(SurfaceVersion(0, 9, 0), install_surface()) == "older"
    assert compare_surface(install_surface(), install_surface()) == "equal"


@pytest.mark.parametrize("data", MALFORMED)
def test_malformed_bytes_are_refused_and_left_unchanged(tmp_path, data):
    assert parse_surface(data) is None
    project = _project(tmp_path)
    path = surface_path(project)
    path.write_bytes(data)
    with pytest.raises(SurfaceRefusal) as caught:
        adopt(project)
    assert str(path) in str(caught.value)
    _assert_one_line(caught.value)
    assert path.read_bytes() == data


def test_adopt_without_a_file_writes_the_install_value(tmp_path):
    project = _project(tmp_path)
    install = install_surface()
    assert adopt(project) == f"Recorded surface {install}: the project held none."
    assert surface_path(project).read_bytes() == format_surface(install)


def test_adopt_over_an_older_value_rewrites_it(tmp_path):
    project = _project(tmp_path)
    path = surface_path(project)
    path.write_bytes(format_surface(SurfaceVersion(0, 9, 0)))
    os.chmod(path, 0o644)
    install = install_surface()
    assert adopt(project) == f"Recorded surface {install}: it was 0.9.0."
    assert path.read_bytes() == format_surface(install)
    assert stat.S_IMODE(path.stat().st_mode) == 0o644


def test_adopt_over_an_equal_value_writes_nothing(tmp_path):
    project = _project(tmp_path)
    path = surface_path(project)
    install = install_surface()
    path.write_bytes(format_surface(install))
    before = path.read_bytes()
    assert adopt(project) == f"Surface {install} is already recorded; nothing written."
    assert path.read_bytes() == before


def test_adopt_refuses_a_newer_value(tmp_path):
    project = _project(tmp_path)
    path = surface_path(project)
    install = install_surface()
    newer = SurfaceVersion(install.major + 1, 0, 0)
    path.write_bytes(format_surface(newer))
    with pytest.raises(SurfaceRefusal) as caught:
        adopt(project)
    assert str(caught.value) == (
        f"The project's surface {newer} is newer than this install's {install}; move the install."
    )
    _assert_one_line(caught.value)
    assert path.read_bytes() == format_surface(newer)


def test_adopt_without_ai_factory_refuses_and_creates_nothing(tmp_path):
    with pytest.raises(SurfaceRefusal) as caught:
        adopt(tmp_path)
    assert str(tmp_path) in str(caught.value)
    _assert_one_line(caught.value)
    assert not (tmp_path / ".ai-factory").exists()


def test_an_unreadable_surface_is_not_called_malformed(tmp_path):
    project = _project(tmp_path)
    path = surface_path(project)
    path.mkdir()
    with pytest.raises(SurfaceRefusal) as caught:
        adopt(project)
    assert "cannot be read" in str(caught.value)
    assert str(path) in str(caught.value)
    _assert_one_line(caught.value)
    assert path.is_dir()


def test_adopt_writes_through_a_linked_ai_factory(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    project = tmp_path / "project"
    project.mkdir()
    (project / ".ai-factory").symlink_to(target)
    adopt(project)
    assert (target / "orchestrator-surface").read_bytes() == format_surface(install_surface())


def test_a_write_leaves_no_temporary_file_and_mode_0644(tmp_path):
    project = _project(tmp_path)
    adopt(project)
    folder = project / ".ai-factory"
    assert [p.name for p in folder.iterdir()] == ["orchestrator-surface"]
    assert stat.S_IMODE(surface_path(project).stat().st_mode) == 0o644


# ---------------------------------------------------------------------------
# The check every command that takes a project makes first


def test_check_returns_on_an_equal_value(tmp_path):
    project = _project(tmp_path)
    write_surface(project, install_surface())
    assert check_surface(project) is None


def test_check_refuses_an_older_value_in_one_line_naming_both_and_the_changelog(tmp_path):
    project = _project(tmp_path)
    write_surface(project, SurfaceVersion(0, 9, 0))
    with pytest.raises(SurfaceRefusal) as caught:
        check_surface(project)
    _assert_one_line(caught.value)
    assert "0.9.0" in str(caught.value)
    assert INSTALL_SURFACE in str(caught.value)
    assert "CHANGELOG.md" in str(caught.value)
    assert "orchestrator adopt" in str(caught.value)


def test_check_refuses_a_newer_value_with_the_text_adopt_gives(tmp_path):
    project = _project(tmp_path)
    install = install_surface()
    newer = SurfaceVersion(install.major + 1, 0, 0)
    write_surface(project, newer)
    with pytest.raises(SurfaceRefusal) as from_check:
        check_surface(project)
    with pytest.raises(SurfaceRefusal) as from_adopt:
        adopt(project)
    _assert_one_line(from_check.value)
    assert str(from_check.value) == str(from_adopt.value)
    assert str(newer) in str(from_check.value)
    assert INSTALL_SURFACE in str(from_check.value)
    assert "move the install" in str(from_check.value)


def test_check_refuses_a_project_with_no_file_naming_adopt_and_the_first_entry(tmp_path):
    project = _project(tmp_path)
    with pytest.raises(SurfaceRefusal) as caught:
        check_surface(project)
    _assert_one_line(caught.value)
    assert str(project) in str(caught.value)
    assert "orchestrator adopt" in str(caught.value)
    assert "CHANGELOG.md" in str(caught.value)
    assert "first entry" in str(caught.value)


def test_check_refuses_a_malformed_file_in_one_line(tmp_path):
    project = _project(tmp_path)
    surface_path(project).write_bytes(b"v0.21.0\n")
    with pytest.raises(SurfaceRefusal) as caught:
        check_surface(project)
    _assert_one_line(caught.value)
    assert str(surface_path(project)) in str(caught.value)


def test_check_refuses_a_project_with_no_ai_factory_in_one_line(tmp_path):
    with pytest.raises(SurfaceRefusal) as caught:
        check_surface(tmp_path)
    _assert_one_line(caught.value)
    assert str(tmp_path) in str(caught.value)


# ---------------------------------------------------------------------------
# The check is wired at the one site of every command that takes a project


def _git_project(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    subprocess.run(["git", "init", "-q", str(project)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(project), "config", "user.email", "test@example.com"],
                   check=True, capture_output=True)
    (project / ".ai-factory").mkdir()
    return project


def _isolated_base(tmp_path, monkeypatch):
    base = tmp_path / "base.json"
    base.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("ORCHESTRATOR_CONFIG", str(base))


def _command_lines(project):
    p = str(project)
    return {
        "implement": ["implement", p],
        "test": ["test", p],
        "run": ["run", "implement", "--arg", "roadmap=ROADMAP", p],
        "show": ["show", "--project-dir", p, "--roadmap", "ROADMAP", "--phase", "1"],
        "rollback": ["rollback", "--project-dir", p, "--roadmap", "ROADMAP", "1.1", "start"],
        "sweep": ["sweep", "--project-dir", p, "--roadmap", "ROADMAP", "--phase", "1"],
        "dispose": ["dispose", "--project-dir", p, "--roadmap", "ROADMAP"],
    }


def _run_cli(monkeypatch, argv):
    monkeypatch.setattr(sys, "argv", ["orchestrator", *argv])
    with pytest.raises(SystemExit) as caught:
        main_module.cli()
    return caught.value


@pytest.fixture
def wired(tmp_path, monkeypatch):
    monkeypatch.setattr(surface_module, "check_surface", REAL_CHECK_SURFACE)
    _isolated_base(tmp_path, monkeypatch)
    project = _git_project(tmp_path)
    factory = project / ".ai-factory"
    (factory / "ROADMAP.md").write_text("# Roadmap\n", encoding="utf-8")
    settings = factory / "run-settings" / "test.json"
    settings.parent.mkdir()
    settings.write_text(json.dumps({"usage_threshold_5h": 50}), encoding="utf-8")
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(b"not json")))
    return project


COMMANDS = ["implement", "test", "run", "show", "rollback", "sweep", "dispose"]


@pytest.mark.parametrize("command", COMMANDS)
def test_an_older_project_is_refused_for_its_surface_by_every_command(wired, monkeypatch, capsys, command):
    write_surface(wired, SurfaceVersion(0, 0, 0))
    with pytest.raises(SurfaceRefusal) as expected:
        REAL_CHECK_SURFACE(wired)
    exit_ = _run_cli(monkeypatch, _command_lines(wired)[command])
    captured = capsys.readouterr()
    assert exit_.code == 1
    assert captured.out == ""
    assert captured.err.splitlines()[0] == str(expected.value)


NARROWER = {
    "dispose": "The deposit is not valid JSON",
    "show": "No phase 1 in the roadmap",
    "sweep": "No phase 1 in the roadmap",
    "rollback": "No task '1.1' in the roadmap",
}


@pytest.mark.parametrize("command", COMMANDS)
def test_the_same_project_at_the_install_s_value_meets_the_narrower_refusal(wired, monkeypatch, capsys, command):
    write_surface(wired, install_surface())
    exit_ = _run_cli(monkeypatch, _command_lines(wired)[command])
    captured = capsys.readouterr()
    if command in ("implement", "test", "run"):
        assert str(exit_.code).startswith("Invalid 'usage_threshold_5h'")
    else:
        assert exit_.code == 1
        assert captured.err.splitlines()[0] == NARROWER[command]


def test_a_refused_call_with_a_completion_file_writes_no_proof_and_prints_nothing(
        tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(surface_module, "check_surface", REAL_CHECK_SURFACE)
    _isolated_base(tmp_path, monkeypatch)
    project = _git_project(tmp_path)
    proof = tmp_path / "proof" / "completion.json"
    proof.parent.mkdir()
    with pytest.raises(SurfaceRefusal) as expected:
        REAL_CHECK_SURFACE(project)
    exit_ = _run_cli(monkeypatch, [
        "implement", str(project),
        "--completion-file", str(proof), "--invocation-id", str(uuid.uuid4()),
    ])
    captured = capsys.readouterr()
    assert exit_.code == 1
    assert captured.out == ""
    assert captured.err.splitlines() == [str(expected.value)]
    assert not proof.exists()
    assert not proof.with_name(proof.name + ".tmp").exists()


@pytest.fixture
def check_must_not_run(monkeypatch):
    def forbidden(project_dir):
        raise AssertionError("a call that names no project is never checked")

    monkeypatch.setattr(surface_module, "check_surface", forbidden)


@pytest.mark.parametrize("argv", [["--help"], ["implement", "--help"]])
def test_help_is_never_refused_for_a_project(check_must_not_run, monkeypatch, capsys, argv):
    assert _run_cli(monkeypatch, argv).code == 0


def test_a_call_with_no_command_gets_its_own_refusal(check_must_not_run, monkeypatch, capsys):
    exit_ = _run_cli(monkeypatch, [])
    assert exit_.code == 1
    assert capsys.readouterr().err.startswith("A command is required: ")


def test_adopt_is_never_refused_for_a_project(check_must_not_run, tmp_path, monkeypatch, capsys):
    project = _project(tmp_path)
    monkeypatch.setattr(sys, "argv", ["orchestrator", "adopt", str(project)])
    main_module.cli()
    assert surface_path(project).read_bytes() == format_surface(install_surface())


def test_the_answer_command_is_never_refused_for_a_project(check_must_not_run, tmp_path, monkeypatch):
    deposit = tmp_path / "x.answer"
    monkeypatch.setattr(sys, "argv", ["orchestrator-answer", str(deposit)])
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(b"the answer\n")))
    with pytest.raises(SystemExit) as caught:
        answer_module.cli()
    assert caught.value.code == 0
    assert deposit.exists()
