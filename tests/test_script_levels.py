"""A script's stored level is an integer scoped to its namespace and identity."""

import pytest

from sakshi.script_levels import level_path, read_level, write_level


def test_levels_are_isolated_by_namespace_and_identity(tmp_path) -> None:
    first = tmp_path / "memory"
    second = tmp_path / "head"

    assert read_level(tmp_path, "retrospective", first) == 0
    write_level(tmp_path, "retrospective", first, 2)
    write_level(tmp_path, "retrospective", second, 4)
    write_level(tmp_path, "compaction", first, 5)

    assert read_level(tmp_path, "retrospective", first) == 2
    assert read_level(tmp_path, "retrospective", second) == 4
    assert read_level(tmp_path, "compaction", first) == 5
    path = level_path(tmp_path, "retrospective", first)
    assert path.parent == tmp_path / "scripts" / "retrospective"
    assert path.read_text(encoding="utf-8") == "2"


def test_reads_level_through_symlink(tmp_path) -> None:
    identity = tmp_path / "memory"
    target = tmp_path / "stored-level.json"
    target.write_text("7", encoding="utf-8")
    path = level_path(tmp_path, "retrospective", identity)
    path.parent.mkdir(parents=True)
    path.symlink_to(target)

    assert read_level(tmp_path, "retrospective", identity) == 7


@pytest.mark.parametrize("contents", ["true", "false", "-1", "1.0", '"1"', "null", "{}", "{"])
def test_malformed_level_is_refused(tmp_path, contents) -> None:
    path = level_path(tmp_path, "retrospective", tmp_path / "memory")
    path.parent.mkdir(parents=True)
    path.write_text(contents, encoding="utf-8")

    with pytest.raises(ValueError, match="script level"):
        read_level(tmp_path, "retrospective", tmp_path / "memory")
