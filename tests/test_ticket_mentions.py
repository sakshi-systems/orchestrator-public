"""A ticket's texts and the mentions that stand in them: the edges of the
login, the writers and the moments that bar a mention, and what of the answer
of ``gh issue view`` reads or is refused."""

import json

import pytest

from sakshi.ticket_mentions import (
    Mention,
    TicketText,
    TicketTexts,
    standing_mentions,
    texts_of,
)

_LOGIN = "sak-shi"
_PERSON = "alice"
_EARLY = "2026-01-01T10:00:00Z"
_LATER = "2026-01-02T10:00:00Z"
_LATEST = "2026-01-03T10:00:00Z"
_REQUIRED = ("id", "author", "body", "createdAt")


def _text(body=f"@{_LOGIN}", writer=_PERSON, moment=_LATER,
          id="I") -> TicketText:
    return TicketText(id=id, writer=writer, moment=moment, body=body)


def _ticket(*comments, own=None) -> TicketTexts:
    """A ticket whose own text names nobody unless given."""
    return TicketTexts(
        own=_text(body="nothing", moment=_EARLY) if own is None else own,
        comments=comments)


def _standing(texts, taken=None) -> list[str]:
    return [mention.id
            for mention in standing_mentions(texts, _LOGIN, taken)]


@pytest.mark.parametrize("before", ["a", "7", "-", "_", "ё"])
def test_a_name_joined_on_the_left_is_no_mention(before) -> None:
    assert _standing(_ticket(_text(f"{before}@{_LOGIN}"))) == []


@pytest.mark.parametrize("before", ["", " ", "\n", "("])
def test_a_mention_may_follow_an_edge(before) -> None:
    assert _standing(_ticket(_text(f"{before}@{_LOGIN}"))) == ["I"]


@pytest.mark.parametrize("after", ["a", "7", "-", "_", "ё"])
def test_a_name_joined_on_the_right_is_no_mention(after) -> None:
    assert _standing(_ticket(_text(f"@{_LOGIN}{after}"))) == []


@pytest.mark.parametrize("after", ["", " ", ".", ",", ")"])
def test_a_mention_may_be_followed_by_an_edge(after) -> None:
    assert _standing(_ticket(_text(f"@{_LOGIN}{after}"))) == ["I"]


@pytest.mark.parametrize("body", [f"@{_LOGIN}-bot", f"@the-{_LOGIN}",
                                  "@shi", "@sak"])
def test_another_login_is_no_mention(body) -> None:
    assert _standing(_ticket(_text(body))) == []


def test_a_longer_login_first_does_not_hide_his_later() -> None:
    body = f"@{_LOGIN}-bot and @{_LOGIN}"

    assert _standing(_ticket(_text(body))) == ["I"]


def test_a_mention_in_another_case_stands() -> None:
    assert _standing(_ticket(_text("@SaK-Shi"))) == ["I"]


def test_a_comment_by_his_login_in_another_case_is_his() -> None:
    texts = _ticket(
        _text(moment=_EARLY, id="before"),
        _text(writer="Sak-Shi", moment=_LATER, id="his"))

    assert _standing(texts) == []


def test_a_mention_in_the_ticket_alone() -> None:
    texts = _ticket(_text("nothing", id="C"), own=_text(id="T", moment=_EARLY))

    assert standing_mentions(texts, _LOGIN, None) == (
        Mention(id="T", writer=_PERSON, moment=_EARLY),)


def test_a_mention_in_a_comment_alone() -> None:
    texts = _ticket(_text(id="C", writer="bob"))

    assert standing_mentions(texts, _LOGIN, None) == (
        Mention(id="C", writer="bob", moment=_LATER),)


def test_mentions_come_the_tickets_first_then_the_comments_in_order() -> None:
    texts = _ticket(
        _text(id="C1", moment=_LATEST), _text(id="C2", moment=_LATER),
        own=_text(id="T", moment=_EARLY))

    assert standing_mentions(texts, _LOGIN, None) == (
        Mention(id="T", writer=_PERSON, moment=_EARLY),
        Mention(id="C1", writer=_PERSON, moment=_LATEST),
        Mention(id="C2", writer=_PERSON, moment=_LATER))


def test_a_text_that_names_him_twice_is_one_mention() -> None:
    body = f"@{_LOGIN}, please, @{_LOGIN}"

    assert _standing(_ticket(_text(body))) == ["I"]


def test_his_own_comment_that_names_him_is_no_mention() -> None:
    assert _standing(_ticket(_text(writer=_LOGIN))) == []


@pytest.mark.parametrize("moment, stands", [
    (_EARLY, []), (_LATER, []), (_LATEST, ["I"])])
def test_a_mention_stands_only_after_his_last_comment(moment, stands) -> None:
    texts = _ticket(
        _text("done", writer=_LOGIN, moment=_LATER, id="his"),
        _text(moment=moment))

    assert _standing(texts) == stands


def test_his_last_comment_is_the_latest_whatever_the_order() -> None:
    texts = _ticket(
        _text("done", writer=_LOGIN, moment=_LATEST, id="his-last"),
        _text(moment=_LATER),
        _text("done", writer=_LOGIN, moment=_EARLY, id="his-first"))

    assert _standing(texts) == []


@pytest.mark.parametrize("moment, stands", [
    (_EARLY, []), (_LATER, []), (_LATEST, ["I"])])
def test_a_mention_stands_only_after_the_moment_taken(moment, stands) -> None:
    assert _standing(_ticket(_text(moment=moment)), taken=_LATER) == stands


def test_nothing_taken_bars_nothing() -> None:
    texts = _ticket(_text(moment=_EARLY), own=_text(moment=_EARLY, id="T"))

    assert _standing(texts, taken=None) == ["T", "I"]


@pytest.mark.parametrize("comment, taken", [
    (_EARLY, _LATEST), (_LATEST, _EARLY)])
def test_a_mention_must_be_later_than_both_bars(comment, taken) -> None:
    texts = _ticket(
        _text("done", writer=_LOGIN, moment=comment, id="his"),
        _text(moment=_LATER))

    assert _standing(texts, taken=taken) == []


def test_a_ticket_he_wrote_gives_none_and_is_no_comment() -> None:
    texts = _ticket(
        _text(moment=_EARLY, id="C"),
        own=_text(writer=_LOGIN, moment=_EARLY, id="T"))

    assert _standing(texts) == ["C"]


def test_a_writer_without_a_login_gives_no_mention() -> None:
    texts = _ticket(_text(writer=None), own=_text(writer=None, id="T"))

    assert _standing(texts) == []


def _comment(**changes) -> dict:
    return {"id": "C", "author": {"login": "bob"}, "body": "a comment",
            "createdAt": _LATER, **changes}


def _answer(**changes) -> dict:
    return {"number": 7, "id": "T", "author": {"login": _PERSON},
            "body": "the ticket", "createdAt": _EARLY,
            "comments": [_comment()], **changes}


def _read(answer) -> TicketTexts:
    return texts_of(json.dumps(answer).encode())


def test_the_texts_of_an_answer_with_other_keys_beside() -> None:
    author = {"login": "bob", "id": "U", "is_bot": False}
    answer = _answer(
        title="a title", comments=[_comment(author=author, url="u")])

    assert _read(answer) == TicketTexts(
        own=TicketText("T", _PERSON, _EARLY, "the ticket"),
        comments=(TicketText("C", "bob", _LATER, "a comment"),))


def test_a_ticket_with_no_comments() -> None:
    assert _read(_answer(comments=[])).comments == ()


@pytest.mark.parametrize("author", [
    None, {"login": ""}, {}, {"is_bot": True, "login": "app/"}])
def test_a_writer_without_a_login_is_read_as_none(author) -> None:
    texts = _read(_answer(author=author,
                          comments=[_comment(author=author)]))

    assert texts.own.writer is None
    assert texts.comments[0].writer is None


def test_an_apps_login_is_kept_as_printed() -> None:
    author = {"is_bot": True, "login": "app/dependabot"}

    assert _read(_answer(author=author)).own.writer == "app/dependabot"


@pytest.mark.parametrize("output", [
    b"not json", b"", b"\xff\xfe{}", b"[]", b"7", b"null"])
def test_what_is_no_json_object_is_refused(output) -> None:
    with pytest.raises(ValueError, match="JSON"):
        texts_of(output)


@pytest.mark.parametrize("key", ["number", "comments", *_REQUIRED])
def test_a_key_the_ticket_lacks_is_named(key) -> None:
    answer = _answer()
    del answer[key]

    with pytest.raises(ValueError, match=f"Missing '{key}' in the ticket"):
        _read(answer)


@pytest.mark.parametrize("key", _REQUIRED)
def test_a_key_a_comment_lacks_is_named(key) -> None:
    comment = _comment()
    del comment[key]

    with pytest.raises(ValueError, match=f"Missing '{key}' in comment 2"):
        _read(_answer(comments=[_comment(), comment]))


@pytest.mark.parametrize("key, value", [
    ("number", True), ("number", "7"),
    ("id", 1), ("id", None),
    ("body", 1), ("body", None),
    ("createdAt", 1), ("createdAt", None),
    ("author", "bob"),
    ("comments", {}), ("comments", ["a comment"]),
])
def test_a_value_of_another_kind_is_named(key, value) -> None:
    with pytest.raises(ValueError, match=f"Invalid '{key}'"):
        _read(_answer(**{key: value}))


@pytest.mark.parametrize("key, value", [
    ("id", 1), ("id", None),
    ("body", 1), ("body", None),
    ("createdAt", 1), ("createdAt", None),
    ("author", "bob"),
])
def test_a_comments_value_of_another_kind_is_named(key, value) -> None:
    with pytest.raises(ValueError, match=f"Invalid '{key}' in comment 1"):
        _read(_answer(comments=[_comment(**{key: value})]))


@pytest.mark.parametrize("login", [1, None])
def test_a_login_of_another_kind_is_refused(login) -> None:
    with pytest.raises(ValueError, match="Invalid 'login' in the ticket"):
        _read(_answer(author={"login": login}))
    with pytest.raises(ValueError, match="Invalid 'login' in comment 1"):
        _read(_answer(comments=[_comment(author={"login": login})]))


@pytest.mark.parametrize("moment", [
    "2026-01-01T10:00:00.000Z", "2026-01-01T10:00:00+00:00", "2026-01-01",
    "2026-01-01T10:00:00Z\n"])
def test_a_moment_of_another_form_is_refused(moment) -> None:
    with pytest.raises(ValueError, match="Invalid 'createdAt' in the ticket"):
        _read(_answer(createdAt=moment))
    with pytest.raises(ValueError, match="Invalid 'createdAt' in comment 1"):
        _read(_answer(comments=[_comment(createdAt=moment)]))
