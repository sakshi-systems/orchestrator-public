"""Unit tests for the surface module: the strict form, the integer comparison,
the file's read and write, and the `adopt` command's cases."""

import os
import stat
import subprocess
import sys
import uuid

import pytest

from orchestrator import main as main_module
from orchestrator import surface as surface_module
from orchestrator.errors import SurfaceRefusal
from orchestrator.surface import (
    INSTALL_SURFACE,
    SurfaceVersion,
    adopt,
    compare_surface,
    format_surface,
    install_surface,
    surface_path,
)
from tests.conftest import REAL_CHECK_SURFACE

def _project(tmp_path):
    (tmp_path / ".ai-factory").mkdir()
    return tmp_path


def test_install_value_parses():
    assert str(install_surface()) == INSTALL_SURFACE


def test_comparison_is_by_integers_not_text():
    assert compare_surface(SurfaceVersion(0, 9, 0), SurfaceVersion(0, 10, 0)) == "older"
    assert compare_surface(SurfaceVersion(0, 10, 0), SurfaceVersion(0, 9, 0)) == "newer"
    assert compare_surface(SurfaceVersion(0, 9, 0), install_surface()) == "older"
    assert compare_surface(install_surface(), install_surface()) == "equal"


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


def test_adopt_writes_through_a_linked_ai_factory(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    project = tmp_path / "project"
    project.mkdir()
    (project / ".ai-factory").symlink_to(target)
    adopt(project)
    assert (target / "orchestrator-surface").read_bytes() == format_surface(install_surface())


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


def _run_cli(monkeypatch, argv):
    monkeypatch.setattr(sys, "argv", ["orchestrator", *argv])
    with pytest.raises(SystemExit) as caught:
        main_module.cli()
    return caught.value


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
