"""The frame every measure between two refs shares: both commits, each one's
files laid into a temporary directory that is removed after, and the head of the
printed object.

It knows neither code nor prose, compares nothing and prints nothing. The
behaviour is docs/shared-services/measures.md; the values are in
docs/shared-services/reference/measures.md.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TypeVar

from .errors import measure_refusal
from .ref_files import commit_of, lay_files

MEASURES_VERSION = 1

_Measurement = TypeVar("_Measurement")


def measure_between(project_dir: Path, *, from_ref: str, to_ref: str, paths: Sequence[str],
                    measure: Callable[[Path, Sequence[str]], _Measurement],
                    left_out: Callable[[str], bool] | None = None,
                    ) -> tuple[dict, _Measurement, _Measurement]:
    """Measure the files under `paths` at both refs with `measure`, which is
    given a directory the files of one ref are laid in and their names. A file
    whose name `left_out` is true of is not measured; a path that holds such a
    file is still held.

    Returns the head of the printed object, the measurement at `from_ref` and
    that at `to_ref`. A path that neither ref holds is refused before anything
    is measured.
    """
    from_commit = commit_of(project_dir, from_ref)
    to_commit = commit_of(project_dir, to_ref)
    with tempfile.TemporaryDirectory() as from_name, tempfile.TemporaryDirectory() as to_name:
        from_directory, to_directory = Path(from_name), Path(to_name)
        from_files, from_held = lay_files(project_dir, from_commit, paths, from_directory,
                                          left_out=left_out)
        to_files, to_held = lay_files(project_dir, to_commit, paths, to_directory,
                                      left_out=left_out)
        for path in paths:
            if path not in from_held and path not in to_held:
                raise measure_refusal(f"The path {path} cannot be measured",
                                      f"neither {from_ref} nor {to_ref} holds it")
        before = measure(from_directory, from_files)
        after = measure(to_directory, to_files)
    head = {"version": MEASURES_VERSION, "from": from_commit, "to": to_commit,
            "paths": list(paths)}
    return head, before, after
