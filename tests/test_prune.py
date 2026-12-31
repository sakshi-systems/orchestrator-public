"""The prune of a project's memory against real git: what is left of the memory
file by file, the commit a feature's row takes, what halts before any write,
where the features table stands and what its drop history holds."""

import os

import pytest

from orchestrator import prune as prune_module
from orchestrator.commands import COMMANDS, CommandCall
from orchestrator.errors import HaltError
from orchestrator.prune import prune_memory
from tests.conftest import git_in
from tests.test_commands import _repository

_HEAD_OF_TABLE = "| Feature | Hashes |\n|---------|--------|\n"
_LINK = "What the system can do, each feature by the commits that closed it: [FEATURES.md](FEATURES.md).\n"


@pytest.fixture(autouse=True)
def _no_global_git_configuration(monkeypatch):
    """The product's git and the test's read the same configuration, so a
    short hash is as long for one as for the other."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


def _write_files(directory, files):
    for name, text in files.items():
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))


def _files(directory):
    """Every file under `directory`, its name from there to its bytes."""
    return {
        path.relative_to(directory).as_posix(): path.read_bytes()
        for path in directory.rglob("*") if path.is_file()
    }


def _project(tmp_path, memory):
    """A project whose memory, the files of `memory`, is a folder of its own
    repository, all of it committed."""
    project = tmp_path / "project"
    (project / ".ai-factory").mkdir(parents=True)
    (project / "code.txt").write_text("base\n")
    _write_files(project / ".ai-factory", memory)
    _repository(project)
    return project


def _short_head(directory):
    return git_in(directory, "rev-parse", "--short", "HEAD").strip()


def _commit_all(directory, message):
    git_in(directory, "add", "-A")
    git_in(directory, "commit", "-q", "-m", message)
    return _short_head(directory)


_ROADMAP = """\
> Owner: a@example.com
> Highest pruned phase: 1

## Shipped direction

### Phase 2 — Closed with a note

The intro. Phase note: [The note](.ai-factory/specs/0002-note.md)

- [x] **2.1 — Alpha** — done. Spec: `.ai-factory/specs/0003-alpha.md`.

---STOP---
Wait for the person.

---WON'T FIX---
Dropped by the person.

---RELEASE---

## Living direction

### Phase 3 — Closed too

- [x] **3.1 — Beta** — done. Spec: `.ai-factory/specs/0004-beta.md`.
- [x] **3.2 — Gamma** — done. Spec: `.ai-factory/../../outside.md`.
- [x] **3.3 — Theta** — done. Spec: `.ai-factory/specs/0009-new.md`.

---PR---
What went out.

---RELEASE---
v1.0.0

### Phase 4 — Open

Its intro names roadmaps/7-team.md.

- [ ] **4.1 — Delta** — open. Spec: `.ai-factory/specs/0005-delta.md`.

### Phase 5 — No task

### Phase 6 — Open past the stop

- [x] **6.1 — Eps** — done. Spec: `.ai-factory/specs/0006-eps.md`.

---STOP---

- [ ] **6.2 — Zeta** — open
"""

_PRUNED_ROADMAP = """\
> Owner: a@example.com
> Highest pruned phase: 3

---STOP---
Wait for the person.

---WON'T FIX---
Dropped by the person.

---RELEASE---

## Living direction

### Phase 4 — Open

Its intro names roadmaps/7-team.md.

- [ ] **4.1 — Delta** — open. Spec: `.ai-factory/specs/0005-delta.md`.

### Phase 5 — No task

### Phase 6 — Open past the stop

- [x] **6.1 — Eps** — done. Spec: `.ai-factory/specs/0006-eps.md`.

---STOP---

- [ ] **6.2 — Zeta** — open
"""

_TEAM_ROADMAP = """\
### Phase 1 — Team closed

- [x] **1.1 — Team task** — done. Spec: `.ai-factory/specs/0007-team.md`.
"""


def _features(row, history):
    return (
        f"## Features\n\n{_HEAD_OF_TABLE}| **Domain** | |\n| Does a thing | {row} |\n"
        f"| **Internal** | |\n| Roadmap drop history | {history} |\n"
    )


def test_every_file_the_prune_leaves_is_the_one_expected(tmp_path):
    repository = tmp_path / "repository"
    project = repository / "project"
    factory = project / ".ai-factory"
    kept = {
        "specs/0002-note.md": "The note.\n",
        "specs/0005-delta.md": "Read [the note](0002-note.md).\n",
        "specs/0006-eps.md": "Eps.\n",
        # The unfinished group of a closed phase.
        "plans/dana/02-3-1-beta.md": "Beta's plan.\n",
        "plans/dana/02-3-1-beta.json": '{"step": "planned:1"}\n',
        # The report of an open phase, and one whose name gives no phase.
        "rescue-reports/amy/0001-4-1-delta.md": "Delta's rescue.\n",
        "rescue-reports/amy/0003-no-second-number.md": "A rescue of no phase.\n",
        "architects/amy/01/buffer.md": "The buffer.\n",
        "architects/amy/01/editor/10-newer.md": "The editor's newer.\n",
        "architects/amy/01/editor/10-again.md": "The editor's newer again.\n",
    }
    goes = {
        "specs/0003-alpha.md": "Alpha.\n",
        "specs/0004-beta.md": "Beta.\n",
        "specs/0007-team.md": "Team.\n",
        "plans/dana/01-2-1-alpha.md": "Alpha's plan.\n",
        "plans/dana/01-2-1-alpha.json": '{"step": "done"}\n',
        "plan-reviews/dana/01-2-1-alpha-plan-review-1.md": "A plan review.\n",
        "reviews/dana/01-2-1-alpha-implementer-1.md": "An answer.\n",
        "reviews/dana/01-2-1-alpha-review-1.md": "A review.\n",
        "dispositions/dana/01-2-1-alpha.json": "{}\n",
        # A phase that goes in this prune, and one gone long ago.
        "rescue-reports/amy/0002-2-1-alpha.md": "Alpha's rescue.\n",
        "rescue-reports/amy/0005-131-3-2-split.md": "An old rescue.\n",
        "architects/amy/01/9-old.md": "The old.\n",
        "architects/amy/01/10-newer.md": "The newer.\n",
        "architects/amy/01/editor/9-old.md": "The editor's old.\n",
    }
    chronicle = "What amy did.\n\n- The first.\n- The second.\n"
    _write_files(factory, {
        **kept, **goes, "roadmaps/dana.md": _ROADMAP, "roadmaps/7-team.md": _TEAM_ROADMAP,
        "chronicle/amy.md": chronicle,
    })
    _write_files(repository, {
        "project/code.txt": "base\n",
        "outside.md": "Outside every memory.\n",
        "other/.ai-factory/roadmaps/dana.md": _TEAM_ROADMAP,
        "other/.ai-factory/specs/0007-team.md": "The other team's.\n",
    })
    _repository(repository)
    closing = _short_head(repository)
    _write_files(factory, {"FEATURES.md": _features("dana/2 dana/3", "1111111")})
    head = _commit_all(repository, "the table")
    uncommitted = {
        "specs/0009-new.md": "Not committed yet.\n",
        "roadmaps/alice.md": "### Phase 1 — Alice closed\n\n- [x] **1.1 — Alice task** — done\n",
        "plans/alice/01-1-1-alice-task.md": "Alice's plan.\n",
        "plans/alice/01-1-1-alice-task.json": '{"step": "done"}\n',
        "architects/amy/01/11-latest.md": "The latest.\n",
        "architects/amy/01/editor/8-late.md": "Written late.\n",
    }
    _write_files(factory, uncommitted)
    (project / "code.txt").write_text("half done\n")
    git_in(repository, "add", "project/code.txt")
    other = _files(repository / "other")

    removed = prune_memory(project)

    expected = {
        **kept, **uncommitted,
        "roadmaps/dana.md": _PRUNED_ROADMAP,
        "roadmaps/7-team.md": "> Highest pruned phase: 1\n",
        "FEATURES.md": _features(f"{closing} {closing}", f"1111111, {head}"),
        "chronicle/amy.md": "What amy did.\n\n",
    }
    assert _files(factory) == {name: text.encode("utf-8") for name, text in expected.items()}
    assert removed == ("7-team/1", "dana/2", "dana/3")
    assert (repository / "outside.md").read_text() == "Outside every memory.\n"
    assert _files(repository / "other") == other
    assert git_in(repository, "log", "-1", "--format=%s") == "Roadmap prune\n"
    committed = git_in(repository, "show", "--name-only", "--format=", "HEAD").splitlines()
    assert committed
    assert all(name.startswith("project/.ai-factory/") for name in committed)
    assert git_in(repository, "status", "--porcelain") == "M  project/code.txt\n"


def test_each_row_takes_the_commit_that_marked_its_phase_s_last_task_done(tmp_path):
    lines = [
        "- [ ] **3.1 — Old number** — open",
        "- [ ] **Mend the (first) [bracket]** — open",
        "- [ ] **4.1 — Another** — open",
    ]

    def roadmap():
        return f"### Phase 4 — First\n\n{lines[0]}\n{lines[1]}\n\n### Phase 6 — Second\n\n{lines[2]}\n"

    project = _project(tmp_path, {
        "roadmaps/dana.md": roadmap(),
        "FEATURES.md": f"## Features\n\n{_HEAD_OF_TABLE}| One | dana/4 |\n| Two | dana/6 |\n",
    })
    marked = []
    for index, line in enumerate(list(lines)):
        lines[index] = line.replace("- [ ]", "- [x]")
        _write_files(project / ".ai-factory", {"roadmaps/dana.md": roadmap()})
        marked.append(_commit_all(project, f"mark {index}"))

    prune_memory(project)

    assert (project / ".ai-factory" / "FEATURES.md").read_text() == (
        f"## Features\n\n{_HEAD_OF_TABLE}| One | {marked[1]} |\n| Two | {marked[2]} |\n"
        f"| **Internal** | |\n| Roadmap drop history | {marked[2]} |\n"
    )


def test_a_row_takes_the_closing_commit_from_before_its_roadmap_was_moved(tmp_path):
    lines = [
        "- [ ] **4.1 — Alpha** — open",
        "- [ ] **4.2 — Beta** — open",
    ]

    def roadmap():
        return f"### Phase 4 — First\n\n{lines[0]}\n{lines[1]}\n"

    project = _project(tmp_path, {
        "ROADMAP.md": roadmap(),
        "FEATURES.md": f"## Features\n\n{_HEAD_OF_TABLE}| One | dana/4 |\n",
    })
    factory = project / ".ai-factory"
    marked = []
    for index, line in enumerate(list(lines)):
        lines[index] = line.replace("- [ ]", "- [x]")
        _write_files(factory, {"ROADMAP.md": roadmap()})
        marked.append(_commit_all(project, f"mark {index}"))
    closing = marked[-1]
    _write_files(factory, {"roadmaps/dana.md": f"> Owner: dana@example.com\n\n{roadmap()}"})
    (factory / "ROADMAP.md").unlink()
    moved = _commit_all(project, "the move")

    prune_memory(project)

    assert (factory / "FEATURES.md").read_text() == (
        f"## Features\n\n{_HEAD_OF_TABLE}| One | {closing} |\n"
        f"| **Internal** | |\n| Roadmap drop history | {moved} |\n"
    )


_TWO_CLOSED_ONE_OPEN = """\
### Phase 12 — First

- [x] **12.1 — Alpha** — done

### Phase 14 — Second

- [x] **14.1 — Beta** — done

### Phase 15 — Third

- [ ] **15.1 — Gamma** — open
"""


@pytest.mark.parametrize(("cell", "record", "row_named"), [
    ("dana/15", '{"step": "done"}', True),
    ("dana/12, dana/14", '{"step": "done"}', True),
    ("dana/12", "not a record", False),
], ids=["an-open-phase", "two-phases-parted-by-a-comma", "an-unreadable-record"])
def test_a_halt_leaves_the_memory_byte_for_byte_as_it_was(tmp_path, cell, record, row_named):
    row = f"| A thing | {cell} |"
    project = _project(tmp_path, {
        "roadmaps/dana.md": _TWO_CLOSED_ONE_OPEN,
        "FEATURES.md": f"## Features\n\n{_HEAD_OF_TABLE}{row}\n",
        "plans/dana/01-12-1-alpha.md": "Alpha's plan.\n",
        "plans/dana/01-12-1-alpha.json": '{"step": "done"}\n',
        "plans/dana/02-14-1-beta.json": record,
    })
    before = _files(project / ".ai-factory")
    head = _short_head(project)

    with pytest.raises(HaltError) as caught:
        prune_memory(project)

    if row_named:
        assert row in str(caught.value).splitlines()[1:]
    assert _files(project / ".ai-factory") == before
    assert _short_head(project) == head


_ONE_CLOSED = "### Phase 1 — First\n\n- [x] **1.1 — Alpha** — done\n"


def test_the_table_of_the_architecture_moves_whole_into_the_features_file(tmp_path):
    above = "# Architecture\n\n## Features and their boundaries\n\nProse.\n\n"
    beneath = "## Beneath\n\nMore.\n"

    def table(row, history):
        return (
            f"## Features (roadmap-prune v2)\n\n{_HEAD_OF_TABLE}| **Domain** | |\n| A thing | {row} |\n"
            f"| **Internal** | |\n| Roadmap drop history |{history}|\n"
        )

    project = _project(tmp_path, {
        "roadmaps/dana.md": _ONE_CLOSED,
        "ARCHITECTURE.md": f"{above}{table('dana/1', ' ')}\n{beneath}",
    })
    head = _short_head(project)

    prune_memory(project)

    factory = project / ".ai-factory"
    assert (factory / "ARCHITECTURE.md").read_text() == f"{above}## Features\n\n{_LINK}\n{beneath}"
    assert (factory / "FEATURES.md").read_text() == table(head, f" {head} ")


@pytest.mark.parametrize(("standing", "expected"), [
    (
        {"FEATURES.md": f"## Features\n\n{_HEAD_OF_TABLE}| A thing | abc1234 |\n"},
        f"## Features\n\n{_HEAD_OF_TABLE}| A thing | abc1234 |\n"
        "| **Internal** | |\n| Roadmap drop history | HEAD |\n",
    ),
    (
        {},
        f"## Features\n\n{_HEAD_OF_TABLE}| **Internal** | |\n| Roadmap drop history | HEAD |\n",
    ),
], ids=["the-row-is-missing", "the-table-is-missing"])
def test_the_drop_history_is_made_where_it_is_missing(tmp_path, standing, expected):
    project = _project(tmp_path, {"roadmaps/dana.md": _ONE_CLOSED, **standing})
    head = _short_head(project)

    prune_memory(project)

    assert (project / ".ai-factory" / "FEATURES.md").read_text() == expected.replace("HEAD", head)


def test_a_prune_in_which_nothing_goes_adds_no_entry(tmp_path):
    project = _project(tmp_path, {
        "roadmaps/dana.md": "### Phase 1 — First\n\n- [ ] **1.1 — Alpha** — open\n",
        "handoffs/01-spent.md": "Spent.\n",
    })
    features = project / ".ai-factory" / "FEATURES.md"

    assert prune_memory(project) == ()
    assert not features.exists()


def test_a_prune_that_takes_only_old_snapshots_gets_its_entry(tmp_path):
    project = _project(tmp_path, {
        "roadmaps/dana.md": "### Phase 1 — First\n\n- [ ] **1.1 — Alpha** — open\n",
        "architects/amy/01/01-first.md": "The first.\n",
        "architects/amy/01/02-second.md": "The second.\n",
    })
    head = _short_head(project)

    assert prune_memory(project) == ()

    factory = project / ".ai-factory"
    assert not (factory / "architects" / "amy" / "01" / "01-first.md").exists()
    assert (factory / "architects" / "amy" / "01" / "02-second.md").exists()
    assert (factory / "FEATURES.md").read_text() == (
        f"## Features\n\n{_HEAD_OF_TABLE}| **Internal** | |\n| Roadmap drop history | {head} |\n"
    )


def test_the_command_commits_the_memory_before_it_removes(tmp_path):
    project = _project(tmp_path, {
        "roadmaps/dana.md": "### Phase 1 — First\n\n- [x] **1.1 — Alpha** — done. Spec: `.ai-factory/specs/01-one.md`.\n",
        "specs/01-one.md": "One.\n",
        "handoffs/01-spent.md": "Spent.\n",
        "chronicle/amy.md": "What amy did.\n",
    })
    factory = project / ".ai-factory"
    (factory / "specs" / "01-one.md").write_text("One, and more.\n")
    (factory / "chronicle" / "amy.md").write_text("What amy did.\n- The first.\n")
    (factory / "handoffs" / "01-spent.md").unlink()

    COMMANDS["prune"].run(CommandCall(project, {}, None))

    assert git_in(project, "log", "-2", "--format=%s") == "Roadmap prune\nThe project's memory\n"
    named = git_in(project, "rev-parse", "--short", "HEAD~1").strip()
    assert f"| Roadmap drop history | {named} |" in (factory / "FEATURES.md").read_text()
    assert git_in(project, "show", f"{named}:.ai-factory/specs/01-one.md") == "One, and more.\n"
    assert git_in(project, "show", f"{named}:.ai-factory/chronicle/amy.md") == "What amy did.\n- The first.\n"
    assert not (factory / "specs" / "01-one.md").exists()
    assert git_in(project, "status", "--porcelain") == ""


class _Cut(Exception):
    pass


def test_a_prune_cut_before_the_roadmaps_completes_with_no_second_entry(tmp_path, monkeypatch):
    project = _project(tmp_path, {
        "roadmaps/dana.md": _ONE_CLOSED,
        "FEATURES.md": f"## Features\n\n{_HEAD_OF_TABLE}| A thing | dana/1 |\n",
    })
    head = _short_head(project)
    real_write = prune_module._write

    def cut_at_a_roadmap(path, text):
        if path.name == "dana.md":
            raise _Cut
        real_write(path, text)

    monkeypatch.setattr(prune_module, "_write", cut_at_a_roadmap)
    with pytest.raises(_Cut):
        prune_memory(project)
    monkeypatch.setattr(prune_module, "_write", real_write)

    assert prune_memory(project) == ("dana/1",)

    factory = project / ".ai-factory"
    assert (factory / "roadmaps" / "dana.md").read_text() == "> Highest pruned phase: 1\n"
    assert (factory / "FEATURES.md").read_text() == (
        f"## Features\n\n{_HEAD_OF_TABLE}| A thing | {head} |\n"
        f"| **Internal** | |\n| Roadmap drop history | {head} |\n"
    )
