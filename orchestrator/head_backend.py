"""The head's backend: one self-contained message through the courier and a
wait, with no bound, for the answer deposited by the head's own command."""

from __future__ import annotations

import shlex
import time
import uuid
from collections.abc import Callable
from pathlib import Path

from foundation.locator import HeadIdentity
from foundation.whole_file import write_whole

from .courier import SendResult
from .errors import HeadNotReachedError
from .exchange import (
    POLL_SECONDS,
    ExchangePaths,
    answer_command,
    exchange_paths,
    standing_id,
)
from .instructions import role_opening

_COVER = "You have a new assignment: read {message} and follow its instructions."


def how_to_answer(paths: ExchangePaths) -> str:
    """The `## How to answer` section of a message: the answer command and the
    message's answer path, the one home of the recipe's wording."""
    command = answer_command()
    return "\n".join([
        "## How to answer",
        "",
        f"Give the result to the command "
        f"`{shlex.quote(str(command))} {shlex.quote(str(paths.answer))}`, whose input is the "
        "result: pipe the result into that command. An answer is owed in every case: the run "
        "waits for it with no bound and does not read this chat. If you will not or cannot do "
        "the work, give as the result your reason under a `## Escalation` heading, with "
        "`ESCALATION` following on its own last line. "
        "Where the instructions call the last message the result, this is it.",
        "",
    ])


class HeadAgentBackend:
    """A head as a runtime a role takes: one message per call, one wait for its
    answer, and no process of the run's own.

    The call's three files lie under the root the backend is built with, their
    names carrying the id of the message. A fresh call, one with no message
    standing, mints an id, composes the message and writes it whole; a standing
    message is taken as it stands, never composed again. A call whose answer is
    already deposited returns it with no send; a call whose marker stands sends
    nothing and only waits; otherwise one sentence carrying the message's path
    goes through the courier, the send is marked and the call waits. The wait
    polls for the deposit every POLL_SECONDS with no bound. Reading removes
    nothing, so a call made again finds its answer and sends nothing; removing
    a call's files belongs to the caller. The session identity is
    `<owner>/<folder>`. The backend holds the settings file that names the
    head, and its messages name that file.
    """

    def __init__(
        self, identity: HeadIdentity, root: Path, settings_file: Path, *,
        send: Callable[[HeadIdentity, str], SendResult], sleep=time.sleep,
    ) -> None:
        self.identity = identity
        self._root = root
        self._settings_file = settings_file
        self._send = send
        self._sleep = sleep

    def run(
        self,
        *,
        role: str,
        prompt: str,
        cwd: str,
        instructions: str,
        session_id: str | None = None,
        exchange: str,
    ) -> tuple[str, str]:
        return self._exchange(
            exchange, lambda paths: self._compose_message(paths, role, prompt, cwd, instructions),
        )

    def settings_sentence(self, role: str) -> str:
        """The sentence of a message that says which file names this head for
        `role`: it states a fact and grants nothing."""
        return f"The project's settings, in {self._settings_file}, name this head for the {role} role."

    def _exchange(self, name: str, compose: Callable[[ExchangePaths], str]) -> tuple[str, str]:
        """Send and wait: `compose` is called and its message written only
        where no message stands for the call."""
        message_id = standing_id(self._root, name)
        if message_id is None:
            paths = exchange_paths(self._root, name, uuid.uuid4().hex)
            write_whole(paths.message, compose(paths))
        else:
            paths = exchange_paths(self._root, name, message_id)
        if paths.answer.exists():
            return self._answer_of(paths)
        if not paths.sent.exists():
            result = self._send(self.identity, _COVER.format(message=paths.message))
            if not result.sent:
                raise HeadNotReachedError(
                    "A head could not be reached\n"
                    f"{self.identity.repository} {self.identity.owner} {self.identity.folder}\n"
                    f"{result.reason}"
                )
            paths.sent.write_text("", encoding="utf-8")
        while True:
            if paths.answer.exists():
                return self._answer_of(paths)
            self._sleep(POLL_SECONDS)

    def _answer_of(self, paths: ExchangePaths) -> tuple[str, str]:
        """Read a deposited answer and return its text with the head's
        identity; nothing is removed."""
        text = paths.answer.read_text(encoding="utf-8")
        return text, f"{self.identity.owner}/{self.identity.folder}"

    def _compose_message(self, paths: ExchangePaths, role: str, prompt: str,
                         cwd: str, instructions: str) -> str:
        head = "\n".join([
            role_opening(role, cwd),
            self.settings_sentence(role),
            "",
            "## Instructions",
            "",
            instructions,
            "",
            "## Assignment",
            "",
            prompt,
            "",
        ])
        return head + "\n" + how_to_answer(paths)
