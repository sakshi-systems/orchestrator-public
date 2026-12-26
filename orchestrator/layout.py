"""Named-roadmap resolution at assembly: the roadmap in play, its test sibling, and the per-roadmap artifact subdirectory; and the names of a project's roadmaps."""

from __future__ import annotations

import subprocess
from pathlib import Path

from foundation.git_runner import run_git_sync

from .errors import HaltError


def _external_evidence_path(project_dir: Path, candidate: Path) -> Path:
    """Resolve an evidence destination outside the target's Git worktree and
    outside the folder its `.ai-factory` resolves to."""
    try:
        target = project_dir.resolve()
        destination = candidate.resolve()
        result = run_git_sync(["rev-parse", "--show-toplevel"], cwd=target)
        root_text = result.stdout.removesuffix("\n")
        if result.returncode != 0 or not root_text:
            raise ValueError(f"Cannot resolve target Git worktree: {target}")
        root = Path(root_text).resolve()
        if destination.is_relative_to(root):
            raise ValueError(f"Evidence path must be outside target Git worktree {root}: {destination}")
        # A linked `.ai-factory` can lie in another repository, and the run
        # commits that folder too, so only the folder itself is refused.
        memory = (target / ".ai-factory").resolve()
        if destination.is_relative_to(memory):
            raise ValueError(f"Evidence path must be outside the project's memory {memory}: {destination}")
        return destination
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as e:
        raise ValueError(f"Invalid external evidence path: {e}") from e


def _resolve_run_roadmap_relpath(project_dir: Path, roadmap: str) -> str:
    """The roadmap `orchestrator run` works on: the file the kinds that read the
    declared ``roadmap`` argument mapped it to, mapped no further here. A
    missing file halts and names that file.
    """
    if not (project_dir / ".ai-factory" / roadmap).exists():
        raise HaltError(f"The roadmap does not exist: .ai-factory/{roadmap}")
    return roadmap


def _tests_sibling(relpath: str) -> str:
    """Derive the test-roadmap sibling path from the roadmap in play."""
    if relpath == "ROADMAP.md":
        return "ROADMAP_TESTS.md"
    path = Path(relpath)
    return str(path.parent / f"{path.stem}-tests{path.suffix}")


def _artifact_subdir(relpath: str) -> str | None:
    """Key artifact dirs by the roadmap file's stem; the default pair stays flat (None)."""
    if relpath in ("ROADMAP.md", "ROADMAP_TESTS.md"):
        return None
    stem = Path(relpath).stem.removesuffix("-tests")
    return stem or Path(relpath).stem


def _roadmap_relpath(name: str) -> str:
    """The file a roadmap's name maps to, relative to ``.ai-factory``:
    ``ROADMAP`` gives ``ROADMAP.md``, ``ROADMAP_TESTS`` gives ``ROADMAP_TESTS.md``
    and any other name gives ``roadmaps/<name>.md``, a named test roadmap's
    ``alice-tests`` among them. The name is one path component, checked by each
    caller before the mapping; nothing is normalized here."""
    if name in ("ROADMAP", "ROADMAP_TESTS"):
        return f"{name}.md"
    return f"roadmaps/{name}.md"


def _roadmap_names(project_dir: Path) -> list[str]:
    """The names of the project's roadmaps, sorted: ``ROADMAP``,
    ``ROADMAP_TESTS`` and the name of every ``.md`` entry of ``roadmaps/``.

    Presence is taken from the folders' listings alone, never from a test of
    the file itself: such a test answers no for a link that leads nowhere or a
    path that cannot be reached, and the roadmap would drop out silently. A
    listed roadmap that cannot be read fails at its read, and a folder that
    cannot be listed fails here.
    """
    factory = project_dir / ".ai-factory"
    entries = {entry.name for entry in factory.iterdir()}
    names = [name for name in ("ROADMAP", "ROADMAP_TESTS") if f"{name}.md" in entries]
    if "roadmaps" in entries:
        names += [
            entry.name.removesuffix(".md")
            for entry in (factory / "roadmaps").iterdir()
            if entry.name.endswith(".md")
        ]
    return sorted(names)
