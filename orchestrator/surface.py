"""The version of the surface a project is written for, and the install's value.

The install holds one value; a project records its own in
`.ai-factory/orchestrator-surface`. This module holds the install's value, the
strict on-disk form, the one comparison of two values, the file's read and
write, the `adopt` command that records the install's value into a project,
and the check every command that takes a project makes first, `adopt` and the
measures aside: the measures read nothing of a project but its git.
"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import Literal, NamedTuple

from .errors import SurfaceRefusal

INSTALL_SURFACE = "1.0.0"

_FORM = re.compile(rb"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\n")


class SurfaceVersion(NamedTuple):
    major: int
    minor: int
    patch: int

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"


def parse_surface(data: bytes) -> SurfaceVersion | None:
    """The version the bytes hold, or None when they are not exactly one line
    of three integers and a newline."""
    match = _FORM.fullmatch(data)
    if match is None:
        return None
    return SurfaceVersion(int(match.group(1)), int(match.group(2)), int(match.group(3)))


def format_surface(version: SurfaceVersion) -> bytes:
    return f"{version}\n".encode("ascii")


def install_surface() -> SurfaceVersion:
    version = parse_surface((INSTALL_SURFACE + "\n").encode("ascii"))
    if version is None:
        raise RuntimeError(f"The install's surface value {INSTALL_SURFACE!r} is malformed.")
    return version


def compare_surface(project: SurfaceVersion, install: SurfaceVersion) -> Literal["older", "equal", "newer"]:
    """How the project's value stands against the install's, as three integers
    in order."""
    if tuple(project) < tuple(install):
        return "older"
    if tuple(project) > tuple(install):
        return "newer"
    return "equal"


def surface_path(project_dir: Path) -> Path:
    return project_dir / ".ai-factory" / "orchestrator-surface"


def read_surface(project_dir: Path) -> SurfaceVersion | None:
    """The project's recorded value, or None when it holds no file."""
    if not (project_dir / ".ai-factory").is_dir():
        raise SurfaceRefusal(f"The project {project_dir} holds no .ai-factory.")
    path = surface_path(project_dir)
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as e:
        raise SurfaceRefusal(
            f"The surface file {path} cannot be read: {e.strerror or type(e).__name__}."
        ) from e
    version = parse_surface(data)
    if version is None:
        raise SurfaceRefusal(f"The surface file {path} is not one line X.Y.Z of three integers.")
    return version


def write_surface(project_dir: Path, value: SurfaceVersion) -> None:
    path = surface_path(project_dir)
    descriptor, temporary = tempfile.mkstemp(dir=str(path.parent), prefix=".orchestrator-surface-")
    try:
        # The file is shared project memory other users read; mkstemp makes 0600.
        os.fchmod(descriptor, 0o644)
        with os.fdopen(descriptor, "wb") as sink:
            sink.write(format_surface(value))
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def adopt(project_dir: Path) -> str:
    """Record the install's value into the project; the line for standard
    output, or a SurfaceRefusal."""
    install = install_surface()
    project = read_surface(project_dir)
    if project is None:
        write_surface(project_dir, install)
        return f"Recorded surface {install}: the project held none."
    stand = compare_surface(project, install)
    if stand == "older":
        write_surface(project_dir, install)
        return f"Recorded surface {install}: it was {project}."
    if stand == "equal":
        return f"Surface {install} is already recorded; nothing written."
    raise _newer_refusal(project, install)


def _newer_refusal(project: SurfaceVersion, install: SurfaceVersion) -> SurfaceRefusal:
    return SurfaceRefusal(
        f"The project's surface {project} is newer than this install's {install}; move the install."
    )


def check_surface(project_dir: Path) -> None:
    """Return where the project's value equals the install's; otherwise raise a
    SurfaceRefusal of one line saying what to do."""
    install = install_surface()
    project = read_surface(project_dir)
    if project is None:
        raise SurfaceRefusal(
            f"The project {project_dir} holds no surface file, and no version is assumed: "
            "a new project records its version with `orchestrator adopt`; a project that has run "
            "reads CHANGELOG.md of the public repository from its first entry, migrates, "
            "then runs `orchestrator adopt`."
        )
    stand = compare_surface(project, install)
    if stand == "older":
        raise SurfaceRefusal(
            f"The project's surface {project} is older than this install's {install}; "
            f"read the entries of CHANGELOG.md of the public repository from {project} to {install}, "
            "migrate the project, then run `orchestrator adopt`."
        )
    if stand == "newer":
        raise _newer_refusal(project, install)
