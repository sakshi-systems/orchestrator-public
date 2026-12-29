"""The record of a scenario run: the one home of its placement and its form,
outside every tree the run commits. The record is a container, the position's
file and the calls' directory beside it, removed together. The position's file
holds six fields: `position`, where the run stands; `deposits`, for each name,
a step's or a printed one, the place it was last left at; `values`, for each
printed name the text last printed; `held`, for each place a position was
written at, the `deposits` and `values` of the last write there; `sessions`,
for the place of each scenario call the session each role goes on in there; and
`target`, the place a rollback takes the run back to, absent where none is
recorded. The engine writes the first four, the role sessions' port writes
`sessions`, and `target` is written by `set_target` and cleared by
`take_target`; each write keeps what it does not write."""

from __future__ import annotations

import json
import os
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from foundation.whole_file import write_whole

from .errors import HaltError
from .exchange import answer_copy, project_digest, remove_call, remove_calls
from .places import place_key
from .ports import RoleSession

_ROOT = Path.home() / ".local/state/orchestrator/runs"
_RECORD_NAME = "record.json"
_CALLS_NAME = "calls"


def _is_strings(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _is_deposits(value: object) -> bool:
    return isinstance(value, dict) and all(map(_is_strings, value.values()))


def _is_values(value: object) -> bool:
    return isinstance(value, dict) and all(isinstance(text, str) for text in value.values())


def _is_held_entry(value: object) -> bool:
    return (
        isinstance(value, dict)
        and value.keys() == {"deposits", "values"}
        and _is_deposits(value["deposits"])
        and _is_values(value["values"])
    )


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
    declared arguments in declared order, the last two kept as `scenario` and
    `arguments`. The key's directory is
    `<digest>/<scenario>/<declared value>[/<declared value>...]`, every
    declared value a directory in declared order, and `<digest>/<scenario>`
    where a scenario declares no argument. In it `path` is the position's file,
    `record.json`, and `calls` is the directory `calls/`, the root of the run's
    calls. The file holds `position`, `deposits`, the names, steps' and printed,
    with their places, `values`, the printed names with their texts, and `held`,
    the deposits and values written with each position, by that place, all
    four written by the engine through `write`, `sessions`, the roles'
    sessions by the place of a scenario call, written by the sessions' acts, and
    `target`, the place of a rollback not yet taken, written by `set_target`. A
    place that keys an entry has its segments joined by `/`. Building the record
    creates nothing on disk."""

    def __init__(self, project_dir: Path, scenario: str, arguments: Iterable[str]) -> None:
        self.scenario = scenario
        self.arguments = tuple(arguments)
        directory = _ROOT.joinpath(project_digest(project_dir), self.scenario, *self.arguments)
        self.path = directory / _RECORD_NAME
        self.calls = directory / _CALLS_NAME

    @classmethod
    def of_project(cls, project_dir: Path) -> list[RunRecord]:
        """Every record kept for the project, each built from the scenario and
        the declared values its directory names, in the order of those names. A
        directory that holds `record.json` is a record; its `calls/` is not
        searched, and its other directories are, since one key's directory may
        lie in another's. No record's file is read."""
        root = _ROOT / project_digest(project_dir)
        records: list[RunRecord] = []
        for directory, subdirectories, files in os.walk(root):
            if _RECORD_NAME in files:
                scenario, *arguments = Path(directory).relative_to(root).parts
                records.append(cls(project_dir, scenario, arguments))
                if _CALLS_NAME in subdirectories:
                    subdirectories.remove(_CALLS_NAME)
            subdirectories.sort()
        return records

    def read(self) -> tuple[list[str], dict[str, list[str]], dict[str, str]] | None:
        """The position the record holds, the place of each name in `deposits`
        and the text of each printed value, or `None` where the key has no file.
        A file with no `deposits` holds no names, and one with no `values` holds
        no values. A file that cannot be read, holds no position or holds
        `deposits`, `values`, `held`, `sessions` or `target` of another form
        raises `HaltError`, and stays as it is."""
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
        if not _is_deposits(record.get("deposits", {})):
            raise self._unreadable("deposits is not an object of lists of strings")
        if not _is_values(record.get("values", {})):
            raise self._unreadable("values is not an object of strings")
        held = record.get("held", {})
        if not isinstance(held, dict) or not all(map(_is_held_entry, held.values())):
            raise self._unreadable("held is not an object of objects of deposits and values")
        sessions = record.get("sessions", {})
        if not isinstance(sessions, dict) or not all(
            isinstance(roles, dict) and all(map(_is_session, roles.values()))
            for roles in sessions.values()
        ):
            raise self._unreadable("sessions is not an object of objects of sessions")
        if "target" in record and not _is_strings(record["target"]):
            raise self._unreadable("target is not a list of strings")
        return record

    def _unreadable(self, cause: str) -> HaltError:
        return HaltError(f"The run's record could not be read\n{self.path}\n{cause}")

    def write(self, position: Sequence[str], deposits: Mapping[str, Sequence[str]], values: Mapping[str, str]) -> None:
        """Write `position`, `deposits` and `values`, and set the entry of
        `held` for `position` to those deposits and values, replacing the one
        that stood there and keeping every other. What the file holds under
        every other key is kept, an absent file being an empty record. The file
        is replaced whole, so a reader never meets half of it, nor one of the
        four without the others. A file that cannot be read raises `HaltError`,
        and stays as it is."""
        record = self._load() or {}
        record["position"] = list(position)
        record["deposits"] = {name: list(place) for name, place in deposits.items()}
        record["values"] = dict(values)
        record.setdefault("held", {})["/".join(position)] = {
            "deposits": record["deposits"],
            "values": record["values"],
        }
        self._replace(record)

    def held_places(self) -> list[list[str]]:
        """The places `held` has an entry for, the places a position was written
        at, in the order of places; none where the key has no file."""
        record = self._load() or {}
        return sorted((key.split("/") for key in record.get("held", {})), key=place_key)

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

    def set_target(self, place: Sequence[str]) -> None:
        """Record `place` as the rollback target, replacing the one that stood
        and keeping every other key."""
        record = self._load() or {}
        record["target"] = list(place)
        self._replace(record)

    def standing_target(self) -> list[str] | None:
        """The recorded rollback target, or `None` where none is recorded."""
        record = self._load() or {}
        return record.get("target")

    def remove_calls_from(self, place: Sequence[str], spare: Sequence[str] | None = None) -> None:
        """Remove the files of the calls from `place` on: for each place of
        `held` that stands at or after it, `spare` excepted, the call's exchange
        files and then its deposit. The record's file is not written and keeps
        every key, so a removal cut short can be repeated: the record still
        names every place."""
        record = self._load() or {}
        first = place_key(place)
        spared = None if spare is None else "/".join(spare)
        for key in record.get("held", {}):
            held_place = key.split("/")
            if place_key(held_place) < first or key == spared:
                continue
            remove_call(self.calls, key)
            self.deposit_path(held_place).unlink(missing_ok=True)

    def take_target(self) -> None:
        """Take the run back to the recorded rollback target; where none is
        recorded, nothing is written. A target with no entry in `held` raises
        `HaltError` before anything is removed. Otherwise the files of the calls
        from the target on are removed, and then in one replacement the target
        becomes the position, its entry's deposits and values the record's, the
        entries of `held` after it go, the sessions whose last turn stands at or
        after it go, a call's place left with no role among them, and the target
        is cleared. The files go before the keys, so a take repeated after a
        stop between the two still knows what to remove and ends in the same
        state."""
        record = self._load()
        if record is None or "target" not in record:
            return
        target = record["target"]
        key = "/".join(target)
        entry = record.get("held", {}).get(key)
        if entry is None:
            raise HaltError(
                "The run's rollback target has no entry in the run's record\n"
                f"{self.path}\n{key}"
            )
        self.remove_calls_from(target)
        first = place_key(target)
        record["position"] = list(target)
        record["deposits"] = entry["deposits"]
        record["values"] = entry["values"]
        record["held"] = {
            held_key: held for held_key, held in record["held"].items()
            if place_key(held_key.split("/")) <= first
        }
        if "sessions" in record:
            standing = {
                call: {role: session for role, session in roles.items() if place_key(session["turn"]) < first}
                for call, roles in record["sessions"].items()
            }
            record["sessions"] = {call: roles for call, roles in standing.items() if roles}
        del record["target"]
        self._replace(record)

    def _replace(self, record: Mapping[str, Any]) -> None:
        write_whole(self.path, json.dumps(record))

    def deposit_path(self, place: Sequence[str]) -> Path:
        """The path of the deposit left at `place`: a step's deposit, a role's,
        a command's or a program's."""
        return answer_copy(self.calls, "/".join(place))

    def remove(self) -> None:
        """Remove the record, ignoring what is missing: every call's message at
        any depth first, then the rest of the calls, then the position's file.
        So a stop in the middle leaves no message whose answer is gone, and a
        record that goes on, never calls without their position. A failed
        removal of the calls raises and leaves the position's file standing."""
        remove_calls(self.calls)
        self.path.unlink(missing_ok=True)
