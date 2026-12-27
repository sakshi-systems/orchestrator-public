"""Unit tests for the orchestrator's agent layer: the helpers and decision table
its agents run on, the backends and roles behind them, and the session and
child-process machinery they share."""

import io
import json
import os
import signal
import subprocess
import time
from pathlib import Path

import pytest

from foundation import claude_facts
from foundation.claude_facts import classify_result
from orchestrator import claude_cli, process_control, state
from orchestrator.agents import (
    CodeReviewer,
    Implementer,
    PlanReviewer,
    Planner,
    SpecLayer,
    _load_prompt,
)
from orchestrator.instructions import load_shared_prompt
from orchestrator.claude_cli import ClaudeAgentBackend, turn_limits
from orchestrator.process_control import kill_active_child
from orchestrator.errors import EmptyAnswerError, EscalationError, HaltError
from orchestrator.protocol import (
    _escalation_excerpt,
    _has_escalation,
    _has_signal,
    _read_artifact,
    _read_sessions,
    _write_artifact,
    _write_session,
)
from orchestrator.ports import IterationState, Repository
from orchestrator.roles import AgentRole
from tests.fakes import FakeAgentBackend, shipped_agents

_ITERATION = IterationState(repository=Repository(directory=Path("project"), folder=None), base="0" * 40, commit="1" * 40, ref="refs/orchestrator-iteration/01-slug")
_ITERATIONS = (_ITERATION,)
_READ_SENTENCE = (
    "Read the iteration with `git show` or `git diff` of the commits named above, "
    "or in a worktree of your own, and never move the run's HEAD: "
    "check out no commit or branch in the run's tree.\n"
)


# ---------------------------------------------------------------------------
# _has_signal — match within the last-5-line window
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _factory_dir(tmp_path):
    (tmp_path / ".ai-factory").mkdir(exist_ok=True)


def test_signal_on_last_line():
    """Signal is the exact last line — most common case."""
    text = "some preamble\nmore text\nREVIEW_PASS"
    assert _has_signal(text, "REVIEW_PASS") is True


def test_signal_is_plan_review_pass():
    """Function is signal-agnostic: PLAN_REVIEW_PASS works the same way."""
    text = "planning notes\nPLAN_REVIEW_PASS"
    assert _has_signal(text, "PLAN_REVIEW_PASS") is True


# ---------------------------------------------------------------------------
# _has_signal — window exclusion and exact-match rejection
# ---------------------------------------------------------------------------


def test_signal_on_line_5_of_10_excluded():
    """Signal is on line 5 (index 4) of a 10-line text — just outside [-5:]."""
    lines = [
        "line1", "line2", "line3", "line4",
        "REVIEW_PASS",  # index 4 — excluded by [-5:]
        "line6", "line7", "line8", "line9", "line10",
    ]
    assert _has_signal("\n".join(lines), "REVIEW_PASS") is False


def test_signal_as_substring_rejected():
    """Signal embedded in a longer line must NOT match (strip+equality check)."""
    text = "some text\nno REVIEW_PASS here\nmore text"
    assert _has_signal(text, "REVIEW_PASS") is False


# ---------------------------------------------------------------------------
# --- resolve_claude ---
# ---------------------------------------------------------------------------


def _make_claude_bin(node_dir: Path) -> Path:
    """Create `node_dir/bin/claude` as an empty file and return its path.

    Content is irrelevant — `resolve_claude` only calls `.exists()` on it.
    """
    bin_dir = node_dir / "bin"
    bin_dir.mkdir(parents=True)
    claude_bin = bin_dir / "claude"
    claude_bin.write_text("")
    return claude_bin


# ---------------------------------------------------------------------------
# resolve_claude — nvm candidate selection -- multi-candidate, partial-install,
# non-dir tolerance
# ---------------------------------------------------------------------------


def test_resolve_claude_multi_candidate_returns_highest(monkeypatch, tmp_path):
    """When multiple version dirs each have `bin/claude`, and the sort happens
    to agree with semver order, the highest-sorting one is returned."""
    fakehome = tmp_path / "fakehome"
    node_dir = fakehome / ".nvm" / "versions" / "node"
    _make_claude_bin(node_dir / "v18.0.0")
    v20 = _make_claude_bin(node_dir / "v20.1.0")
    monkeypatch.setattr(claude_facts.shutil, "which", lambda name: None)
    monkeypatch.setattr(claude_facts.Path, "home", lambda: fakehome)
    assert claude_facts.resolve_claude() == str(v20)


# ---------------------------------------------------------------------------
# _sorted_nvm_node_dirs -- direct unit cases on the pure helper
# ---------------------------------------------------------------------------


def test_sorted_nvm_node_dirs_orders_by_semver_not_lexicographic():
    """Single- vs double-digit majors order semantically: v20 and v10 both
    outrank v9, which a plain lexicographic sort would get wrong."""
    dirs = [Path("v9.0.0"), Path("v20.11.0"), Path("v10.0.0")]
    result = claude_facts._sorted_nvm_node_dirs(dirs)
    assert [d.name for d in result] == ["v20.11.0", "v10.0.0", "v9.0.0"]


@pytest.fixture
def clean_usage_reads():
    """No fake process is left in the registry for the real exit hook."""
    yield
    with process_control._usage_reads_lock:
        leftover = set(process_control._usage_reads)
        process_control._usage_reads.clear()
    assert not leftover


class _FakeProbe:
    pid = 4242

    def __init__(self, outcome):
        self.outcome = outcome
        self.communicate_calls = []
        self.registered_during = None
        self.waits = 0
        self.stdout = _FakePipe()
        self.stderr = _FakePipe()

    def communicate(self, timeout=None):
        self.communicate_calls.append(timeout)
        with process_control._usage_reads_lock:
            self.registered_during = self in process_control._usage_reads
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome, ""

    def wait(self):
        self.waits += 1

    def poll(self):
        return None

    def kill(self):
        pass


class _FakePipe:
    closed = False

    def close(self):
        self.closed = True


def test_run_usage_probe_timeout_kills_group_reaps_and_unregisters(monkeypatch, clean_usage_reads):
    """A timed-out probe's group is killed and reaped, its pipes closed, and the same timeout propagates."""
    monkeypatch.setattr(claude_cli, "resolve_claude", lambda: "/marker/bin/claude")
    timeout = subprocess.TimeoutExpired(["claude", "/usage"], 30)
    probe = _FakeProbe(timeout)
    monkeypatch.setattr(claude_cli.subprocess, "Popen", lambda *a, **k: probe)
    group_kills = []
    monkeypatch.setattr(process_control.os, "getpgid", lambda pid: pid)
    monkeypatch.setattr(process_control.os, "killpg", lambda pid, sig: group_kills.append((pid, sig)))

    with pytest.raises(subprocess.TimeoutExpired) as raised:
        claude_cli._run_usage_probe()

    assert raised.value is timeout
    assert group_kills == [(4242, signal.SIGKILL)]
    assert probe.waits == 1
    assert probe.communicate_calls == [30]
    assert probe.stdout.closed and probe.stderr.closed
    assert process_control._usage_reads == set()


# ---------------------------------------------------------------------------
# _read_sessions reads and validates the sidecar
# ---------------------------------------------------------------------------


def test_read_sessions_valid_json_roundtrips(tmp_path):
    """Should return the parsed dict when the sidecar contains valid JSON."""
    plan_path = tmp_path / ".ai-factory" / "01-foo-plan.md"
    sidecar = tmp_path / ".ai-factory" / "01-foo-plan.json"
    sidecar.write_text(json.dumps({"planner": "sid-123", "step": "planned"}))
    assert _read_sessions(plan_path) == {"planner": "sid-123", "step": "planned"}


def _halt_lines(exc_info):
    return str(exc_info.value).splitlines()


def test_read_sessions_malformed_json_halts_and_keeps_evidence(tmp_path):
    """Should halt, not return {}, when the sidecar holds malformed JSON — and leave
    the sidecar bytes untouched so the evidence survives."""
    plan_path = tmp_path / ".ai-factory" / "01-foo-plan.md"
    sidecar = tmp_path / ".ai-factory" / "01-foo-plan.json"
    original = b"{not valid json"
    sidecar.write_bytes(original)
    with pytest.raises(HaltError) as exc_info:
        _read_sessions(plan_path)
    lines = _halt_lines(exc_info)
    assert lines[0] == "Sidecar is not valid JSON"
    assert str(sidecar) in lines[1:]
    assert sidecar.read_bytes() == original


# ---------------------------------------------------------------------------
# _write_session create, merge, and overwrite
# ---------------------------------------------------------------------------


def test_write_session_merges_without_clobbering_other_keys(tmp_path):
    """Should merge the new key into an existing sidecar without clobbering other keys."""
    plan_path = tmp_path / ".ai-factory" / "01-foo-plan.md"
    sidecar = tmp_path / ".ai-factory" / "01-foo-plan.json"
    sidecar.write_text(json.dumps({"planner": "sid-abc", "step": "planned"}))
    _write_session(plan_path, "implementer", "sid-xyz")
    assert json.loads(sidecar.read_text()) == {
        "planner": "sid-abc",
        "step": "planned",
        "implementer": "sid-xyz",
    }


# ---------------------------------------------------------------------------
# _write_session evidence preservation and atomic write
# ---------------------------------------------------------------------------


@pytest.fixture
def replace_spy(monkeypatch):
    """Record every os.replace call made by the protocol module, delegating to the real one."""
    calls = []
    real_replace = os.replace

    def spy(src, dst):
        calls.append((Path(src), Path(dst)))
        return real_replace(src, dst)

    monkeypatch.setattr("orchestrator.protocol.os.replace", spy)
    return calls


def test_write_session_corruption_preserves_original_evidence(tmp_path, replace_spy):
    """Should halt and leave a corrupted sidecar byte-identical when written to.

    This is the data-loss silent-failure surface: a corrupted sidecar must not
    lose the session identities it held on the next write. The write halts
    instead of replacing the original with a one-key record.
    """
    plan_path = tmp_path / ".ai-factory" / "01-foo-plan.md"
    sidecar = tmp_path / ".ai-factory" / "01-foo-plan.json"
    original = b"{not valid json"
    sidecar.write_bytes(original)
    with pytest.raises(HaltError):
        _write_session(plan_path, "step", "planned")
    assert sidecar.read_bytes() == original
    assert replace_spy == []
    assert not plan_path.with_suffix(".json.tmp").exists()


# ---------------------------------------------------------------------------
# --- kill_active_child ---
# ---------------------------------------------------------------------------


@pytest.fixture
def clean_active_proc():
    """Reset the shared state.active_proc global to None before and after each
    test — it's a module-level global, not per-instance, so leftover state would
    silently corrupt unrelated tests."""
    state.active_proc = None
    try:
        yield
    finally:
        state.active_proc = None


# ---------------------------------------------------------------------------
# kill_active_child kills a live process group
# ---------------------------------------------------------------------------


def test_kill_active_child_kills_live_process_group(clean_active_proc):
    """Should kill the live process group and clear state.active_proc when the
    process is still running."""
    proc = subprocess.Popen(["sleep", "5"], preexec_fn=os.setsid)
    state.active_proc = proc
    try:
        kill_active_child()
        deadline = time.monotonic() + 1.0
        while proc.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert proc.poll() is not None
        assert state.active_proc is None
    finally:
        proc.wait()


# ---------------------------------------------------------------------------
# --- classify_result ---
# ---------------------------------------------------------------------------
#
# The decision table: which terminal action a finished CLI invocation maps to.
# ---------------------------------------------------------------------------


def test_classify_result_network_death_retry_left():
    """Row 2: no result event, nonzero returncode, retries remain -> retry."""
    assert classify_result({}, "", 1, False, 1, 3) == "retry"


def test_classify_result_network_death_exhausted():
    """Row 3: no result event, nonzero returncode, retries exhausted -> network_halt."""
    assert classify_result({}, "", 1, False, 3, 3) == "network_halt"


def test_classify_result_rate_limit_via_returncode():
    """Row 4: nonzero returncode with a rate-limit signal -> ratelimit."""
    assert classify_result({"result": "You hit your limit"}, "You hit your limit", 1, False, 3, 3) == "ratelimit"


def test_classify_result_clean_success():
    """Row 8: zero returncode, no error -> ok."""
    assert classify_result({"result": "done", "is_error": False}, "done", 0, False, 1, 3) == "ok"


def test_classify_result_transport_marker_in_successful_result_is_inert():
    """A transport marker inside a successful result text is not a transport fault."""
    assert classify_result({"result": "handles connection reset", "is_error": False}, "handles connection reset", 0, False, 1, 3) == "ok"


# ---------------------------------------------------------------------------
# --- _run_claude's launch and what a turn tells of the limits ---
# ---------------------------------------------------------------------------


class _FakeClaudeProc:
    """Minimal stand-in for subprocess.Popen exposing only what _run_claude touches
    for a single attempt, a successful one by default: .stdout, .wait(), and .returncode."""

    def __init__(self, lines=('{"session_id": "s1", "result": "ok"}\n',), returncode=0):
        self.stdout = list(lines)
        self.returncode = returncode

    def wait(self):
        pass


def test_run_claude_argv_resumed_call(monkeypatch, tmp_path, clean_active_proc):
    """A resumed call's full argv is the fresh call's with --resume <id> in
    place of the system prompt, and the environment still carries the shared
    turn variable."""
    monkeypatch.setattr(claude_cli, "_CLAUDE_BIN", "/usr/local/bin/claude")
    fake = _FakeClaudeProc()
    recorded: dict = {}

    def _fake_popen(*args, **kwargs):
        recorded["cmd"] = args[0]
        recorded["env"] = kwargs.get("env")
        return fake

    monkeypatch.setattr(claude_cli.subprocess, "Popen", _fake_popen)

    claude_cli._run_claude("do it", cwd=str(tmp_path), tell_limits=lambda limits: None, session_id="s1")

    assert recorded["cmd"] == [
        "/usr/local/bin/claude",
        "-p", "do it",
        "--output-format", "stream-json",
        "--verbose",
        "--dangerously-skip-permissions",
        "--disallowedTools", "Monitor,ScheduleWakeup,CronCreate",
        "--resume", "s1",
    ]
    assert recorded["env"]["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] == "1"


def test_run_claude_environment_drops_compaction_switch_and_keeps_the_rest(monkeypatch, tmp_path, clean_active_proc):
    """A role's process gets the caller's environment without the compaction
    switch, with the shared turn variable."""
    monkeypatch.setattr(claude_cli, "_CLAUDE_BIN", "/usr/local/bin/claude")
    fake = _FakeClaudeProc()
    recorded: dict = {}

    def _fake_popen(*args, **kwargs):
        recorded["env"] = kwargs.get("env")
        return fake

    monkeypatch.setattr(claude_cli.subprocess, "Popen", _fake_popen)
    monkeypatch.setenv("DISABLE_AUTO_COMPACT", "1")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/tmp/claude-config-of-the-caller")

    claude_cli._run_claude("do it", cwd=str(tmp_path), tell_limits=lambda limits: None)

    assert "DISABLE_AUTO_COMPACT" not in recorded["env"]
    assert recorded["env"]["CLAUDE_CONFIG_DIR"] == "/tmp/claude-config-of-the-caller"
    assert recorded["env"]["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] == "1"


def test_turn_limits_gives_the_events_objects_in_order_and_as_they_came():
    """Lines that are no JSON or no object, events of another type and events with no
    `rate_limit_info` object are passed over; nothing inside an object is read."""
    first = {"status": "allowed", "unifiedWindows": {"seven_day": {"utilization": 0.07, "resetsAt": 1798491600}}}
    second = {"unifiedWindows": "no object", "another": [1, None]}
    lines = [
        "a warning on standard error",
        "",
        "[1, 2]",
        json.dumps({"type": "system", "session_id": "s1", "rate_limit_info": {"of": "another type"}}),
        json.dumps({"type": "rate_limit_event", "rate_limit_info": first}),
        json.dumps({"type": "rate_limit_event"}),
        json.dumps({"type": "rate_limit_event", "rate_limit_info": "no object"}),
        json.dumps({"type": "rate_limit_event", "rate_limit_info": second}),
        json.dumps({"type": "result", "result": "ok"}),
    ]

    assert turn_limits(lines) == [first, second]


def test_a_turn_that_ends_in_an_error_has_told_the_limits_before_it_raises(monkeypatch, tmp_path, clean_active_proc):
    """The callable gets the failed turn's objects once, and the turn's own error still surfaces."""
    info = {"unifiedWindows": {"seven_day": {"utilization": 0.07}}}
    fake = _FakeClaudeProc(
        lines=[
            json.dumps({"type": "rate_limit_event", "session_id": "s1", "rate_limit_info": info}) + "\n",
            json.dumps({"type": "result", "session_id": "s1", "is_error": True, "result": "the work failed"}) + "\n",
        ],
        returncode=1,
    )
    monkeypatch.setattr(claude_cli, "_CLAUDE_BIN", "/usr/local/bin/claude")
    monkeypatch.setattr(claude_cli.subprocess, "Popen", lambda *args, **kwargs: fake)
    told = []
    backend = ClaudeAgentBackend(shipped_agents("claude"), told.append)

    with pytest.raises(RuntimeError, match="exit code 1"):
        backend.run(exchange="plans/01-slug", role=AgentRole.IMPLEMENTER, prompt="p", cwd=str(tmp_path), instructions="i")

    assert told == [[info]]


def test_a_turn_whose_output_raises_ends_its_process(monkeypatch, tmp_path, clean_active_proc):
    """An error while the output is read ends the turn's process, and the same error comes out."""
    error = OSError("the output cannot be read")

    def _broken_output():
        yield '{"session_id": "s1"}\n'
        raise error

    fake = _FakeClaudeProc()
    fake.stdout = _broken_output()
    monkeypatch.setattr(claude_cli, "_CLAUDE_BIN", "/usr/local/bin/claude")
    monkeypatch.setattr(claude_cli.subprocess, "Popen", lambda *args, **kwargs: fake)
    killed = []
    monkeypatch.setattr(claude_cli, "kill_active_child", lambda: killed.append(state.active_proc))
    told = []

    with pytest.raises(OSError) as raised:
        claude_cli._run_claude("do it", cwd=str(tmp_path), tell_limits=told.append)

    assert raised.value is error
    assert killed == [fake]
    assert told == []


# ---------------------------------------------------------------------------
# --- EscalationError / _has_escalation / _escalation_excerpt ---
# ---------------------------------------------------------------------------


def test_has_escalation_on_last_line():
    """The ESCALATION marker is detected via the same last-5-line exact-match rule as
    REVIEW_PASS/PLAN_REVIEW_PASS."""
    text = "some findings\n\n## Escalation\nDecide A or B.\n\nESCALATION"
    assert _has_escalation(text) is True


def test_escalation_excerpt_extracts_first_line_under_heading():
    """Should return the first non-empty, non-heading line under `## Escalation`."""
    text = "notes\n\n## Escalation\nThe missing decision is X.\nOption A\nOption B\n\nESCALATION"
    assert _escalation_excerpt(text) == "The missing decision is X."


# ---------------------------------------------------------------------------
# --- ESCALATION detection wired into the four agent methods ---
# ---------------------------------------------------------------------------


ESCALATION_ARTIFACT = "Some notes\n\n## Escalation\nMissing decision: pick A or B.\n\nESCALATION"


def test_plan_escalation_raises_and_writes_sidecar(tmp_path):
    """plan() raises EscalationError and the sidecar ends with step=escalated plus the
    escalation summary naming the plan file when the planner's answer ends with ESCALATION."""
    plan_path = tmp_path / ".ai-factory" / "01-slug.md"
    backend = FakeAgentBackend(on_call=lambda call: ESCALATION_ARTIFACT, sid="sid-1")
    pr = Planner(tmp_path, backend)

    with pytest.raises(EscalationError):
        pr.plan("Task title", "Task description", plan_path)

    assert plan_path.read_text() == ESCALATION_ARTIFACT
    sessions = json.loads(plan_path.with_suffix(".json").read_text())
    assert sessions["step"] == "escalated"
    assert sessions["escalation"] == f"planner: Missing decision: pick A or B. ({plan_path})"


def test_review_escalation_raises_before_review_pass_check(tmp_path, monkeypatch):
    """review() raises EscalationError and writes the sidecar when the reviewer's
    answer ends with ESCALATION, without falling through to the REVIEW_PASS check.
    The answer is recorded at the review path before the raise."""
    plan_path = tmp_path / ".ai-factory" / "01-slug.md"
    plan_path.write_text("# Plan")
    review_path = tmp_path / ".ai-factory" / "01-slug-review-1.md"
    backend = FakeAgentBackend(on_call=lambda call: ESCALATION_ARTIFACT, sid="sid-1")
    pr = CodeReviewer(tmp_path, backend)

    with pytest.raises(EscalationError):
        pr.review(plan_path, review_path, iteration_states=_ITERATIONS)

    assert review_path.read_text() == ESCALATION_ARTIFACT
    sessions = json.loads(plan_path.with_suffix(".json").read_text())
    assert sessions["step"] == "escalated"
    assert sessions["escalation"]


# ---------------------------------------------------------------------------
# Regression: REVIEW_PASS/PLAN_REVIEW_PASS with no ESCALATION behaves as before
# ---------------------------------------------------------------------------


def test_review_regression_no_escalation_returns_bool(tmp_path, monkeypatch):
    """An answer ending with REVIEW_PASS and no ESCALATION line returns True, with
    no raise, and lands verbatim at the review path."""
    plan_path = tmp_path / ".ai-factory" / "01-slug.md"
    plan_path.write_text("# Plan")
    review_path = tmp_path / ".ai-factory" / "01-slug-review-1.md"
    backend = FakeAgentBackend(on_call=lambda call: "All good\n\nREVIEW_PASS", sid="sid-1")
    pr = CodeReviewer(tmp_path, backend)

    assert pr.review(plan_path, review_path, iteration_states=_ITERATIONS) is True

    assert review_path.read_text() == "All good\n\nREVIEW_PASS"
    sessions = json.loads(plan_path.with_suffix(".json").read_text())
    assert sessions.get("step") != "escalated"
    assert "escalation" not in sessions


def test_review_plan_regression_no_escalation_returns_bool(tmp_path):
    """An answer ending with PLAN_REVIEW_PASS and no ESCALATION line returns True, with
    no raise, and lands verbatim at the review path. The sidecar holds only the
    reviewer's session id, with no 'step' and no 'escalation'."""
    plan_path = tmp_path / ".ai-factory" / "01-slug.md"
    plan_path.write_text("# Plan")
    review_path = tmp_path / ".ai-factory" / "01-slug-plan-review-1.md"
    backend = FakeAgentBackend(on_call=lambda call: "All good\n\nPLAN_REVIEW_PASS", sid="sid-1")
    reviewer = PlanReviewer(tmp_path, backend)

    assert reviewer.review_plan(plan_path, review_path, 1) is True

    assert review_path.read_text() == "All good\n\nPLAN_REVIEW_PASS"
    assert json.loads(plan_path.with_suffix(".json").read_text()) == {"plan-reviewer-1": "sid-1"}


# ---------------------------------------------------------------------------
# A review that was never written halts
# ---------------------------------------------------------------------------


def test_review_blank_answer_raises_empty_answer_error(tmp_path, monkeypatch):
    """CodeReviewer.review raises EmptyAnswerError, not a False verdict, when the
    reviewer's answer is blank. The code-reviewer write still happens, no review file is
    written, and `step` stays at its value before the turn, so a resumed run
    repeats the review."""
    plan_path = tmp_path / ".ai-factory" / "01-slug.md"
    plan_path.write_text("# Plan")
    plan_path.with_suffix(".json").write_text(json.dumps({"runtime": "claude", "step": "implemented:1"}))
    review_path = tmp_path / ".ai-factory" / "01-slug-review-1.md"
    backend = FakeAgentBackend(on_call=lambda call: "  \n", sid="sid-1")
    pr = CodeReviewer(tmp_path, backend)

    with pytest.raises(EmptyAnswerError) as exc_info:
        pr.review(plan_path, review_path, iteration_states=_ITERATIONS)

    lines = str(exc_info.value).splitlines()
    assert lines[0] == "Agent returned an empty answer"
    assert lines[1] == str(review_path)

    assert not review_path.exists()
    assert json.loads(plan_path.with_suffix(".json").read_text()) == {
        "runtime": "claude", "step": "implemented:1", "code-reviewer": "sid-1",
    }


# ---------------------------------------------------------------------------
# Roles reach the runtime only through the injected backend
# ---------------------------------------------------------------------------


def _artifact_writing_backend(plan_review_text: str = "ok\n\nPLAN_REVIEW_PASS",
                              review_text: str = "All good\n\nREVIEW_PASS") -> FakeAgentBackend:
    """A fake that writes whatever artifact the prompt names, shaped by the role;
    the plan reviewer and the code reviewer return their reviews as their answers."""

    def _write(call):
        if call.role is AgentRole.PLAN_REVIEWER:
            return plan_review_text
        if call.role is AgentRole.CODE_REVIEWER:
            return review_text
        return "# Plan"

    return FakeAgentBackend(on_call=_write)


def test_review_message_carries_plan_answer_and_no_previous_review_or_diff(tmp_path):
    """A first review carries no diff section, holds the plan and the implementer's
    answer under their headings with no path of the run's tree, and names the
    repository — the project's, one-repository tree — with its base and the
    iteration's commit on its ref."""
    plan_path = tmp_path / ".ai-factory" / "01-slug.md"
    plan_path.write_text("# Plan: The work")
    answer_path = tmp_path / ".ai-factory" / "01-slug-implementer-1.md"
    answer_path.write_text("Did the work.\nDEVIATION: said x / showed y / did z")
    review_path = tmp_path / ".ai-factory" / "01-slug-review-1.md"
    backend = FakeAgentBackend(on_call=lambda call: "All good\n\nREVIEW_PASS", sid="sid-1")
    pr = CodeReviewer(tmp_path, backend)
    iteration = IterationState(repository=Repository(directory=Path("project"), folder=None), base="0" * 40, commit="1" * 40, ref="refs/orchestrator-iteration/01-slug")

    assert pr.review(plan_path, review_path, implementer_answer_path=answer_path, iteration_states=(iteration,)) is True

    prompt = backend.calls[0].prompt
    assert (
        f"Run `git diff {iteration.base} {iteration.commit}` to see ALL changes of the project's repository: "
        f"the base is `{iteration.base}`, the iteration's commit is `{iteration.commit}` "
        f"on the ref `{iteration.ref}`."
    ) in prompt
    assert _READ_SENTENCE in prompt
    assert "git diff HEAD" not in prompt
    assert "## Diff against the base" not in prompt
    assert "## Plan\n\n# Plan: The work" in prompt
    assert "## The implementer's answer\n\nDid the work.\nDEVIATION: said x / showed y / did z" in prompt
    assert "## The previous review" not in prompt
    assert "Return your full review as your answer." in prompt
    assert "If you have no findings at all, end your answer with REVIEW_PASS on its own line." in prompt
    for path in (plan_path, review_path, answer_path):
        assert str(path) not in prompt


def test_re_review_message_keeps_the_quoted_obligations_and_carries_the_previous_review(tmp_path):
    """A re-review message carries the previous review's text under its heading,
    tells the reviewer to see the changes itself, carries no diff section and
    keeps the re-review obligations byte-identical."""
    plan_path = tmp_path / ".ai-factory" / "01-slug.md"
    plan_path.write_text("# Plan")
    review_1 = tmp_path / ".ai-factory" / "01-slug-review-1.md"
    review_1.write_text("Finding one.")
    review_2 = tmp_path / ".ai-factory" / "01-slug-review-2.md"
    backend = FakeAgentBackend(on_call=lambda call: "All good\n\nREVIEW_PASS", sid="sid-1")
    pr = CodeReviewer(tmp_path, backend)
    iteration = IterationState(repository=Repository(directory=Path("project"), folder=None), base="0" * 40, commit="1" * 40, ref="refs/orchestrator-iteration/01-slug")

    assert pr.review(plan_path, review_2, prev_review_path=review_1, iteration_states=(iteration,)) is True

    prompt = backend.calls[0].prompt
    assert "This is a RE-REVIEW after fixes were applied to address the previous review under `## The previous review`." in prompt
    assert "Do NOT trust your session memory about file contents — the code has changed since your last pass." in prompt
    assert (
        "For each finding in the previous review, open the cited file as it is now and read it in full, "
        "quote the CURRENT content relevant to that finding, and give a verdict: Fixed or Not fixed, "
        "with the quote as evidence."
    ) in prompt
    assert "Then run the normal full review for new issues:" in prompt
    assert "Return your full review (per-finding verdicts plus any new issues) as your answer." in prompt
    assert "## The previous review\n\nFinding one." in prompt
    assert (
        f"Run `git diff {iteration.base} {iteration.commit}` to see ALL changes of the project's repository: "
        f"the base is `{iteration.base}`, the iteration's commit is `{iteration.commit}` "
        f"on the ref `{iteration.ref}`."
    ) in prompt
    assert _READ_SENTENCE in prompt
    assert "git diff HEAD" not in prompt
    assert "## Diff against the base" not in prompt
    assert str(review_1) not in prompt and str(review_2) not in prompt


def test_plan_answer_lands_verbatim_at_plan_path(tmp_path):
    plan_path = tmp_path / ".ai-factory" / "01-slug.md"
    backend = FakeAgentBackend(on_call=lambda call: "# Plan: Fresh\n\nbody\n", sid="sid-1")
    pr = Planner(tmp_path, backend)

    pr.plan("Task title", "Task description", plan_path)

    assert plan_path.read_text() == "# Plan: Fresh\n\nbody\n"


def test_artifacts_round_trip_through_one_utf_8_reader(tmp_path, monkeypatch):
    """An artifact _write_artifact wrote with non-ASCII text reads back identical through
    _read_artifact under a default text encoding that is not UTF-8, modelled by patching
    io.text_encoding so a missing encoding resolves to latin-1 — pathlib routes a missing
    encoding through it, so the modelled locale reaches Path.read_text and not the read."""
    path = tmp_path / ".ai-factory" / "01-slug-plan-review-1.md"
    text = "Ревью — résumé ✓\n"
    _write_artifact(path, text)

    monkeypatch.setattr(io, "text_encoding", lambda enc, *a, **k: "latin-1" if enc is None else enc)
    assert path.read_text() != text  # the modelled default reaches the read, and it is not UTF-8

    assert _read_artifact(path) == text


def test_review_plan_message_carries_the_plan_text_and_names_no_path(tmp_path):
    """The reviewer's message carries the plan's text under a ## Plan heading, keeps the
    Check-for sentence byte-identical, and names neither the plan's path nor the
    review's path."""
    plan_path = tmp_path / ".ai-factory" / "01-slug.md"
    plan_path.write_text("# Plan: Add the door\n\n1. Do it.\n")
    review_path = tmp_path / ".ai-factory" / "01-slug-plan-review-1.md"
    backend = _artifact_writing_backend()
    reviewer = PlanReviewer(tmp_path, backend)

    assert reviewer.review_plan(plan_path, review_path, 1) is True

    prompt = backend.calls[0].prompt
    assert "## Plan\n\n# Plan: Add the door\n\n1. Do it.\n" in prompt
    assert (
        "Check for: missing steps, wrong assumptions about the codebase, "
        "architectural mistakes, missing migrations, security issues, "
        "incorrect file paths or API usage.\n"
    ) in prompt
    assert str(plan_path) not in prompt
    assert str(review_path) not in prompt


def test_implementer_fixes_continue_session_with_complete_instructions(tmp_path):
    backend = FakeAgentBackend()
    impl = Implementer(tmp_path, backend)
    plan_path = tmp_path / ".ai-factory" / "01-slug.md"
    plan_path.write_text("# Plan: The work")
    feedback = tmp_path / ".ai-factory" / "01-slug-review-1.md"
    feedback.write_text("Fix the edge case.")
    answer_1 = tmp_path / ".ai-factory" / "01-slug-implementer-1.md"
    answer_2 = tmp_path / ".ai-factory" / "01-slug-implementer-2.md"

    impl.implement(plan_path, answer_1)
    impl.implement(plan_path, answer_2, feedback_path=feedback)

    first, second = backend.calls
    for call in (first, second):
        assert call.role is AgentRole.IMPLEMENTER
        assert call.instructions == impl.system_prompt
        assert _load_prompt("implementer") in call.instructions
        assert load_shared_prompt("escalation") in call.instructions
        assert load_shared_prompt("execution") not in call.instructions
    assert first.session_id is None
    assert second.session_id == backend.returned[0]
    assert "## Plan\n\n# Plan: The work" in first.prompt
    assert str(plan_path) not in first.prompt
    assert "Apply the fixes of the review below." in second.prompt
    assert "## Review\n\nFix the edge case." in second.prompt
    assert str(feedback) not in second.prompt
    assert str(plan_path) not in second.prompt
    assert answer_1.read_text() == "fake output"
    assert answer_2.read_text() == "fake output"


_EXPECTED_POLICY = {
    AgentRole.PLANNER: ("opus", "high"),
    AgentRole.PLAN_REVIEWER: ("opus", "high"),
    AgentRole.IMPLEMENTER: ("sonnet", "high"),
    AgentRole.CODE_REVIEWER: ("opus", "high"),
}


@pytest.mark.parametrize("role", list(AgentRole))
def test_claude_backend_policy_and_instruction_delivery(monkeypatch, role):
    """Shipped settings follow the role; only fresh sessions receive instructions; every
    call carries the callable the backend was built with."""
    seen: list[dict] = []

    def _tell(limits):
        pass

    def _recorder(**kwargs):
        seen.append(kwargs)
        return ("out", "sid-x")

    monkeypatch.setattr(claude_cli, "_CLAUDE_BIN", "/usr/local/bin/claude")
    monkeypatch.setattr(claude_cli, "_run_claude", _recorder)
    model, effort = _EXPECTED_POLICY[role]

    assert ClaudeAgentBackend(shipped_agents("claude"), _tell).run(exchange="plans/01-slug", role=role, prompt="p", cwd="c", instructions="FULL") == ("out", "sid-x")
    assert ClaudeAgentBackend(shipped_agents("claude"), _tell).run(exchange="plans/01-slug", role=role, prompt="p", cwd="c", instructions="FULL", session_id="s1") == ("out", "sid-x")

    fresh, resumed = seen
    sent = load_shared_prompt("execution") + "\n\n---\n\n" + "FULL"
    assert fresh == dict(prompt="p", cwd="c", tell_limits=_tell, system_prompt=sent, session_id=None,
                         model=model, effort=effort)
    assert resumed == dict(prompt="p", cwd="c", tell_limits=_tell, system_prompt=None, session_id="s1",
                           model=model, effort=effort)


def test_each_role_passes_the_exchange_its_artifact_gives(tmp_path):
    factory = tmp_path / ".ai-factory"
    plans = factory / "plans" / "john-doe"
    plans.mkdir(parents=True)
    (factory / "plan-reviews" / "john-doe").mkdir(parents=True)
    (factory / "reviews" / "john-doe").mkdir(parents=True)
    plan_path = plans / "01-slug.md"
    plan_path.write_text("# Plan")
    answer_path = factory / "reviews" / "john-doe" / "01-slug-implementer-1.md"
    answer_path.write_text("Did the work.")
    plan_review_path = factory / "plan-reviews" / "john-doe" / "01-slug-plan-review-1.md"
    plan_review_path.write_text("Review notes")
    review_1 = factory / "reviews" / "john-doe" / "01-slug-review-1.md"
    review_1.write_text("Finding one.")
    review_2 = factory / "reviews" / "john-doe" / "01-slug-review-2.md"
    iteration = IterationState(repository=Repository(directory=Path("project"), folder=None), base="0" * 40, commit="1" * 40, ref="refs/orchestrator-iteration/01-slug")
    backend = FakeAgentBackend(on_call=lambda call: {
        AgentRole.PLANNER: "# Plan\n\n## Test Command\n`true`\n",
    }.get(call.role, "REVIEW_PASS\n" if call.role is not AgentRole.IMPLEMENTER else "Did the work.\n"))

    Planner(tmp_path, backend).plan("T", "D", plan_path)
    assert backend.calls[-1].exchange == "plans/john-doe/planner-01-slug"

    Planner(tmp_path, backend).plan("T", "D", plan_path, plan_review_path=plan_review_path)
    assert backend.calls[-1].exchange == "plan-reviews/john-doe/planner-01-slug-plan-review-1"

    PlanReviewer(tmp_path, backend).review_plan(plan_path, plan_review_path, 1)
    assert backend.calls[-1].exchange == "plan-reviews/john-doe/plan_reviewer-01-slug-plan-review-1"

    CodeReviewer(tmp_path, backend).review(plan_path, review_2, prev_review_path=review_1,
                                           iteration_states=(iteration,))
    assert backend.calls[-1].exchange == "reviews/john-doe/code_reviewer-01-slug-review-2"

    Implementer(tmp_path, backend).implement(plan_path, answer_path)
    assert backend.calls[-1].exchange == "reviews/john-doe/implementer-01-slug-implementer-1"


# ---------------------------------------------------------------------------
# SpecLayer: the plan stage without a planner
# ---------------------------------------------------------------------------

_SPEC_TITLE = "Runtime task"
_SPEC_TEXT = "# The task's spec\n\nBuild it — über/plain, no trailing newline"


def _spec_project(tmp_path: Path, text: str = _SPEC_TEXT) -> Path:
    spec = tmp_path / ".ai-factory" / "specs" / "01-thing.md"
    spec.parent.mkdir(parents=True)
    spec.write_text(text, encoding="utf-8")
    return spec


def _spec_description(relpath: str = ".ai-factory/specs/01-thing.md") -> str:
    return f"Do the work. Spec: `{relpath}`."


def test_spec_layer_lays_the_spec_byte_exact_under_the_plan_heading(tmp_path):
    """The laid file is the plan's heading, a blank line, then the spec's bytes unchanged."""
    _spec_project(tmp_path)
    plan = tmp_path / "plans" / "01-slug.md"

    SpecLayer(tmp_path).plan(_SPEC_TITLE, _spec_description(), plan)

    assert plan.read_bytes() == f"# Plan: {_SPEC_TITLE}\n\n{_SPEC_TEXT}".encode("utf-8")
