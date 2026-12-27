"""The retrospective notice follows the stored level of a listed checkout's memory."""

import io
import json
from pathlib import Path

import pytest

from foundation import whole_file
from sakshi import retrospective_script
from sakshi.script_levels import level_path, read_level, write_level


@pytest.fixture
def state(tmp_path, monkeypatch):
    directory = tmp_path / "state"
    directory.mkdir()
    monkeypatch.setenv("SAKSHI_STATE_DIR", str(directory))
    return directory


def _run(payload, repositories):
    stdout, stderr = io.BytesIO(), io.StringIO()
    status = retrospective_script.run(
        [str(path) for path in repositories], io.BytesIO(payload), stdout.write, stderr,
    )
    return status, stdout.getvalue().decode("utf-8"), stderr.getvalue()


def _check(checkout, *repositories, roles=("builder",)):
    payload = json.dumps({"cwd": str(checkout), "roles": roles}).encode("utf-8")
    return _run(payload, repositories or (checkout,))


def _roadmap(path, tasks):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("- [x] finished\n" * tasks, encoding="utf-8")


def _snapshots(head, count):
    head.mkdir(parents=True)
    for number in range(count):
        (head / f"{number}-snapshot.md").touch()


def test_notice_counts_all_roadmaps_and_resolves_snapshot_ties(tmp_path, state) -> None:
    checkout = tmp_path / "my checkout"
    memory = checkout / ".ai-factory"
    _roadmap(memory / "ROADMAP.md", 20)
    _roadmap(memory / "roadmaps" / "alice.md", 20)
    _roadmap(memory / "roadmaps" / "bob.md", 19)
    with (memory / "roadmaps" / "bob.md").open("a", encoding="utf-8") as file:
        file.write(" - [x] indented\n- [X] uppercase\n- [ ] open\n- [x]literal\n")
    _roadmap(memory / "roadmaps" / "ignored.txt", 100)
    _roadmap(memory / "roadmaps" / "nested.md" / "ignored.md", 100)

    architects = memory / "architects"
    _snapshots(architects / "bob" / "01", 30)
    _snapshots(architects / "alice" / "2", 30)
    _snapshots(architects / "alice" / "10", 30)
    _snapshots(architects / "alice" / "notes", 60)
    _snapshots(architects / "aaron" / "00", 29)
    _snapshots(architects / "aaron" / "00" / "99-directory.md", 40)

    alias = tmp_path / "alias"
    alias.symlink_to(checkout, target_is_directory=True)
    status, stdout, stderr = _check(alias, checkout)

    repository = checkout.resolve()
    assert (status, stderr) == (0, "")
    assert stdout == (
        f"It is time for a retrospective of {repository}.\n"
        "Its roadmaps hold 60 finished tasks, and 60 call for one.\n"
        "alice/10 has 30 snapshots, and 30 call for one.\n"
        "Agree on the moment with the heads that work the phases, now or after a phase you name. "
        "The person's settings carry his go for it, so start it yourself then, when no run stands on this tree:\n"
        f"orchestrator-launch run retrospective '{repository}'\n"
        "It calls the heads it needs, and what they have read is then removed from the memory.\n"
    )
    assert read_level(state, "retrospective", memory.resolve()) == 1


def test_listed_checkouts_share_a_level_that_can_fall_and_rise(tmp_path, state, monkeypatch) -> None:
    memory = tmp_path / "memory"
    roadmap = memory / "ROADMAP.md"
    _roadmap(roadmap, 120)
    first, second, unlisted = [tmp_path / name for name in ("first", "second", "unlisted")]
    for checkout in (first, second, unlisted):
        checkout.mkdir()
        (checkout / ".ai-factory").symlink_to(memory, target_is_directory=True)

    with monkeypatch.context() as environment:
        environment.delenv("SAKSHI_STATE_DIR")
        assert _check(unlisted, first, second) == (0, "", "")
        assert _check(first, first, second, roles=("Builder", "builder-helper")) == (0, "", "")

    status, notice, stderr = _check(first, first, second)
    assert (status, stderr) == (0, "")
    assert f"of {first.resolve()}." in notice
    assert "120 finished tasks" in notice
    assert "snapshots" not in notice
    assert _check(second, first, second) == (0, "", "")
    assert read_level(state, "retrospective", memory.resolve()) == 2

    _roadmap(roadmap, 60)
    assert _check(second, first, second) == (0, "", "")
    assert read_level(state, "retrospective", memory.resolve()) == 1

    roadmap.unlink()
    assert _check(first, first, second) == (0, "", "")
    assert read_level(state, "retrospective", memory.resolve()) == 0

    _snapshots(memory / "architects" / "alice" / "01", 30)
    status, notice, stderr = _check(second, first, second)
    assert (status, stderr) == (0, "")
    assert f"of {second.resolve()}." in notice
    assert "alice/01 has 30 snapshots" in notice
    assert "finished tasks" not in notice


@pytest.mark.parametrize("failure", ["list", "replace"])
def test_failure_preserves_previous_level_and_prints_no_notice(tmp_path, state, monkeypatch, failure) -> None:
    memory = tmp_path / ".ai-factory"
    _roadmap(memory / "ROADMAP.md", 120)
    head = memory / "architects" / "alice" / "01"
    _snapshots(head, 30)
    identity = memory.resolve()
    write_level(state, "retrospective", identity, 1)
    record = level_path(state, "retrospective", identity)
    before = record.read_bytes()

    if failure == "list":
        iterdir = Path.iterdir

        def fail_on_head(path):
            if path == head.resolve():
                raise PermissionError("cannot list head")
            return iterdir(path)

        monkeypatch.setattr(Path, "iterdir", fail_on_head)
        diagnostic = "cannot list head"
    else:
        def fail_replace(source, target):
            raise PermissionError("cannot write level")

        monkeypatch.setattr(whole_file.os, "replace", fail_replace)
        diagnostic = "cannot write level"

    status, stdout, stderr = _check(tmp_path)

    assert (status, stdout) == (1, "")
    assert diagnostic in stderr
    assert record.read_bytes() == before


@pytest.mark.parametrize("payload", [
    b"{", b"[]", b'{"cwd":"\\u0000","roles":[]}', b'{"cwd":"","roles":[]}',
    b'{"cwd":"here","roles":"builder"}', b'{"cwd":"here","roles":[1]}',
    b'{"cwd":"here"}', b'{"cwd":"\xff","roles":[]}',
])
def test_malformed_input_fails(tmp_path, payload) -> None:
    status, stdout, stderr = _run(payload, (tmp_path,))

    assert (status, stdout) == (1, "")
    assert "Cannot read retrospective input" in stderr


@pytest.mark.parametrize("state_value", [None, "", "relative", "missing", "file"])
def test_eligible_calls_require_available_state(tmp_path, monkeypatch, state_value) -> None:
    unavailable = tmp_path / "unavailable"
    if state_value == "file":
        unavailable.touch()
    if state_value is None:
        monkeypatch.delenv("SAKSHI_STATE_DIR", raising=False)
    else:
        value = str(unavailable) if state_value in ("missing", "file") else state_value
        monkeypatch.setenv("SAKSHI_STATE_DIR", value)

    status, stdout, stderr = _check(tmp_path)

    assert (status, stdout) == (1, "")
    assert "SAKSHI_STATE_DIR" in stderr


def test_malformed_record_fails_before_notice(tmp_path, state) -> None:
    memory = tmp_path / ".ai-factory"
    _roadmap(memory / "ROADMAP.md", 60)
    record = level_path(state, "retrospective", memory.resolve())
    record.parent.mkdir(parents=True)
    record.write_text("true", encoding="utf-8")

    status, stdout, stderr = _check(tmp_path)

    assert (status, stdout) == (1, "")
    assert "Invalid script level" in stderr
    assert record.read_text(encoding="utf-8") == "true"
