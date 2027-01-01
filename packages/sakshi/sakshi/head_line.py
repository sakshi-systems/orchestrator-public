"""Sakshi's entries of Claude's settings, each put into the text of the settings
and taken out of it: the head's line, the `SessionStart` entry that tells a held
head its folder and its roles, and the letters' hook, the `PreToolUse` entry
that has a letter's reader stand before a `SendMessage` goes.

The file is the person's, and other hooks lie in it: all that is not the entry
asked for keeps its value and its place, and a text that cannot be read as
settings is refused. Nothing here touches a file: `machine_setup` reads and
writes it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import NoReturn


@dataclass(frozen=True)
class SettingsEntry:
    """One entry of Claude's settings that is Sakshi's: the event it lies under,
    the group it belongs in and the words by which an entry is Sakshi's."""

    event: str
    group: dict
    known_by: str


# A wrong word in this command is silent, since the command ends in `|| true`:
# no head hears its folder.
HEAD_LINE = SettingsEntry(
    event="SessionStart",
    group={"hooks": [{
        "type": "command",
        "command": '[ -n "$SAKSHI_HEAD" ] && sakshi hook session-start || true'}]},
    known_by="sakshi hook session-start")

LETTERS_HOOK = SettingsEntry(
    event="PreToolUse",
    group={"matcher": "SendMessage", "hooks": [{
        "type": "command",
        "command": "command -v sakshi >/dev/null || exit 0; sakshi hook letter",
        "timeout": 150}]},
    known_by="sakshi hook letter")

_ENTRIES = (HEAD_LINE, LETTERS_HOOK)


class SettingsRefused(Exception):
    """A text that cannot be read as settings. Its own text is a clause that
    says what is wrong."""


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Refuse a key written twice in one object, which would lose a value."""
    seen: set[str] = set()
    for key, _value in pairs:
        if key in seen:
            raise SettingsRefused(f"the key {key!r} is written twice in one object")
        seen.add(key)
    return dict(pairs)


def _no_json(name: str) -> NoReturn:
    """Refuse `NaN` and the infinities, which Python alone reads."""
    raise SettingsRefused(f"{name} is not valid JSON")


def _read(text: str) -> dict:
    """The settings of a text, in the form the entries need."""
    try:
        data = json.loads(text, object_pairs_hook=_unique_keys,
                          parse_constant=_no_json)
    except (ValueError, RecursionError) as error:
        raise SettingsRefused(f"it cannot be read as JSON: {error}") from None
    if not isinstance(data, dict):
        raise SettingsRefused("it is not an object")
    # Asked for with a default, so that a null is refused and not taken for a
    # key that is missing.
    hooks = data.get("hooks", {})
    if not isinstance(hooks, dict):
        raise SettingsRefused("'hooks' is not an object")
    for entry in _ENTRIES:
        if not isinstance(hooks.get(entry.event, []), list):
            raise SettingsRefused(f"{entry.event!r} is not a list")
    return data


def _groups(data: dict, event: str) -> list:
    """The groups of an event, none where it is missing."""
    return data.get("hooks", {}).get(event, [])


def _hooks_of(group: object) -> list:
    """The hooks of a group, none where its form is not known."""
    if isinstance(group, dict) and isinstance(group.get("hooks"), list):
        return group["hooks"]
    return []


def _is_ours(hook: object, known_by: str) -> bool:
    if not isinstance(hook, dict):
        return False
    command = hook.get("command")
    return isinstance(command, str) and known_by in command


def _count_ours(groups: list, known_by: str) -> int:
    return sum(_is_ours(hook, known_by)
               for group in groups for hook in _hooks_of(group))


def _without_ours(groups: list, known_by: str) -> list:
    """The groups with no hook of ours. A group that this leaves empty goes;
    one in which nothing is ours stays as it is, an empty one too."""
    kept = []
    for group in groups:
        hooks = _hooks_of(group)
        others = [hook for hook in hooks if not _is_ours(hook, known_by)]
        if len(others) == len(hooks):
            kept.append(group)
        elif others:
            kept.append({**group, "hooks": others})
    return kept


def _written(data: dict) -> str:
    """The text of settings that were changed."""
    text = json.dumps(data, indent=2, ensure_ascii=False)
    # Half of a surrogate pair cannot be written as UTF-8: it is the escape again.
    return text.encode("utf-8", "backslashreplace").decode("utf-8") + "\n"


def with_line(text: str, entry: SettingsEntry) -> str:
    """The text with the entry standing exactly once, in the group it belongs
    in, and the very text that was given where that is so already."""
    data = _read(text)
    groups = _groups(data, entry.event)
    if _count_ours(groups, entry.known_by) == 1 and entry.group in groups:
        return text
    data.setdefault("hooks", {})[entry.event] = [
        *_without_ours(groups, entry.known_by), entry.group]
    return _written(data)


def without_line(text: str, entry: SettingsEntry) -> str:
    """The text without the entry, and the very text that was given where it is
    not there. What this leaves empty goes too, up to `hooks`."""
    data = _read(text)
    groups = _groups(data, entry.event)
    if _count_ours(groups, entry.known_by) == 0:
        return text
    hooks = data["hooks"]
    kept = _without_ours(groups, entry.known_by)
    if kept:
        hooks[entry.event] = kept
    else:
        del hooks[entry.event]
        if not hooks:
            del data["hooks"]
    return _written(data)
