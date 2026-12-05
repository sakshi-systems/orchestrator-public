"""Named-roadmap resolution at assembly: the roadmap in play, its test sibling, and the per-roadmap artifact subdirectory."""

from __future__ import annotations

import subprocess
from pathlib import Path

from .config import OrchestratorConfig
from .errors import HaltError
from .git_runner import run_git_sync
from .user_slug import USER_SLUG_MISSING, git_config_value, user_slug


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


def _slug_roadmap_relpath(project_dir: Path, slug: str) -> str:
    """The named roadmap `roadmaps/<slug>.md`, halting when its file is absent."""
    relpath = f"roadmaps/{slug}.md"
    if not (project_dir / ".ai-factory" / relpath).exists():
        raise HaltError(
            f"Named roadmap not found\n"
            f".ai-factory/{relpath}"
        )
    return relpath


def resolve_my_roadmap(project_dir: Path) -> str:
    """The current developer's named roadmap, `roadmaps/<slug>.md`, from the
    project alone — no settings are read.

    The slug comes from the git identity; the file must exist and its first
    line must be the owner line of that identity. Halts with the shared no-slug
    text where no slug derives, with "Named roadmap not found" where the file
    is absent, and where the owner line does not match.
    """
    slug = user_slug(project_dir)
    if slug is None:
        raise HaltError(USER_SLUG_MISSING)
    relpath = _slug_roadmap_relpath(project_dir, slug)
    roadmap_file = project_dir / ".ai-factory" / relpath

    lines = roadmap_file.read_text().splitlines()
    first_line = lines[0] if lines else ""
    identity = (
        git_config_value(project_dir, "user.email")
        or git_config_value(project_dir, "user.name")
    )
    expected_owner = f"> Owner: {identity}"
    if first_line.strip() != expected_owner:
        raise HaltError(
            f"Named roadmap owner line does not match the current git identity\n"
            f"{relpath}: {first_line!r} vs. expected {expected_owner!r}"
        )
    return relpath


def _resolve_roadmap_relpath(config: OrchestratorConfig, project_dir: Path, roadmap: str | None = None) -> str:
    """The script engine's resolution of the roadmap in play: three explicit
    states keyed on the roadmap value — absent, 'my', or an explicit path.

    The value is `roadmap` where one is given, and the configured
    `roadmap_path` where none is. 'my' is delegated to `resolve_my_roadmap`,
    whose no-slug halt gains the script engine's line about `roadmap_path`.

    An explicit path is returned in its normalized form: redundant separators
    and ``.`` components come off, so the alias ``./ROADMAP.md`` is the
    default roadmap and selects the flat artifact namespace the plain
    spelling does, and a path already normal, a named roadmap's among them,
    is returned unchanged. ``..`` segments stay for the guard to refuse, not
    for the normalization to rewrite.
    """
    value = roadmap if roadmap is not None else config.roadmap_path
    if value is None:
        return "ROADMAP.md"

    if value == "my":
        if user_slug(project_dir) is None:
            raise HaltError(
                f"{USER_SLUG_MISSING}\n"
                f"or set roadmap_path to an explicit path."
            )
        return resolve_my_roadmap(project_dir)

    return str(Path(value))


def _resolve_run_roadmap_relpath(config: OrchestratorConfig, project_dir: Path, roadmap: str | None) -> str:
    """The roadmap `orchestrator run` works on, from its ``--roadmap`` value.

    Three values: absent, ``my`` and a slug. Absent falls back to the
    configured `roadmap_path`; ``my`` resolves as the shared resolver resolves
    it, owner-line check included; any other value is a slug naming
    `roadmaps/<slug>.md`, taken with no owner check and winning over
    `roadmap_path`. A slug whose file is missing halts.
    """
    if roadmap is None or roadmap == "my":
        return _resolve_roadmap_relpath(config, project_dir, roadmap)
    return _slug_roadmap_relpath(project_dir, roadmap)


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
