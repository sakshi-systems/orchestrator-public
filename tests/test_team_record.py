"""A team's record: what reads, what is refused with the file and the key named,
what a write keeps and leaves, and the sentence a head is told."""

import json
import os
from pathlib import Path

import pytest

from foundation.locator import HeadIdentity, identity_of_folder
from sakshi.team_record import (RECORD_NAME, TeamRecordFault, head_sentence,
                                head_title, read_roles, write_roles)


def _folder(tmp_path, number="01") -> str:
    return f"{tmp_path}/repo/.ai-factory/architects/max/{number}"


def _head(tmp_path, number="01") -> HeadIdentity:
    return identity_of_folder(_folder(tmp_path, number))


def _owner(tmp_path) -> Path:
    return tmp_path / "repo" / ".ai-factory" / "architects" / "max"


def _fields(number="01", **changes) -> dict:
    fields = {"folder": number, "roles": ["architect"]}
    fields.update(changes)
    return fields


def _record_file(tmp_path, payload) -> Path:
    owner = _owner(tmp_path)
    owner.mkdir(parents=True, exist_ok=True)
    path = owner / RECORD_NAME
    if isinstance(payload, bytes):
        path.write_bytes(payload)
    elif isinstance(payload, str):
        path.write_text(payload, encoding="utf-8")
    else:
        path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _fault(tmp_path) -> str:
    with pytest.raises(TeamRecordFault) as raised:
        read_roles(_owner(tmp_path))
    return str(raised.value)


def test_an_absent_file_is_an_empty_record_and_nothing_is_created(tmp_path) -> None:
    assert RECORD_NAME == "team.json"

    assert read_roles(_owner(tmp_path)) == {}
    assert not (_owner(tmp_path) / RECORD_NAME).exists()
    assert not _owner(tmp_path).exists()


def test_written_roles_read_back_and_the_other_entries_are_kept(tmp_path) -> None:
    owner = _owner(tmp_path)

    assert write_roles(_head(tmp_path, "01"), ["architect"]) is True
    assert write_roles(_head(tmp_path, "02"), ["razor", "navigator"]) is True
    assert write_roles(_head(tmp_path, "01"), ["builder"]) is True

    assert list(read_roles(owner).items()) == [
        ("01", ("builder",)), ("02", ("razor", "navigator"))]

    assert write_roles(_head(tmp_path, "131"), ["musafir"]) is True
    assert list(read_roles(owner)) == ["01", "02", "131"]

    text = (owner / RECORD_NAME).read_text(encoding="utf-8")
    assert text == json.dumps(json.loads(text), indent=2) + "\n"


@pytest.mark.parametrize("payload, key", [
    ({"heads": [], "since": 1}, "since"),
    ({"heads": [_fields(since=1)]}, "heads[0].since"),
    ({}, "heads"),
    ({"heads": [{"roles": ["architect"]}]}, "heads[0].folder"),
    ({"heads": [{"folder": "01"}]}, "heads[0].roles"),
    ('{"heads": [], "heads": []}', "heads"),
    ('{"heads": [{"folder": "01", "folder": "02", "roles": ["razor"]}]}', "folder"),
    ({"heads": {}}, "heads"),
    ({"heads": ["a head"]}, "heads[0]"),
    *[({"heads": [_fields(folder=value)]}, "heads[0].folder")
      for value in (1, "\u0660\u0661")],
    ({"heads": [_fields("01"), _fields("01", roles=["razor"])]}, "heads[1].folder"),
    ({"heads": [_fields(roles="razor")]}, "heads[0].roles"),
    ({"heads": [_fields(roles=[])]}, "heads[0].roles"),
    ({"heads": [_fields(roles=["razor", "Not A Slug"])]}, "heads[0].roles[1]"),
    ({"heads": [_fields(roles=[["razor"]])]}, "heads[0].roles[0]"),
    ({"heads": [_fields(roles=["razor", "razor"])]}, "heads[0].roles[1]"),
])
def test_a_record_outside_the_form_is_a_fault_by_key_and_is_not_written_over(
        tmp_path, payload, key) -> None:
    path = _record_file(tmp_path, payload)
    before = path.read_bytes()

    message = _fault(tmp_path)
    assert str(path) in message
    assert f"'{key}'" in message

    with pytest.raises(TeamRecordFault) as raised:
        write_roles(_head(tmp_path), ["builder"])
    assert str(path) in str(raised.value)
    assert f"'{key}'" in str(raised.value)
    assert path.read_bytes() == before


@pytest.mark.parametrize("payload", [
    pytest.param(b"\xff", id="invalid-utf-8"),
    pytest.param(b"{", id="invalid-json"),
    pytest.param(b"", id="empty"),
    pytest.param(b"[]", id="top-level-list"),
    pytest.param(b"[" * 200000, id="nested-too-deeply"),
    pytest.param(b'{"heads": ' + b"1" * 5000 + b"}", id="number-too-large"),
])
def test_a_file_that_cannot_be_read_as_a_record_is_a_fault_naming_it(
        tmp_path, payload) -> None:
    path = _record_file(tmp_path, payload)

    assert str(path) in _fault(tmp_path)


def test_a_directory_at_the_path_is_a_fault_naming_it(tmp_path) -> None:
    path = _owner(tmp_path) / RECORD_NAME
    path.mkdir(parents=True)

    assert str(path) in _fault(tmp_path)


def test_a_dangling_link_at_the_path_is_a_fault_naming_it(tmp_path) -> None:
    _owner(tmp_path).mkdir(parents=True)
    path = _owner(tmp_path) / RECORD_NAME
    path.symlink_to(tmp_path / "nowhere")

    assert str(path) in _fault(tmp_path)


def test_the_same_roles_write_nothing_and_do_not_differ(tmp_path) -> None:
    path = _record_file(
        tmp_path, '{"heads":[{"folder":"01","roles":["architect","razor"]}]}')
    before = path.read_bytes()

    assert write_roles(_head(tmp_path), ["architect", "razor"]) is False
    assert path.read_bytes() == before

    assert write_roles(_head(tmp_path), ["razor", "architect"]) is True
    assert read_roles(_owner(tmp_path)) == {"01": ("razor", "architect")}


def test_a_missing_owner_folder_is_created_with_the_record_alone(tmp_path) -> None:
    write_roles(_head(tmp_path), ["architect"])

    assert [entry.name for entry in _owner(tmp_path).iterdir()] == [RECORD_NAME]


def test_a_failed_write_is_a_fault_and_leaves_the_file_as_it_was(
        tmp_path, monkeypatch) -> None:
    path = _record_file(tmp_path, {"heads": [_fields()]})
    before = path.read_bytes()

    def refuse(source, target) -> None:
        raise OSError("no room")

    monkeypatch.setattr(os, "replace", refuse)

    with pytest.raises(TeamRecordFault) as raised:
        write_roles(_head(tmp_path), ["razor"])
    assert str(path) in str(raised.value)
    assert path.read_bytes() == before


def test_an_owner_folder_that_cannot_be_made_is_a_fault(tmp_path) -> None:
    (tmp_path / "repo").mkdir()
    (tmp_path / "repo" / ".ai-factory").symlink_to(tmp_path / "nowhere")

    with pytest.raises(TeamRecordFault) as raised:
        write_roles(_head(tmp_path), ["architect"])
    assert str(_owner(tmp_path) / RECORD_NAME) in str(raised.value)


def test_a_record_behind_a_linked_ai_factory_is_written_where_the_link_leads(
        tmp_path) -> None:
    memory = tmp_path / "memory"
    memory.mkdir()
    (tmp_path / "repo").mkdir()
    link = tmp_path / "repo" / ".ai-factory"
    link.symlink_to(memory)

    write_roles(_head(tmp_path), ["architect"])

    assert (memory / "architects" / "max" / RECORD_NAME).is_file()
    assert link.is_symlink()
    assert read_roles(_owner(tmp_path)) == {"01": ("architect",)}


_WITH_AND_WITHOUT_A_HAND = pytest.mark.parametrize(
    "listed", [False, True], ids=["no-hand", "hand"])


def _hand_and_words(tmp_path, listed: bool) -> tuple[str | None, str]:
    """The hand a sentence is given and what the sentence says of it."""
    if not listed:
        return None, ""
    hand = f"{_folder(tmp_path)}/editor"
    return hand, f" Your hand: {hand}."


@_WITH_AND_WITHOUT_A_HAND
def test_the_sentence_names_the_folder_and_the_roles_in_order(
        tmp_path, listed) -> None:
    write_roles(_head(tmp_path), ["razor", "architect"])
    hand, words = _hand_and_words(tmp_path, listed)

    assert head_sentence(_folder(tmp_path), hand) == (
        f"Your folder: {_folder(tmp_path)}. Your roles: razor, architect."
        f"{words}")


def test_a_hand_is_told_its_folder_and_its_heads_roles_and_is_titled_hand(
        tmp_path) -> None:
    write_roles(_head(tmp_path), ["razor", "architect"])
    hand = f"{_folder(tmp_path)}/editor"

    assert head_sentence(hand, None) == (
        f"Your folder: {hand}. Your roles: razor, architect.")
    assert head_title(hand) == "max/01 hand"


@pytest.mark.parametrize("payload", [
    pytest.param(None, id="no-file"),
    pytest.param({"heads": [_fields("02")]}, id="no-entry"),
])
@_WITH_AND_WITHOUT_A_HAND
def test_the_sentence_of_a_head_with_no_roles_says_none_recorded(
        tmp_path, payload, listed) -> None:
    if payload is not None:
        _record_file(tmp_path, payload)
    hand, words = _hand_and_words(tmp_path, listed)

    assert head_sentence(_folder(tmp_path), hand) == (
        f"Your folder: {_folder(tmp_path)}. Your roles: none recorded.{words}")


@_WITH_AND_WITHOUT_A_HAND
def test_the_sentence_over_a_faulty_record_names_the_record(
        tmp_path, listed) -> None:
    path = _record_file(tmp_path, b"{")
    hand, words = _hand_and_words(tmp_path, listed)

    assert head_sentence(_folder(tmp_path), hand) == (
        f"Your folder: {_folder(tmp_path)}. Your roles cannot be read: {path}."
        f"{words}")
