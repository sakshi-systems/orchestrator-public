"""The record of a scenario run: its key, its whole-file replacement, the keys
each write keeps, the roles' sessions and the order of its removal."""

from __future__ import annotations

import json
import os

import pytest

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

    monkeypatch.setattr(exchange.os, "replace", refuse)
    with pytest.raises(OSError, match="the replace failed"):
        record.write(("1-y",), {}, {})

    assert json.loads(record.path.read_text(encoding="utf-8")) == {"position": ["0-x"], "deposits": {}, "values": {}}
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

    assert _held(record) == {"position": ["1-y"], "deposits": {}, "values": {}, "sessions": sessions}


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
