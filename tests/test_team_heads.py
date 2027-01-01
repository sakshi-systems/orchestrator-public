"""The heads of a repository: which names are owners and heads, what each is
given with, and which failures are a head's, a record's or the whole read's."""

import json
from pathlib import Path

import pytest

from sakshi.head_address import HeadAddress, LocatorFault
from sakshi.team_heads import RepositoryHeads, heads_of
from sakshi.team_record import RECORD_NAME, TeamRecordFault


def _architects(repository: Path) -> Path:
    return repository / ".ai-factory" / "architects"


def _head(repository: Path, owner: str, number: str,
          session_name: str | None = None) -> None:
    folder = _architects(repository) / owner / number
    folder.mkdir(parents=True, exist_ok=True)
    fields = {"session-id": f"{owner}-{number}", "runtime": "claude"}
    if session_name is not None:
        fields["session-name"] = session_name
    (folder / "address.json").write_text(json.dumps(fields), encoding="utf-8")


def _record(repository: Path, owner: str, roles: dict[str, list[str]]) -> Path:
    folder = _architects(repository) / owner
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / RECORD_NAME
    path.write_text(json.dumps({"heads": [
        {"folder": number, "roles": held} for number, held in roles.items()]}),
        encoding="utf-8")
    return path


def _address(owner: str, number: str,
             session_name: str | None = None) -> HeadAddress:
    return HeadAddress(runtime="claude", session_id=f"{owner}-{number}",
                       session_name=session_name, permission_mode=None)


def test_heads_come_by_owner_and_number_with_roles_and_addresses(tmp_path) -> None:
    _head(tmp_path, "zed", "02")
    _head(tmp_path, "zed", "01")
    _head(tmp_path, "amy", "03", "repo-03")
    _head(tmp_path, "amy", "01")
    _record(tmp_path, "zed", {"02": ["razor"], "01": ["architect"]})
    _record(tmp_path, "amy", {"03": ["navigator", "razor"], "01": ["builder"]})

    found = heads_of(tmp_path)

    assert [tuple(head) for head in found.heads] == [
        ("amy", "01", ("builder",), _address("amy", "01")),
        ("amy", "03", ("navigator", "razor"), _address("amy", "03", "repo-03")),
        ("zed", "01", ("architect",), _address("zed", "01")),
        ("zed", "02", ("razor",), _address("zed", "02")),
    ]
    assert found.record_faults == ()


def test_a_head_is_a_folder_or_an_entry_of_the_record(tmp_path) -> None:
    _head(tmp_path, "amy", "02")
    _record(tmp_path, "amy", {"03": ["razor"], "01": ["architect"]})

    found = heads_of(tmp_path)

    assert [(head.number, head.roles) for head in found.heads] == [
        ("01", ("architect",)), ("02", None), ("03", ("razor",))]
    unfoldered, unrecorded, _other = found.heads
    assert unrecorded.address == _address("amy", "02")
    assert isinstance(unfoldered.address, LocatorFault)


def test_a_faulty_locator_is_its_own_head_s_alone(tmp_path) -> None:
    _head(tmp_path, "amy", "01")
    _head(tmp_path, "amy", "02")
    (_architects(tmp_path) / "amy" / "01" / "address.json").write_text(
        "{", encoding="utf-8")

    faulty, sound = heads_of(tmp_path).heads

    assert isinstance(faulty.address, LocatorFault)
    assert sound.address == _address("amy", "02")


def test_a_faulty_record_is_its_owner_s_alone_and_its_heads_are_given(tmp_path) -> None:
    _head(tmp_path, "amy", "01")
    _head(tmp_path, "zed", "01")
    _head(tmp_path, "zed", "02")
    _record(tmp_path, "amy", {"01": ["builder"]})
    path = _architects(tmp_path) / "zed" / RECORD_NAME
    path.write_text("{", encoding="utf-8")

    found = heads_of(tmp_path)

    sound, first, second = found.heads
    assert sound.roles == ("builder",)
    assert isinstance(first.roles, TeamRecordFault)
    assert isinstance(second.roles, TeamRecordFault)
    assert first.address == _address("zed", "01")
    assert second.address == _address("zed", "02")
    assert len(found.record_faults) == 1
    assert str(path) in str(found.record_faults[0])


def test_a_plain_file_and_a_dangling_link_are_no_owners(tmp_path) -> None:
    architects = _architects(tmp_path)
    architects.mkdir(parents=True)
    (architects / "notes.md").write_text("", encoding="utf-8")
    (architects / "gone").symlink_to(tmp_path / "nowhere")

    assert heads_of(tmp_path) == RepositoryHeads((), ())


def test_files_named_by_digits_are_heads_by_number_and_other_names_are_not(tmp_path) -> None:
    owner = _architects(tmp_path) / "amy"
    owner.mkdir(parents=True)
    for name in ("120", "99", "7", "07", "notes"):
        (owner / name).write_text("", encoding="utf-8")

    found = heads_of(tmp_path)

    assert [head.number for head in found.heads] == ["07", "7", "99", "120"]
    assert isinstance(found.heads[0].address, LocatorFault)
    assert found.record_faults == ()


def test_a_repository_with_no_architects_has_no_heads(tmp_path) -> None:
    assert heads_of(tmp_path) == RepositoryHeads((), ())


def test_a_refused_listing_leaves_the_function(tmp_path) -> None:
    if tmp_path.owner() == "root":
        pytest.skip("the listing barrier is a permission bit")
    _head(tmp_path, "amy", "01")
    _head(tmp_path, "zed", "01")
    closed = _architects(tmp_path) / "zed"
    closed.chmod(0)
    try:
        with pytest.raises(PermissionError):
            heads_of(tmp_path)
    finally:
        closed.chmod(0o755)
