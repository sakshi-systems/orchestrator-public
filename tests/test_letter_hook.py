"""Tests for sakshi.letter_hook: which addressee is asked to stand at the
heads' door, which letter is refused and in what words, over a stand-in for
the door."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sakshi.heads_door import HeadsAnswer, HeadsDoorUnavailable, HeadsRefusal
from sakshi.letter_hook import refusal_of

ACCEPTED = HeadsAnswer(None, None)
ENDED_ADDRESS = (
    "This address has ended. If a head wrote from it, find it by the tool team "
    "of the server sakshi, or with: sakshi team <repository>")
STOPPING_THE_LETTER = {
    HeadsRefusal.LOAD_REFUSED: "the agent refused the load",
    HeadsRefusal.ADAPTER_MISSING:
        "the agent's adapter is missing or cannot be started",
    HeadsRefusal.LOAD_UNANSWERED: "the agent did not answer the load",
    HeadsRefusal.AGENT_NOT_ENDED: "its agent could not be ended",
    HeadsRefusal.AGENT_ENDED:
        "its agent ended again within a minute of its load",
}


class _Door:
    """Keeps the names asked to stand and gives, or raises, what the case
    sets."""

    def __init__(self, answer: HeadsAnswer | Exception = ACCEPTED) -> None:
        self.answer = answer
        self.asked: list[str] = []

    def stand(self, name: str) -> HeadsAnswer:
        self.asked.append(name)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def _letter(to: object) -> str:
    return json.dumps({"tool_input": {"to": to}})


@pytest.mark.parametrize("to, name", [
    ("repo-01", "repo-01"),
    ("repo-01 [abc]", "repo-01"),
    ("repo [abc] 01", "repo [abc] 01"),
    ("repo-01[abc]", "repo-01[abc]"),
])
def test_the_name_asked_is_the_addressee_less_a_ref_at_its_end(to, name) -> None:
    door = _Door()

    assert refusal_of(_letter(to), door.stand) is None
    assert door.asked == [name]


@pytest.mark.parametrize("to", ["repo-01", "repo-01 [abc]"])
@pytest.mark.parametrize("refusal, clause", STOPPING_THE_LETTER.items())
def test_a_head_that_cannot_be_woken_refuses_the_letter(
        to, refusal, clause) -> None:
    door = _Door(HeadsAnswer(refusal, None))

    sentence = refusal_of(_letter(to), door.stand)

    assert sentence == f"repo-01 cannot be woken: {clause}"
    assert door.asked == ["repo-01"]


@pytest.mark.parametrize("refusal", [
    refusal for refusal in HeadsRefusal if refusal not in STOPPING_THE_LETTER])
def test_any_other_refusal_lets_the_letter_go(refusal) -> None:
    door = _Door(HeadsAnswer(refusal, None))

    assert refusal_of(_letter("repo-01"), door.stand) is None
    assert door.asked == ["repo-01"]


def test_a_door_that_cannot_be_reached_lets_the_letter_go() -> None:
    door = _Door(HeadsDoorUnavailable("no door"))

    assert refusal_of(_letter("repo-01"), door.stand) is None
    assert door.asked == ["repo-01"]


@pytest.mark.parametrize("ref", ["", " [abc]"], ids=["bare", "with-a-ref"])
def test_an_address_with_nothing_at_its_path_has_ended(
        tmp_path: Path, ref) -> None:
    door = _Door()

    sentence = refusal_of(_letter(f"uds:{tmp_path / 'gone.sock'}{ref}"),
                          door.stand)

    assert sentence == ENDED_ADDRESS
    assert door.asked == []


@pytest.mark.parametrize("ref", ["", " [abc]"], ids=["bare", "with-a-ref"])
def test_an_address_with_something_at_its_path_lets_the_letter_go(
        tmp_path: Path, ref) -> None:
    there = tmp_path / "there.sock"
    there.write_bytes(b"")
    door = _Door()

    assert refusal_of(_letter(f"uds:{there}{ref}"), door.stand) is None
    assert door.asked == []


@pytest.mark.parametrize("asked", [
    "",
    "{",
    "[]",
    "{}",
    json.dumps({"tool_input": "repo-01"}),
    json.dumps({"tool_input": {}}),
    _letter(["repo-01"]),
    _letter("uds:"),
], ids=["empty", "broken-json", "a-list", "no-tool-input",
        "tool-input-no-object", "no-to", "to-no-string", "bare-uds"])
def test_a_text_outside_its_form_lets_the_letter_go(asked) -> None:
    door = _Door()

    assert refusal_of(asked, door.stand) is None
    assert door.asked == []
