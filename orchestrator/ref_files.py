"""A ref of a project's repository told as its commit, and the files of a commit
laid into a directory byte for byte as the commit holds them.

The files are read by `git ls-tree` and `git cat-file`: `git archive` leaves out
what is marked `export-ignore`, and a checkout applies line ends and filters.
Neither the working tree nor the index is touched.

It also answers where a range of the first parent's line begins: the newest
commit as old as a time or older, the first commit, and whether a commit holds
a path. The behaviour is docs/shared-services/measures.md.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Sequence
from pathlib import Path

from foundation.git_runner import as_bytes, run_git_sync

from .errors import measure_refusal

# The modes of a file, plain and executable: a link and a submodule have others.
_FILE_MODES = (b"100644", b"100755")


def _ask_git(arguments: Sequence[str], project_dir: Path, opening: str,
             stdin: bytes | None = None) -> str:
    """What git prints in the project's directory. A git that cannot be started
    there, or ends with another status than 0, is a refusal that opens with
    `opening` and gives the first line of what was said."""
    try:
        # No bound: how long a read takes is the size of the project's.
        result = run_git_sync(arguments, cwd=project_dir, timeout=None, stdin=stdin)
    except OSError as error:
        said = str(error)
    else:
        if result.returncode == 0:
            return result.stdout
        said = result.stderr.strip() or f"git exited {result.returncode}"
    lines = said.splitlines()
    raise measure_refusal(opening, lines[0] if lines else "")


def commit_of(project_dir: Path, ref: str) -> str:
    """The full hash of the commit `ref` names in the project's repository."""
    opening = f"The ref {ref} gives no commit in {project_dir}"
    answer = _ask_git(["rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}"],
                      project_dir, opening)
    commit = answer.removesuffix("\n")
    # A negated ref passes `--verify` and is printed with its `^`.
    if commit.startswith("^"):
        raise measure_refusal(opening, "it is a negated ref")
    return commit


# The two questions below walk the first parent's line alone: without
# `--first-parent` a branch merged later would supply a commit that is older
# than the time asked, or a root of its own, and the range would begin there.


def commit_as_old_as(project_dir: Path, commit: str, seconds: int) -> str | None:
    """The newest commit of `commit`'s first parent's line that was committed at
    `seconds` or before, or None where every commit of the line is younger."""
    answer = _ask_git(["rev-list", "-1", "--first-parent", f"--min-age={seconds}", commit],
                      project_dir, f"The commits of {commit} cannot be listed")
    return answer.removesuffix("\n") or None


def first_commit_of(project_dir: Path, commit: str) -> str:
    """The first commit of `commit`'s first parent's line."""
    answer = _ask_git(["rev-list", "--first-parent", "--max-parents=0", commit],
                      project_dir, f"The first commit of {commit} cannot be told")
    return answer.removesuffix("\n")


def commit_holds(project_dir: Path, commit: str, path: str) -> bool:
    """Whether the commit lists anything at `path`, counted from the
    repository's top."""
    listing = _ask_git(["ls-tree", "--full-tree", commit, "--", path],
                       project_dir, f"The path {path} cannot be listed")
    return bool(listing)


def lay_files(project_dir: Path, commit: str, paths: Sequence[str], directory: Path,
              *, left_out: Callable[[str], bool] | None = None,
              ) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Lay the text files the commit holds under `paths` into `directory`, each
    at its path from the repository's top. The caller makes the directory,
    empty, and removes it. A file whose name `left_out` is true of is neither
    read nor laid.

    Returns the paths of the files written, sorted, and those of the given
    `paths`, in their order, under which the commit lists anything at all, a
    link, a submodule, a file that is no text or one left out too.
    """
    held: list[str] = []
    # By a file's path, so one that several of the paths hold is read once.
    objects: dict[str, bytes] = {}
    for path in paths:
        # `--full-tree` counts the path from the top also where the project lies
        # beneath it, and `-z` gives every name unquoted.
        listing = as_bytes(_ask_git(["ls-tree", "-r", "-z", "--full-tree", commit, "--", path],
                                    project_dir, f"The path {path} cannot be listed"))
        if listing:
            held.append(path)
        for record in listing.split(b"\0")[:-1]:
            # At the first tab alone: a name may itself hold one.
            entry, name = record.split(b"\t", 1)
            mode, _, object_id = entry.split()
            if mode in _FILE_MODES:
                decoded = os.fsdecode(name)
                if left_out is None or not left_out(decoded):
                    objects[decoded] = object_id

    names = sorted(objects)
    # A crafted tree may hold a name that is absolute or has a `..` in it, and
    # git lists it as it is. All are checked before any file is written.
    for name in names:
        if name.startswith("/") or ".." in name.split("/"):
            raise measure_refusal(f"The file {name} cannot be laid",
                                  "its name leads out of the directory")
    contents = as_bytes(_ask_git(["cat-file", "--batch"], project_dir,
                                 f"The files of {commit} cannot be read",
                                 stdin=b"".join(objects[name] + b"\n" for name in names)))
    written: list[str] = []
    offset = 0
    for name in names:
        # Each file is a header line, its bytes and a newline. Only the header's
        # size tells where the bytes end.
        end = contents.index(b"\n", offset)
        header = contents[offset:end]
        fields = header.split()
        # git exits with 0 also where it has no such object.
        if len(fields) != 3 or fields[1] != b"blob":
            raise measure_refusal(f"The file {name} cannot be read",
                                  header.decode("utf-8", "replace"))
        size = int(fields[2])
        content = contents[end + 1:end + 1 + size]
        offset = end + 1 + size + 1
        if b"\0" in content:
            continue
        target = directory / name
        target.parent.mkdir(parents=True, exist_ok=True)
        # Created exclusively: on a disk that ignores case two of the commit's
        # names may be one file, and the second must not silently replace the
        # first.
        with target.open("xb") as laid:
            laid.write(content)
        written.append(name)
    return tuple(written), tuple(held)
