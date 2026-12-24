"""The head's line in the text of Claude's settings: put in, corrected and
taken out, with all else in the text kept, and the texts that are refused."""

import json

import pytest

from sakshi.head_line import SettingsRefused, with_line, without_line

GROUP = {"hooks": [{
    "type": "command",
    "command": '[ -n "$SAKSHI_HEAD" ] && sakshi hook session-start || true'}]}

# the same group and an entry by another path, as they are written in a text
GROUP_TEXT = (r'{"hooks": [{"type": "command", "command": '
              r'"[ -n \"$SAKSHI_HEAD\" ] && sakshi hook session-start || true"}]}')
OTHER_PATH = '{"type": "command", "command": "/tools/sakshi hook session-start"}'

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


def test_the_line_goes_into_a_persons_file_and_out_of_it() -> None:
    person = json.loads(PERSON)
    expected = json.loads(PERSON)
    expected["hooks"]["SessionStart"].append(GROUP)

    text = with_line(PERSON)

    assert json.loads(text) == expected
    assert "Čeština" in text
    assert "Grüße, 世界" in text
    assert r"a \ud83d b" in text
    assert text.encode("utf-8").decode("utf-8") == text
    assert with_line(text) == text
    assert json.loads(without_line(text)) == person


@pytest.mark.parametrize(
    "text", [PERSON, "{}", '{"hooks": {"SessionStart": []}}'])
def test_a_text_without_the_line_is_given_back_as_it_is(text) -> None:
    assert without_line(text) == text


def test_a_text_whose_line_stands_is_given_back_as_it_is() -> None:
    text = (r'{"hooks":{"SessionStart":[{"hooks":[{"type":"command","command":'
            r'"[ -n \"$SAKSHI_HEAD\" ] && sakshi hook session-start || true"}]},'
            r'{"matcher":"startup","hooks":[{"type":"command","command":"greet"}'
            r']}]},"model":"opus"}')

    assert with_line(text) == text


@pytest.mark.parametrize("groups", [
    '{"matcher": "startup", ' + GROUP_TEXT[1:],
    '{"hooks": [' + OTHER_PATH + ']}',
    GROUP_TEXT + ', ' + GROUP_TEXT,
    GROUP_TEXT + ', {"matcher": "startup", "hooks": [' + OTHER_PATH + ']}',
], ids=["with a matcher", "by another path", "twice", "beside another"])
def test_an_entry_in_another_form_becomes_the_one(groups) -> None:
    text = with_line('{"hooks": {"SessionStart": [' + groups + ']}}')

    assert json.loads(text) == {"hooks": {"SessionStart": [GROUP]}}


def test_every_key_keeps_its_place() -> None:
    text = ('{"env": {"A": "1"}, "hooks": {"SessionStart": [{"hooks": ['
            + OTHER_PATH + ']}], "Stop": [{"hooks": [{"type": "command", '
            '"command": "say done"}]}]}, "model": "opus"}')

    assert with_line(text) == r'''{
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


def test_what_stands_beside_the_line_and_what_is_not_known_are_kept() -> None:
    text = ('{"hooks": {"SessionStart": ["a group", {"matcher": "resume"}, '
            '{"matcher": "startup", "hooks": ["an entry", ' + OTHER_PATH + ', '
            '{"type": "command", "command": 7}, '
            '{"type": "command", "command": "greet"}]}]}}')
    others = ["a group", {"matcher": "resume"},
              {"matcher": "startup", "hooks": [
                  "an entry",
                  {"type": "command", "command": 7},
                  {"type": "command", "command": "greet"}]}]

    assert json.loads(with_line(text)) == {
        "hooks": {"SessionStart": [*others, GROUP]}}
    assert json.loads(without_line(text)) == {"hooks": {"SessionStart": others}}


def test_empty_settings_get_the_group_alone_and_are_empty_without_it() -> None:
    text = with_line("{}")

    assert json.loads(text) == {"hooks": {"SessionStart": [GROUP]}}
    assert json.loads(without_line(text)) == {}


@pytest.mark.parametrize("change", [with_line, without_line])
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
])
def test_a_text_that_is_no_settings_is_refused(change, text, word) -> None:
    with pytest.raises(SettingsRefused) as refused:
        change(text)

    assert word in str(refused.value)
