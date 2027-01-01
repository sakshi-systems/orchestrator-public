"""The judgment of a letter's addressee before a `SendMessage` is sent: that
a head of the name stands, and that an address of one process has not ended.

The text is what the harness hands its hook, and what asks the heads' door that
the heads of a name stand is handed in.  Nothing is printed here: the sentence
that refuses the letter is returned, and saying it is the caller's.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable

from .agent_session import NOT_HELD_CLAUSES, HoldReason
from .heads_door import HeadsAnswer, HeadsDoorUnavailable, HeadsRefusal

# a ` [<ref>]` at the end of an addressee, and nowhere else
_REF = re.compile(r" \[[^\[\]]+\]\Z")

_ADDRESS_OF_A_PROCESS = "uds:"

_ENDED_ADDRESS = (
    "This address has ended. If a head wrote from it, find it by the tool team "
    "of the server sakshi, or with: sakshi team <repository>")


def refusal_of(asked: str,
               stand: Callable[[str], HeadsAnswer]) -> str | None:
    """The sentence that refuses the letter ``asked`` tells of, or None where
    the letter goes, as it does for any text outside the harness's form."""
    try:
        payload = json.loads(asked)
    except (ValueError, RecursionError):
        return None
    if not isinstance(payload, dict):
        return None
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    to = tool_input.get("to")
    if not isinstance(to, str):
        return None
    name = _REF.sub("", to)
    if name.startswith(_ADDRESS_OF_A_PROCESS):
        return _refusal_of_address(name.removeprefix(_ADDRESS_OF_A_PROCESS))
    try:
        answer = stand(name)
    except HeadsDoorUnavailable:
        return None
    if answer.refusal is None:
        return None
    return _refusal_of_head(name, answer.refusal)


def _refusal_of_address(path: str) -> str | None:
    """The refusal of an address with nothing at its path."""
    if not path:
        return None
    # lstat, and not a question of existence, which answers no for a path that
    # cannot be looked at too: such a fault is no ended address.
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return _ENDED_ADDRESS
    return None


def _refusal_of_head(name: str, refusal: HeadsRefusal) -> str | None:
    """The refusal of a head that cannot be woken: only a failed load or end
    of an agent says so."""
    try:
        reason = HoldReason(refusal.value)
    except ValueError:
        return None
    return f"{name} cannot be woken: {NOT_HELD_CLAUSES[reason]}"
