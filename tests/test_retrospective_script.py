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


def _folder(repository, owner="alice", number="01"):
    return f"{repository}/.ai-factory/architects/{owner}/{number}"


def _settings_file(checkout, owner="alice"):
    return checkout / ".ai-factory" / "scenario-settings" / f"{owner}.json"


def _settings(checkout, repository, owner="alice", number="01"):
    path = _settings_file(checkout, owner)
    path.parent.mkdir(parents=True, exist_ok=True)
    head = {"repository": str(repository), "owner": owner, "folder": number}
    path.write_text(_builder({"runtime": "head", "head": head}), encoding="utf-8")


def _builder(entry):
    return json.dumps({"roles": {"builder": entry}})


def _check(folder, *repositories):
    payload = json.dumps({"folder": folder}).encode("utf-8")
    return _run(payload, repositories)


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
    _roadmap(memory / "roadmaps" / "carol.md", 20)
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
    _settings(checkout, checkout)
    status, stdout, stderr = _check(_folder(alias), checkout)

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


def test_memory_with_no_roadmaps_is_told_of_its_snapshots(tmp_path, state) -> None:
    _snapshots(tmp_path / ".ai-factory" / "architects" / "alice" / "01", 30)
    _settings(tmp_path, tmp_path)

    status, stdout, stderr = _check(_folder(tmp_path), tmp_path)

    assert (status, stderr) == (0, "")
    assert "alice/01 has 30 snapshots, and 30 call for one.\n" in stdout
    assert "finished tasks" not in stdout


def test_listed_checkouts_share_a_level_that_can_fall_and_rise(tmp_path, state, monkeypatch) -> None:
    memory = tmp_path / "memory"
    roadmap = memory / "roadmaps" / "alice.md"
    _roadmap(roadmap, 120)
    first, second = tmp_path / "first", tmp_path / "second"
    for checkout in (first, second):
        checkout.mkdir()
        (checkout / ".ai-factory").symlink_to(memory, target_is_directory=True)
    _settings(first, first)
    _settings_file(first, "bob").write_text(_settings_file(first).read_text(encoding="utf-8"), encoding="utf-8")
    folder = _folder(first)

    with monkeypatch.context() as environment:
        environment.delenv("SAKSHI_STATE_DIR")
        assert _check(_folder(first, number="02"), first, second) == (0, "", "")
        assert _check(_folder(second), first, second) == (0, "", "")
        assert _check(_folder(first, owner="bob"), first, second) == (0, "", "")

    status, notice, stderr = _check(folder, first, second)
    assert (status, stderr) == (0, "")
    assert f"of {first.resolve()}." in notice
    assert f"of {second.resolve()}." not in notice
    assert "120 finished tasks" in notice
    assert "snapshots" not in notice
    assert _check(folder, first, second) == (0, "", "")
    assert read_level(state, "retrospective", memory.resolve()) == 2

    _roadmap(roadmap, 60)
    assert _check(folder, first, second) == (0, "", "")
    assert read_level(state, "retrospective", memory.resolve()) == 1

    roadmap.unlink()
    assert _check(folder, first, second) == (0, "", "")
    assert read_level(state, "retrospective", memory.resolve()) == 0

    _snapshots(memory / "architects" / "alice" / "01", 30)
    status, notice, stderr = _check(folder, first, second)
    assert (status, stderr) == (0, "")
    assert f"of {first.resolve()}." in notice
    assert f"of {second.resolve()}." not in notice
    assert "alice/01 has 30 snapshots" in notice
    assert "finished tasks" not in notice


def test_head_of_another_repository_is_told_of_the_listed_one(tmp_path, state) -> None:
    home, listed = tmp_path / "home", tmp_path / "listed"
    home.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(home, target_is_directory=True)
    _roadmap(listed / ".ai-factory" / "roadmaps" / "alice.md", 60)
    _settings(listed, alias, owner="bob")

    status, stdout, stderr = _check(_folder(home, owner="bob"), listed)

    assert (status, stderr) == (0, "")
    assert f"of {listed.resolve()}." in stdout


def test_hand_of_the_builder_is_told_nothing(tmp_path, state) -> None:
    memory = tmp_path / ".ai-factory"
    _roadmap(memory / "roadmaps" / "alice.md", 60)
    _settings(tmp_path, tmp_path)
    hand = f"{_folder(tmp_path)}/editor"

    assert _check(hand, tmp_path) == (0, "", "")
    assert not level_path(state, "retrospective", memory.resolve()).exists()

    _settings_file(tmp_path).unlink()
    status, stdout, stderr = _check(hand, tmp_path)

    assert (status, stdout) == (1, "")
    assert str(tmp_path) in stderr


_ADDRESS = {"repository": "/repository", "owner": "alice", "folder": "01"}


@pytest.mark.parametrize("settings", [
    None,
    "{",
    json.dumps({"roles": {}}),
    _builder({"runtime": "claude", "model": "opus", "effort": "high", "session": "scenario"}),
    _builder({"runtime": "head", "head": "01"}),
    _builder({"runtime": "head", "head": {**_ADDRESS, "repository": "repository"}}),
    _builder({"runtime": "head", "head": {"repository": "/repository", "owner": "alice"}}),
    _builder({"runtime": "head", "head": {**_ADDRESS, "owner": 1}}),
], ids=[
    "missing", "not-json", "no-builder", "model", "head-not-object",
    "relative-repository", "no-folder", "owner-not-string",
])
def test_settings_naming_no_head_are_a_fault(tmp_path, state, settings) -> None:
    _roadmap(tmp_path / ".ai-factory" / "roadmaps" / "alice.md", 60)
    if settings is not None:
        path = _settings_file(tmp_path)
        path.parent.mkdir(parents=True)
        path.write_text(settings, encoding="utf-8")

    status, stdout, stderr = _check(_folder(tmp_path), tmp_path)

    assert (status, stdout) == (1, "")
    assert str(tmp_path) in stderr
    assert not (state / "scripts").exists()


@pytest.mark.parametrize("faulty_first", [True, False])
def test_faulty_repository_keeps_back_no_other_text(tmp_path, state, faulty_first) -> None:
    due, faulty = tmp_path / "due", tmp_path / "faulty"
    _roadmap(due / ".ai-factory" / "roadmaps" / "alice.md", 60)
    _settings(due, due)
    faulty.mkdir()
    repositories = (faulty, due) if faulty_first else (due, faulty)

    status, stdout, stderr = _check(_folder(due), *repositories)

    assert status == 0
    assert f"of {due.resolve()}." in stdout
    assert str(faulty) in stderr


def test_malformed_record_keeps_back_no_other_text(tmp_path, state) -> None:
    broken, sound = tmp_path / "broken", tmp_path / "sound"
    for checkout in (broken, sound):
        _roadmap(checkout / ".ai-factory" / "roadmaps" / "alice.md", 60)
        _settings(checkout, broken)
    record = level_path(state, "retrospective", (broken / ".ai-factory").resolve())
    record.parent.mkdir(parents=True)
    record.write_text("true", encoding="utf-8")

    status, stdout, stderr = _check(_folder(broken), broken, sound)

    assert status == 0
    assert f"of {sound.resolve()}." in stdout
    assert f"of {broken.resolve()}." not in stdout
    assert str(broken) in stderr
    assert record.read_text(encoding="utf-8") == "true"


def test_due_repositories_are_told_together_in_the_listed_order(tmp_path, state, monkeypatch) -> None:
    listed = tmp_path / "beta", tmp_path / "alpha"
    for checkout in listed:
        _roadmap(checkout / ".ai-factory" / "roadmaps" / "alice.md", 60)
        _settings(checkout, listed[0])
    folder = _folder(listed[0])
    alone = [_check(folder, checkout)[1] for checkout in listed]
    together = tmp_path / "together"
    together.mkdir()
    monkeypatch.setenv("SAKSHI_STATE_DIR", str(together))

    status, stdout, stderr = _check(folder, *listed)

    assert (status, stderr) == (0, "")
    assert all(alone)
    assert stdout == "\n".join(alone)
    for checkout in listed:
        assert read_level(together, "retrospective", (checkout / ".ai-factory").resolve()) == 1


def test_notice_that_cannot_be_written_is_a_failure(tmp_path, state) -> None:
    _roadmap(tmp_path / ".ai-factory" / "roadmaps" / "alice.md", 60)
    _settings(tmp_path, tmp_path)
    payload = json.dumps({"folder": _folder(tmp_path)}).encode("utf-8")
    stderr = io.StringIO()

    def fail_write(text):
        raise BrokenPipeError("cannot write notice")

    assert retrospective_script.run([str(tmp_path)], io.BytesIO(payload), fail_write, stderr) == 1
    assert "cannot write notice" in stderr.getvalue()


@pytest.mark.parametrize("failure", ["list", "replace"])
def test_failure_preserves_previous_level_and_prints_no_notice(tmp_path, state, monkeypatch, failure) -> None:
    memory = tmp_path / ".ai-factory"
    _roadmap(memory / "roadmaps" / "alice.md", 120)
    head = memory / "architects" / "alice" / "01"
    _snapshots(head, 30)
    _settings(tmp_path, tmp_path)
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

    status, stdout, stderr = _check(_folder(tmp_path), tmp_path)

    assert (status, stdout) == (1, "")
    assert diagnostic in stderr
    assert record.read_bytes() == before


@pytest.mark.parametrize("payload", [
    b'{"folder":"\xff"}', b"{", b"[]", b"{}", b'{"folder":1}', b'{"folder":"here"}',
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
    _settings(tmp_path, tmp_path)

    status, stdout, stderr = _check(_folder(tmp_path), tmp_path)

    assert (status, stdout) == (1, "")
    assert "SAKSHI_STATE_DIR" in stderr


def test_malformed_record_fails_before_notice(tmp_path, state) -> None:
    memory = tmp_path / ".ai-factory"
    _roadmap(memory / "roadmaps" / "alice.md", 60)
    record = level_path(state, "retrospective", memory.resolve())
    record.parent.mkdir(parents=True)
    record.write_text("true", encoding="utf-8")
    _settings(tmp_path, tmp_path)

    status, stdout, stderr = _check(_folder(tmp_path), tmp_path)

    assert (status, stdout) == (1, "")
    assert "Invalid script level" in stderr
    assert record.read_text(encoding="utf-8") == "true"
