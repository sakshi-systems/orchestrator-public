"""The heads of a repository as data: each owner's heads with their roles from
the team's record and their addresses from their locators, and beside them the
faults of the records.  And the text of them, one line for each head, which
`sakshi team` and the tool `team` both give.

An owner is a name under `<repository>/.ai-factory/architects/` whose own
listing succeeds, and a head is a name of decimal digits in that folder or
an entry of the owner's record. A listing that finds no directory is no fault;
any other failed listing is raised.  The module prints nothing.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import NamedTuple

from foundation.locator import HeadIdentity, is_head_number

from .head_address import HeadAddress, LocatorFault, read_address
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


class TeamText(NamedTuple):
    """The heads of a repository as text: the fault of each faulty record, and
    one line for each head."""

    faults: tuple[str, ...]
    heads: tuple[str, ...]


class TeamNotRead(Exception):
    """A repository whose heads cannot be read, told in words."""


def _team_line(repository: Path, head: TeamHead) -> str:
    """One head's line, its parts separated by tabs: the head, its roles,
    where it is and, where its locator is readable, its folder.  A head with a
    faulty locator has what is wrong in place of where it is, and no folder.
    The values are as they were read, and the folder is the repository's by its
    text, with no link resolved."""
    if head.roles is None:
        roles = "no role recorded"
    elif isinstance(head.roles, TeamRecordFault):
        roles = "roles unreadable"
    else:
        roles = ", ".join(head.roles)
    line = [f"{head.owner}/{head.number}", roles]
    address = head.address
    if isinstance(address, LocatorFault):
        line.append(str(address))
    else:
        parts = (address.runtime, address.session_name, address.session_id)
        line.append(" ".join(part for part in parts if part is not None))
        line.append(str(repository / ".ai-factory" / "architects"
                        / head.owner / head.number))
    return "\t".join(line)


def team_text(repository: Path) -> TeamText:
    """The text of a repository's heads, read from its files alone.

    ``repository`` is an absolute path.  Raises ``TeamNotRead`` where it is no
    directory or a folder of its heads cannot be listed.
    """
    if not os.path.isdir(repository):
        raise TeamNotRead(f"Not a directory: {repository}")
    try:
        found = heads_of(repository)
    except OSError as e:
        raise TeamNotRead(f"Cannot list the heads' folder: {e}") from e
    return TeamText(
        tuple(str(fault) for fault in found.record_faults),
        tuple(_team_line(repository, head) for head in found.heads))
