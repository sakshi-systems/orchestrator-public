"""The head's line: the `SessionStart` entry that tells a held head its folder
and its roles, put into the text of Claude's settings and taken out of it.

The file is the person's, and other hooks lie in it: all that is not the line
keeps its value and its place, and a text that cannot be read as settings is
refused. Nothing here touches a file: `machine_setup` reads and writes it.
"""

from __future__ import annotations

import json
from typing import NoReturn

COMMAND = '[ -n "$SAKSHI_HEAD" ] && sakshi hook session-start || true'
GROUP = {"hooks": [{"type": "command", "command": COMMAND}]}

# The words by which an entry is Sakshi's. A wrong word in the command is
# silent, since the command ends in `|| true`: no head hears its folder.
_OURS = "sakshi hook session-start"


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
    """The settings of a text, in the form the line needs."""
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
    if not isinstance(hooks.get("SessionStart", []), list):
        raise SettingsRefused("'SessionStart' is not a list")
    return data


def _groups(data: dict) -> list:
    """The groups of `SessionStart`, none where it is missing."""
    return data.get("hooks", {}).get("SessionStart", [])


def _entries(group: object) -> list:
    """The entries of a group, none where its form is not known."""
    if isinstance(group, dict) and isinstance(group.get("hooks"), list):
        return group["hooks"]
    return []


def _is_ours(entry: object) -> bool:
    if not isinstance(entry, dict):
        return False
    command = entry.get("command")
    return isinstance(command, str) and _OURS in command


def _count_ours(groups: list) -> int:
    return sum(_is_ours(entry) for group in groups for entry in _entries(group))


def _without_ours(groups: list) -> list:
    """The groups with no entry of ours. A group that this leaves empty goes;
    one in which nothing is ours stays as it is, an empty one too."""
    kept = []
    for group in groups:
        entries = _entries(group)
        others = [entry for entry in entries if not _is_ours(entry)]
        if len(others) == len(entries):
            kept.append(group)
        elif others:
            kept.append({**group, "hooks": others})
    return kept


def _written(data: dict) -> str:
    """The text of settings that were changed."""
    text = json.dumps(data, indent=2, ensure_ascii=False)
    # Half of a surrogate pair cannot be written as UTF-8: it is the escape again.
    return text.encode("utf-8", "backslashreplace").decode("utf-8") + "\n"


def with_line(text: str) -> str:
    """The text with exactly one entry of ours, in the group it belongs in, and
    the very text that was given where that is so already."""
    data = _read(text)
    groups = _groups(data)
    if _count_ours(groups) == 1 and GROUP in groups:
        return text
    data.setdefault("hooks", {})["SessionStart"] = [*_without_ours(groups), GROUP]
    return _written(data)


def without_line(text: str) -> str:
    """The text with no entry of ours, and the very text that was given where
    there is none. What this leaves empty goes too, up to `hooks`."""
    data = _read(text)
    groups = _groups(data)
    if _count_ours(groups) == 0:
        return text
    hooks = data["hooks"]
    kept = _without_ours(groups)
    if kept:
        hooks["SessionStart"] = kept
    else:
        del hooks["SessionStart"]
        if not hooks:
            del data["hooks"]
    return _written(data)
