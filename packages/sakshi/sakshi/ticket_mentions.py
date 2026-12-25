"""A ticket's texts, read strictly out of the answer of ``gh issue view``,
and the mentions that stand in them.

Nothing here calls a command: the answer is handed in.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import NoReturn

from .ticket_state import MOMENT

#: ``gh`` puts this before the login of a ticket's author who is no user, and
#: prints it alone where there is no author at all. No GitHub login holds a
#: ``/``, so this hides no real writer.
_NO_LOGIN = "app/"


@dataclass(frozen=True)
class TicketText:
    """The ticket's own text or a comment's. ``writer`` is ``None`` for a
    writer without a login."""

    id: str
    writer: str | None
    moment: str
    body: str


@dataclass(frozen=True)
class TicketTexts:
    """A ticket's texts, its own apart from the comments, which alone tell
    when someone last commented."""

    own: TicketText
    comments: tuple[TicketText, ...]


@dataclass(frozen=True)
class Mention:
    """A standing mention: the text that holds it, by its id, its writer and
    its moment."""

    id: str
    writer: str
    moment: str


def texts_of(output: bytes) -> TicketTexts:
    """The texts of the ticket that the answer prints.

    An answer that is not in the form raises a ``ValueError`` that says what
    is wrong; keys it does not need are passed by."""
    try:
        data = json.loads(output.decode("utf-8"))
    except (ValueError, RecursionError) as e:
        raise ValueError(f"The ticket's answer is no JSON: {e}") from e
    if not isinstance(data, dict):
        raise ValueError("The ticket's answer is no JSON object")
    # ``type``, since a boolean is an ``int`` too.
    if type(_value(data, "number", "the ticket")) is not int:
        _fail("number", "must be a whole number", "the ticket")
    comments = _value(data, "comments", "the ticket")
    if not isinstance(comments, list):
        _fail("comments", "must be a list", "the ticket")
    own = _text_of(data, "the ticket")
    texts = []
    for position, comment in enumerate(comments, start=1):
        where = f"comment {position}"
        if not isinstance(comment, dict):
            _fail("comments", "must be an object", where)
        texts.append(_text_of(comment, where))
    return TicketTexts(own=own, comments=tuple(texts))


def standing_mentions(texts: TicketTexts, login: str,
                      taken: str | None) -> tuple[Mention, ...]:
    """The mentions of ``login`` that stand, given the moment taken for this
    ticket or ``None``: the ticket's own first, then the comments' in their
    order.

    Whether a writer may write to the repository is not judged here; it is the
    caller's to ask."""
    mention = re.compile(rf"(?<![\w-])@{re.escape(login)}(?![\w-])",
                         re.IGNORECASE)
    his = login.lower()
    last_of_his = max(
        (comment.moment for comment in texts.comments
         if comment.writer is not None and comment.writer.lower() == his),
        default=None)
    bars = tuple(bar for bar in (last_of_his, taken) if bar is not None)
    return tuple(
        Mention(id=text.id, writer=text.writer, moment=text.moment)
        for text in (texts.own, *texts.comments)
        if text.writer is not None and text.writer.lower() != his
        and all(text.moment > bar for bar in bars)
        and mention.search(text.body))


def _text_of(data: dict[str, object], where: str) -> TicketText:
    """The text that a ticket or a comment holds."""
    text_id = _string(data, "id", where)
    writer = _writer_of(_value(data, "author", where), where)
    body = _string(data, "body", where)
    moment = _string(data, "createdAt", where)
    if not MOMENT.fullmatch(moment):
        _fail("createdAt", "must be of the form YYYY-MM-DDTHH:MM:SSZ", where)
    return TicketText(id=text_id, writer=writer, moment=moment, body=body)


def _writer_of(author: object, where: str) -> str | None:
    """The login of a text's author, ``None`` where there is none."""
    if author is None:
        return None
    if not isinstance(author, dict):
        _fail("author", "must be an object or null", where)
    if "login" not in author:
        return None
    login = author["login"]
    if not isinstance(login, str):
        _fail("login", "must be a string", where)
    return None if login in ("", _NO_LOGIN) else login


def _value(data: dict[str, object], key: str, where: str) -> object:
    if key not in data:
        raise ValueError(f"Missing '{key}' in {where}")
    return data[key]


def _string(data: dict[str, object], key: str, where: str) -> str:
    value = _value(data, key, where)
    if not isinstance(value, str):
        _fail(key, "must be a string", where)
    return value


def _fail(key: str, requirement: str, where: str) -> NoReturn:
    raise ValueError(f"Invalid '{key}' in {where} ({requirement})")
