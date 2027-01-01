"""A head's address in its folder: both forms read by name, one that cannot be
read told as a fault, `address.json` written whole, and the name of a head's session."""

import json
from pathlib import Path

import pytest

from foundation.locator import HeadIdentity
from sakshi.head_address import HeadAddress, LocatorFault, read_address, session_name, write_address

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


@pytest.mark.parametrize("kind", ["unprobeable", "loop", "md-bytes", "deep-json"])
def test_an_address_that_cannot_be_read_is_a_fault_that_names_it(tmp_path, kind):
    folder = _folder_of(tmp_path)
    folder.mkdir(parents=True)
    if kind == "unprobeable":
        if tmp_path.owner() == "root":
            pytest.skip("the probe barrier is a permission bit")
        _write_json(tmp_path, {"session-id": "tid", "runtime": "codex"})
        folder.chmod(0)
    elif kind == "loop":
        # The legacy form beside it is sound and is not the answer.
        _write_legacy(tmp_path, ["session-id: legacy-tid", "runtime: codex"])
        link = folder / "address.json"
        link.symlink_to(link)
    elif kind == "md-bytes":
        (folder / "address.md").write_bytes(b"\xff\xfe")
    else:
        (folder / "address.json").write_text("[" * 100000 + "]" * 100000, encoding="utf-8")

    try:
        with pytest.raises(LocatorFault) as raised:
            read_address(_identity(tmp_path))
    finally:
        folder.chmod(0o755)

    assert str(tmp_path) in str(raised.value)


def test_a_session_is_named_after_its_repository_and_folder():
    identity = HeadIdentity(repository=Path("/srv/code/orchestrator"), owner="max", folder="01")

    assert session_name(identity) == "orchestrator-01"


def test_a_hands_session_name_says_it_is_a_hands():
    identity = HeadIdentity(repository=Path("/srv/code/orchestrator"), owner="max", folder="01", hand=True)

    assert session_name(identity) == "orchestrator-01-hand"


@pytest.mark.parametrize("address", [
    HeadAddress(runtime="claude", session_id="session-1",
                session_name="repo-01", permission_mode="bypassPermissions"),
    HeadAddress(runtime="codex", session_id="session-2",
                session_name=None, permission_mode=None),
    HeadAddress(runtime="hermes", session_id="session-3",
                session_name=None, permission_mode=None),
], ids=["claude", "codex", "hermes"])
def test_a_written_address_reads_back_equal(tmp_path, address):
    assert not _folder_of(tmp_path).exists()

    write_address(_identity(tmp_path), address)

    assert read_address(_identity(tmp_path)) == address


def test_a_head_and_its_hand_each_have_an_address_of_their_own(tmp_path):
    head = _identity(tmp_path)
    hand = head._replace(hand=True)
    heads_address = HeadAddress("codex", "head-session", None, None)
    hands_address = HeadAddress("codex", "hand-session", None, None)
    head_file = _folder_of(tmp_path) / "address.json"
    hand_file = _folder_of(tmp_path) / "editor" / "address.json"
    write_address(head, heads_address)
    write_address(hand, hands_address)

    assert read_address(head) == heads_address
    assert read_address(hand) == hands_address

    hand_before = hand_file.read_bytes()
    write_address(head, heads_address._replace(session_id="head-again"))
    assert hand_file.read_bytes() == hand_before

    head_before = head_file.read_bytes()
    write_address(hand, hands_address._replace(session_id="hand-again"))
    assert head_file.read_bytes() == head_before


def test_a_write_keeps_nothing_of_the_file_before(tmp_path):
    _write_json(tmp_path, {
        "session-id": "old-session", "runtime": "claude",
        "session-name": "old name", "permission-mode": "plan",
        "unknown": {"anything": True},
    })

    write_address(_identity(tmp_path),
                  HeadAddress("codex", "session-2", None, None))

    path = _folder_of(tmp_path) / "address.json"
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "session-id": "session-2", "runtime": "codex"}
