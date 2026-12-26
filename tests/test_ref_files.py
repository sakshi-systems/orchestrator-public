"""A ref's commit and the files laid out of it, against real git."""

from pathlib import Path

import pytest

from orchestrator.errors import MeasureRefusal
from orchestrator.ref_files import commit_of, lay_files
from tests.conftest import git_in


def _write(repository: Path, files: dict[str, bytes]) -> None:
    for name, content in files.items():
        path = repository / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)


def _repository(tmp_path: Path, files: dict[str, bytes]) -> Path:
    """A repository whose one commit holds `files`."""
    repository = tmp_path / "project"
    repository.mkdir()
    git_in(repository, "init", "-q", "-b", "main", ".")
    _write(repository, files)
    git_in(repository, "add", "-A")
    git_in(repository, "commit", "-q", "-m", "the base")
    return repository


def _head(repository: Path) -> str:
    return git_in(repository, "rev-parse", "HEAD").strip()


def _empty_directory(tmp_path: Path, name: str = "laid") -> Path:
    directory = tmp_path / name
    directory.mkdir()
    return directory


def _files_under(directory: Path) -> dict[str, bytes]:
    return {path.relative_to(directory).as_posix(): path.read_bytes()
            for path in directory.rglob("*") if path.is_symlink() or path.is_file()}


def test_the_attributes_of_the_project_change_nothing_that_is_laid(tmp_path):
    files = {
        ".gitattributes": b"ignored.txt export-ignore\nlines.txt text eol=crlf\n",
        "ignored.txt": b"left out of an archive\n",
        "lines.txt": b"one\ntwo\n",
        # A character of two bytes makes the count of bytes differ from the
        # count of characters; `\xe9` alone is no UTF-8.
        "mixed.txt": b"first \xc3\xa9\r\nsecond \xe9\r\n",
        "next.txt": b"the file after\n",
    }
    repository = _repository(tmp_path, files)
    directory = _empty_directory(tmp_path)

    answer = lay_files(repository, _head(repository), ["."], directory)

    assert answer == ((".gitattributes", "ignored.txt", "lines.txt", "mixed.txt", "next.txt"), (".",))
    assert _files_under(directory) == files


def test_a_link_a_submodule_and_a_binary_file_are_held_but_not_laid(tmp_path):
    repository = _repository(tmp_path, {
        "kept/binary.bin": b"\x89PNG\x00\x01",
        "kept/empty.txt": b"",
        "kept/text.txt": b"text\n",
    })
    (repository / "kept" / "link").symlink_to("text.txt")
    git_in(repository, "add", "-A")
    # The entry has no directory in the working tree, so a later `add -A`
    # would drop it.
    git_in(repository, "update-index", "--add", "--cacheinfo",
           f"160000,{_head(repository)},kept/submodule")
    git_in(repository, "commit", "-q", "-m", "a link and a submodule")
    directory = _empty_directory(tmp_path)

    answer = lay_files(repository, _head(repository), ["kept"], directory)

    assert answer == (("kept/empty.txt", "kept/text.txt"), ("kept",))
    assert _files_under(directory) == {"kept/empty.txt": b"", "kept/text.txt": b"text\n"}

    alone = ["kept/link", "kept/submodule", "kept/binary.bin"]
    nothing = _empty_directory(tmp_path, "nothing")

    assert lay_files(repository, _head(repository), alone, nothing) == ((), tuple(alone))
    assert _files_under(nothing) == {}


def test_names_with_a_space_and_letters_outside_ascii_are_laid_as_they_are(tmp_path):
    files = {
        "two words.txt": b"spaced\n",
        "папка два/слово два.txt": b"outside ascii\n",
    }
    repository = _repository(tmp_path, files)
    directory = _empty_directory(tmp_path)

    answer = lay_files(repository, _head(repository), ["two words.txt", "папка два"], directory)

    assert answer == (("two words.txt", "папка два/слово два.txt"), ("two words.txt", "папка два"))
    assert _files_under(directory) == files


def test_the_paths_count_from_the_top_where_the_project_lies_beneath_it(tmp_path):
    repository = _repository(tmp_path, {"sub/inner.txt": b"inner\n"})
    directory = _empty_directory(tmp_path)

    answer = lay_files(repository / "sub", _head(repository), ["sub/inner.txt", "inner.txt"], directory)

    assert answer == (("sub/inner.txt",), ("sub/inner.txt",))
    assert _files_under(directory) == {"sub/inner.txt": b"inner\n"}


def test_the_dot_lays_the_whole_commit_also_from_a_project_beneath_the_top(tmp_path):
    files = {"outer.txt": b"outer\n", "sub/inner.txt": b"inner\n"}
    repository = _repository(tmp_path, files)
    directory = _empty_directory(tmp_path)

    answer = lay_files(repository / "sub", _head(repository), ["."], directory)

    assert answer == (("outer.txt", "sub/inner.txt"), (".",))
    assert _files_under(directory) == files


def test_a_file_that_two_paths_hold_is_laid_once_and_both_paths_are_held(tmp_path):
    files = {"kept/one.txt": b"one\n", "kept/two.txt": b"two\n"}
    repository = _repository(tmp_path, files)
    directory = _empty_directory(tmp_path)

    answer = lay_files(repository, _head(repository), ["kept", "kept/one.txt"], directory)

    assert answer == (("kept/one.txt", "kept/two.txt"), ("kept", "kept/one.txt"))
    assert _files_under(directory) == files


def test_a_path_the_commit_does_not_hold_is_only_left_out_of_the_held(tmp_path):
    repository = _repository(tmp_path, {"there.txt": b"there\n"})
    directory = _empty_directory(tmp_path)

    answer = lay_files(repository, _head(repository), ["absent", "there.txt"], directory)

    assert answer == (("there.txt",), ("there.txt",))
    assert _files_under(directory) == {"there.txt": b"there\n"}


def test_an_annotated_tag_gives_its_commit(tmp_path):
    repository = _repository(tmp_path, {"file.txt": b"base\n"})
    git_in(repository, "tag", "-a", "v1", "-m", "the tag")

    assert git_in(repository, "rev-parse", "v1").strip() != _head(repository)
    assert commit_of(repository, "v1") == _head(repository)


# git reads the first as an option where it is not told that options have ended,
# and prints the second's hash with the `^` in front.
@pytest.mark.parametrize("ref", ["--all", "^HEAD"])
def test_a_ref_with_a_sign_in_front_is_refused_as_a_ref(tmp_path, ref):
    repository = _repository(tmp_path, {"file.txt": b"base\n"})

    with pytest.raises(MeasureRefusal) as refused:
        commit_of(repository, ref)

    message = str(refused.value)
    assert message.splitlines() == [message]
    assert ref in message


def _dotted_tree(repository: Path, blob: str, tmp_path: Path) -> tuple[str, str]:
    """A tree with a directory named `..`, and the name git lists under it."""
    inner = git_in(repository, "mktree", input=f"100644 blob {blob}\tescaped.txt\n").strip()
    # `+kept.txt` sorts before the name that leads out.
    tree = git_in(repository, "mktree",
                  input=f"100644 blob {blob}\t+kept.txt\n040000 tree {inner}\t..\n").strip()
    return tree, "../escaped.txt"


def _absolute_tree(repository: Path, blob: str, tmp_path: Path) -> tuple[str, str]:
    """A tree with an entry whose name is an absolute path, which `mktree` does
    not make, so the tree is written as its raw bytes."""
    name = str(tmp_path / "escaped.txt")
    raw = tmp_path / "raw-tree"
    raw.write_bytes(b"".join(b"100644 " + entry.encode() + b"\0" + bytes.fromhex(blob)
                             for entry in ("+kept.txt", name)))
    tree = git_in(repository, "hash-object", "-t", "tree", "-w", "--literally", str(raw)).strip()
    return tree, name


@pytest.mark.parametrize("build", [_dotted_tree, _absolute_tree], ids=["dot-dot", "absolute"])
def test_a_name_that_leads_out_of_the_directory_is_refused_and_nothing_is_written(tmp_path, build):
    repository = _repository(tmp_path, {"file.txt": b"base\n"})
    blob = git_in(repository, "hash-object", "-w", "--stdin", input="planted\n").strip()
    tree, name = build(repository, blob, tmp_path)
    commit = git_in(repository, "commit-tree", "-m", "a name that leads out", tree).strip()
    directory = _empty_directory(tmp_path)

    with pytest.raises(MeasureRefusal) as refused:
        lay_files(repository, commit, ["."], directory)

    message = str(refused.value)
    assert message.splitlines() == [message]
    assert name in message
    assert _files_under(directory) == {}
    assert not (tmp_path / "escaped.txt").exists()


def test_the_index_head_and_uncommitted_changes_stay_as_they_were(tmp_path):
    files = {"changed.txt": b"committed\n", "staged.txt": b"committed\n"}
    repository = _repository(tmp_path, files)
    (repository / "staged.txt").write_bytes(b"staged\n")
    git_in(repository, "add", "staged.txt")
    (repository / "changed.txt").write_bytes(b"not staged\n")

    # No `git status` here: it may rewrite the index.
    def state():
        return ((repository / ".git" / "index").read_bytes(),
                (repository / ".git" / "HEAD").read_bytes(),
                _head(repository),
                (repository / "changed.txt").read_bytes(),
                (repository / "staged.txt").read_bytes())

    before = state()
    directory = _empty_directory(tmp_path)

    answer = lay_files(repository, commit_of(repository, "HEAD"), ["."], directory)

    assert state() == before
    assert answer == (("changed.txt", "staged.txt"), (".",))
    assert _files_under(directory) == files
