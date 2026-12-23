"""The `sweep` command over a built project tree: a finished phase swept to
nothing while another phase's tree stands, a finished group's reviews and test
runs going whatever the roadmap is named; a phase that holds an open task
refused with nothing removed; a phase the roadmap lacks refused; and the named
roadmap's segment and the flat pair both, an unfinished group of the same slug
staying."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from orchestrator.surface import install_surface, write_surface
from tests.conftest import git_environment
from tests.run_tree import build

REPO = Path(__file__).resolve().parents[1]


def _sweep(
    root: Path, *arguments: str, roadmap: str | None = "ROADMAP", cwd: Path = REPO,
) -> subprocess.CompletedProcess[bytes]:
    """Run the sweep command as a client runs it, against the tree built
    under `root`, with the machine's base the tree carries and git's
    configuration files silenced, so the command reads no config of the
    machine it runs on. The required `--roadmap` is given as `roadmap` where
    the arguments name none; None leaves the option out."""
    if roadmap is not None and "--roadmap" not in arguments:
        arguments = ("--roadmap", roadmap, *arguments)
    environment = git_environment()
    environment["ORCHESTRATOR_CONFIG"] = str(root / "base.json")
    return subprocess.run(
        [sys.executable, "-m", "orchestrator.main", "sweep", *arguments],
        cwd=cwd, env=environment, capture_output=True,
    )


def _project(tmp_path: Path) -> Path:
    project = build(tmp_path)
    write_surface(project, install_surface())
    return project


def _factory_files(project: Path) -> dict[str, bytes]:
    """Every file under `.ai-factory`, by its path relative to the factory
    and by its bytes, so a refusal is seen to remove nothing and a sweep's
    whole reach is seen at once."""
    factory = project / ".ai-factory"
    return {
        path.relative_to(factory).as_posix(): path.read_bytes()
        for path in sorted(factory.rglob("*"))
        if path.is_file()
    }


def _check_lines(project: Path, relpath: str, numbers: tuple[str, ...]) -> None:
    """Check the roadmap lines of the given task numbers — the closed phase
    the sweep takes."""
    path = project / ".ai-factory" / relpath
    lines = path.read_text(encoding="utf-8").splitlines()
    wanted = list(numbers)
    for i, line in enumerate(lines):
        for number in wanted:
            if line.lstrip().startswith(f"- [ ] **{number} "):
                lines[i] = line.replace("- [ ]", "- [x]", 1)
                wanted.remove(number)
    assert not wanted, f"lines not found: {wanted}"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _done(project: Path, stem: str, segment: str | None = None) -> None:
    """Close a group's record the way a landed task's reads."""
    directory = project / ".ai-factory" / "plans"
    if segment is not None:
        directory = directory / segment
    (directory / f"{stem}.json").write_text(json.dumps({"step": "done"}), encoding="utf-8")


def _write(project: Path, dirname: str, name: str, text: str = "planted\n", segment: str | None = None) -> None:
    directory = project / ".ai-factory" / dirname
    if segment is not None:
        directory = directory / segment
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_text(text, encoding="utf-8")


def _assert_swept(project: Path, before: dict[str, bytes], swept: set[str]) -> None:
    """Exactly the named files are gone and every other byte of the tree
    stands as it stood."""
    assert _factory_files(project) == {
        name: content for name, content in before.items() if name not in swept
    }


def _assert_refused(project: Path, line: str, *arguments: str) -> None:
    before = _factory_files(project)
    result = _sweep(project.parent, "--project-dir", str(project), *arguments)
    assert result.returncode == 1
    assert result.stdout == b""
    assert result.stderr == f"{line}\n".encode("utf-8")
    assert _factory_files(project) == before


# ---------------------------------------------------------------------------
# --- a finished phase, swept to nothing ---
# ---------------------------------------------------------------------------

def test_a_finished_phase_is_swept_to_nothing_while_another_phase_s_tree_stands(tmp_path):
    project = _project(tmp_path)
    _check_lines(project, "ROADMAP.md", ("1.2", "1.3", "1.4"))
    _done(project, "02-1-2-beta")
    _done(project, "03-1-3-gamma")
    # The finished group of Phase 2 stays, and the test run planted on a Phase 1
    # slug goes with the rest of its group.
    _write(project, "plans", "05-2-1-epsilon.md", "# Plan: 2.1 — Epsilon\n")
    _done(project, "05-2-1-epsilon")
    _write(project, "plan-reviews", "05-2-1-epsilon-plan-review-1.md")
    _write(project, "reviews", "05-2-1-epsilon-implementer-1.md")
    _write(project, "reviews", "05-2-1-epsilon-review-1.md")
    _write(project, "dispositions", "05-2-1-epsilon.json", "{}\n")
    _write(project, "test-runs", "01-1-1-alpha-test-1.txt")
    before = _factory_files(project)

    result = _sweep(project.parent, "--project-dir", str(project), "--phase", "1")

    assert result.returncode == 0, result.stderr.decode("utf-8")
    assert result.stdout == json.dumps({"version": 4, "phase": 1}, indent=2).encode("utf-8") + b"\n"
    _assert_swept(project, before, {
        "plans/01-1-1-alpha.md", "plans/01-1-1-alpha.json",
        "plans/02-1-2-beta.md", "plans/02-1-2-beta.json",
        "plans/03-1-3-gamma.md", "plans/03-1-3-gamma.json",
        "plan-reviews/01-1-1-alpha-plan-review-1.md",
        "plan-reviews/01-1-1-alpha-plan-review-2.md",
        "plan-reviews/02-1-2-beta-plan-review-1.md",
        "plan-reviews/03-1-3-gamma-plan-review-1.md",
        "reviews/01-1-1-alpha-implementer-1.md",
        "reviews/01-1-1-alpha-review-1.md",
        "reviews/02-1-2-beta-implementer-1.md",
        "reviews/02-1-2-beta-review-1.md",
        "reviews/03-1-3-gamma-implementer-1.md",
        "dispositions/01-1-1-alpha.json",
        "dispositions/02-1-2-beta.json",
        "test-runs/01-1-1-alpha-test-1.txt",
    })


def test_a_sweep_repeated_after_it_ran_prints_the_same_object_and_removes_nothing(tmp_path):
    project = _project(tmp_path)
    _check_lines(project, "ROADMAP.md", ("1.2", "1.3", "1.4"))
    _done(project, "02-1-2-beta")
    _done(project, "03-1-3-gamma")
    first = _sweep(project.parent, "--project-dir", str(project), "--phase", "1")
    assert first.returncode == 0, first.stderr.decode("utf-8")
    after_first = _factory_files(project)

    second = _sweep(project.parent, "--project-dir", str(project), "--phase", "1")

    assert second.returncode == 0, second.stderr.decode("utf-8")
    assert second.stdout == first.stdout
    assert _factory_files(project) == after_first


def test_a_group_an_earlier_attempt_left_unfinished_stays(tmp_path):
    project = _project(tmp_path)
    _check_lines(project, "ROADMAP.md", ("1.2", "1.3", "1.4"))
    _done(project, "03-1-3-gamma")
    # Beta's line is checked but its group never closed: the group stays
    # whole, and Alpha's finished group still goes.
    before = _factory_files(project)

    result = _sweep(project.parent, "--project-dir", str(project), "--phase", "1")

    assert result.returncode == 0, result.stderr.decode("utf-8")
    assert result.stdout == json.dumps({"version": 4, "phase": 1}, indent=2).encode("utf-8") + b"\n"
    _assert_swept(project, before, {
        "plans/01-1-1-alpha.md", "plans/01-1-1-alpha.json",
        "plan-reviews/01-1-1-alpha-plan-review-1.md",
        "plan-reviews/01-1-1-alpha-plan-review-2.md",
        "reviews/01-1-1-alpha-implementer-1.md",
        "reviews/01-1-1-alpha-review-1.md",
        "dispositions/01-1-1-alpha.json",
        "plans/03-1-3-gamma.md", "plans/03-1-3-gamma.json",
        "plan-reviews/03-1-3-gamma-plan-review-1.md",
        "reviews/03-1-3-gamma-implementer-1.md",
    })


# ---------------------------------------------------------------------------
# --- the refusals ---
# ---------------------------------------------------------------------------

def test_a_phase_that_holds_an_open_task_is_refused_and_nothing_is_removed(tmp_path):
    project = _project(tmp_path)
    _assert_refused(
        project, "Phase 1 holds a task that is not done: 1.2, 1.3, 1.4", "--phase", "1",
    )


def test_a_later_group_s_unreadable_record_halts_before_the_earlier_groups_are_removed(tmp_path):
    project = _project(tmp_path)
    _check_lines(project, "ROADMAP.md", ("1.2", "1.3", "1.4"))
    _done(project, "02-1-2-beta")
    (project / ".ai-factory" / "plans" / "03-1-3-gamma.json").write_text("not json", encoding="utf-8")

    # Every group's record is read before the first group is removed, so the
    # halt names the record and leaves the whole phase's tree standing —
    # Alpha's and Beta's included, though their own records read fine.
    _assert_refused(project, "Sidecar is not valid JSON", "--phase", "1")


# ---------------------------------------------------------------------------
# --- the named roadmap's segment and the flat pair both ---
# ---------------------------------------------------------------------------

def test_the_named_roadmap_s_segment_is_swept_and_its_unfinished_group_stays(tmp_path):
    project = _project(tmp_path)
    _check_lines(project, "roadmaps/named.md", ("7.1",))
    _done(project, "01-7-1-eta", segment="named")
    # An unfinished attempt of the same slug, and a disposition record and a
    # test run of the finished group under the segment: the attempt stays whole,
    # and the record and the test run go with the finished group.
    _write(project, "plans", "02-7-1-eta.md", "# Plan: 7.1 — Eta\n", segment="named")
    _write(project, "plans", "02-7-1-eta.json", json.dumps({"step": "implemented:1"}), segment="named")
    _write(project, "plan-reviews", "02-7-1-eta-plan-review-1.md", segment="named")
    _write(project, "reviews", "02-7-1-eta-implementer-1.md", segment="named")
    _write(project, "dispositions", "01-7-1-eta.json", "{}\n", segment="named")
    _write(project, "test-runs", "01-7-1-eta-test-1.txt", segment="named")
    before = _factory_files(project)

    result = _sweep(project.parent, "--project-dir", str(project), "--roadmap", "named", "--phase", "7")

    assert result.returncode == 0, result.stderr.decode("utf-8")
    assert result.stdout == json.dumps({"version": 4, "phase": 7}, indent=2).encode("utf-8") + b"\n"
    _assert_swept(project, before, {
        "plans/named/01-7-1-eta.md", "plans/named/01-7-1-eta.json",
        "plan-reviews/named/01-7-1-eta-plan-review-1.md",
        "reviews/named/01-7-1-eta-implementer-1.md",
        "dispositions/named/01-7-1-eta.json",
        "test-runs/named/01-7-1-eta-test-1.txt",
    })
    # The directories a sweep empties stay.
    factory = project / ".ai-factory"
    assert (factory / "plans" / "named").is_dir()
    assert (factory / "plan-reviews" / "named").is_dir()
    assert (factory / "reviews" / "named").is_dir()
    assert (factory / "dispositions" / "named").is_dir()
