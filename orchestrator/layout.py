"""Roadmap resolution at assembly: the roadmap in play and the per-roadmap artifact subdirectory; and the names of a project's roadmaps."""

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
        raise HaltError(f"The roadmap does not exist\n.ai-factory/{roadmap}")
    return roadmap


def _artifact_subdir(relpath: str) -> str:
    """Key artifact dirs by the roadmap file's stem."""
    return Path(relpath).stem


def _roadmap_relpath(name: str) -> str:
    """The file a roadmap's name maps to, relative to ``.ai-factory``:
    ``roadmaps/<name>.md``. The name is one path component, checked by each
    caller before the mapping; nothing is normalized here."""
    return f"roadmaps/{name}.md"


def _roadmap_names(project_dir: Path) -> list[str]:
    """The names of the project's roadmaps, sorted: the name of every ``.md``
    entry of ``roadmaps/``.

    Presence is taken from the folders' listings alone, never from a test of
    the file itself: such a test answers no for a link that leads nowhere or a
    path that cannot be reached, and the roadmap would drop out silently. A
    listed roadmap that cannot be read fails at its read, and a folder that
    cannot be listed fails here.
    """
    factory = project_dir / ".ai-factory"
    if "roadmaps" not in {entry.name for entry in factory.iterdir()}:
        return []
    return sorted(
        entry.name.removesuffix(".md")
        for entry in (factory / "roadmaps").iterdir()
        if entry.name.endswith(".md")
    )
