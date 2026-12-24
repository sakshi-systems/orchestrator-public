"""The heads of a repository as data: each owner's heads with their roles from
the team's record and their addresses from their locators, and beside them the
faults of the records.

An owner is a name under `<repository>/.ai-factory/architects/` whose own
listing succeeds, and a head is a name of decimal digits in that folder or
an entry of the owner's record. A listing that finds no directory is no fault;
any other failed listing is raised.  The module prints nothing.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import NamedTuple

from foundation.locator import (HeadAddress, HeadIdentity, LocatorFault,
                                is_head_number, read_address)

from .team_record import TeamRecordFault, read_roles


class TeamHead(NamedTuple):
    """One head of a repository.  Its roles are None where none is recorded
    and the record's fault where the owner's record is faulty."""

    owner: str
    number: str
    roles: tuple[str, ...] | TeamRecordFault | None
    address: HeadAddress | LocatorFault


class RepositoryHeads(NamedTuple):
    """The heads of a repository by owner and number, and the fault of each
    faulty record in owner order, its owner having a head to show or not."""

    heads: tuple[TeamHead, ...]
    record_faults: tuple[TeamRecordFault, ...]


def _names(folder: Path) -> list[str] | None:
    """The names in a folder, or None where no directory stands at the path."""
    try:
        return os.listdir(folder)
    except (FileNotFoundError, NotADirectoryError):
        return None


def heads_of(repository: Path) -> RepositoryHeads:
    """Read the heads of a repository, fresh at every call; no link is
    resolved in the addresses asked.

    A faulty record or locator is given in place of what it would have said.
    A folder that stands and cannot be listed raises OSError.
    """
    architects = repository / ".ai-factory" / "architects"
    heads: list[TeamHead] = []
    faults: list[TeamRecordFault] = []
    for owner in sorted(_names(architects) or []):
        owner_folder = architects / owner
        # listed before the record is read: the reader takes a path under a
        # plain file for a faulty record
        names = _names(owner_folder)
        if names is None:
            continue
        roles: dict[str, tuple[str, ...]] = {}
        fault: TeamRecordFault | None = None
        try:
            roles = read_roles(owner_folder)
        except TeamRecordFault as e:
            fault = e
            faults.append(e)
        folders = {name for name in names if is_head_number(name)}
        for number in sorted(folders | roles.keys(),
                             key=lambda number: (int(number), number)):
            try:
                address = read_address(
                    HeadIdentity(repository, owner, number))
            except LocatorFault as e:
                address = e
            heads.append(TeamHead(owner, number,
                                  fault or roles.get(number), address))
    return RepositoryHeads(tuple(heads), tuple(faults))
