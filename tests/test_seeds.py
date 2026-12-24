"""Sakshi lays the seeds it is given sources for: a clone into an
empty path, an update to the source's new head, one laying per path,
and the refusals — against a local bare origin."""

from __future__ import annotations

import asyncio
import os
import stat
from pathlib import Path

import pytest

from sakshi import seeds
from sakshi.sakshi_settings import (ReviewedRepository, ReviewTeam,
                                    RoleSettings, SakshiSettings)
from sakshi.seeds import SeedFault, lay_seeds

from tests.conftest import GitStand, git_in


def _role(seed: Path, source: str | None = None) -> RoleSettings:
    return RoleSettings(seed=seed, user="review_01", model="claude-3",
                        effort="high", head="01", source=source)


def _settings(roles: list[RoleSettings],
              musafir: RoleSettings | None = None) -> SakshiSettings:
    team = ReviewTeam(memory=Path("/srv/memory"), deadline_seconds=30,
                      roles={f"role-{index}": role
                             for index, role in enumerate(roles)},
                      musafir=musafir)
    return SakshiSettings(
        workspace_root=Path("/srv/sakshi"),
        repositories={"owner/name": ReviewedRepository(
            checkout=Path("/srv/checkouts/name"), team=team)})


def test_a_seed_is_cloned_into_an_empty_directory(
        tmp_path: Path, git_stand: GitStand) -> None:
    seed = tmp_path / "seeds" / "reviewer-1"
    seed.parent.mkdir()
    seed.mkdir()

    async def scenario() -> None:
        await lay_seeds(_settings([_role(seed, str(git_stand.origin))]))

    asyncio.run(scenario())
    assert (seed / ".git").exists()
    assert (seed / "file.txt").read_text(encoding="utf-8") == \
        "the first content\n"


def test_a_source_with_no_repository_is_a_seed_fault(tmp_path: Path) -> None:
    seed = tmp_path / "seeds" / "reviewer-1"
    seed.parent.mkdir()
    seed.mkdir()

    with pytest.raises(SeedFault) as raised:
        asyncio.run(lay_seeds(_settings([
            _role(seed, str(tmp_path / "no-origin"))])))

    assert str(raised.value).startswith(
        f"Seed {seed.resolve()} cannot be laid: ")


def test_a_seed_s_path_taken_by_something_else_is_no_seed_fault(
        tmp_path: Path, git_stand: GitStand) -> None:
    seed = tmp_path / "seeds" / "reviewer-1"
    seed.parent.mkdir()
    seed.mkdir()
    (seed / "note.txt").write_text("a person's file\n", encoding="utf-8")

    with pytest.raises(SystemExit) as raised:
        asyncio.run(lay_seeds(_settings([
            _role(seed, str(git_stand.origin))])))

    assert not isinstance(raised.value, SeedFault)
    assert str(raised.value) == \
        f"Seed {seed.resolve()} is neither empty nor a repository"


def test_an_update_moves_a_seed_to_the_remotes_new_head(
        tmp_path: Path, git_stand: GitStand) -> None:
    seed = tmp_path / "seeds" / "reviewer-1"
    seed.parent.mkdir()
    seed.mkdir()

    async def scenario() -> None:
        await lay_seeds(_settings([_role(seed, str(git_stand.origin))]))
        first = (seed / "file.txt").read_text(encoding="utf-8")
        git_in(git_stand.seed, "checkout", "main")
        (git_stand.seed / "file.txt").write_text("a second content\n",
                                                 encoding="utf-8")
        git_in(git_stand.seed, "add", "-A")
        git_in(git_stand.seed, "commit", "-m", "the seed moves on")
        git_in(git_stand.seed, "push", str(git_stand.origin), "main")
        await lay_seeds(_settings([_role(seed, str(git_stand.origin))]))
        return first

    first = asyncio.run(scenario())
    assert first == "the first content\n"
    assert (seed / "file.txt").read_text(encoding="utf-8") == \
        "a second content\n"


def test_two_spellings_of_one_seed_directory_lay_once(
        tmp_path: Path, git_stand: GitStand,
        monkeypatch: pytest.MonkeyPatch) -> None:
    seeds_dir = tmp_path / "seeds"
    (seeds_dir / "reviewer-1").mkdir(parents=True)
    real = seeds._lay_one
    calls: list = []

    async def recording(seed_path: Path, source: str) -> None:
        calls.append(seed_path)
        await real(seed_path, source)

    monkeypatch.setattr(seeds, "_lay_one", recording)

    async def scenario() -> None:
        await lay_seeds(_settings([
            _role(seeds_dir / "reviewer-1", str(git_stand.origin)),
            _role(seeds_dir / ".." / "seeds" / "reviewer-1",
                  str(git_stand.origin))]))

    asyncio.run(scenario())
    assert calls == [(seeds_dir / "reviewer-1").resolve()]
    assert (seeds_dir / "reviewer-1" / "file.txt").exists()


def _other_origin(tmp_path: Path) -> Path:
    origin = tmp_path / "other-origin.git"
    git_in(tmp_path, "init", "--bare", "-b", "main", str(origin))
    work = tmp_path / "other-work"
    git_in(tmp_path, "clone", str(origin), str(work))
    (work / "other.txt").write_text("the other content\n", encoding="utf-8")
    git_in(work, "add", "-A")
    git_in(work, "commit", "-m", "an unrelated history")
    git_in(work, "push", str(origin), "main")
    return origin


def test_a_changed_source_moves_the_seed_to_the_new_origin(
        tmp_path: Path, git_stand: GitStand) -> None:
    seed = tmp_path / "seeds" / "reviewer-1"
    seed.parent.mkdir()
    seed.mkdir()
    other = _other_origin(tmp_path)

    async def scenario() -> None:
        await lay_seeds(_settings([_role(seed, str(git_stand.origin))]))
        await lay_seeds(_settings([_role(seed, str(other))]))

    asyncio.run(scenario())
    assert (seed / "other.txt").read_text(encoding="utf-8") == \
        "the other content\n"
    assert not (seed / "file.txt").exists()
    assert git_in(seed, "remote", "get-url", "origin").strip() == str(other)


def test_the_seed_is_readable_by_others_under_umask_077(
        tmp_path: Path, git_stand: GitStand) -> None:
    seed = tmp_path / "seeds" / "reviewer-1"
    seed.parent.mkdir()
    seed.mkdir()

    async def scenario() -> None:
        await lay_seeds(_settings([_role(seed, str(git_stand.origin))]))

    old = os.umask(0o077)
    try:
        asyncio.run(scenario())
    finally:
        os.umask(old)
    assert stat.S_IMODE(seed.stat().st_mode) == 0o755
    assert stat.S_IMODE((seed / "file.txt").stat().st_mode) == 0o644
    assert stat.S_IMODE((seed / ".git").stat().st_mode) == 0o755
