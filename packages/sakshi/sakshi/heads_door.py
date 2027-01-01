"""The heads' door: the boundary a request to hold or to release a head, to
have the heads of one name stand, to take a letter for a head, or to say
whether a head is held crosses.

The socket's mechanics are the line door's; this module holds the request's
form, its refusals, the answers on the wire, the port of what answers the door
and the client. Standard library only, beside the line door,
``agent_session``, whose reasons name the refusals of a failed load or end of
an agent, and ``reviews``, the slug's home. Only a refusal's value ever
crosses the wire; a detail, which may carry the sender's own text, never
reaches the wire, standard error or a log.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Collection, Mapping
from enum import StrEnum
from pathlib import Path
from typing import NamedTuple, Protocol

from .agent_session import HoldReason
from .line_door import (
    LineDoor,
    LineDoorUnavailable,
    bind_line_door,
    exchange_line,
)
from .reviews import is_slug

HEADS_SOCKET_NAME = "heads.sock"


class _Fields(NamedTuple):
    """The fields of one command beside ``command``."""

    required: tuple[str, ...]
    optional: tuple[str, ...] = ()


#: Which fields each command requires and which it may take.
_FIELDS_OF = {
    "hold": _Fields(
        ("folder",),
        ("runtime", "model", "effort", "session", "new", "roles")),
    "release": _Fields(("folder",)),
    "stand": _Fields(("name",)),
    "tell": _Fields(("folder", "text"), ("from",)),
    "held": _Fields(("folder",)),
}
_TEXT_FIELDS = ("model", "effort", "session")


class HeadsRefusal(StrEnum):
    """The typed refusals of a request at the heads' door.

    The values are the contract a sender branches on, so they are part of the
    boundary and never respelled. A failure's reason is the refusal of the same
    value.
    """

    #: A field is missing, unknown or outside its form, or no line was read.
    INVALID_REQUEST = "invalid-request"
    #: A stop is in progress.
    STOPPING = "stopping"
    #: The folder, or a ``tell``'s writer, is outside the form of a head's
    #: folder and of its hand's, or, for a ``hold``, its repository is no
    #: directory.
    INVALID_FOLDER = "invalid-folder"
    #: A ``hold`` of a hand's folder gives roles: a hand has its head's.
    HAND_HAS_ITS_HEADS_ROLES = "hand-has-its-heads-roles"
    #: The head is not on the list, or was released while the request waited,
    #: or a ``stand`` gave a name no head of the list has in its address, or a
    #: ``tell`` or a ``held`` a folder no listed head has.
    HEAD_NOT_LISTED = "head-not-listed"
    #: A head not on the list was given without a runtime, a model or an
    #: effort, or a listed head was given another runtime without a model or an
    #: effort.
    RUNTIME_MODEL_AND_EFFORT_REQUIRED = "runtime-model-and-effort-required"
    #: A listed head was given another runtime with neither a session nor a new
    #: one.
    ANOTHER_RUNTIME_NEEDS_A_SESSION = "another-runtime-needs-a-session"
    #: The session is another head's.
    SESSION_ALREADY_LISTED = "session-already-listed"
    #: A ``hold`` of a head with no hand on the list met a settings file that
    #: cannot be used.
    SETTINGS_UNUSABLE = "settings-unusable"
    #: The team's record is faulty or cannot be written.
    TEAM_RECORD_FAILED = "team-record-failed"
    LOAD_REFUSED = HoldReason.LOAD_REFUSED.value
    ADAPTER_MISSING = HoldReason.ADAPTER_MISSING.value
    LOAD_UNANSWERED = HoldReason.LOAD_UNANSWERED.value
    AGENT_NOT_ENDED = HoldReason.AGENT_NOT_ENDED.value
    AGENT_ENDED = HoldReason.AGENT_ENDED.value


class HeadsRefused(Exception):
    """A refused request, carried by meaning.

    The message is the refusal's value, followed by ": " and the detail when
    there is one.
    """

    def __init__(self, refusal: HeadsRefusal, detail: str | None = None) -> None:
        self.refusal = refusal
        self.detail = detail
        if detail:
            super().__init__(f"{refusal}: {detail}")
        else:
            super().__init__(f"{refusal}")


class HeadsUnanswered(Exception):
    """The act failed for something that is no refusal, and what answers the
    door has already told it on standard error."""


class HeadsDoorUnavailable(Exception):
    """The heads' door cannot be reached, or its reply is not the answer's
    form."""


class HeadsRequest(NamedTuple):
    """One request to hold or release a head; ``None`` where a value was not
    given, and ``new`` true where a new session is asked for."""

    command: str
    folder: str
    runtime: str | None
    model: str | None
    effort: str | None
    session: str | None
    new: bool
    roles: tuple[str, ...] | None = None


class StandRequest(NamedTuple):
    """One request to have an agent stand for every listed head whose address
    carries a session's name."""

    name: str


class TellRequest(NamedTuple):
    """One request to take a letter for the head of ``folder``, ``writer``
    being the folder of the head that wrote it, or ``None`` for a letter of an
    orchestrator run."""

    folder: str
    writer: str | None
    text: str


class HeldRequest(NamedTuple):
    """One request to say whether the head of ``folder`` is listed and on what
    runtime."""

    folder: str


class HeadsAnswer(NamedTuple):
    """The answer to a request: a refusal, or none when it is accepted, the
    session's id of an accepted ``hold`` and the runtime of an accepted
    ``held``."""

    refusal: HeadsRefusal | None
    session: str | None
    runtime: str | None = None


class HeadsHandlerProtocol(Protocol):
    """What answers the heads' door.  Any of the methods may raise
    ``HeadsUnanswered``, and the connection is then closed with no answer."""

    async def hold(self, request: HeadsRequest) -> HeadsAnswer:
        """Lay what the request gives over the head's entry, or over none."""
        ...

    async def release(self, request: HeadsRequest) -> HeadsAnswer:
        """Take the head off the list and end its agent."""
        ...

    async def stand(self, request: StandRequest) -> HeadsAnswer:
        """Have an agent stand for every listed head of that name."""
        ...

    async def tell(self, request: TellRequest) -> HeadsAnswer:
        """Put a letter into the queue of the head it is for.  A head's letter
        is answered once it has its place in the queue, a run's once its prompt
        has been handed to the head's agent."""
        ...

    async def held(self, request: HeldRequest) -> HeadsAnswer:
        """Answer with the listed head's runtime, loading nobody."""
        ...


def _invalid(detail: str) -> HeadsRefused:
    return HeadsRefused(HeadsRefusal.INVALID_REQUEST, detail)


def parse_heads_request(
        fields: object, runtimes: Collection[str],
) -> HeadsRequest | StandRequest | TellRequest | HeldRequest:
    """Read one request, refusing an invalid one by meaning with the key in the
    detail.  ``runtimes`` are the names a given runtime may have.

    No value is converted. A folder is only asked to be a string here, and a
    ``tell``'s folder, and its writer where one is given, to be nonempty ones:
    whether it is a head's folder is for what answers the door.
    """
    if not isinstance(fields, Mapping):
        raise _invalid("not an object")
    if "command" not in fields:
        raise _invalid("missing field: command")
    command = fields["command"]
    # The type first: a list or an object cannot be looked up in a table.
    if not isinstance(command, str) or command not in _FIELDS_OF:
        raise _invalid("invalid field: command")
    of_command = _FIELDS_OF[command]
    for key in fields:
        if (key != "command" and key not in of_command.required
                and key not in of_command.optional):
            raise _invalid(f"field not of a {command}: {key}")
    for key in of_command.required:
        if key not in fields:
            raise _invalid(f"missing field: {key}")
    # From here on every field there is one of the command's.
    if command == "stand":
        name = fields["name"]
        if not isinstance(name, str) or not name:
            raise _invalid("invalid field: name")
        return StandRequest(name)
    if command == "tell":
        for key in (*of_command.required, *of_command.optional):
            if key in fields and (not isinstance(fields[key], str)
                                  or not fields[key]):
                raise _invalid(f"invalid field: {key}")
        return TellRequest(
            folder=fields["folder"], writer=fields.get("from"),
            text=fields["text"])
    folder = fields["folder"]
    if not isinstance(folder, str):
        raise _invalid("invalid field: folder")
    if command == "held":
        return HeldRequest(folder)
    # The type first: a list or an object cannot be looked up in every
    # collection.
    if "runtime" in fields and (not isinstance(fields["runtime"], str)
                                or fields["runtime"] not in runtimes):
        raise _invalid("invalid field: runtime")
    for key in _TEXT_FIELDS:
        if key in fields and (not isinstance(fields[key], str)
                              or not fields[key]):
            raise _invalid(f"invalid field: {key}")
    if "new" in fields and fields["new"] is not True:
        raise _invalid("invalid field: new")
    if "new" in fields and "session" in fields:
        raise _invalid("new beside session")
    if "roles" in fields:
        roles = fields["roles"]
        # The slugs first: an item that cannot be hashed never reaches a set.
        if (not isinstance(roles, list) or not roles
                or not all(is_slug(role) for role in roles)
                or len(set(roles)) != len(roles)):
            raise _invalid("invalid field: roles")
    return HeadsRequest(
        command=command,
        folder=folder,
        runtime=fields.get("runtime"),
        model=fields.get("model"),
        effort=fields.get("effort"),
        session=fields.get("session"),
        new="new" in fields,
        roles=tuple(fields["roles"]) if "roles" in fields else None)


def _reply_line(command: str | None, answer: HeadsAnswer) -> bytes:
    """An answer as its line.  A refusal needs no command."""
    if answer.refusal is not None:
        payload: dict[str, object] = {
            "accepted": False, "refusal": answer.refusal.value}
    elif command == "hold":
        payload = {"accepted": True, "session": answer.session}
    elif command == "held":
        payload = {"accepted": True, "runtime": answer.runtime}
    else:
        payload = {"accepted": True}
    return json.dumps(payload).encode("utf-8")


def _decision(handler: HeadsHandlerProtocol, runtimes: Collection[str],
              ) -> Callable[[bytes], Awaitable[bytes | None]]:
    """The heads' decision: one request line to its answer's line, or to none
    where the act was left unanswered."""

    acts = {"hold": handler.hold, "release": handler.release,
            "stand": handler.stand, "tell": handler.tell,
            "held": handler.held}

    async def decide(line: bytes) -> bytes | None:
        try:
            fields = json.loads(line.decode("utf-8"))
            request = parse_heads_request(fields, runtimes)
        except (UnicodeDecodeError, ValueError, RecursionError, HeadsRefused):
            return _reply_line(
                None, HeadsAnswer(HeadsRefusal.INVALID_REQUEST, None))
        command = fields["command"]
        try:
            answer = await acts[command](request)
        except HeadsUnanswered:
            return None
        return _reply_line(command, answer)

    return decide


def serve_heads(directory: Path, handler: HeadsHandlerProtocol,
                runtimes: Collection[str]) -> LineDoor:
    """Bind the heads' socket in the state directory and return its door, under
    the line door's rules for a name already taken.  ``runtimes`` are the names
    a request's runtime may have."""
    return bind_line_door(directory, HEADS_SOCKET_NAME, "heads",
                          _decision(handler, runtimes))


def ask_heads(directory: Path,
              fields: Mapping[str, object]) -> HeadsAnswer:
    """Send one request over the socket and wait for its answer, with no time
    limit.

    When the door cannot be reached, closes with no answer or replies outside
    the answer's form for the command sent, HeadsDoorUnavailable names the
    socket path.
    """
    path = directory / HEADS_SOCKET_NAME
    # Not as escapes, which would make a long letter outside ASCII pass the
    # line's bound. Half of a surrogate pair, which a path may hold, cannot be
    # written as UTF-8: it is the escape again.
    payload = json.dumps(fields, ensure_ascii=False).encode(
        "utf-8", "backslashreplace")
    try:
        line = exchange_line(path, payload, None, "heads")
    except LineDoorUnavailable as e:
        raise HeadsDoorUnavailable(str(e)) from e
    outside_form = f"the heads door at {path} answered outside its form"
    try:
        reply = json.loads(line.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise HeadsDoorUnavailable(outside_form) from None
    if not isinstance(reply, dict):
        raise HeadsDoorUnavailable(outside_form)
    command = fields.get("command")
    if (command == "hold" and set(reply) == {"accepted", "session"}
            and reply["accepted"] is True
            and isinstance(reply["session"], str) and reply["session"]):
        return HeadsAnswer(None, reply["session"])
    if (command == "held" and set(reply) == {"accepted", "runtime"}
            and reply["accepted"] is True
            and isinstance(reply["runtime"], str) and reply["runtime"]):
        return HeadsAnswer(None, None, reply["runtime"])
    if (command not in ("hold", "held") and set(reply) == {"accepted"}
            and reply["accepted"] is True):
        return HeadsAnswer(None, None)
    if (set(reply) == {"accepted", "refusal"} and reply["accepted"] is False
            and isinstance(reply["refusal"], str)):
        try:
            refusal = HeadsRefusal(reply["refusal"])
        except ValueError:
            raise HeadsDoorUnavailable(outside_form) from None
        return HeadsAnswer(refusal, None)
    raise HeadsDoorUnavailable(outside_form)
