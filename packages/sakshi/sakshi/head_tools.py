"""The tools a held head is given, and every word a head reads of them: the
server's instructions, each tool's description and its fields'.

It knows nothing of the door that serves them.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable, Mapping
from functools import partial
from pathlib import Path

from .agent_session import NOT_HELD_CLAUSES
from .heads_door import (
    HeadsAnswer,
    HeadsRefusal,
    HeadsUnanswered,
    TellRequest,
)
from .team_heads import TeamNotRead, team_text
from .tool_parts import Tool, ToolAnswer

#: The seconds a ``tell`` waits for its reader to stand: Claude gives a call up
#: after about a minute, and the answer has to reach it before that.
TELL_WAIT = 45.0

INSTRUCTIONS = (
    "Letters between heads go by this server. To write to another head, or to "
    "answer one, call the tool tell with the reader's folder and the text, "
    "whatever the reader runs on. Use it in place of SendMessage, of codex "
    "queue and of any command in the shell. A head's folder is the last part "
    "of its line in the tool team; a hand's is the one your own line names. "
    "The reader reads the letter after the turn it is in, and its answer "
    "comes to you as a letter. Answer a letter by tell, to the folder in its "
    "first line. To a head this Sakshi does not hold tell sends nothing, and "
    "says how it is written to. Another owner's head is never written to by "
    "its session's name, which a head here can have too.")

_TEAM = (
    "The heads of a repository, one line for each: its owner and number, its "
    "roles, what it runs on with its session, and last its folder.")
_REPOSITORY = "The repository's directory, as an absolute path."
_TELL = (
    "Give a letter to another head or to a hand, whatever it runs on. It "
    "answers accepted as soon as the letter has its place, and never waits "
    "for the reader's answer.")
_HEAD = (
    "The reader's folder, as an absolute path: the last part of its line in "
    "team, or the folder in the first line of the letter you answer.")
_TEXT = "The letter, word for word, of any length."

#: What each refusal of a letter means to the head that wrote it.
_NOT_SENT: Mapping[HeadsRefusal, str] = {
    HeadsRefusal.HEAD_NOT_LISTED:
        "this Sakshi does not hold that head, so nothing was sent. If its "
        "folder has the same owner as yours, write to it by its runtime's own "
        "way. Another owner's head is reached neither by SendMessage nor by "
        "codex queue, and a head here can have its session's name: write to "
        "it in the way your project says, and where it says none, tell the "
        "person.",
    HeadsRefusal.INVALID_FOLDER:
        "that is no folder of a head or of a hand, so nothing was sent; the "
        "tool team gives a head's",
    HeadsRefusal.STOPPING:
        "Sakshi is stopping, so nothing was sent; send the letter again when "
        "he is back",
    **{HeadsRefusal(reason.value): f"{clause}, so nothing was sent"
       for reason, clause in NOT_HELD_CLAUSES.items()},
}


async def _team(_folder: str, fields: Mapping[str, str]) -> ToolAnswer:
    path = fields["repository"]
    # A relative path would be read from Sakshi's own directory.
    if not os.path.isabs(path):
        return ToolAnswer(f"Not a directory: {path}", failed=True)
    try:
        # Made absolute by its text alone, as a head's folder is.  The files
        # are read off the loop's thread.
        found = await asyncio.to_thread(
            team_text, Path(os.path.abspath(path)))
    except TeamNotRead as error:
        return ToolAnswer(str(error), failed=True)
    return ToolAnswer("\n".join((*found.faults, *found.heads)))


async def _tell(
        tell: Callable[[TellRequest], Awaitable[HeadsAnswer]],
        sleep: Callable[[float], Awaitable[None]],
        writer: str, fields: Mapping[str, str]) -> ToolAnswer:
    telling = asyncio.ensure_future(tell(TellRequest(
        folder=fields["head"], writer=writer, text=fields["text"])))
    timer = asyncio.ensure_future(sleep(TELL_WAIT))
    try:
        await asyncio.wait(
            {telling, timer}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        timer.cancel()
    # Only how the ``tell`` ended decides, never which of the two came first.
    # ``HeldHeads.tell`` awaits nothing once a head's letter has its place, so
    # one that ends cancelled has sent nothing, and its cancelled wait for the
    # reader withdraws no load.
    telling.cancel()
    await asyncio.wait({telling})
    if telling.cancelled():
        return ToolAnswer(
            "nothing was sent: the reader is still being loaded; send "
            "the letter again in a minute", failed=True)
    try:
        refusal = telling.result().refusal
    except HeadsUnanswered:
        return ToolAnswer(
            "Sakshi could not take the letter, so nothing was sent; his log "
            "says why", failed=True)
    if refusal is None:
        return ToolAnswer("accepted")
    return ToolAnswer(f"{refusal.value}: {_NOT_SENT[refusal]}", failed=True)


def head_tools(
        tell: Callable[[TellRequest], Awaitable[HeadsAnswer]],
        sleep: Callable[[float], Awaitable[None]]) -> tuple[Tool, ...]:
    """The tools, each with its words and its act.  ``tell`` takes a letter
    for a head, and ``sleep`` counts the time its reader is waited for."""
    return (
        Tool("team", _TEAM, {"repository": _REPOSITORY}, _team),
        Tool("tell", _TELL, {"head": _HEAD, "text": _TEXT},
             partial(_tell, tell, sleep)),
    )
