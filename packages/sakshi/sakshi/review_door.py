"""The review door: the boundary a request crosses into the intake.

The socket's mechanics are the line door's; this module holds the
review's form, its refusals and its socket name. Standard library only,
beside the line door, ``reviews``, whose request form parses the wire's
object, and the intake, whose answers cross back. Only a refusal's value
ever crosses the wire; a detail, which may carry the sender's own text,
never reaches the wire, standard error or a log.
"""

from __future__ import annotations

import json
import socket
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path

from .line_door import (
    LineDoor,
    LineDoorUnavailable,
    bind_line_door,
    exchange_line,
)
from .review_intake import ReviewIntake
from .reviews import (
    ReviewAnswer,
    ReviewRefusal,
    ReviewRefused,
    parse_review_request,
)

SOCKET_NAME = "review.sock"


class ReviewDoorUnavailable(Exception):
    """The review door cannot be reached, or its reply is not the
    answer's form."""


def _decision(
        intake: ReviewIntake) -> Callable[[bytes], Awaitable[bytes]]:
    """The review's decision: one request line to its answer's line."""

    def answer_to(line: bytes) -> ReviewAnswer:
        invalid = ReviewAnswer(refusal=ReviewRefusal.INVALID_REQUEST)
        try:
            fields = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            return invalid
        if not isinstance(fields, dict):
            return invalid
        try:
            request = parse_review_request(fields)
        except ReviewRefused:
            return invalid
        return intake.admit(request)

    async def decide(line: bytes) -> bytes:
        # No await here: the intake records a review before handing it on.
        answer = answer_to(line)
        if answer.accepted:
            payload: dict[str, object] = {"accepted": True}
        else:
            payload = {"accepted": False, "refusal": answer.refusal.value}
        return json.dumps(payload).encode("utf-8")

    return decide


class ReviewDoor(LineDoor):
    """The line door of the review socket: one request per connection,
    answered by the intake."""

    def __init__(self, listener: socket.socket, path: Path,
                 intake: ReviewIntake) -> None:
        super().__init__(listener, path, _decision(intake))


def serve(directory: Path, intake: ReviewIntake) -> ReviewDoor:
    """Bind the review socket in the state directory and return the
    door, under the line door's rules for a name already taken."""
    bound = bind_line_door(directory, SOCKET_NAME, "review",
                           _decision(intake))
    return ReviewDoor(bound.listener, bound.path, intake)


def ask(directory: Path, fields: Mapping[str, object],
        *, timeout: float = 10.0) -> ReviewAnswer:
    """Send one review request over the socket and read its answer.

    When the door cannot be reached — nothing listens, or the socket's
    path is too long — or its reply is not the answer's form,
    ReviewDoorUnavailable names the socket path.
    """
    path = directory / SOCKET_NAME
    payload = json.dumps(fields).encode("utf-8")
    try:
        line = exchange_line(path, payload, timeout, "review")
    except LineDoorUnavailable as e:
        raise ReviewDoorUnavailable(str(e)) from e
    try:
        reply = json.loads(line.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise ReviewDoorUnavailable(
            f"the review door at {path} answered outside its form"
        ) from None
    if (isinstance(reply, dict) and set(reply) == {"accepted"}
            and reply["accepted"] is True):
        return ReviewAnswer(refusal=None)
    if (isinstance(reply, dict) and set(reply) == {"accepted", "refusal"}
            and reply["accepted"] is False
            and isinstance(reply["refusal"], str)):
        try:
            refusal = ReviewRefusal(reply["refusal"])
        except ValueError:
            raise ReviewDoorUnavailable(
                f"the review door at {path} answered outside its form"
            ) from None
        return ReviewAnswer(refusal=refusal)
    raise ReviewDoorUnavailable(
        f"the review door at {path} answered outside its form")
