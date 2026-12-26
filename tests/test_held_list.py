"""The list of held heads: what reads, what refuses with the file named, the
order of its entries and what a failed write leaves."""

import json
import os
import stat
from pathlib import Path

import pytest

from sakshi.held_list import LIST_NAME, HeldEntry, HeldList

_KEYS = ("folder", "runtime", "session", "model", "effort", "start_owed",
         "since", "share", "touched")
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
        "share": None,
        "touched": 1_700_000_500.5,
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


@pytest.mark.parametrize("touched", [1_700_000_500.5, None])
@pytest.mark.parametrize("share", [None, 0.6])
@pytest.mark.parametrize("start_owed", [True, False])
def test_an_entry_reads_back_as_it_was_put(
        tmp_path, start_owed, share, touched) -> None:
    path = tmp_path / LIST_NAME
    entry = _entry(start_owed=start_owed, share=share, touched=touched)
    HeldList.read(path, _RUNTIMES).put(entry)

    assert HeldList.read(path, _RUNTIMES).entries() == (entry,)
    written = json.loads(path.read_text(encoding="utf-8"))
    assert list(written) == ["heads"]
    assert list(written["heads"][0]) == list(_KEYS)
    assert written["heads"][0]["since"] == entry.since
    assert written["heads"][0]["share"] == share
    assert written["heads"][0]["touched"] == touched


def test_an_entry_with_no_touched_takes_its_since(tmp_path) -> None:
    path = _list_file(tmp_path, {"heads": [_without("touched")]})

    [entry] = HeldList.read(path, _RUNTIMES).entries()

    assert entry == _entry(touched=_fields()["since"])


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
    # An entry with no ``runtime`` or no ``touched`` is in the form.
    *[({"heads": [_without(name)]}, f"heads[0].{name}")
      for name in _KEYS if name not in ("runtime", "touched")],
    ({"heads": [{name: value for name, value in _without("since").items()
                 if name != "touched"}]}, "heads[0].since"),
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
    *[({"heads": [_fields(share=value)]}, "heads[0].share")
      for value in (0, True, "0.5", float("inf"))],
    *[({"heads": [_fields(touched=value)]}, "heads[0].touched")
      for value in ("1", True)],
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
