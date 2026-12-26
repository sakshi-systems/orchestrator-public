"""The one reader of a head's locator: both forms, by name, with typed faults."""

import json
from pathlib import Path

import pytest

from foundation.locator import (
    FolderFormFault,
    HeadAddress,
    HeadIdentity,
    identity_of_folder,
    read_address,
    session_name,
    snapshot_number,
)

OWNER = "max"
FOLDER = "r&d-head"
def _identity(tmp_path, owner=OWNER, folder=FOLDER) -> HeadIdentity:
    return HeadIdentity(repository=tmp_path, owner=owner, folder=folder)


def _folder_of(tmp_path, owner=OWNER, folder=FOLDER) -> Path:
    return tmp_path / ".ai-factory" / "architects" / owner / folder


def _write_json(tmp_path, payload, owner=OWNER, folder=FOLDER) -> None:
    folder = _folder_of(tmp_path, owner, folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "address.json").write_text(json.dumps(payload), encoding="utf-8")


def _write_legacy(tmp_path, lines, owner=OWNER, folder=FOLDER) -> None:
    folder = _folder_of(tmp_path, owner, folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "address.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _drop_json(tmp_path, owner=OWNER, folder=FOLDER) -> None:
    (_folder_of(tmp_path, owner, folder) / "address.json").unlink(missing_ok=True)


def test_both_forms_are_read_by_name_with_unknown_fields_ignored(tmp_path):
    _write_json(tmp_path, {
        "session-id": "tid", "runtime": "codex",
        "unknown": {"anything": True}, "another": 7,
    })
    address = read_address(_identity(tmp_path))
    assert address == HeadAddress(runtime="codex", session_id="tid",
                                  session_name=None, permission_mode=None)

    _drop_json(tmp_path)
    _write_legacy(tmp_path, [
        "runtime: claude",
        "session-id: another-tid",
        "note: a line nobody reads",
        "session-name: the head",
    ])
    address = read_address(_identity(tmp_path))
    assert address == HeadAddress(runtime="claude", session_id="another-tid",
                                  session_name="the head", permission_mode=None)


def test_the_legacy_form_is_never_read_when_address_json_is_present(tmp_path):
    _write_json(tmp_path, {"session-id": "json-tid", "runtime": "codex"})
    _write_legacy(tmp_path, ["session-id: legacy-tid", "runtime: "])

    assert read_address(_identity(tmp_path)).session_id == "json-tid"


def _beside_valid_legacy(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "address.md").write_text("session-id: legacy-tid\nruntime: codex\n", encoding="utf-8")


@pytest.mark.parametrize("kind", ["unprobeable", "loop", "md-bytes", "deep-json"])
def test_every_locator_fault_reaches_send_as_a_non_send(tmp_path, monkeypatch, kind):
    from orchestrator.courier import send

    folder = _folder_of(tmp_path)
    folder.mkdir(parents=True)
    if kind == "unprobeable":
        if tmp_path.owner() == "root":
            pytest.skip("the probe barrier is a permission bit")
        (folder / "address.json").write_text("{}", encoding="utf-8")
        folder.chmod(0)
        try:
            result = send(_identity(tmp_path), "a text", lambda limits: None)
        finally:
            folder.chmod(0o755)
    elif kind in ("loop", "dangling"):
        _beside_valid_legacy(folder)
        link = folder / "address.json"
        link.symlink_to(link if kind == "loop" else folder / "nowhere")
        result = send(_identity(tmp_path), "a text", lambda limits: None)
    elif kind == "md-directory":
        (folder / "address.md").mkdir()
        result = send(_identity(tmp_path), "a text", lambda limits: None)
    elif kind == "md-bytes":
        (folder / "address.md").write_bytes(b"\xff\xfe")
        result = send(_identity(tmp_path), "a text", lambda limits: None)
    else:
        (folder / "address.json").write_text("[" * 100000 + "]" * 100000, encoding="utf-8")
        result = send(_identity(tmp_path), "a text", lambda limits: None)

    assert result.sent is False
    assert result.reason and str(tmp_path) in result.reason


@pytest.mark.parametrize("number", ["01", "7", "131"])
def test_a_head_folder_is_read_into_its_parts(number):
    identity = identity_of_folder(f"/srv/code/orchestrator/.ai-factory/architects/max/{number}")

    assert identity == HeadIdentity(repository=Path("/srv/code/orchestrator"), owner="max", folder=number)
    assert isinstance(identity.repository, Path)


def test_a_folder_through_a_link_is_read_as_its_text(tmp_path):
    memory = tmp_path / "memory"
    (memory / "architects" / OWNER / "01").mkdir(parents=True)
    repository = tmp_path / "code"
    repository.mkdir()
    (repository / ".ai-factory").symlink_to(memory, target_is_directory=True)

    identity = identity_of_folder(f"{repository}/.ai-factory/architects/{OWNER}/01")

    assert identity.repository == repository


@pytest.mark.parametrize("folder", [
    "srv/code/.ai-factory/architects/max/01",
    "/srv/code/.ai-factory/architects/max/01/",
    "/srv//code/.ai-factory/architects/max/01",
    "/srv/./code/.ai-factory/architects/max/01",
    "/srv/code/../other/.ai-factory/architects/max/01",
    "/srv/code/ai-factory/architects/max/01",
    "/srv/code/.ai-factory/max/01",
    "/srv/code/.ai-factory/architects/max/01\n",
    "/srv/code/.ai-factory/architects/max/ab",
    "/srv/code/.ai-factory/architects/max/\u0660\u0661",
    "/.ai-factory/architects/max/01",
    "/srv/co\x00de/.ai-factory/architects/max/01",
])
def test_a_folder_outside_the_form_is_refused(folder):
    with pytest.raises(FolderFormFault):
        identity_of_folder(folder)


def test_a_session_is_named_after_its_repository_and_folder():
    identity = HeadIdentity(repository=Path("/srv/code/orchestrator"), owner="max", folder="01")

    assert session_name(identity) == "orchestrator-01"


@pytest.mark.parametrize(("name", "number"), [
    ("9-old.md", 9),
    ("010-later.md", 10),
    ("0-first.md", 0),
    ("buffer.md", None),
    ("12.md", None),
    ("12-notes.txt", None),
])
def test_a_snapshot_is_told_by_its_name_and_gives_its_number(name, number):
    assert snapshot_number(name) == number
