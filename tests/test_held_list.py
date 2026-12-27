"""The list of held heads: what reads, what refuses with the file named, the
order of its entries and what a failed write leaves."""

import json
import os
import stat
from pathlib import Path

import pytest
from foundation.whole_file import write_whole

from sakshi.held_list import LIST_NAME, HeldEntry, HeldList

_KEYS = ("folder", "runtime", "session", "model", "effort", "start_owed",
         "since")
_RUNTIMES = ("claude", "other")


def _fields(number="01", **changes) -> dict:
    fields = {
        "folder": f"/srv/code/name/.ai-factory/architects/max/{number}",
        "runtime": "claude",
        "session": f"session-{number}",
        "model": "opus",
        "effort": "high",
        "start_owed": False,
        "since": 1_700_000_000.25,
    }
    fields.update(changes)
    return fields


def _entry(number="01", **changes) -> HeldEntry:
    return HeldEntry(**_fields(number, **changes))


def _list_file(tmp_path, payload) -> Path:
    path = tmp_path / LIST_NAME
    if isinstance(payload, str):
        path.write_text(payload, encoding="utf-8")
    else:
        path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _refusal(path: Path) -> str:
    with pytest.raises(SystemExit) as raised:
        HeldList.read(path, _RUNTIMES)
    return str(raised.value)


def _without(key: str, number="01") -> dict:
    fields = _fields(number)
    del fields[key]
    return fields


def test_an_absent_file_is_an_empty_list_and_is_not_created(tmp_path) -> None:
    assert LIST_NAME == "heads.json"
    path = tmp_path / LIST_NAME

    assert HeldList.read(path, _RUNTIMES).entries() == ()
    assert not path.exists()


def test_a_list_keeps_legacy_entries_and_drops_retired_keys_on_write(tmp_path) -> None:
    path = _list_file(tmp_path, {"heads": [
        _fields("01", touched=1_700_000_500.5, share="obsolete"),
        _fields("02", touched=None, share=0.6, start_owed=True),
        _fields("03"),
    ]})
    standing = path.read_bytes()

    held = HeldList.read(path, _RUNTIMES)

    assert held.entries() == (
        _entry("01"), _entry("02", start_owed=True), _entry("03"))
    assert path.read_bytes() == standing

    updated = _entry("03", model="sonnet")
    held.put(updated)

    written = json.loads(path.read_text(encoding="utf-8"))
    assert list(written) == ["heads"]
    assert [set(fields) for fields in written["heads"]] == [set(_KEYS)] * 3
    assert written["heads"] == [
        _fields("01"), _fields("02", start_owed=True),
        _fields("03", model="sonnet"),
    ]


def test_a_list_holding_a_head_and_its_hand_reads(tmp_path) -> None:
    hand = _fields("01", folder=f"{_fields('01')['folder']}/editor",
                   session="session-hand")
    path = _list_file(tmp_path, {"heads": [_fields("01"), hand]})

    held = HeldList.read(path, _RUNTIMES)

    assert held.entries() == (_entry("01"), HeldEntry(**hand))


def test_a_heads_hand_is_answered_where_the_list_holds_it(tmp_path) -> None:
    head, alone = _fields("01")["folder"], _fields("02")["folder"]
    hand = _fields("01", folder=f"{head}/editor", session="session-hand")
    path = _list_file(tmp_path, {"heads": [_fields("01"), hand, _fields("02")]})

    held = HeldList.read(path, _RUNTIMES)

    assert held.listed_hand(head) == hand["folder"]
    assert held.listed_hand(alone) is None
    assert held.listed_hand(hand["folder"]) is None


def test_an_entry_with_no_runtime_is_claudes_until_a_write_puts_it_in(
        tmp_path) -> None:
    path = _list_file(tmp_path, {"heads": [
        _without("runtime", "01"), _without("runtime", "02")]})
    standing = path.read_bytes()

    held = HeldList.read(path, _RUNTIMES)

    assert held.entries() == (_entry("01"), _entry("02"))
    assert path.read_bytes() == standing

    held.put(_entry("02", model="sonnet"))

    written = json.loads(path.read_text(encoding="utf-8"))["heads"]
    assert [list(fields) for fields in written] == [list(_KEYS)] * 2
    assert [fields["runtime"] for fields in written] == ["claude", "claude"]


@pytest.mark.parametrize("payload, key", [
    ({"heads": [], "since": 1}, "since"),
    ({"heads": [_fields(role="razor")]}, "heads[0].role"),
    ({}, "heads"),
    # An entry with no ``runtime`` is in the form.
    *[({"heads": [_without(name)]}, f"heads[0].{name}")
      for name in _KEYS if name != "runtime"],
    *[({"heads": [_fields(runtime=value)]}, "heads[0].runtime")
      for value in ("unknown", "", None, 1, ["claude"])],
    ({"heads": {}}, "heads"),
    ({"heads": ["a head"]}, "heads[0]"),
    ({"heads": [_fields(folder=1)]}, "heads[0].folder"),
    ({"heads": [_fields(folder="/srv/code/name")]}, "heads[0].folder"),
    *[({"heads": [_fields(**{name: value})]}, f"heads[0].{name}")
      for name in ("session", "model", "effort")
      for value in ("", 1)],
    *[({"heads": [_fields(start_owed=value)]}, "heads[0].start_owed")
      for value in (1, 0, "true")],
    *[({"heads": [_fields(since=value)]}, "heads[0].since")
      for value in (True, "1", float("inf"), float("nan"), 10**400)],
    ({"heads": [_fields("01"), _fields("01", session="other")]}, "heads[1].folder"),
    ({"heads": [_fields("01"), _fields("02", session="session-01")]}, "heads[1].session"),
])
def test_an_entry_or_file_outside_the_form_is_refused_by_key(tmp_path, payload, key) -> None:
    path = _list_file(tmp_path, payload)

    message = _refusal(path)

    assert str(path) in message
    assert f"'{key}'" in message


@pytest.mark.parametrize("text, key", [
    ('{"heads": [], "heads": []}', "heads"),
    ('{"heads": [{"session": "a", "session": "b"}]}', "session"),
    ('{"heads": [{"touched": 1, "touched": null}]}', "touched"),
    ('{"heads": [{"share": 1, "share": null}]}', "share"),
])
def test_a_key_written_twice_is_refused(tmp_path, text, key) -> None:
    path = _list_file(tmp_path, text)

    message = _refusal(path)

    assert str(path) in message
    assert f"'{key}'" in message
    assert "written twice" in message


@pytest.mark.parametrize("kind", ["bytes", "invalid-json", "empty", "top-level-list",
                                  "directory", "dangling"])
def test_a_file_that_cannot_be_read_as_the_list_is_never_empty(tmp_path, kind) -> None:
    path = tmp_path / LIST_NAME
    if kind == "bytes":
        path.write_bytes(b"\xff\xfe")
    elif kind == "invalid-json":
        path.write_text("{", encoding="utf-8")
    elif kind == "empty":
        path.write_text("", encoding="utf-8")
    elif kind == "top-level-list":
        path.write_text("[]", encoding="utf-8")
    elif kind == "directory":
        path.mkdir()
    else:
        path.symlink_to(tmp_path / "nowhere")

    assert str(path) in _refusal(path)


def test_entries_keep_the_order_they_were_put_in(tmp_path) -> None:
    path = tmp_path / LIST_NAME
    held = HeldList.read(path, _RUNTIMES)
    first, second, third = _entry("01"), _entry("02"), _entry("03")
    for entry in (first, second, third):
        held.put(entry)
    assert held.entries() == (first, second, third)

    replaced = _entry("02", model="sonnet")
    held.put(replaced)
    assert held.entries() == (first, replaced, third)
    assert HeldList.read(path, _RUNTIMES).entries() == (first, replaced, third)

    held.remove(first.folder)
    held.put(first)
    assert held.entries() == (replaced, third, first)
    assert HeldList.read(path, _RUNTIMES).entries() == (replaced, third, first)


def test_several_folders_leave_the_list_in_one_write(
        tmp_path, monkeypatch) -> None:
    path = tmp_path / LIST_NAME
    held = HeldList.read(path, _RUNTIMES)
    first, second, third = _entry("01"), _entry("02"), _entry("03")
    for entry in (first, second, third):
        held.put(entry)
    writes = []

    def counting(*args, **kwargs):
        writes.append(args)
        write_whole(*args, **kwargs)

    monkeypatch.setattr("sakshi.held_list.write_whole", counting)

    held.remove(first.folder, third.folder)

    assert len(writes) == 1
    assert held.entries() == (second,)
    assert HeldList.read(path, _RUNTIMES).entries() == (second,)


def test_an_entry_is_found_by_folder_and_by_session(tmp_path) -> None:
    held = HeldList.read(tmp_path / LIST_NAME, _RUNTIMES)
    entry = _entry()
    held.put(entry)

    assert held.get(entry.folder) == entry
    assert held.holder_of(entry.session) == entry
    assert held.get(_fields("02")["folder"]) is None
    assert held.holder_of("unknown") is None

    held.put(_entry(session="another"))
    assert held.holder_of(entry.session) is None


@pytest.mark.parametrize("change", ["new-put", "replacing-put", "remove"])
def test_a_failed_write_leaves_object_and_file_as_they_were(tmp_path, monkeypatch, change) -> None:
    path = tmp_path / LIST_NAME
    held = HeldList.read(path, _RUNTIMES)
    held.put(_entry("01"))
    entries, written = held.entries(), path.read_bytes()

    def fail(*args, **kwargs):
        raise OSError("no space left")

    monkeypatch.setattr(os, "replace", fail)

    with pytest.raises(OSError):
        if change == "new-put":
            held.put(_entry("02"))
        elif change == "replacing-put":
            held.put(_entry("01", model="sonnet"))
        else:
            held.remove(_fields("01")["folder"])

    assert held.entries() == entries
    assert path.read_bytes() == written


def test_the_file_is_owner_only(tmp_path) -> None:
    path = tmp_path / LIST_NAME
    HeldList.read(path, _RUNTIMES).put(_entry())

    assert stat.S_IMODE(path.stat().st_mode) == 0o600
