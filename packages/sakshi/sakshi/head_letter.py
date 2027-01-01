"""The text of a letter to a head.  Its first line tells the reader who wrote
it, and the letter follows as given.  Beneath a head's letter stands the command
that answers it; a run's letter, which an orchestrator run sends, has nothing
beneath it.

The line that opens what Sakshi says to a head has its home here too. Standard
library only, beside the foundation and, for a session's name, the package's
``head_address``.
"""

from __future__ import annotations

import shlex

from foundation.locator import identity_of_folder

from .head_address import session_name

#: The line that opens what Sakshi itself says to a head. It stands alone on
#: its line because what follows it there is a sender's address.
FIXED_LINE = "[sakshi]"


def tell_command(folder: str) -> str:
    """The command that sends a letter to the head of this folder, up to its
    ``-``, the folder quoted for a shell where its path needs it."""
    return f"sakshi tell {shlex.quote(folder)} -"


def run_letter_text(text: str) -> str:
    """What the reader of a run's letter is handed: the first line and the
    letter, with nothing beneath it."""
    return (
        f"{FIXED_LINE} a letter from an orchestrator run, not from the person."
        f"\n\n{text}")


def letter_text(writer: str, text: str) -> str:
    """What the reader of a letter is handed, the writer being a head's or a
    hand's folder.  The closing ``<text>`` is literal: the reader puts its
    answer there."""
    name = session_name(identity_of_folder(writer))
    return (
        f"{FIXED_LINE} {name} ({writer}): "
        "a letter from a head, not from the person.\n"
        "\n"
        f"{text}\n"
        "\n"
        f"Answer: {tell_command(writer)} <<'LETTER'\n"
        "<text>\n"
        "LETTER")
