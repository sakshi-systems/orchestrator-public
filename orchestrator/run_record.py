"""The record of a scenario run: the one home of its placement and its form,
outside every tree the run commits."""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Iterable, Sequence
from pathlib import Path

from .errors import HaltError
from .exchange import project_digest

_ROOT = Path.home() / ".local/state/orchestrator/runs"
_RECORD_NAME = "record.json"


class RunRecord:
    """The record of one key: the project, the scenario and the values of its
    declared arguments in declared order. The file lies at
    `<digest>/<scenario>/<declared value>[/<declared value>...]/record.json`,
    every declared value a directory in declared order and the file's name
    fixed; a scenario that declares no argument has its record at
    `<digest>/<scenario>/record.json`."""

    def __init__(self, project_dir: Path, scenario: str, arguments: Iterable[str]) -> None:
        parts = (project_digest(project_dir), scenario, *arguments)
        self.path = _ROOT.joinpath(*parts, _RECORD_NAME)

    def read(self) -> list[str] | None:
        """The position the record holds, or `None` where the key has no file.
        A file that cannot be read or holds no position raises `HaltError`, and
        stays as it is."""
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except (OSError, UnicodeDecodeError) as e:
            raise self._unreadable(str(e)) from None
        try:
            record = json.loads(text)
        except json.JSONDecodeError as e:
            raise self._unreadable(f"not valid JSON: {e}") from None
        if not isinstance(record, dict):
            raise self._unreadable("not a JSON object")
        position = record.get("position")
        if not isinstance(position, list) or not all(isinstance(place, str) for place in position):
            raise self._unreadable("position is not a list of strings")
        return list(position)

    def _unreadable(self, cause: str) -> HaltError:
        return HaltError(f"The run's record could not be read\n{self.path}\n{cause}")

    def write(self, position: Sequence[str]) -> None:
        """Replace the record whole with `position`, so a reader never meets
        half of it: a temporary sibling is written and renamed over the file.
        The temporary file is removed where the write fails."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=str(self.path.parent), prefix=".record-", suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as written:
                written.write(json.dumps({"position": list(position)}))
            os.replace(temporary, self.path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise

    def remove(self) -> None:
        """Remove the record, ignoring one that is missing."""
        self.path.unlink(missing_ok=True)
