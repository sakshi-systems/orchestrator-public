"""A head's folder and its hand's read into an identity, and a snapshot's
name."""

from pathlib import Path

import pytest

from foundation.locator import (
    FolderFormFault,
    HeadIdentity,
    hand_folder,
    identity_of_folder,
    snapshot_number,
)

OWNER = "max"


@pytest.mark.parametrize("number", ["01", "7", "131"])
def test_a_head_folder_is_read_into_its_parts(number):
    identity = identity_of_folder(f"/srv/code/orchestrator/.ai-factory/architects/max/{number}")

    assert identity == HeadIdentity(repository=Path("/srv/code/orchestrator"), owner="max", folder=number)
    assert identity.hand is False
    assert isinstance(identity.repository, Path)


def test_a_hands_folder_is_read_into_its_heads_parts():
    identity = identity_of_folder("/srv/code/orchestrator/.ai-factory/architects/max/01/editor")

    assert identity == HeadIdentity(repository=Path("/srv/code/orchestrator"), owner="max", folder="01",
                                    hand=True)


def test_a_heads_hand_folder_lies_beneath_it_and_reads_as_a_hands():
    head = "/srv/code/orchestrator/.ai-factory/architects/max/01"

    hand = hand_folder(head)

    assert hand == f"{head}/editor"
    assert identity_of_folder(hand).hand is True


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
    "/srv/code/.ai-factory/architects/max/01/editor/editor",
    "/srv/code/.ai-factory/architects/max/01/other",
])
def test_a_folder_outside_the_form_is_refused(folder):
    with pytest.raises(FolderFormFault):
        identity_of_folder(folder)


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
