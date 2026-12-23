"""The one reader of a head's locator: both forms, by name, with typed faults."""

import json
from pathlib import Path

import pytest

from orchestrator.locator import HeadAddress, HeadIdentity, read_address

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
            result = send(_identity(tmp_path), "a text")
        finally:
            folder.chmod(0o755)
    elif kind in ("loop", "dangling"):
        _beside_valid_legacy(folder)
        link = folder / "address.json"
        link.symlink_to(link if kind == "loop" else folder / "nowhere")
        result = send(_identity(tmp_path), "a text")
    elif kind == "md-directory":
        (folder / "address.md").mkdir()
        result = send(_identity(tmp_path), "a text")
    elif kind == "md-bytes":
        (folder / "address.md").write_bytes(b"\xff\xfe")
        result = send(_identity(tmp_path), "a text")
    else:
        (folder / "address.json").write_text("[" * 100000 + "]" * 100000, encoding="utf-8")
        result = send(_identity(tmp_path), "a text")

    assert result.sent is False
    assert result.reason and str(tmp_path) in result.reason
