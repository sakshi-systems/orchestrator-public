"""The record of a scenario run: its key, its whole-file replacement, the keys
each write keeps, the roles' sessions and the order of its removal."""

from __future__ import annotations

import json
import os

import pytest

from foundation import whole_file
from orchestrator import exchange
from orchestrator.errors import HaltError
from orchestrator.ports import RoleSession
from orchestrator.run_record import RunRecord


def test_roadmaps_scenarios_and_projects_each_key_a_file_of_their_own(tmp_path):
    one, other = tmp_path / "one", tmp_path / "other"

    paths = {
        RunRecord(one, "s", ()).path,
        RunRecord(one, "s", ("alice",)).path,
        RunRecord(one, "s", ("bob",)).path,
        RunRecord(one, "t", ()).path,
        RunRecord(other, "s", ()).path,
    }

    assert len(paths) == 5


def test_a_failed_replace_keeps_the_previous_record_and_leaves_no_temporary(tmp_path, monkeypatch):
    record = RunRecord(tmp_path, "s", ())
    record.write(("0-x",), {}, {})

    def refuse(source, destination):
        raise OSError("the replace failed")

    monkeypatch.setattr(whole_file.os, "replace", refuse)
    with pytest.raises(OSError, match="the replace failed"):
        record.write(("1-y",), {}, {})

    assert json.loads(record.path.read_text(encoding="utf-8")) == {
        "position": ["0-x"],
        "deposits": {},
        "values": {},
        "held": {"0-x": {"deposits": {}, "values": {}}},
    }
    assert os.listdir(record.path.parent) == [record.path.name]


def test_a_written_record_reads_back_its_position_its_deposits_and_its_values(tmp_path):
    record = RunRecord(tmp_path, "s", ())
    record.write(["1-cycle", "1", "0-a"], {"verdict": ("0-x",)}, {"task": "1.1"})

    assert record.read() == (["1-cycle", "1", "0-a"], {"verdict": ["0-x"]}, {"task": "1.1"})


def test_a_record_with_no_values_reads_as_holding_none(tmp_path):
    record = RunRecord(tmp_path, "s", ())
    record.path = tmp_path / "record.json"
    record.path.write_text(json.dumps({"position": ["0-x"], "deposits": {}}), encoding="utf-8")

    assert record.read() == (["0-x"], {}, {})


def test_a_failed_removal_of_the_calls_has_taken_every_message_and_keeps_the_position(
    tmp_path, monkeypatch,
):
    record = RunRecord(tmp_path, "s", ())
    record.write(["0-x"], {}, {})
    calls = [
        exchange.exchange_paths(record.calls, name, "0123456789abcdef0123456789abcdef")
        for name in ("0-x", "0-cycle/1/0-a")
    ]
    for paths in calls:
        paths.message.parent.mkdir(parents=True, exist_ok=True)
        paths.message.write_text("a message", encoding="utf-8")
        paths.answer.write_text("an answer", encoding="utf-8")
    real = exchange.shutil.rmtree

    def refuse(path):
        raise OSError("the removal failed")

    monkeypatch.setattr(exchange.shutil, "rmtree", refuse)
    with pytest.raises(OSError, match="the removal failed"):
        record.remove()

    assert not list(record.calls.rglob("*.message.md"))
    assert all(paths.answer.exists() for paths in calls)
    assert record.path.exists()

    monkeypatch.setattr(exchange.shutil, "rmtree", real)
    record.remove()

    assert not record.path.exists()
    assert not record.calls.exists()


def _lay(record, content):
    record.path.parent.mkdir(parents=True, exist_ok=True)
    record.path.write_text(json.dumps(content), encoding="utf-8")


def _held(record):
    return json.loads(record.path.read_text(encoding="utf-8"))


def _entry(session):
    return {"identity": session.identity, "player": session.player, "turn": list(session.turn)}


def test_a_write_of_the_position_keeps_the_sessions_and_an_unknown_key(tmp_path):
    record = RunRecord(tmp_path, "s", ())
    _lay(record, {"position": ["0-x"], "deposits": {}, "values": {}, "unknown": [1]})
    session = RoleSession("id-1", "claude", ("0-x",))
    record.keep_session((), "implementer", session)

    record.write(["1-y"], {"verdict": ("0-x",)}, {"task": "1.1"})

    assert _held(record) == {
        "position": ["1-y"],
        "deposits": {"verdict": ["0-x"]},
        "values": {"task": "1.1"},
        "held": {"1-y": {"deposits": {"verdict": ["0-x"]}, "values": {"task": "1.1"}}},
        "sessions": {"": {"implementer": _entry(session)}},
        "unknown": [1],
    }


def test_keeping_and_removing_a_session_keeps_every_other_key(tmp_path):
    record = RunRecord(tmp_path, "s", ())
    others = {"position": ["0-x"], "deposits": {"verdict": ["0-x"]}, "values": {"task": "1.1"}, "unknown": [1]}
    _lay(record, others)
    session = RoleSession("id-1", "claude", ("0-x",))

    record.keep_session((), "implementer", session)

    assert _held(record) == {**others, "sessions": {"": {"implementer": _entry(session)}}}

    record.remove_session((), "implementer")

    assert _held(record) == {**others, "sessions": {}}


def test_a_record_with_sessions_reads_as_its_position_its_deposits_and_its_values(tmp_path):
    record = RunRecord(tmp_path, "s", ())
    record.write(["0-x"], {"verdict": ["0-x"]}, {"task": "1.1"})
    record.keep_session((), "implementer", RoleSession("id-1", "claude", ("0-x",)))

    assert record.read() == (["0-x"], {"verdict": ["0-x"]}, {"task": "1.1"})


def test_a_session_is_kept_given_back_replaced_and_removed_by_place_and_role(tmp_path):
    record = RunRecord(tmp_path, "s", ())
    call = ("1-cycle", "2", "0-build")
    top = RoleSession("id-top", "claude", ("0-a",))
    built = RoleSession("id-build", "codex", (*call, "0-b"))
    reviewed = RoleSession("id-review", "hermes:one", (*call, "1-c"))
    rebuilt = RoleSession("id-again", "codex", (*call, "2-d"))

    record.keep_session((), "implementer", top)

    assert record.session((), "implementer") == top

    record.keep_session(call, "implementer", built)
    record.keep_session(call, "code-reviewer", reviewed)

    assert record.session((), "implementer") == top
    assert record.session(call, "implementer") == built
    assert record.session(call, "code-reviewer") == reviewed
    assert record.session((), "code-reviewer") is None
    assert record.session(("1-cycle", "3", "0-build"), "implementer") is None
    assert _held(record) == {"sessions": {
        "": {"implementer": _entry(top)},
        "1-cycle/2/0-build": {"implementer": _entry(built), "code-reviewer": _entry(reviewed)},
    }}

    record.keep_session(call, "implementer", rebuilt)

    assert record.session(call, "implementer") == rebuilt
    assert _held(record) == {"sessions": {
        "": {"implementer": _entry(top)},
        "1-cycle/2/0-build": {"implementer": _entry(rebuilt), "code-reviewer": _entry(reviewed)},
    }}

    record.remove_session(call, "implementer")

    assert record.session(call, "implementer") is None
    assert _held(record) == {"sessions": {
        "": {"implementer": _entry(top)},
        "1-cycle/2/0-build": {"code-reviewer": _entry(reviewed)},
    }}

    record.remove_session(call, "code-reviewer")

    assert _held(record) == {"sessions": {"": {"implementer": _entry(top)}}}

    record.remove_session((), "implementer")

    assert record.session((), "implementer") is None
    assert _held(record) == {"sessions": {}}


def test_the_first_session_of_an_absent_file_creates_it_with_the_sessions_alone(tmp_path):
    record = RunRecord(tmp_path, "s", ())
    session = RoleSession("id-1", "claude", ("0-x",))

    record.keep_session((), "implementer", session)

    sessions = {"": {"implementer": _entry(session)}}
    assert _held(record) == {"sessions": sessions}
    assert record.session((), "implementer") == session

    record.write(["1-y"], {}, {})

    assert _held(record) == {
        "position": ["1-y"],
        "deposits": {},
        "values": {},
        "held": {"1-y": {"deposits": {}, "values": {}}},
        "sessions": sessions,
    }


def test_each_place_written_keeps_the_deposits_and_values_of_its_own_write(tmp_path):
    record = RunRecord(tmp_path, "s", ())
    nested = ("1-cycle", "1", "0-a")

    record.write(("0-x",), {"verdict": ("0-w",)}, {"task": "1.1"})
    record.write(nested, {"verdict": ("0-x",), "task": ("0-x",)}, {"task": "1.2"})

    assert _held(record)["held"] == {
        "0-x": {"deposits": {"verdict": ["0-w"]}, "values": {"task": "1.1"}},
        "1-cycle/1/0-a": {"deposits": {"verdict": ["0-x"], "task": ["0-x"]}, "values": {"task": "1.2"}},
    }


def test_a_write_of_a_place_again_replaces_its_entry_whole(tmp_path):
    record = RunRecord(tmp_path, "s", ())
    record.write(("0-x",), {"verdict": ("0-w",), "task": ("0-w",)}, {"task": "1.1"})

    record.write(("0-x",), {"plan": ("0-v",)}, {"phase": "7"})

    assert _held(record)["held"] == {"0-x": {"deposits": {"plan": ["0-v"]}, "values": {"phase": "7"}}}


def test_keeping_and_removing_a_session_keeps_what_each_place_held(tmp_path):
    record = RunRecord(tmp_path, "s", ())
    record.write(("0-x",), {"verdict": ("0-w",)}, {"task": "1.1"})
    record.write(("1-y",), {}, {})
    held = _held(record)["held"]

    record.keep_session((), "implementer", RoleSession("id-1", "claude", ("1-y",)))

    assert _held(record)["held"] == held

    record.remove_session((), "implementer")

    assert _held(record)["held"] == held


def test_a_record_with_no_held_and_no_place_for_a_printed_name_reads_as_laid(tmp_path):
    record = RunRecord(tmp_path, "s", ())
    _lay(record, {"position": ["1-y"], "deposits": {"verdict": ["0-x"]}, "values": {"task": "1.1"}})

    assert record.read() == (["1-y"], {"verdict": ["0-x"]}, {"task": "1.1"})


_SESSION = {"identity": "id-1", "player": "claude", "turn": ["0-x"]}


def _of_one_role(session):
    return {"": {"implementer": session}}


def _without(field):
    return {name: value for name, value in _SESSION.items() if name != field}


@pytest.mark.parametrize("sessions", [
    None,
    [],
    "",
    {"": []},
    {"": None},
    _of_one_role([]),
    _of_one_role(None),
    _of_one_role(_without("identity")),
    _of_one_role(_without("player")),
    _of_one_role(_without("turn")),
    _of_one_role({**_SESSION, "extra": "x"}),
    _of_one_role({**_SESSION, "identity": 1}),
    _of_one_role({**_SESSION, "player": None}),
    _of_one_role({**_SESSION, "turn": "0-x"}),
    _of_one_role({**_SESSION, "turn": ["0-x", 1]}),
])
def test_sessions_of_another_form_halt_every_act_and_leave_the_file(tmp_path, sessions):
    record = RunRecord(tmp_path, "s", ())
    _lay(record, {"position": ["0-x"], "sessions": sessions})
    laid = record.path.read_bytes()
    session = RoleSession("id-2", "claude", ("0-x",))
    acts = (
        record.read,
        lambda: record.session((), "implementer"),
        lambda: record.keep_session((), "implementer", session),
        lambda: record.remove_session((), "implementer"),
        lambda: record.write(["1-y"], {}, {}),
    )

    for act in acts:
        with pytest.raises(HaltError) as halted:
            act()
        assert str(record.path) in str(halted.value)
        assert record.path.read_bytes() == laid


_HELD_ENTRY = {"deposits": {"verdict": ["0-x"]}, "values": {"task": "1.1"}}


def _of_one_place(entry):
    return {"0-x": entry}


@pytest.mark.parametrize("held", [
    None,
    [],
    "",
    _of_one_place([]),
    _of_one_place(None),
    _of_one_place({"values": {}}),
    _of_one_place({"deposits": {}}),
    _of_one_place({**_HELD_ENTRY, "extra": "x"}),
    _of_one_place({**_HELD_ENTRY, "deposits": []}),
    _of_one_place({**_HELD_ENTRY, "deposits": {"verdict": "0-x"}}),
    _of_one_place({**_HELD_ENTRY, "deposits": {"verdict": ["0-x", 1]}}),
    _of_one_place({**_HELD_ENTRY, "values": []}),
    _of_one_place({**_HELD_ENTRY, "values": {"task": 1}}),
])
def test_a_held_of_another_form_halts_every_act_and_leaves_the_file(tmp_path, held):
    record = RunRecord(tmp_path, "s", ())
    _lay(record, {"position": ["0-x"], "held": held})
    laid = record.path.read_bytes()
    session = RoleSession("id-2", "claude", ("0-x",))
    acts = (
        record.read,
        lambda: record.session((), "implementer"),
        lambda: record.keep_session((), "implementer", session),
        lambda: record.remove_session((), "implementer"),
        lambda: record.write(["1-y"], {}, {}),
    )

    for act in acts:
        with pytest.raises(HaltError) as halted:
            act()
        assert str(record.path) in str(halted.value)
        assert record.path.read_bytes() == laid


def test_a_target_is_set_beside_every_other_key_and_kept_by_every_other_write(tmp_path):
    record = RunRecord(tmp_path, "s", ())
    _lay(record, {"unknown": [1]})
    record.write(("0-x",), {"verdict": ("0-x",)}, {"task": "1.1"})
    session = RoleSession("id-1", "claude", ("0-x",))
    record.keep_session((), "implementer", session)
    before = _held(record)

    record.set_target(("0-x",))

    assert _held(record) == {**before, "target": ["0-x"]}
    assert record.standing_target() == ["0-x"]

    record.write(("1-y",), {}, {})

    assert record.standing_target() == ["0-x"]

    record.keep_session((), "code-reviewer", session)

    assert record.standing_target() == ["0-x"]

    record.remove_session((), "implementer")

    assert record.standing_target() == ["0-x"]


def test_a_record_with_no_target_gives_none(tmp_path):
    record = RunRecord(tmp_path, "s", ())

    assert record.standing_target() is None
    assert not record.path.exists()

    record.write(("0-x",), {}, {})

    assert record.standing_target() is None


@pytest.mark.parametrize("target", [None, "0-x", {}, ["0-x", 1]])
def test_a_target_of_another_form_halts_every_act_and_leaves_the_file(tmp_path, target):
    record = RunRecord(tmp_path, "s", ())
    _lay(record, {"position": ["0-x"], "target": target})
    laid = record.path.read_bytes()
    session = RoleSession("id-2", "claude", ("0-x",))
    acts = (
        record.read,
        lambda: record.session((), "implementer"),
        lambda: record.keep_session((), "implementer", session),
        lambda: record.remove_session((), "implementer"),
        lambda: record.write(["1-y"], {}, {}),
        record.standing_target,
        lambda: record.set_target(["1-y"]),
        record.take_target,
        lambda: record.remove_calls_from(["0-x"]),
    )

    for act in acts:
        with pytest.raises(HaltError) as halted:
            act()
        assert str(record.path) in str(halted.value)
        assert record.path.read_bytes() == laid


_MESSAGE_IDS = ("0" * 32, "1" * 32)


def _lay_call(record, place):
    """Lay the files of one call at `place`, the exchange files of two ids and
    the step's deposit, and return their paths."""
    paths = [
        path
        for message_id in _MESSAGE_IDS
        for path in exchange.exchange_paths(record.calls, "/".join(place), message_id)
    ]
    paths.append(record.deposit_path(place))
    for path in paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x", encoding="utf-8")
    return paths


def _standing(files):
    return [path.exists() for path in files]


def test_a_removal_from_a_place_takes_the_calls_at_and_after_it_and_keeps_the_record(tmp_path):
    record = RunRecord(tmp_path, "s", ())
    earlier = [("0-a",), ("1-cycle", "2", "0-a")]
    taken = [("1-cycle", "2", "1-b"), ("1-cycle", "10", "0-a"), ("2-z",)]
    spared = ("1-cycle", "10", "1-b")
    files = {}
    for place in (*earlier, *taken, spared):
        record.write(place, {}, {})
        files[place] = _lay_call(record, place)
    laid = record.path.read_bytes()

    record.remove_calls_from(("1-cycle", "2", "1-b"), spare=spared)

    for place in taken:
        assert not any(_standing(files[place])), place
    for place in (*earlier, spared):
        assert all(_standing(files[place])), place
    assert record.path.read_bytes() == laid


_EARLIER = ("0-cycle", "2", "0-a")
_TARGET = ("0-cycle", "2", "1-b")
_LATER = (("0-cycle", "10", "0-a"), ("1-z",))


def _laid_for_a_take(tmp_path):
    """A record with a target between an earlier place and two later ones, the
    files of each place's call, and what the take leaves in the record."""
    record = RunRecord(tmp_path, "s", ())
    _lay(record, {"unknown": [1]})
    at_target = {"deposits": {"task": list(_EARLIER)}, "values": {"task": "1.1"}}
    record.write(_EARLIER, {}, {})
    record.write(_TARGET, at_target["deposits"], at_target["values"])
    for place in _LATER:
        record.write(place, {"task": _EARLIER, "verdict": _TARGET}, {"task": "1.2", "note": "x"})
    record.set_target(_TARGET)
    files = {place: _lay_call(record, place) for place in (_EARLIER, _TARGET, *_LATER)}
    taken = {
        "position": list(_TARGET),
        **at_target,
        "held": {
            "/".join(_EARLIER): {"deposits": {}, "values": {}},
            "/".join(_TARGET): at_target,
        },
        "unknown": [1],
    }
    return record, files, taken


def _assert_calls_taken(files):
    assert all(_standing(files[_EARLIER]))
    for place in (_TARGET, *_LATER):
        assert not any(_standing(files[place])), place


def test_a_take_makes_the_target_the_position_with_what_its_step_was_first_handed(tmp_path):
    record, files, taken = _laid_for_a_take(tmp_path)

    record.take_target()

    assert _held(record) == taken
    assert record.standing_target() is None
    _assert_calls_taken(files)


def test_a_take_stopped_before_the_replacement_ends_the_same_when_repeated(tmp_path, monkeypatch):
    record, files, taken = _laid_for_a_take(tmp_path)
    laid = record.path.read_bytes()
    real = whole_file.os.replace

    def refuse(source, destination):
        raise OSError("the replace failed")

    monkeypatch.setattr(whole_file.os, "replace", refuse)
    with pytest.raises(OSError, match="the replace failed"):
        record.take_target()

    assert record.path.read_bytes() == laid
    _assert_calls_taken(files)

    monkeypatch.setattr(whole_file.os, "replace", real)
    record.take_target()

    assert _held(record) == taken
    _assert_calls_taken(files)


def test_a_take_drops_the_sessions_whose_last_turn_is_at_or_after_the_target(tmp_path):
    record = RunRecord(tmp_path, "s", ())
    target = ("1-call", "1-b")
    record.write(("1-call", "0-a"), {}, {})
    record.write(target, {}, {})
    before = RoleSession("id-before", "claude", ("0-a",))
    within = RoleSession("id-within", "claude", ("1-call", "0-a"))
    record.keep_session((), "planner", before)
    record.keep_session((), "implementer", RoleSession("id-at", "claude", target))
    record.keep_session(("1-call",), "implementer", within)
    # The call's place stands before the target and the role's turn after it.
    record.keep_session(("1-call",), "code-reviewer", RoleSession("id-after", "claude", ("1-call", "2-c")))
    record.keep_session(("1-call", "2-c"), "implementer", RoleSession("id-under", "claude", ("1-call", "2-c", "0-x")))
    record.set_target(target)

    record.take_target()

    assert _held(record)["sessions"] == {
        "": {"planner": _entry(before)},
        "1-call": {"implementer": _entry(within)},
    }


def test_a_take_of_a_target_with_no_entry_halts_naming_both_and_removes_nothing(tmp_path):
    record = RunRecord(tmp_path, "s", ())
    files = []
    for place in (("0-a",), ("6-z",)):
        record.write(place, {}, {})
        files.extend(_lay_call(record, place))
    record.set_target(("5-cycle", "1", "0-a"))
    laid = record.path.read_bytes()

    with pytest.raises(HaltError) as halted:
        record.take_target()

    assert str(record.path) in str(halted.value)
    assert "5-cycle/1/0-a" in str(halted.value)
    assert record.path.read_bytes() == laid
    assert all(_standing(files))


def test_a_take_with_no_target_recorded_changes_nothing(tmp_path):
    record = RunRecord(tmp_path, "s", ())

    record.take_target()

    assert not record.path.exists()

    files = []
    for place in (("0-a",), ("1-b",)):
        record.write(place, {}, {})
        files.extend(_lay_call(record, place))
    laid = record.path.read_bytes()

    record.take_target()

    assert record.path.read_bytes() == laid
    assert all(_standing(files))
