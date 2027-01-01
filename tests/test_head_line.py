"""The head's line and the letters' hook in the text of Claude's settings: each
put in, corrected and taken out, with all else in the text kept, and the texts
that are refused."""

import json
from dataclasses import dataclass

import pytest

from sakshi.head_line import (
    HEAD_LINE,
    LETTERS_HOOK,
    SettingsEntry,
    SettingsRefused,
    with_line,
    without_line,
)


@dataclass(frozen=True)
class Case:
    """An entry and what is expected of it, written out here: its event, its
    group, and a hook of it by another path, as it is written in a text."""

    entry: SettingsEntry
    event: str
    group: dict
    other_path: str


HEAD = Case(
    entry=HEAD_LINE,
    event="SessionStart",
    group={"hooks": [{
        "type": "command",
        "command": '[ -n "$SAKSHI_HEAD" ] && sakshi hook session-start || true'}]},
    other_path='{"type": "command", "command": "/tools/sakshi hook session-start"}')
LETTERS = Case(
    entry=LETTERS_HOOK,
    event="PreToolUse",
    group={"matcher": "SendMessage", "hooks": [{
        "type": "command",
        "command": "command -v sakshi >/dev/null || exit 0; sakshi hook letter",
        "timeout": 150}]},
    other_path='{"type": "command", "command": "/tools/sakshi hook letter"}')

BOTH = pytest.mark.parametrize(
    "case", [HEAD, LETTERS], ids=["head's line", "letters' hook"])

# a person's file, which holds half of a surrogate pair as an escape
PERSON = r'''{
    "language": "Čeština",
    "env": {"GREETING": "Grüße, 世界", "HALF": "a \ud83d b"},
    "hooks": {
        "Stop": [{"hooks": [{"type": "command", "command": "say done"}]}],
        "SessionStart": [
            {"matcher": "startup", "hooks": [{"type": "command", "command": "greet"}]}
        ]
    },
    "model": "opus"
}'''


@BOTH
def test_an_entry_goes_into_a_persons_file_and_out_of_it(case) -> None:
    person = json.loads(PERSON)
    expected = json.loads(PERSON)
    expected["hooks"].setdefault(case.event, []).append(case.group)

    text = with_line(PERSON, case.entry)

    assert json.loads(text) == expected
    assert "Čeština" in text
    assert "Grüße, 世界" in text
    assert r"a \ud83d b" in text
    assert text.encode("utf-8").decode("utf-8") == text
    assert with_line(text, case.entry) == text
    assert json.loads(without_line(text, case.entry)) == person


@BOTH
@pytest.mark.parametrize("text", [
    PERSON, "{}", '{"hooks": {"SessionStart": []}}',
    '{"hooks": {"PreToolUse": []}}'])
def test_a_text_without_the_entry_is_given_back_as_it_is(case, text) -> None:
    assert without_line(text, case.entry) == text


@BOTH
def test_a_text_whose_entry_stands_is_given_back_as_it_is(case) -> None:
    greet = {"matcher": "startup",
             "hooks": [{"type": "command", "command": "greet"}]}
    text = json.dumps(
        {"hooks": {case.event: [case.group, greet]}, "model": "opus"},
        separators=(",", ":"))

    assert with_line(text, case.entry) == text


@BOTH
@pytest.mark.parametrize("form", [
    lambda group, other: [{**group, "matcher": "startup"}],
    lambda group, other: [{"hooks": [other]}],
    lambda group, other: [group, group],
    lambda group, other: [group, {"matcher": "startup", "hooks": [other]}],
], ids=["with a matcher", "by another path", "twice", "beside another"])
def test_an_entry_in_another_form_becomes_the_one(case, form) -> None:
    groups = form(case.group, json.loads(case.other_path))

    text = with_line(json.dumps({"hooks": {case.event: groups}}), case.entry)

    assert json.loads(text) == {"hooks": {case.event: [case.group]}}


def test_every_key_keeps_its_place() -> None:
    text = ('{"env": {"A": "1"}, "hooks": {"SessionStart": [{"hooks": ['
            + HEAD.other_path + ']}], "Stop": [{"hooks": [{"type": "command", '
            '"command": "say done"}]}]}, "model": "opus"}')

    assert with_line(text, HEAD_LINE) == r'''{
  "env": {
    "A": "1"
  },
  "hooks": {
    "SessionStart": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "[ -n \"$SAKSHI_HEAD\" ] && sakshi hook session-start || true"
          }
        ]
      }
    ],
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "say done"
          }
        ]
      }
    ]
  },
  "model": "opus"
}
'''


@BOTH
def test_what_stands_beside_an_entry_and_what_is_not_known_are_kept(case) -> None:
    unknown = {"type": "command", "command": 7}
    greet = {"type": "command", "command": "greet"}
    text = json.dumps({"hooks": {case.event: [
        "a group", {"matcher": "resume"},
        {"matcher": "startup", "hooks": [
            "an entry", json.loads(case.other_path), unknown, greet]}]}})
    others = ["a group", {"matcher": "resume"},
              {"matcher": "startup", "hooks": ["an entry", unknown, greet]}]

    assert json.loads(with_line(text, case.entry)) == {
        "hooks": {case.event: [*others, case.group]}}
    assert json.loads(without_line(text, case.entry)) == {
        "hooks": {case.event: others}}


@BOTH
def test_empty_settings_get_the_group_alone_and_are_empty_without_it(
        case) -> None:
    text = with_line("{}", case.entry)

    assert json.loads(text) == {"hooks": {case.event: [case.group]}}
    assert json.loads(without_line(text, case.entry)) == {}


@pytest.mark.parametrize("one, other", [(HEAD, LETTERS), (LETTERS, HEAD)],
                         ids=["head's line", "letters' hook"])
def test_each_entry_leaves_the_other_alone(one, other) -> None:
    both = with_line(with_line("{}", one.entry), other.entry)

    assert json.loads(both) == {"hooks": {
        one.event: [one.group], other.event: [other.group]}}
    assert with_line(both, one.entry) == both
    assert json.loads(without_line(both, one.entry)) == {
        "hooks": {other.event: [other.group]}}


@pytest.mark.parametrize("change", [with_line, without_line])
@BOTH
@pytest.mark.parametrize("text, word", [
    ("", "JSON"),
    ("{", "JSON"),
    ('{"a": NaN}', "NaN"),
    ("[]", "not an object"),
    ('{"model": "a", "model": "b"}', "'model'"),
    ('{"env": {"A": "1", "A": "2"}}', "'A'"),
    ('{"hooks": []}', "'hooks'"),
    ('{"hooks": null}', "'hooks'"),
    ('{"hooks": {"SessionStart": {}}}', "'SessionStart'"),
    ('{"hooks": {"PreToolUse": {}}}', "'PreToolUse'"),
    ('{"hooks": {"PreToolUse": null}}', "'PreToolUse'"),
])
def test_a_text_that_is_no_settings_is_refused(change, case, text, word) -> None:
    with pytest.raises(SettingsRefused) as refused:
        change(text, case.entry)

    assert word in str(refused.value)
