"""The record of a scenario run: its key and its whole-file replacement."""

from __future__ import annotations

import json
import os

import pytest

from orchestrator import run_record
from orchestrator.errors import HaltError
from orchestrator.exchange import project_digest
from orchestrator.run_record import RunRecord


@pytest.mark.parametrize("arguments", [(), ("a1b2", "c3d4")])
def test_the_record_lies_under_the_project_scenario_arguments_and_roadmap(tmp_path, arguments):
    record = RunRecord(tmp_path, "review", arguments, "roadmaps/alice.md")

    assert record.path == run_record._ROOT.joinpath(
        project_digest(tmp_path), "review", *arguments, "roadmaps", "alice.md.json"
    )


def test_roadmaps_scenarios_and_projects_each_key_a_file_of_their_own(tmp_path):
    one, other = tmp_path / "one", tmp_path / "other"

    paths = {
        RunRecord(one, "s", (), "ROADMAP.md").path,
        RunRecord(one, "s", (), "roadmaps/alice.md").path,
        RunRecord(one, "t", (), "ROADMAP.md").path,
        RunRecord(other, "s", (), "ROADMAP.md").path,
    }

    assert len(paths) == 4


def test_a_write_creates_the_directories_replaces_the_record_and_leaves_no_temporary(tmp_path):
    record = RunRecord(tmp_path, "s", ("a",), "roadmaps/alice.md")

    record.write(("0-x",))
    record.write(("1-cycle", "0-y"))

    assert json.loads(record.path.read_text(encoding="utf-8")) == {"position": ["1-cycle", "0-y"]}
    assert os.listdir(record.path.parent) == [record.path.name]


def test_a_failed_replace_keeps_the_previous_record_and_leaves_no_temporary(tmp_path, monkeypatch):
    record = RunRecord(tmp_path, "s", (), "ROADMAP.md")
    record.write(("0-x",))

    def refuse(source, destination):
        raise OSError("the replace failed")

    monkeypatch.setattr(run_record.os, "replace", refuse)
    with pytest.raises(OSError, match="the replace failed"):
        record.write(("1-y",))

    assert json.loads(record.path.read_text(encoding="utf-8")) == {"position": ["0-x"]}
    assert os.listdir(record.path.parent) == [record.path.name]


def test_a_removal_unlinks_the_record_and_ignores_a_missing_one(tmp_path):
    record = RunRecord(tmp_path, "s", (), "ROADMAP.md")
    record.remove()

    record.write(("0-x",))
    record.remove()

    assert not record.path.exists()


def test_a_missing_record_reads_as_none(tmp_path):
    assert RunRecord(tmp_path, "s", (), "ROADMAP.md").read() is None


def test_a_written_record_reads_back_its_position(tmp_path):
    record = RunRecord(tmp_path, "s", (), "ROADMAP.md")
    record.write(["1-cycle", "0-a"])

    assert record.read() == ["1-cycle", "0-a"]


@pytest.mark.parametrize(
    "content",
    [b"not json", b"\xff", b'["0-x"]', b"{}", b'{"position": "0-x"}', b'{"position": [1]}'],
    ids=["not-json", "not-utf8", "not-an-object", "no-position", "position-a-string", "position-of-numbers"],
)
def test_a_record_that_holds_no_position_halts_naming_the_file_and_stays_as_it_is(tmp_path, content):
    record = RunRecord(tmp_path, "s", (), "ROADMAP.md")
    record.path.parent.mkdir(parents=True)
    record.path.write_bytes(content)

    with pytest.raises(HaltError) as halted:
        record.read()

    assert str(record.path) in str(halted.value)
    assert record.path.read_bytes() == content


def test_a_record_under_a_file_is_not_read_as_absent(tmp_path):
    record = RunRecord(tmp_path, "s", (), "roadmaps/alice.md")
    record.path.parent.parent.mkdir(parents=True)
    record.path.parent.write_text("a file where the directory belongs", encoding="utf-8")

    with pytest.raises(HaltError) as halted:
        record.read()

    assert str(record.path) in str(halted.value)
