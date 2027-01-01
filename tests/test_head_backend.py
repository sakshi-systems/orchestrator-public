"""The head's backend: a message, a marker and a wait, with stand-ins for the
send and the sleep — no real codex or claude is ever reached."""

import json
from pathlib import Path

import pytest

from foundation.locator import HeadIdentity
from orchestrator import exchange
from orchestrator.courier import SendResult
from orchestrator.errors import HeadNotReachedError
from orchestrator.exchange import answer_command, exchange_paths, exchange_root, standing_id
from orchestrator.head_backend import HeadAgentBackend
from orchestrator.instructions import compose_instructions, load_shared_prompt
from orchestrator.ports import Repository
from orchestrator.roles import AgentRole
from tests.conftest import bounded_sleep
from tests.fakes import common_settings, orchestrator_config

IDENTITY = HeadIdentity(repository=Path("/repos/the-project"), owner="max", folder="r-d-head")
PROMPT = "Review the changes, please."
INSTRUCTIONS = "The reviewer's instructions, verbatim."
EXCHANGE = "reviews/john-doe/code_reviewer-01-slug-review-1"
MESSAGE_ID = "0123456789abcdef0123456789abcdef"
SETTINGS_FILE = Path("/repos/the-project/.ai-factory/run-settings/max.json")


class Sender:
    """A stand-in courier send: records the call, answers scripted results."""

    def __init__(self, results=None):
        self.calls = []
        self.results = list(results or [])

    def __call__(self, identity, text):
        self.calls.append((identity, text))
        return self.results.pop(0) if self.results else SendResult(sent=True, reason=None)


class Sleeper:
    """A stand-in sleep that deposits on its first call and fails the test
    after a fixed number of calls, so a wait that never ends fails, not hangs.
    The call's paths are resolved on the first call and kept."""

    def __init__(self, root, name, text, limit=5):
        self.root = root
        self.name = name
        self.paths = None
        self.text = text
        self.limit = limit
        self.calls = 0
        self.observed = []
        self.observed_message = ""

    def __call__(self, seconds):
        self.calls += 1
        if self.calls == 1:
            self.paths = exchange_paths(self.root, self.name, standing_id(self.root, self.name))
            self.observed.append(self.paths.sent.exists())
            self.observed_message = self.paths.message.read_text(encoding="utf-8")
            exchange.deposit(self.paths.answer, self.text)
        elif self.calls > self.limit:
            raise AssertionError("the wait never found its answer")


def _backend(project, sender, sleeper=None):
    return HeadAgentBackend(
        HeadIdentity(repository=IDENTITY.repository, owner=IDENTITY.owner, folder=IDENTITY.folder),
        exchange_root(project),
        SETTINGS_FILE,
        send=sender, sleep=sleeper if sleeper is not None else bounded_sleep(),
    )


def _run(backend, project, exchange_name=EXCHANGE, *, instructions=INSTRUCTIONS):
    return backend.run(
        role=AgentRole.CODE_REVIEWER, prompt=PROMPT, cwd=str(project),
        instructions=instructions, session_id=None, exchange=exchange_name,
    )


def _paths_of(project, message_id=MESSAGE_ID):
    return exchange_paths(exchange_root(project), EXCHANGE, message_id)


def test_the_message_holds_the_turn_the_instructions_the_assignment_and_the_command(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    sender = Sender()
    sleeper = Sleeper(exchange_root(project), EXCHANGE, "the head's answer\n")
    backend = _backend(project, sender, sleeper)

    answer, session = _run(backend, project)

    assert answer == "the head's answer\n"
    assert session == "max/r-d-head"
    (identity, line), = sender.calls
    assert identity == IDENTITY
    paths = sleeper.paths
    assert str(paths.message) in line  # one sentence carrying the message's absolute path
    message = sleeper.observed_message  # the message as it stood during the wait
    assert str(project) in message  # the project's absolute path, cwd
    assert "code_reviewer" in message  # the role
    assert str(SETTINGS_FILE) in message  # the file that names the head
    assert f"## Instructions\n\n{INSTRUCTIONS}" in message
    assert f"## Assignment\n\n{PROMPT}" in message
    how_to = message.split("## How to answer", 1)[1]
    assert str(answer_command()) in how_to
    assert str(paths.answer) in how_to
    assert "An answer is owed in every case" in how_to
    assert "`## Escalation`" in how_to


@pytest.mark.parametrize("role_prompt", ["The reviewer's prompt.", None])
def test_the_message_lays_the_instructions_verbatim_and_no_execution_instructions(tmp_path, role_prompt):
    project = tmp_path / "project"
    project.mkdir()
    sleeper = Sleeper(exchange_root(project), EXCHANGE, "the head's answer\n")
    backend = _backend(project, Sender(), sleeper)

    _run(backend, project, instructions=compose_instructions(role_prompt))

    message = sleeper.observed_message
    assert f"## Instructions\n\n{compose_instructions(role_prompt)}\n\n## Assignment" in message
    for line in load_shared_prompt("execution").splitlines():
        if line.strip():
            assert line not in message
    how_to = message.split("## How to answer", 1)[1]
    assert how_to.endswith("`ESCALATION` following on its own last line.\n")
    assert "Where the instructions call the last message the result" not in message


def test_a_send_writes_the_marker_and_a_non_send_raises_the_halt(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    sender = Sender(results=[SendResult(sent=False, reason="no agent named 'max' is reachable")])
    backend = _backend(project, sender)

    with pytest.raises(HeadNotReachedError) as caught:
        _run(backend, project)

    lines = str(caught.value).splitlines()
    assert lines[0] == "A head could not be reached"
    assert lines[1] == "/repos/the-project max r-d-head"
    assert "no agent named 'max' is reachable" in str(caught.value)
    paths = _paths_of(project, standing_id(exchange_root(project), EXCHANGE))
    assert paths.message.exists()  # the message stays for the resume
    assert not paths.sent.exists()  # and no marker stands


def test_a_deposit_already_made_is_returned_with_no_send(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    paths = _paths_of(project)
    paths.message.parent.mkdir(parents=True, exist_ok=True)
    paths.message.write_text("a standing message", encoding="utf-8")
    exchange.deposit(paths.answer, "deposited before the call\n")
    sender = Sender()
    backend = _backend(project, sender)

    answer, session = _run(backend, project)

    assert answer == "deposited before the call\n"
    assert session == "max/r-d-head"
    assert sender.calls == []


def test_the_call_s_files_stand_after_the_read_and_a_repeated_call_sends_nothing(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    sleeper = Sleeper(exchange_root(project), EXCHANGE, "the head's answer\n")

    first, _ = _run(_backend(project, Sender(), sleeper), project)

    paths = sleeper.paths
    assert paths.message.exists() and paths.sent.exists() and paths.answer.exists()

    sender = Sender()
    again, _ = _run(_backend(project, sender), project)

    assert first == again == "the head's answer\n"
    assert sender.calls == []
    assert sorted(paths.message.parent.iterdir()) == sorted(paths)


def test_a_standing_message_with_no_marker_is_sent_as_it_stands(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    paths = _paths_of(project)
    paths.message.parent.mkdir(parents=True)
    paths.message.write_text("the message composed before the stop", encoding="utf-8")
    sent = []

    def send(identity, line):
        messages = list(paths.message.parent.glob("*.message.md"))
        sent.append((line, messages, paths.message.read_text(encoding="utf-8")))
        exchange.deposit(paths.answer, "the head's answer\n")
        return SendResult(sent=True, reason=None)

    answer, _ = _run(_backend(project, send), project)

    assert answer == "the head's answer\n"
    (line, messages, text), = sent
    assert str(paths.message) in line
    assert messages == [paths.message]  # no second message was minted
    assert text == "the message composed before the stop"


# ---------------------------------------------------------------------------
# The task's start and end, through the whole flow


def _flow_project(tmp_path, monkeypatch):
    """A project repository with a roadmap of one task and the plan
    directories, ready for process_task."""
    from orchestrator import landing as landing_module
    from orchestrator import pipeline as pipeline_module
    from tests.conftest import git_in

    project = tmp_path / "project"
    (project / ".ai-factory" / "plans" / "dana").mkdir(parents=True)
    (project / ".ai-factory" / "plan-reviews" / "dana").mkdir(parents=True)
    (project / ".ai-factory" / "reviews" / "dana").mkdir(parents=True)
    (project / ".ai-factory" / "roadmaps").mkdir(parents=True)
    (project / ".ai-factory" / "roadmaps" / "dana.md").write_text(
        "# Work\n\n- [ ] **Some task** — Some description\n", encoding="utf-8",
    )
    git_in(project, "init", "-q", "-b", "main", ".")
    git_in(project, "config", "user.email", "test@example.com")
    git_in(project, "config", "user.name", "Test")
    git_in(project, "add", "-A")
    git_in(project, "commit", "-q", "-m", "the base")
    monkeypatch.setattr(landing_module, "mark_done", lambda *a, **k: None)
    monkeypatch.setattr(landing_module, "commit_task", lambda *a, **k: None)
    monkeypatch.setattr(pipeline_module, "report", lambda *a, **k: None)
    config = orchestrator_config(max_iterations=3, enable_phase_sessions=False)
    return project, config


def _routed(project, sender, roles=None):
    from orchestrator.role_backend import RoleRoutedBackend, backend_key
    from tests.fakes import FakeAgentBackend

    identity = HeadIdentity(repository=project, owner="max", folder="r-d")
    head = HeadAgentBackend(identity, exchange_root(project), SETTINGS_FILE, send=sender, sleep=bounded_sleep())
    local = FakeAgentBackend(on_call=lambda call: {
        AgentRole.PLAN_REVIEWER: "Fine\n\nPLAN_REVIEW_PASS",
        AgentRole.IMPLEMENTER: "Did the work.",
    }.get(call.role, "fake output"))
    if roles is None:
        roles = {
            "planner": {"runtime": "head", "head": {
                "repository": str(project), "owner": "max", "folder": "r-d"}},
            "plan_reviewer": {"runtime": "claude"},
            "implementer": {"runtime": "claude"},
            "code_reviewer": {"runtime": "head", "head": {
                "repository": str(project), "owner": "max", "folder": "r-d"}},
        }
    return RoleRoutedBackend(
        {backend_key(entry): (head if entry["runtime"] == "head" else local) for entry in roles.values()},
        roles,
    )


class _TaskStub:
    slug = "some-task"
    title = "Some task"
    description = "Some description"
    line_number = 0


def _run_task(project, config, backend):
    from orchestrator.pipeline import process_task
    process_task(project, _TaskStub(), 1, config, backend=backend,
                 alerts=common_settings(), tree=(Repository(directory=project, folder=None),))


def test_the_task_end_sweep_removes_an_orphan_call_and_keeps_another_task_s(tmp_path, monkeypatch):
    """A task that stopped at its first review's send, leaving a record, is
    resumed; an orphan call's files under its plan stem, named for a review
    number no call takes, are swept when the task ends, and another task's
    files beside them stay."""
    from orchestrator.exchange import deposit
    project, config = _flow_project(tmp_path, monkeypatch)
    config.roles = {
        "planner": {"runtime": "claude"}, "plan_reviewer": {"runtime": "claude"},
        "implementer": {"runtime": "claude"},
        "code_reviewer": {"runtime": "head", "head": {
            "repository": str(project), "owner": "max", "folder": "r-d"}},
    }
    plan = project / ".ai-factory" / "plans" / "dana" / "01-some-task.md"
    plan.write_text("# Plan\n", encoding="utf-8")
    plan.with_suffix(".json").write_text(json.dumps({
        "runtime": {"planner": {"runtime": "claude"}, "plan_reviewer": {"runtime": "claude"},
                    "implementer": {"runtime": "claude"},
                    "code_reviewer": {"runtime": "head", "head": {
                        "repository": str(project), "owner": "max", "folder": "r-d"}}},
        "step": "implemented:1",
    }), encoding="utf-8")
    (project / ".ai-factory" / "plan-reviews" / "dana" / "01-some-task-plan-review-1.md").write_text(
        "PLAN_REVIEW_PASS", encoding="utf-8")
    (project / ".ai-factory" / "reviews" / "dana" / "01-some-task-implementer-1.md").write_text(
        "Did the work.", encoding="utf-8")
    orphan = exchange.exchange_paths(
        exchange_root(project), "reviews/dana/code_reviewer-01-some-task-review-9", MESSAGE_ID)
    other = exchange.exchange_paths(
        exchange_root(project), "reviews/dana/code_reviewer-02-other-task-review-1", MESSAGE_ID)
    for paths in (orphan, other):
        paths.message.parent.mkdir(parents=True, exist_ok=True)
        paths.message.write_text("an earlier message", encoding="utf-8")
        paths.sent.write_text("", encoding="utf-8")
    paths = exchange.exchange_paths(
        exchange_root(project), "reviews/dana/code_reviewer-01-some-task-review-1", MESSAGE_ID)
    paths.message.parent.mkdir(parents=True, exist_ok=True)
    paths.message.write_text("the message of this review", encoding="utf-8")
    deposit(paths.answer, "REVIEW_PASS\n")  # the review this resume does take

    class Reviewing:
        def __call__(self, identity, text):
            raise AssertionError("the review's deposit is already made; nothing is sent")

    _run_task(project, config, _routed(project, Reviewing()))

    assert not orphan.message.exists() and not orphan.sent.exists()  # swept at the task's end
    assert other.message.exists() and other.sent.exists()  # another task's files remain


def test_a_plan_review_failed_on_its_last_attempt_takes_the_call_with_it(tmp_path, monkeypatch):
    """The record stays at the plan, so the resume makes the same review call
    again: it asks anew and never reads the rejected answer."""
    from orchestrator.errors import PipelineStopError
    project, config = _flow_project(tmp_path, monkeypatch)
    config.plan_review_iterations = 1
    config.roles = {
        "planner": {"runtime": "claude"},
        "plan_reviewer": {"runtime": "head", "head": {
            "repository": str(project), "owner": "max", "folder": "r-d"}},
        "implementer": {"runtime": "claude"},
        "code_reviewer": {"runtime": "claude"},
    }
    sent = []

    def rejecting(identity, text):
        sent.append(text)
        message = Path(text.split("read ", 1)[1].split(" and follow", 1)[0])
        exchange.deposit(
            message.with_name(message.name.replace(".message.md", ".answer")),
            "The plan misses a case.\n",
        )
        return SendResult(sent=True, reason=None)

    with pytest.raises(PipelineStopError):
        _run_task(project, config, _routed(project, rejecting, config.roles))

    assert (project / ".ai-factory" / "plan-reviews" / "dana" / "01-some-task-plan-review-1.md").exists()
    sidecar = project / ".ai-factory" / "plans" / "dana" / "01-some-task.json"
    assert json.loads(sidecar.read_text(encoding="utf-8"))["step"] == "planned:1"
    assert [p for p in (exchange_root(project) / "plan-reviews" / "dana").iterdir() if p.is_file()] == []

    with pytest.raises(PipelineStopError):
        _run_task(project, config, _routed(project, rejecting, config.roles))

    assert len(sent) == 2
