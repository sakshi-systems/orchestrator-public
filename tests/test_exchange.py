"""The exchange placement and the answer command, against real files."""

import hashlib
import sys
from pathlib import Path

import pytest

from orchestrator import answer, exchange
from orchestrator.artifact_layout import task_call_prefixes
from orchestrator.exchange import (
    answer_copy,
    deposit,
    exchange_paths,
    exchange_root,
    remove_call,
    remove_task,
    standing_id,
)

MESSAGE_ID = "0123456789abcdef0123456789abcdef"
OTHER_ID = "fedcba9876543210fedcba9876543210"


@pytest.fixture
def root(tmp_path, monkeypatch):
    root = tmp_path / "exchanges"
    monkeypatch.setattr(exchange, "_ROOT", root)
    return root


def _project(tmp_path) -> Path:
    return tmp_path / "project"


def test_the_paths_sit_under_the_digest_of_the_resolved_project(tmp_path, root):
    project = _project(tmp_path)
    project.mkdir()
    resolved = project.resolve()

    paths = exchange_paths(
        exchange_root(project), "reviews/john-doe/code_reviewer-01-slug-review-1", MESSAGE_ID,
    )

    digest = hashlib.sha256(str(resolved).encode("utf-8")).hexdigest()
    assert paths.message == root / digest / "reviews/john-doe" / f"code_reviewer-01-slug-review-1.{MESSAGE_ID}.message.md"
    assert paths.sent == root / digest / "reviews/john-doe" / f"code_reviewer-01-slug-review-1.{MESSAGE_ID}.sent"
    assert paths.answer == root / digest / "reviews/john-doe" / f"code_reviewer-01-slug-review-1.{MESSAGE_ID}.answer"


def test_a_deposit_appears_whole_and_the_first_answer_stands(tmp_path):
    directory = tmp_path / "deposits"
    directory.mkdir()
    answer_path = directory / "x.answer"

    deposit(answer_path, "the first answer\n")

    with pytest.raises(FileExistsError):
        deposit(answer_path, "the second answer\n")

    assert answer_path.read_text(encoding="utf-8") == "the first answer\n"
    assert not any(entry.name.startswith(".deposit-") for entry in directory.iterdir())


def _task_files(root, project, plan_name="01-slug", segment=None):
    """Lay the exchange files of one task: the planner's, the plan reviewer's
    and the reviewer's, under the project's digest."""
    digest = hashlib.sha256(str(project.resolve()).encode("utf-8")).hexdigest()
    laid = []
    base = Path(root, digest)
    for directory, role, name in (
        ("plans", "planner", f"{plan_name}.{MESSAGE_ID}.message.md"),
        ("plans", "planner", f"{plan_name}.{MESSAGE_ID}.sent"),
        ("plan-reviews", "plan_reviewer", f"{plan_name}-plan-review-1.{MESSAGE_ID}.message.md"),
        ("plan-reviews", "plan_reviewer", f"{plan_name}-plan-review-1.{MESSAGE_ID}.answer"),
        ("reviews", "code_reviewer", f"{plan_name}-review-1.{MESSAGE_ID}.message.md"),
        ("reviews", "code_reviewer", f"{plan_name}-review-1.{MESSAGE_ID}.sent"),
    ):
        path = base / directory
        if segment:
            path = path / segment
        path = path / f"{role}-{name}"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x", encoding="utf-8")
        laid.append(path)
    return laid, base


def test_remove_task_removes_the_task_s_files_and_no_other_task_s(tmp_path, root):
    project = _project(tmp_path)
    project.mkdir()
    laid, base = _task_files(root, project)
    other = base / "plans" / f"planner-07-other.{MESSAGE_ID}.message.md"
    other.write_text("x", encoding="utf-8")
    bystander = base / "reviews" / f"code_reviewer-07-other.{MESSAGE_ID}.answer"
    bystander.parent.mkdir(parents=True, exist_ok=True)
    bystander.write_text("x", encoding="utf-8")
    plan = project / ".ai-factory" / "plans" / "01-slug.md"
    plan.parent.mkdir(parents=True)

    remove_task(project, plan, task_call_prefixes(plan.stem))

    assert not any(path.exists() for path in laid)
    assert other.exists() and bystander.exists()


def test_a_sweep_stopped_at_its_first_file_that_is_no_message_has_taken_every_message(
    tmp_path, root, monkeypatch,
):
    project = _project(tmp_path)
    project.mkdir()
    calls = [
        exchange_paths(exchange_root(project), f"reviews/code_reviewer-01-slug-review-{number}", MESSAGE_ID)
        for number in (1, 2)
    ]
    for paths in calls:
        for path in paths:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x", encoding="utf-8")
    plan = project / ".ai-factory" / "plans" / "01-slug.md"
    plan.parent.mkdir(parents=True)
    listed, unlinked = Path.iterdir, Path.unlink

    def by_name(directory):
        """List by name, which puts a call's answer before its message."""
        return iter(sorted(listed(directory), key=lambda entry: entry.name))

    def messages_only(path, missing_ok=False):
        if not path.name.endswith(".message.md"):
            raise OSError("the removal failed")
        unlinked(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "iterdir", by_name)
    monkeypatch.setattr(Path, "unlink", messages_only)
    with pytest.raises(OSError, match="the removal failed"):
        remove_task(project, plan, task_call_prefixes(plan.stem))

    assert not any(paths.message.exists() for paths in calls)
    assert all(paths.answer.exists() for paths in calls)


def test_a_call_s_files_are_found_and_removed_by_its_name_taken_literally(tmp_path):
    root = tmp_path / "calls"
    name = "0-cycle/1/0-a[b]"
    assert standing_id(root, name) is None  # no directory yet
    copy = answer_copy(root, name)
    copy.parent.mkdir(parents=True)
    copy.write_text("x", encoding="utf-8")
    assert standing_id(root, name) is None  # the copy is no message
    paths = exchange_paths(root, name, MESSAGE_ID)
    for path in paths:
        path.write_text("x", encoding="utf-8")
    orphan = exchange_paths(root, name, OTHER_ID)
    orphan.sent.write_text("x", encoding="utf-8")
    orphan.answer.write_text("x", encoding="utf-8")

    assert standing_id(root, name) == MESSAGE_ID
    remove_call(root, name)

    assert list(copy.parent.iterdir()) == [copy]


# ---------------------------------------------------------------------------
# The answer command


def _cli(monkeypatch, capsys, argv, stdin):
    monkeypatch.setattr(sys, "argv", ["orchestrator-answer", *argv])
    monkeypatch.setattr(sys, "stdin", _Stdin(stdin))
    try:
        answer.cli()
    except SystemExit as exc:
        return exc.code
    raise AssertionError("cli returned without exiting")


class _Stdin:
    """A standard input stand-in that carries bytes: reading it as text fails
    the test, so the command must take its input as bytes and decode UTF-8
    itself."""

    class _Buffer:
        def __init__(self, raw):
            self._raw = raw

        def read(self):
            return self._raw

    def __init__(self, raw):
        self.buffer = self._Buffer(raw)

    def read(self):
        raise AssertionError("the command must read standard input as bytes")


def test_an_answer_holding_non_ascii_text_is_deposited_byte_for_byte(tmp_path, monkeypatch, capsys):
    directory = tmp_path / "deposits"
    directory.mkdir()
    paths = exchange_paths(directory, "x", MESSAGE_ID)
    paths.message.write_text("the message", encoding="utf-8")
    raw = "Réponse — révision, проверка, 検証\n".encode("utf-8")

    assert _cli(monkeypatch, capsys, [str(paths.answer)], raw) == 0
    assert paths.answer.read_bytes() == raw


def test_an_answer_whose_message_is_gone_is_refused_and_nothing_is_written(tmp_path, monkeypatch, capsys):
    directory = tmp_path / "deposits"
    directory.mkdir()
    other = exchange_paths(directory, "x", OTHER_ID)
    other.message.write_text("the message", encoding="utf-8")
    gone = exchange_paths(directory, "x", MESSAGE_ID)

    assert _cli(monkeypatch, capsys, [str(gone.answer)], b"a late answer\n") == 1
    assert capsys.readouterr().err == "the call this answer belongs to is gone\n"
    assert list(directory.iterdir()) == [other.message]
