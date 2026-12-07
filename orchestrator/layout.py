"""Named-roadmap resolution at assembly: the roadmap in play, its test sibling, and the per-roadmap artifact subdirectory."""

from __future__ import annotations

import subprocess
from pathlib import Path

from .config import OrchestratorConfig
from .errors import HaltError
from .git_runner import run_git_sync


def _external_evidence_path(project_dir: Path, candidate: Path) -> Path:
    """Resolve an evidence destination outside the target's Git worktree."""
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
        return destination
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as e:
        raise ValueError(f"Invalid external evidence path: {e}") from e


def _resolve_roadmap_relpath(config: OrchestratorConfig, project_dir: Path) -> str:
    """The script engine's reading of `roadmap_path`: `None` is the default
    roadmap, ``ROADMAP.md``; any other value is returned unchanged, because
    `load_config` has already normalized it through the roadmap guard.
    """
    value = config.roadmap_path
    if value is None:
        return "ROADMAP.md"
    return value


def _resolve_run_roadmap_relpath(project_dir: Path, roadmap: str) -> str:
    """The roadmap `orchestrator run` works on: the ``--roadmap`` value as the
    roadmap guard returned it, normalized already and normalized no further
    here. A missing file halts and names that file.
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
