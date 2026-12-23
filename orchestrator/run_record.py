"""The record of a scenario run: the one home of its placement and its form,
outside every tree the run commits. The record is a container, the position's
file and the calls' directory beside it, removed together. The position's file
holds four fields: `position`, where the run stands; `deposits`, for each named
step the place of that name's last deposit; `values`, for each printed name the
text last printed; and `sessions`, for the place of each scenario call the
session each role goes on in there. The engine writes the first three and the
role sessions' port writes `sessions`; each write keeps what it does not
write."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from .errors import HaltError
from .exchange import answer_copy, project_digest, remove_calls, write_whole
from .ports import RoleSession

_ROOT = Path.home() / ".local/state/orchestrator/runs"
_RECORD_NAME = "record.json"
_CALLS_NAME = "calls"


def _is_strings(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _is_session(value: object) -> bool:
    return (
        isinstance(value, dict)
        and value.keys() == set(RoleSession._fields)
        and isinstance(value["identity"], str)
        and isinstance(value["player"], str)
        and _is_strings(value["turn"])
    )


class RunRecord:
    """The record of one key: the project, the scenario and the values of its
    declared arguments in declared order. The key's directory is
    `<digest>/<scenario>/<declared value>[/<declared value>...]`, every
    declared value a directory in declared order, and `<digest>/<scenario>`
    where a scenario declares no argument. In it `path` is the position's file,
    `record.json`, and `calls` is the directory `calls/`, the root of the run's
    calls. The file holds `position`, `deposits`, the names of the deposits
    with their places, and `values`, the printed names with their texts, all
    three written by the engine through `write`, and `sessions`, the roles'
    sessions by the place of a scenario call, its segments joined by `/`,
    written by the sessions' acts. Building the record creates nothing on
    disk."""

    def __init__(self, project_dir: Path, scenario: str, arguments: Iterable[str]) -> None:
        parts = (project_digest(project_dir), scenario, *arguments)
        directory = _ROOT.joinpath(*parts)
        self.path = directory / _RECORD_NAME
        self.calls = directory / _CALLS_NAME

    def read(self) -> tuple[list[str], dict[str, list[str]], dict[str, str]] | None:
        """The position the record holds, the place of each named deposit and
        the text of each printed value, or `None` where the key has no file. A
        file with no `deposits` holds no names, and one with no `values` holds
        no values. A file that cannot be read, holds no position or holds
        `deposits`, `values` or `sessions` of another form raises `HaltError`,
        and stays as it is."""
        record = self._load()
        if record is None:
            return None
        if "position" not in record:
            raise self._unreadable("position is not a list of strings")
        return list(record["position"]), record.get("deposits", {}), record.get("values", {})

    def _load(self) -> dict[str, Any] | None:
        """Everything the position's file holds, unknown keys included, or
        `None` where the key has no file. A file that cannot be read, or holds
        a field of another form, raises `HaltError`, and stays as it is. No
        field is required."""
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
        if "position" in record and not _is_strings(record["position"]):
            raise self._unreadable("position is not a list of strings")
        deposits = record.get("deposits", {})
        if not isinstance(deposits, dict) or not all(map(_is_strings, deposits.values())):
            raise self._unreadable("deposits is not an object of lists of strings")
        values = record.get("values", {})
        if not isinstance(values, dict) or not all(isinstance(text, str) for text in values.values()):
            raise self._unreadable("values is not an object of strings")
        sessions = record.get("sessions", {})
        if not isinstance(sessions, dict) or not all(
            isinstance(roles, dict) and all(map(_is_session, roles.values()))
            for roles in sessions.values()
        ):
            raise self._unreadable("sessions is not an object of objects of sessions")
        return record

    def _unreadable(self, cause: str) -> HaltError:
        return HaltError(f"The run's record could not be read\n{self.path}\n{cause}")

    def write(self, position: Sequence[str], deposits: Mapping[str, Sequence[str]], values: Mapping[str, str]) -> None:
        """Write `position`, `deposits` and `values`, keeping what the file
        holds under every other key, an absent file being an empty record. The
        file is replaced whole, so a reader never meets half of it, nor one of
        the three without the others. A file that cannot be read raises
        `HaltError`, and stays as it is."""
        record = self._load() or {}
        record["position"] = list(position)
        record["deposits"] = {name: list(place) for name, place in deposits.items()}
        record["values"] = dict(values)
        self._replace(record)

    def session(self, place: Sequence[str], role: str) -> RoleSession | None:
        """The session kept for `role` at the call's `place`, or `None`."""
        record = self._load() or {}
        kept = record.get("sessions", {}).get("/".join(place), {}).get(role)
        if kept is None:
            return None
        return RoleSession(kept["identity"], kept["player"], tuple(kept["turn"]))

    def keep_session(self, place: Sequence[str], role: str, session: RoleSession) -> None:
        """Keep `session` for `role` at the call's `place`, replacing the entry
        that stood."""
        record = self._load() or {}
        roles = record.setdefault("sessions", {}).setdefault("/".join(place), {})
        roles[role] = {
            "identity": session.identity,
            "player": session.player,
            "turn": list(session.turn),
        }
        self._replace(record)

    def remove_session(self, place: Sequence[str], role: str) -> None:
        """Remove the entry of `role` at the call's `place`, and the place with
        its last role. Where there is no entry, nothing is written."""
        record = self._load() or {}
        sessions = record.get("sessions", {})
        key = "/".join(place)
        roles = sessions.get(key, {})
        if role not in roles:
            return
        del roles[role]
        if not roles:
            del sessions[key]
        self._replace(record)

    def _replace(self, record: Mapping[str, Any]) -> None:
        write_whole(self.path, json.dumps(record))

    def deposit_path(self, place: Sequence[str]) -> Path:
        """The path of the deposit left at `place`: a step's deposit, a role's
        or a command's."""
        return answer_copy(self.calls, "/".join(place))

    def remove(self) -> None:
        """Remove the record, ignoring what is missing: every call's message at
        any depth first, then the rest of the calls, then the position's file.
        So a stop in the middle leaves no message whose answer is gone, and a
        record that goes on, never calls without their position. A failed
        removal of the calls raises and leaves the position's file standing."""
        remove_calls(self.calls)
        self.path.unlink(missing_ok=True)
