"""Unit tests for the run's flow: resume and step detection, the task flow and its
printed choices, and the usage, layout and command-line helpers around them."""

import dataclasses
import fcntl
import itertools
import json
import os
import shlex
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest
from pathlib import Path

from orchestrator import alert_step as alert_step_module
from orchestrator import claude_cli as claude_module
from orchestrator import codex_cli as codex_module
from orchestrator import landing as landing_module
from orchestrator import main as main_module
from orchestrator import pipeline as pipeline_module
from orchestrator import runtime as runtime_module
from orchestrator import state
from orchestrator import surface as surface_module
from orchestrator import usage as usage_module
from orchestrator.agents import REVIEW_VERIFY, TEST_RUN_VERIFY, Planner, SpecLayer
from orchestrator.errors import EscalationError, HaltError, PipelineStopError, RateLimitError, RunStoppedError, ScenarioRefusal
from orchestrator.config import OrchestratorConfig, load_config, role_runtimes
from orchestrator.layout import (
    _artifact_subdir,
    _roadmap_relpath,
    _tests_sibling,
)
from orchestrator.notify import Outcome, compose
from orchestrator.protocol import _read_sessions
from orchestrator.pipeline import (
    TEST_MODE,
    _artifact_dir,
    _run_summary,
    process_task,
)
from orchestrator.resume import (
    _detect_step,
    _validate_sidecar_step,
)
from orchestrator.role_backend import RoleRoutedBackend
from orchestrator.usage import Reading, _parse_pct, read_claude_usage, read_codex_usage, reached
from orchestrator.agents import _load_prompt
from orchestrator.instructions import load_shared_prompt
from orchestrator.ports import Repository, StepResult
from orchestrator.roles import AgentRole
from tests.conftest import git_in, held_tree_lock
from orchestrator.roadmap import mark_done
from orchestrator.exchange import exchange_paths
from orchestrator.run_record import RunRecord
from orchestrator.task_rounds import RoundKeeper
from orchestrator.scenario_file import Cycle, Scenario, ScenarioCall, Step
from orchestrator.scenario_lookup import TEMPLATES_DIR
from orchestrator.scenario_run import PositionMiss, ScenarioEnd, StartPoint
from tests.fakes import FakeAgentBackend, FakeUsageWatcher, common_settings, fake_usage_watcher_class, orchestrator_config, scenario_settings

# ---------------------------------------------------------------------------
# Helpers / constants shared across _validate_sidecar_step tests
# ---------------------------------------------------------------------------

SEQ = "01"
SLUG = "slug"
FAIL_PREFIX = "review_failed:"
FAIL_SUFFIX = "-review-{n}.md"


def _dirs(tmp_path: Path) -> tuple[Path, Path]:
    """Return (plan_reviews_dir, artifact_dir), both created."""
    plan_reviews_dir = tmp_path / "plan-reviews"
    artifact_dir = tmp_path / "reviews"
    plan_reviews_dir.mkdir(parents=True)
    artifact_dir.mkdir(parents=True)
    return plan_reviews_dir, artifact_dir


def _call(step_value: str, plan_reviews_dir: Path, artifact_dir: Path) -> str:
    return _validate_sidecar_step(
        step_value, SEQ, SLUG, plan_reviews_dir, artifact_dir, FAIL_PREFIX, FAIL_SUFFIX
    )


# ---------------------------------------------------------------------------
# _validate_sidecar_step — pass-through values that need no artifact
# ---------------------------------------------------------------------------


def test_validate_planned_n_returns_planned_n(tmp_path):
    """Should return 'planned:2' when step_value is 'planned:2'."""
    prd, art = _dirs(tmp_path)
    assert _call("planned:2", prd, art) == "planned:2"


# ---------------------------------------------------------------------------
# _validate_sidecar_step — plan_review_failed:N gated on the plan-review file
# ---------------------------------------------------------------------------


def test_validate_plan_review_failed_file_present(tmp_path):
    """Should return 'plan_review_failed:2' when plan-reviews/01-slug-plan-review-2.md exists."""
    prd, art = _dirs(tmp_path)
    (prd / "01-slug-plan-review-2.md").write_text("some review content")
    assert _call("plan_review_failed:2", prd, art) == "plan_review_failed:2"


def test_validate_plan_review_failed_file_missing(tmp_path):
    """Should return '' when step_value is 'plan_review_failed:2' but the plan-review file is missing."""
    prd, art = _dirs(tmp_path)
    assert _call("plan_review_failed:2", prd, art) == ""


# Production patterns verbatim from usage.py
SESSION_PATTERN = r"Current session:\s+(\d+(?:\.\d+)?)%"
WEEKLY_PATTERN = r"Current week \(all models\):\s+(\d+(?:\.\d+)?)%"


# ---------------------------------------------------------------------------
# _parse_pct — successful matches return the captured percentage as a float
# ---------------------------------------------------------------------------


def test_session_pattern_integer_percentage():
    """Should return 85.0 when session pattern matches 'Current session: 85%'."""
    result = _parse_pct("Current session: 85%", SESSION_PATTERN)
    assert result == 85.0


def test_weekly_pattern_decimal_percentage():
    """Should return 42.5 when weekly pattern matches 'Current week (all models): 42.5%'."""
    result = _parse_pct("Current week (all models): 42.5%", WEEKLY_PATTERN)
    assert result == 42.5


# ---------------------------------------------------------------------------
# _parse_pct — non-matching input returns None
# ---------------------------------------------------------------------------


def test_no_match_unrelated_text():
    """Should return None when session pattern finds no match in unrelated text."""
    result = _parse_pct("No usage data available.", SESSION_PATTERN)
    assert result is None


# ---------------------------------------------------------------------------
# _parse_pct — re.search scans the whole string, returning the first match anywhere
# ---------------------------------------------------------------------------


def test_multiline_returns_first_match():
    """Should return the first matching percentage when given a multi-line output string."""
    text = (
        "Claude Code usage\n"
        "Some other metric: 99\n"
        "Current session: 70%\n"
        "Current week (all models): 30%\n"
    )
    result = _parse_pct(text, SESSION_PATTERN)
    assert result == 70.0


# ---------------------------------------------------------------------------
# _detect_task_step tests
# ---------------------------------------------------------------------------

DMS_SEQ = "01"
DMS_SLUG = "slug"
DMS_MAX_ITERATIONS = 3


def _detect_task_step(
    seq: str, slug: str,
    plan_path: Path, plan_reviews_dir: Path, reviews_dir: Path,
    max_iterations: int = DMS_MAX_ITERATIONS,
) -> tuple[str, int, Path]:
    """Detect where a previous implement run stopped: `_detect_step` with `REVIEW_VERIFY`."""
    return _detect_step(
        seq, slug, plan_path, plan_reviews_dir, reviews_dir,
        REVIEW_VERIFY, max_iterations=max_iterations, runtimes=role_runtimes("claude"),
        plan_review_iterations=max_iterations,
    )


def _detect_test_task_step(
    seq: str, slug: str,
    plan_path: Path, plan_reviews_dir: Path, test_runs_dir: Path,
    max_iterations: int = DMS_MAX_ITERATIONS,
) -> tuple[str, int, Path]:
    """Detect where a previous test run stopped: `_detect_step` with `TEST_RUN_VERIFY`."""
    return _detect_step(
        seq, slug, plan_path, plan_reviews_dir, test_runs_dir,
        TEST_RUN_VERIFY, max_iterations=max_iterations, runtimes=role_runtimes("claude"),
        plan_review_iterations=max_iterations,
    )


def _flow_repo(project):
    """Make a flow's directory a git repository with an identity set, so the
    iteration's commit can be made."""
    git_in(project, "init", "-q", "-b", "main", ".")
    git_in(project, "config", "user.email", "test@example.com")
    git_in(project, "config", "user.name", "Test")
    (project / ".gitkeep").write_text("")
    git_in(project, "add", ".gitkeep")
    git_in(project, "commit", "-q", "-m", "initial")


def _dms_dirs(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Build .ai-factory/{plans,plan-reviews,reviews} and return (plan_reviews_dir, reviews_dir, plan_path).

    plan_path points to plans/01-slug.md (not created — caller decides whether to write it).
    The project is a git repository with an identity set, so the iteration's
    commit can be made.
    """
    plans_dir = tmp_path / ".ai-factory" / "plans"
    plan_reviews_dir = tmp_path / ".ai-factory" / "plan-reviews"
    reviews_dir = tmp_path / ".ai-factory" / "reviews"
    plans_dir.mkdir(parents=True)
    plan_reviews_dir.mkdir(parents=True)
    reviews_dir.mkdir(parents=True)
    _flow_repo(tmp_path)
    plan_path = plans_dir / f"{DMS_SEQ}-{DMS_SLUG}.md"
    return plan_reviews_dir, reviews_dir, plan_path


# ---------------------------------------------------------------------------
# _detect_task_step — fresh start and sidecar-driven steps (no git repo needed)
# ---------------------------------------------------------------------------


def test_detect_task_step_no_plan_file_returns_plan(tmp_path):
    """Should return ("plan", 1, plan_path) when the plan file does not exist."""
    prd, rv, plan_path = _dms_dirs(tmp_path)
    # plan_path intentionally not created on disk
    step, counter, returned_path = _detect_task_step(
        DMS_SEQ, DMS_SLUG, plan_path, prd, rv
    )
    assert step == "plan"
    assert counter == 1
    assert returned_path == plan_path


def test_detect_task_step_halts_at_a_task_the_scenario_engine_holds(tmp_path):
    """A record that names the scenario engine halts the detection, a plan standing beside it."""
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    record = plan_path.with_suffix(".json")
    record.write_text(json.dumps({"bases": ["0" * 40], "engine": "scenario"}))
    with pytest.raises(HaltError) as halt:
        _detect_task_step("02", DMS_SLUG, plan_path, prd, rv)
    first, *rest = str(halt.value).splitlines()
    assert first == "A task is held by the scenario engine"
    assert str(record) in rest
    assert any("Roll the task back to `start`" in line for line in rest)


def test_detect_task_step_sidecar_planned_1_returns_plan_review_1(tmp_path):
    """Should return ("plan_review", 1, plan_path) when sidecar step is "planned:1"."""
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": "planned:1"}))
    step, counter, returned_path = _detect_task_step(
        DMS_SEQ, DMS_SLUG, plan_path, prd, rv
    )
    assert step == "plan_review"
    assert counter == 1
    assert returned_path == plan_path


def test_detect_task_step_sidecar_implemented_1_returns_review_1(tmp_path):
    """Should return ("review", 1, plan_path) when sidecar step is "implemented:1"."""
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": "implemented:1"}))
    step, counter, returned_path = _detect_task_step(
        DMS_SEQ, DMS_SLUG, plan_path, prd, rv
    )
    assert step == "review"
    assert counter == 1
    assert returned_path == plan_path


def test_detect_task_step_sidecar_review_failed_returns_implement(tmp_path):
    """Should return ("implement", 2, plan_path) when sidecar step is "review_failed:1" and reviews/01-slug-review-1.md is present."""
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": "review_failed:1"}))
    (rv / f"{DMS_SEQ}-{DMS_SLUG}-review-1.md").write_text("review content")
    step, counter, returned_path = _detect_task_step(
        DMS_SEQ, DMS_SLUG, plan_path, prd, rv
    )
    assert step == "implement"
    assert counter == 2
    assert returned_path == plan_path


def test_detect_task_step_sidecar_plan_review_failed_returns_plan(tmp_path):
    """Should return ("plan", 3, plan_path) when sidecar step is "plan_review_failed:2" and plan-reviews/01-slug-plan-review-2.md is present."""
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": "plan_review_failed:2"}))
    (prd / f"{DMS_SEQ}-{DMS_SLUG}-plan-review-2.md").write_text("review content")
    step, counter, returned_path = _detect_task_step(
        DMS_SEQ, DMS_SLUG, plan_path, prd, rv
    )
    assert step == "plan"
    assert counter == 3
    assert returned_path == plan_path


def test_detect_task_step_sidecar_escalated_returns_escalated(tmp_path):
    """Should return ("escalated", 0, plan_path) when sidecar step is "escalated" — a
    terminal, unindexed step that never falls through to plan-review detection."""
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": "escalated"}))
    step, counter, returned_path = _detect_task_step(
        DMS_SEQ, DMS_SLUG, plan_path, prd, rv
    )
    assert step == "escalated"
    assert counter == 0
    assert returned_path == plan_path


def test_detect_task_step_sidecar_plan_reviewed_returns_implement(tmp_path):
    """Should return ("implement", 1, plan_path) when sidecar step is "plan_reviewed" and a passing plan-review file is present."""
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": "plan_reviewed"}))
    (prd / f"{DMS_SEQ}-{DMS_SLUG}-plan-review-1.md").write_text(
        "Review notes\n\nPLAN_REVIEW_PASS"
    )
    step, counter, returned_path = _detect_task_step(
        DMS_SEQ, DMS_SLUG, plan_path, prd, rv
    )
    assert step == "implement"
    assert counter == 1
    assert returned_path == plan_path


# ---------------------------------------------------------------------------
# Fall-through to plan-review detection: latest plan-review passing
# ---------------------------------------------------------------------------


def test_detect_task_step_plan_review_pass_with_stray_line_returns_implement(tmp_path):
    """Should return ("implement", 1, plan_path) when the plan-review carries PLAN_REVIEW_PASS as an exact line followed by a stray line.
    A resume that misreads a passing plan-review silently repeats finished work."""
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    (prd / f"{DMS_SEQ}-{DMS_SLUG}-plan-review-1.md").write_text(
        "Review notes\n\nPLAN_REVIEW_PASS\nstray trailing line\n"
    )
    step, counter, returned_path = _detect_task_step(
        DMS_SEQ, DMS_SLUG, plan_path, prd, rv
    )
    assert step == "implement"
    assert counter == 1
    assert returned_path == plan_path


# ---------------------------------------------------------------------------
# Resume adoption gate: a plan whose sidecar says `done` is skipped;
# the lowest-numbered of the rest is adopted.
# ---------------------------------------------------------------------------


def test_detect_task_step_done_plan_is_skipped(tmp_path):
    """A plan whose sidecar says `done` must not be adopted, even when its plan review and review passed."""
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": "done"}))
    (prd / f"{DMS_SEQ}-{DMS_SLUG}-plan-review-1.md").write_text(
        "Review notes\n\nPLAN_REVIEW_PASS"
    )
    (rv / f"{DMS_SEQ}-{DMS_SLUG}-review-1.md").write_text("Review notes\n\nREVIEW_PASS")
    fresh_seq = "02"
    fresh_plan_path = plan_path.parent / f"{fresh_seq}-{DMS_SLUG}.md"
    step, counter, returned_path = _detect_task_step(
        fresh_seq, DMS_SLUG, fresh_plan_path, prd, rv
    )
    assert (step, counter, returned_path) == ("plan", 1, fresh_plan_path)


# ---------------------------------------------------------------------------
# Attempt limits: explicit counters are checked against max_iterations
# ---------------------------------------------------------------------------


def _seed_sidecar(plan_path: Path, step: str) -> None:
    plan_path.write_text("# Plan")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": step}))


def test_detect_planned_at_bound_resumes_plan_review(tmp_path):
    prd, rv, plan_path = _dms_dirs(tmp_path)
    _seed_sidecar(plan_path, "planned:3")
    step, counter, _ = _detect_task_step(DMS_SEQ, DMS_SLUG, plan_path, prd, rv)
    assert (step, counter) == ("plan_review", 3)


# ---------------------------------------------------------------------------
# _detect_test_task_step tests
# ---------------------------------------------------------------------------

DTMS_SEQ = "01"
DTMS_SLUG = "slug"


def _dtms_dirs(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Build .ai-factory/{plans,plan-reviews,test-runs} and return (plan_reviews_dir, test_runs_dir, plan_path).

    plan_path points to plans/01-slug.md (not created — caller decides whether to write it).
    """
    plans_dir = tmp_path / ".ai-factory" / "plans"
    plan_reviews_dir = tmp_path / ".ai-factory" / "plan-reviews"
    test_runs_dir = tmp_path / ".ai-factory" / "test-runs"
    plans_dir.mkdir(parents=True)
    plan_reviews_dir.mkdir(parents=True)
    test_runs_dir.mkdir(parents=True)
    plan_path = plans_dir / f"{DTMS_SEQ}-{DTMS_SLUG}.md"
    return plan_reviews_dir, test_runs_dir, plan_path


# ---------------------------------------------------------------------------
# _detect_test_task_step — fresh start and sidecar-driven steps (no git repo needed)
# ---------------------------------------------------------------------------


def test_detect_test_task_step_sidecar_implemented_2_returns_test_run_2(tmp_path):
    """Should return ("test_run", 2, plan_path) when sidecar step is "implemented:2"."""
    prd, trd, plan_path = _dtms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": "implemented:2"}))
    step, counter, returned_path = _detect_test_task_step(
        DTMS_SEQ, DTMS_SLUG, plan_path, prd, trd
    )
    assert step == "test_run"
    assert counter == 2
    assert returned_path == plan_path


def test_detect_test_task_step_sidecar_test_run_failed_returns_implement(tmp_path):
    """Should return ("implement", 2, plan_path) when sidecar step is "test_run_failed:1" and test-runs/01-slug-test-1.txt is present."""
    prd, trd, plan_path = _dtms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": "test_run_failed:1"}))
    (trd / f"{DTMS_SEQ}-{DTMS_SLUG}-test-1.txt").write_text("test output")
    step, counter, returned_path = _detect_test_task_step(
        DTMS_SEQ, DTMS_SLUG, plan_path, prd, trd
    )
    assert step == "implement"
    assert counter == 2
    assert returned_path == plan_path


# ---------------------------------------------------------------------------
# _run_summary — what the script engine says of a run in an alert's last line
# ---------------------------------------------------------------------------


def test_run_summary_with_elapsed_and_count():
    """Should append the ' · N tasks done' suffix when run_started is set."""
    saved_started, saved_done = state.run_started, state.tasks_done
    try:
        state.run_started = time.monotonic() - 5
        state.tasks_done = 3
        result = _run_summary()
        assert result.startswith("Ran for ")
        assert result.endswith(" · 3 tasks done")
    finally:
        state.run_started, state.tasks_done = saved_started, saved_done


# ---------------------------------------------------------------------------
# cli() exception-routing tests
# ---------------------------------------------------------------------------


def _cli_config() -> OrchestratorConfig:
    return orchestrator_config(
        max_iterations=3,
        enable_phase_sessions=False,
    )


def _run_cli_with(monkeypatch, exc):
    """Patch load_common_settings/load_config/run_implement/report/argv; return the list report() calls get recorded into."""
    recorded = []

    monkeypatch.setattr(main_module, "load_common_settings", lambda project_dir, user_slug: common_settings())
    monkeypatch.setattr(main_module, "load_config", lambda project_dir, user_slug, hermes_instances: _cli_config())

    def _raise_run_implement(project_dir, config, common):
        raise exc

    monkeypatch.setattr(main_module, "run_implement", _raise_run_implement)

    def _fake_report(config, outcome, project, detail, run_summary):
        recorded.append((outcome, detail))

    monkeypatch.setattr(main_module, "report", _fake_report)
    monkeypatch.setattr(sys, "argv", ["orchestrator", "implement", "."])
    return recorded


def test_cli_pipeline_stop_error_routes_to_unconverged(monkeypatch):
    """Should record Outcome.UNCONVERGED and exit via SystemExit when run_implement raises PipelineStopError."""
    recorded = _run_cli_with(monkeypatch, PipelineStopError("boom"))
    with pytest.raises(SystemExit):
        main_module.cli()
    assert recorded[-1][0] is Outcome.UNCONVERGED


def test_cli_rate_limit_error_routes_to_halted(monkeypatch):
    """Should record Outcome.HALTED when run_implement raises RateLimitError."""
    recorded = _run_cli_with(monkeypatch, RateLimitError("boom"))
    with pytest.raises(SystemExit):
        main_module.cli()
    assert recorded[-1][0] is Outcome.HALTED


def test_cli_escalation_error_routes_to_escalated_with_no_detail(monkeypatch):
    """Should record Outcome.ESCALATED with detail=None when run_implement raises EscalationError —
    the path and model-prose excerpt the exception carries must not reach the alert."""
    recorded = _run_cli_with(monkeypatch, EscalationError("some/plan.md: a paragraph of model prose"))
    with pytest.raises(SystemExit):
        main_module.cli()
    assert recorded[-1] == (Outcome.ESCALATED, None)


def test_cli_run_stopped_error_exits_zero_and_reports_nothing(monkeypatch, capsys):
    """Should exit 0 without a report or a frame when run_implement raises RunStoppedError —
    the loop already reported the stop."""
    recorded = _run_cli_with(monkeypatch, RunStoppedError("the person stopped the run"))
    with pytest.raises(SystemExit) as caught:
        main_module.cli()
    assert caught.value.code == 0
    assert recorded == []
    assert "=" * 60 not in capsys.readouterr().out


# ---------------------------------------------------------------------------
# the Claude reader and the one comparison
# ---------------------------------------------------------------------------


def test_process_task_escalated_sidecar_raises_without_constructing_agents(tmp_path, monkeypatch):
    """Should raise EscalationError immediately, before constructing any agent
    (Planner/CodeReviewer/Implementer/PlanReviewer) and without calling mark_done/commit_task,
    when the sidecar step is "escalated" — a resumed-but-unresolved escalation must not
    silently re-run past the decision it stopped for."""
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    plan_path.with_suffix(".json").write_text(
        json.dumps({"step": "escalated", "escalation": "planner: pick A or B (01-slug.md)"})
    )

    def _fail_if_constructed(*args, **kwargs):
        raise AssertionError("agent must not be constructed for an escalated task")

    monkeypatch.setattr(pipeline_module, "Planner", _fail_if_constructed)
    monkeypatch.setattr(pipeline_module, "CodeReviewer", _fail_if_constructed)
    monkeypatch.setattr(pipeline_module, "Implementer", _fail_if_constructed)
    monkeypatch.setattr(pipeline_module, "PlanReviewer", _fail_if_constructed)

    def _fail_if_called(*args, **kwargs):
        raise AssertionError("must not be called for an escalated task")

    monkeypatch.setattr(landing_module, "mark_done", _fail_if_called)
    monkeypatch.setattr(landing_module, "commit_task", _fail_if_called)

    config = orchestrator_config(
        max_iterations=3,
        enable_phase_sessions=False,
    )

    class _TaskStub:
        slug = DMS_SLUG
        title = "Some task"
        description = "Some description"
        line_number = 0

    with pytest.raises(EscalationError, match="pick A or B"):
        process_task(tmp_path, _TaskStub(), 1, config, backend=FakeAgentBackend(), alerts=common_settings(), tree=(Repository(directory=tmp_path, folder=None),))


def test_process_task_records_done_after_mark_and_before_commit(tmp_path, monkeypatch):
    """The sidecar reads `done` once the roadmap is marked and before the commit runs."""
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": "implemented:1"}))
    (prd / f"{DMS_SEQ}-{DMS_SLUG}-plan-review-1.md").write_text(
        "Review notes\n\nPLAN_REVIEW_PASS"
    )

    class _RoleStub:
        def __init__(self, *args, **kwargs):
            self.session_id = None

        def verify(self, plan_path, out_path, prev_out_path, implementer_answer_path, iteration_states):
            return True

    class _ImplementerStub:
        def __init__(self, *args, **kwargs):
            self.session_id = None

    monkeypatch.setattr(pipeline_module, "Planner", _RoleStub)
    monkeypatch.setattr(pipeline_module, "CodeReviewer", _RoleStub)
    monkeypatch.setattr(pipeline_module, "Implementer", _ImplementerStub)

    recorded: list[str | None] = []

    def _record(*args, **kwargs):
        recorded.append(_read_sessions(plan_path).get("step"))

    monkeypatch.setattr(landing_module, "mark_done", _record)
    monkeypatch.setattr(landing_module, "commit_task", _record)
    monkeypatch.setattr(pipeline_module.state, "tasks_done", 0)

    config = orchestrator_config(
        max_iterations=3,
        enable_phase_sessions=False,
    )

    class _TaskStub:
        slug = DMS_SLUG
        title = "Some task"
        description = "Some description"
        line_number = 0

    process_task(tmp_path, _TaskStub(), 1, config, backend=FakeAgentBackend(), alerts=common_settings(), tree=(Repository(directory=tmp_path, folder=None),))

    assert recorded == ["implemented:1", "done"]


# ---------------------------------------------------------------------------
# _resolve_run_roadmap_relpath: the named file's existence
# ---------------------------------------------------------------------------


def _write_named_roadmap(project, slug, first_line="> Owner: alice@example.com"):
    path = project / ".ai-factory" / "roadmaps" / f"{slug}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{first_line}\n\n- [ ] **Task** — one\n")
    return path


# ---------------------------------------------------------------------------
# _tests_sibling: derive the test-roadmap sibling from the roadmap in play
# ---------------------------------------------------------------------------


def test_tests_sibling_named_roadmap_uses_suffix():
    """Should map a named roadmap to its '-tests' suffixed sibling in the same directory."""
    assert _tests_sibling("roadmaps/john-doe.md") == "roadmaps/john-doe-tests.md"


# ---------------------------------------------------------------------------
# _artifact_subdir: key artifact dirs by the roadmap file's stem; default pair stays flat
# ---------------------------------------------------------------------------


def test_artifact_subdir_default_roadmap_is_flat():
    """Should return None for the default 'ROADMAP.md' (byte-stable flat layout)."""
    assert _artifact_subdir("ROADMAP.md") is None


def test_artifact_subdir_named_roadmap_uses_stem():
    """Should key a named roadmap's artifacts by its stem."""
    assert _artifact_subdir("roadmaps/john-doe.md") == "john-doe"


# ---------------------------------------------------------------------------
# _roadmap_relpath: a declared roadmap's name maps to its file
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name, relpath",
    [
        ("ROADMAP", "ROADMAP.md"),
        ("alice", "roadmaps/alice.md"),
    ],
)
def test_roadmap_relpath_maps_a_declared_name_to_its_file(name, relpath):
    """The default pair keeps its flat file; any other name is a roadmap under
    roadmaps/, a named test roadmap's slug among them."""
    assert _roadmap_relpath(name) == relpath


# ---------------------------------------------------------------------------
# process_task with the real roles and a fake backend
# ---------------------------------------------------------------------------


class _TaskStub:
    slug = DMS_SLUG
    title = "Some task"
    description = "Some description"
    line_number = 0


def _flow_config() -> OrchestratorConfig:
    return orchestrator_config(
        max_iterations=3,
        enable_phase_sessions=False,
    )


def _neutralize_side_effects(monkeypatch):
    """Replace the roadmap mark, the commit and the report; the in-loop
    `git add -A` runs in the project's real repository."""
    monkeypatch.setattr(landing_module, "mark_done", lambda *a, **k: None)
    monkeypatch.setattr(landing_module, "commit_task", lambda *a, **k: None)
    monkeypatch.setattr(pipeline_module, "report", lambda *a, **k: None)
    monkeypatch.setattr(pipeline_module.state, "tasks_done", 0)


def _seed_review_failed(tmp_path: Path, sidecar: dict) -> tuple[Path, Path]:
    """Seed a task resumed after a failed review; return (plan_path, review_2_path)."""
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    plan_path.with_suffix(".json").write_text(json.dumps(sidecar))
    (rv / f"{DMS_SEQ}-{DMS_SLUG}-review-1.md").write_text("Findings, no pass")
    (prd / f"{DMS_SEQ}-{DMS_SLUG}-plan-review-1.md").write_text("Fine\n\nPLAN_REVIEW_PASS")
    return plan_path, rv / f"{DMS_SEQ}-{DMS_SLUG}-review-2.md"


def _review_writing_backend(review_2: Path) -> FakeAgentBackend:
    def _write(call):
        if call.role is AgentRole.CODE_REVIEWER and "Review the CODE CHANGES" in call.prompt:
            return "All good\n\nREVIEW_PASS"

    return FakeAgentBackend(on_call=_write)


def test_process_task_restores_saved_sessions_from_disk(tmp_path, monkeypatch):
    """The implementer and the code reviewer each resume their own saved session; the
    planner's identity is never the reviewer's."""
    plan_path, review_2 = _seed_review_failed(
        tmp_path, {"planner": "saved-planner", "implementer": "saved-impl",
                   "code-reviewer": "saved-reviewer", "step": "review_failed:1"}
    )
    _neutralize_side_effects(monkeypatch)
    backend = _review_writing_backend(review_2)

    process_task(tmp_path, _TaskStub(), 1, _flow_config(), phase_session_id="phase-sid", backend=backend, alerts=common_settings(), tree=(Repository(directory=tmp_path, folder=None),))

    impl_call, review_call = backend.calls
    assert impl_call.role is AgentRole.IMPLEMENTER
    assert impl_call.session_id == "saved-impl"
    assert "Apply the fixes of the review below." in impl_call.prompt
    assert "## Review\n\nFindings, no pass" in impl_call.prompt
    assert str(review_2.with_name(f"{DMS_SEQ}-{DMS_SLUG}-review-1.md")) not in impl_call.prompt
    assert _load_prompt("implementer") in impl_call.instructions
    assert load_shared_prompt("escalation") in impl_call.instructions
    assert load_shared_prompt("execution") not in impl_call.instructions
    assert review_call.role is AgentRole.CODE_REVIEWER
    assert review_call.session_id == "saved-reviewer"
    assert _load_prompt("reviewer") in review_call.instructions
    assert load_shared_prompt("escalation") in review_call.instructions
    sessions = _read_sessions(plan_path)
    assert sessions["step"] == "done"
    assert sessions["planner"] == "saved-planner"
    assert sessions["code-reviewer"] == backend.returned[1]
    assert sessions["implementer"] == backend.returned[0]


def test_process_task_counts_the_task_it_landed_in_its_alert(tmp_path, monkeypatch):
    """The alert of a landed task ends in the run's count with that task in it."""
    _, review_2 = _seed_review_failed(
        tmp_path, {"planner": "saved-planner", "implementer": "saved-impl",
                   "code-reviewer": "saved-reviewer", "step": "review_failed:1"}
    )
    _neutralize_side_effects(monkeypatch)
    texts = []
    monkeypatch.setattr(pipeline_module, "report", lambda alerts, *said: texts.append(compose(*said)))
    monkeypatch.setattr(pipeline_module, "_run_elapsed", lambda: "41m 10s")

    process_task(tmp_path, _TaskStub(), 1, _flow_config(), backend=_review_writing_backend(review_2), alerts=common_settings(), tree=(Repository(directory=tmp_path, folder=None),))

    assert texts == [f"Completed: {tmp_path.name}\nSome task\nRan for 41m 10s · 1 tasks done"]


def test_process_task_phase_session_never_reaches_the_code_reviewer(tmp_path, monkeypatch):
    """Without a saved planner the phase identity reaches no role that runs here, and the
    code reviewer opens a session of its own."""
    plan_path, review_2 = _seed_review_failed(
        tmp_path, {"implementer": "saved-impl", "step": "review_failed:1"}
    )
    _neutralize_side_effects(monkeypatch)
    backend = _review_writing_backend(review_2)

    process_task(tmp_path, _TaskStub(), 1, _flow_config(), phase_session_id="phase-sid", backend=backend, alerts=common_settings(), tree=(Repository(directory=tmp_path, folder=None),))

    impl_call, review_call = backend.calls
    assert impl_call.session_id == "saved-impl"
    assert review_call.session_id is None


def test_process_task_test_mode_verifies_by_shell_not_backend(tmp_path, monkeypatch):
    """Test mode makes exactly the planning, plan-review and implement backend calls; the test run is shell."""
    _neutralize_side_effects(monkeypatch)
    _flow_repo(tmp_path)

    def _write(call):
        if call.role is AgentRole.PLANNER:
            return "# Plan\n\n## Test Command\n`true`\n"
        elif call.role is AgentRole.PLAN_REVIEWER:
            return "Fine\n\nPLAN_REVIEW_PASS"

    backend = FakeAgentBackend(on_call=_write)

    process_task(tmp_path, _TaskStub(), 1, _flow_config(), TEST_MODE, backend=backend, alerts=common_settings(), tree=(Repository(directory=tmp_path, folder=None),))

    assert [c.role for c in backend.calls] == [
        AgentRole.PLANNER, AgentRole.PLAN_REVIEWER, AgentRole.IMPLEMENTER,
    ]
    assert _load_prompt("test-planner") in backend.calls[0].instructions
    test_run = _artifact_dir(tmp_path, TEST_MODE, "test-runs") / f"{DMS_SEQ}-{DMS_SLUG}-test-1.txt"
    assert test_run.read_text().rstrip().endswith("TEST_PASS")


def test_process_task_runs_each_role_on_its_own_runtime_and_records_the_split(tmp_path, monkeypatch):
    """A run whose roles take two runtimes reaches each role through its own backend and
    the sidecar records each role's runtime, the code reviewer on the runtime roles names."""
    _neutralize_side_effects(monkeypatch)

    def claude_call(call):
        if call.role is AgentRole.PLAN_REVIEWER:
            return "Fine\n\nPLAN_REVIEW_PASS"
        return "# Plan"

    def codex_call(call):
        if call.role is AgentRole.CODE_REVIEWER:
            return "All good\n\nREVIEW_PASS"
        return None

    roles = {"implementer": {"runtime": "codex"}, "code_reviewer": {"runtime": "codex"}}
    claude_backend = FakeAgentBackend(on_call=claude_call)
    codex_backend = FakeAgentBackend(on_call=codex_call, sid="codex-sid")
    routed = RoleRoutedBackend(
        {"claude": claude_backend, "codex": codex_backend},
        role_runtimes("claude", roles),
    )
    config = dataclasses.replace(_flow_config(), roles=roles)
    prd, rv, plan_path = _dms_dirs(tmp_path)

    process_task(tmp_path, _TaskStub(), 1, config, backend=routed, alerts=common_settings(), tree=(Repository(directory=tmp_path, folder=None),))

    assert [call.role for call in claude_backend.calls] == [AgentRole.PLANNER, AgentRole.PLAN_REVIEWER]
    assert [call.role for call in codex_backend.calls] == [AgentRole.IMPLEMENTER, AgentRole.CODE_REVIEWER]
    record = _read_sessions(plan_path)
    assert record["step"] == "done"
    assert record["runtime"] == role_runtimes("claude", roles)
    assert record["implementer"] == "codex-sid"
    assert record["code-reviewer"] == "codex-sid"
    assert record["planner"].startswith("planner-sid-")


def _write_loop_roadmaps(project_dir, content=""):
    factory_dir = project_dir / ".ai-factory"
    factory_dir.mkdir(exist_ok=True)
    for name in ("ROADMAP.md", "ROADMAP_TESTS.md"):
        (factory_dir / name).write_text(content)


def _unexpected_runtime(*args, **kwargs):
    pytest.fail("Unselected runtime was reached")


def _hold_usage_watcher(monkeypatch, registered=None, prefix=""):
    """Put a recording fake in the run's watcher slot and return the list its registrations land in."""
    registered = [] if registered is None else registered
    monkeypatch.setattr(state, "usage_watcher", FakeUsageWatcher(registered, prefix))
    return registered


# ---------------------------------------------------------------------------
# The loops' verify kinds and the run's printed choices
# ---------------------------------------------------------------------------


def _capture_loop_assembly(monkeypatch, project_dir):
    """Capture the loop's mode, the config it hands on and the runtimes the assembly registers."""
    captured = {"registered": _hold_usage_watcher(monkeypatch)}
    monkeypatch.setattr(main_module, "ClaudeAgentBackend", lambda agents, tell_limits: FakeAgentBackend())
    monkeypatch.setattr(main_module, "CodexAgentBackend", lambda agents=None: FakeAgentBackend())
    monkeypatch.setattr(
        main_module, "_run_dynamic_loop",
        lambda project_dir, roadmap_path, config, process_fn, *, mode, **k:
        captured.update(mode=mode, config=config),
    )
    _write_loop_roadmaps(project_dir)
    return captured


def test_implement_loop_assembles_the_spec_layer_and_two_roles_under_planning_off(tmp_path, monkeypatch):
    """The mode's factory builds SpecLayer, its roles are the implementer and the code
    reviewer, and the loop runs on a copy of the configuration whose budget is 0."""
    captured = _capture_loop_assembly(monkeypatch, tmp_path)
    config = dataclasses.replace(_flow_config(), planning=False, plan_review_iterations=5)

    main_module._implement_loop(tmp_path, config, common_settings())

    planner = captured["mode"].make_planner(tmp_path, FakeAgentBackend(), "planner")
    assert isinstance(planner, SpecLayer)
    assert captured["mode"].roles == (AgentRole.IMPLEMENTER, AgentRole.CODE_REVIEWER)
    assert captured["config"].planning is False
    assert captured["config"].plan_review_iterations == 0
    assert config.plan_review_iterations == 5  # the caller's configuration is untouched


def test_implement_loop_keeps_the_planner_and_all_four_roles_with_planning_on(tmp_path, monkeypatch):
    """With planning true nothing differs: the factory builds the Planner, all four
    roles stand, and the configuration passes through as it is."""
    captured = _capture_loop_assembly(monkeypatch, tmp_path)
    config = dataclasses.replace(_flow_config(), plan_review_iterations=5)

    main_module._implement_loop(tmp_path, config, common_settings())

    planner = captured["mode"].make_planner(tmp_path, FakeAgentBackend(), "planner")
    assert isinstance(planner, Planner)
    assert captured["mode"].roles == tuple(AgentRole)
    assert captured["config"] is config


# ---------------------------------------------------------------------------
# the slug that names the person's run settings file
# ---------------------------------------------------------------------------


def _git_project(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    git_in(project, "init", "-q", "-b", "main", ".")
    git_in(project, "config", "user.email", "alice@example.com")
    git_in(project, "config", "user.name", "Alice")
    return project


@pytest.mark.parametrize("directory", ["run-settings", "scenario-settings"])
def test_settings_slug_derives_the_slug_where_either_settings_directory_exists(tmp_path, directory):
    """Where .ai-factory/run-settings/ or .ai-factory/scenario-settings/ exists the slug comes from the project's git identity."""
    project = _git_project(tmp_path)
    (project / ".ai-factory" / directory).mkdir(parents=True)

    assert main_module._settings_slug(project) == "alice"


@pytest.mark.parametrize("directory", ["run-settings", "scenario-settings"])
def test_cli_hands_load_config_the_derived_slug(monkeypatch, tmp_path, directory):
    """cli derives the slug where either settings directory exists and hands it to load_config."""
    project = tmp_path / "project"
    project.mkdir()
    (project / ".ai-factory" / directory).mkdir(parents=True)
    recorded = []
    recorded_common = []

    def _load_config(project_dir, user_slug, hermes_instances):
        recorded.append(user_slug)
        return _cli_config()

    def _load_common_settings(project_dir, user_slug):
        recorded_common.append(user_slug)
        return common_settings()

    monkeypatch.setattr(main_module, "user_slug", lambda project_dir: "alice")
    monkeypatch.setattr(main_module, "load_common_settings", _load_common_settings)
    monkeypatch.setattr(main_module, "load_config", _load_config)
    monkeypatch.setattr(main_module, "run_implement", lambda project_dir, config, common: None)
    monkeypatch.setattr(main_module, "report", lambda *a, **k: None)
    monkeypatch.setattr(sys, "argv", ["orchestrator", "implement", str(project)])

    main_module.cli()

    assert recorded == ["alice"]
    assert recorded_common == ["alice"]


def test_cli_writes_a_run_s_line_out_when_it_is_printed(monkeypatch, tmp_path):
    """A line a run prints into a file is in that file before the run goes on."""
    project = tmp_path / "project"
    project.mkdir()
    log = tmp_path / "run.log"
    found = []

    def _run_implement(project_dir, config, common):
        print("a line of the run")
        found.append(log.read_text(encoding="utf-8"))

    monkeypatch.setattr(main_module, "load_common_settings", lambda project_dir, user_slug: common_settings())
    monkeypatch.setattr(main_module, "load_config", lambda project_dir, user_slug, hermes_instances: _cli_config())
    monkeypatch.setattr(main_module, "run_implement", _run_implement)
    monkeypatch.setattr(main_module, "report", lambda *a, **k: None)
    monkeypatch.setattr(sys, "argv", ["orchestrator", "implement", str(project)])

    with open(log, "w", encoding="utf-8") as stream:
        with monkeypatch.context() as patched:
            patched.setattr(sys, "stdout", stream)
            main_module.cli()

    assert found == ["a line of the run\n"]


def test_make_runtime_builds_each_taken_runtime_and_registers_each_once(tmp_path, monkeypatch, capsys):
    """A roles object that splits the run's roles over two runtimes builds one backend
    per runtime, prints each role with its runtime, and registers `claude` and `codex`
    with the usage watcher once each, in role order; a runtime no role takes is built
    and registered by no one. Claude's backend is handed the `told` of the run's watcher."""
    constructed = []
    handed = []
    claude_backend, codex_backend = FakeAgentBackend(), FakeAgentBackend()
    registered = _hold_usage_watcher(monkeypatch)

    def claude_factory(agents, tell_limits):
        constructed.append(("claude", agents))
        handed.append(tell_limits)
        return claude_backend

    def codex_factory(agents=None):
        constructed.append(("codex", agents))
        return codex_backend

    monkeypatch.setattr(main_module, "ClaudeAgentBackend", claude_factory)
    monkeypatch.setattr(main_module, "CodexAgentBackend", codex_factory)
    config = dataclasses.replace(
        _flow_config(),
        roles={"implementer": {"runtime": "codex"}, "code_reviewer": {"runtime": "codex"}},
    )

    backend = main_module._make_runtime(config, common_settings(), tmp_path, tuple(AgentRole))

    assert constructed == [("claude", config.claude_agents), ("codex", config.codex_agents)]
    assert handed == [state.usage_watcher.told]
    assert registered == ["claude", "codex"]
    assert capsys.readouterr().out == (
        "Agent runtime: claude\n"
        "  planner: claude fake-planner (fake-effort)\n"
        "  plan_reviewer: claude fake-plan_reviewer (fake-effort)\n"
        "  implementer: codex fake-implementer (fake-effort)\n"
        "  code_reviewer: codex fake-code_reviewer (fake-effort)\n"
    )
    backend.run(exchange="plans/01-slug", role=AgentRole.PLANNER, prompt="p", cwd="c", instructions="i")
    backend.run(exchange="plans/01-slug", role=AgentRole.IMPLEMENTER, prompt="p", cwd="c", instructions="i")
    assert [call.role for call in claude_backend.calls] == [AgentRole.PLANNER]
    assert [call.role for call in codex_backend.calls] == [AgentRole.IMPLEMENTER]


def test_make_runtime_builds_one_hermes_backend_per_named_instance_and_prints_his_roles(
    tmp_path, monkeypatch, capsys,
):
    """A role on Hermes gets one backend per named instance, the line `  <role>: hermes
    <instance>`, no registration of his own with the usage watcher, and dispatch to his
    backend: the only registration is the `claude` of the Claude roles."""
    constructed = []
    local = FakeAgentBackend()
    registered = _hold_usage_watcher(monkeypatch)

    def claude_factory(agents, tell_limits):
        constructed.append(("claude", agents))
        return local

    def hermes_factory(server, port, key_file):
        constructed.append(("hermes", server, port, key_file))
        return FakeAgentBackend(sid=f"{server}:{port}")

    monkeypatch.setattr(main_module, "ClaudeAgentBackend", claude_factory)
    monkeypatch.setattr(main_module, "HermesAgentBackend", hermes_factory)
    monkeypatch.setattr(main_module, "CodexAgentBackend", _unexpected_runtime)
    instances = {
        "main": {"server": "127.0.0.1", "port": 8801, "key_file": "/stand/keys/main"},
        "second": {"server": "127.0.0.1", "port": 8802, "key_file": "/stand/keys/second"},
    }
    common = common_settings(hermes_instances=instances)
    config = dataclasses.replace(
        _flow_config(),
        roles={
            "planner": {"runtime": "hermes", "instance": "main"},
            "code_reviewer": {"runtime": "hermes", "instance": "second"},
        },
    )

    backend = main_module._make_runtime(config, common, tmp_path, tuple(AgentRole))

    assert constructed == [  # one backend per distinct key, in the roles' order
        ("hermes", "127.0.0.1", 8801, "/stand/keys/main"),
        ("claude", config.claude_agents),
        ("hermes", "127.0.0.1", 8802, "/stand/keys/second"),
    ]
    assert registered == ["claude"]
    assert capsys.readouterr().out == (
        "Agent runtime: claude\n"
        "  planner: hermes main\n"
        "  plan_reviewer: claude fake-plan_reviewer (fake-effort)\n"
        "  implementer: claude fake-implementer (fake-effort)\n"
        "  code_reviewer: hermes second\n"
    )
    assert backend.role_settings == {
        role: local.role_settings[role]
        for role in (AgentRole.PLAN_REVIEWER, AgentRole.IMPLEMENTER)
    }
    text, session = backend.run(exchange="plans/01-slug", role=AgentRole.PLANNER, prompt="p", cwd="c", instructions="i")
    assert session == "127.0.0.1:8801"


# ---------------------------------------------------------------------------
# Resume attempt limits through process_task
# ---------------------------------------------------------------------------


def _failing_plan_reviews(prd: Path, numbers) -> None:
    for n in numbers:
        (prd / f"{DMS_SEQ}-{DMS_SLUG}-plan-review-{n}.md").write_text("Findings, no pass")


def _passing_backend(plan_review_passes: bool = True, code_review_passes: bool = True) -> FakeAgentBackend:
    """Answer the plan reviewer; write each other assigned artifact: plans as text,
    reviews with or without the PASS signal."""

    def _write(call):
        if call.role is AgentRole.IMPLEMENTER:
            return None
        if call.role is AgentRole.PLAN_REVIEWER:
            return "Fine\n\nPLAN_REVIEW_PASS" if plan_review_passes else "Findings, no pass"
        if call.role is AgentRole.CODE_REVIEWER:
            return "All good\n\nREVIEW_PASS" if code_review_passes else "Findings, no pass"
        return "# Plan\n\n## Test Command\n`false`\n"

    return FakeAgentBackend(on_call=_write)


def test_process_task_planned_at_bound_runs_plan_review_at_that_attempt(tmp_path, monkeypatch):
    _neutralize_side_effects(monkeypatch)
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": "planned:3"}))
    backend = _passing_backend()

    process_task(tmp_path, _TaskStub(), 1, _flow_config(), backend=backend, alerts=common_settings(), tree=(Repository(directory=tmp_path, folder=None),))

    first = backend.calls[0]
    assert first.role is AgentRole.PLAN_REVIEWER
    assert (prd / f"{DMS_SEQ}-{DMS_SLUG}-plan-review-3.md").read_text() == "Fine\n\nPLAN_REVIEW_PASS"


def test_process_task_plan_review_failed_in_budget_revises_then_reviews_next_attempt(tmp_path, monkeypatch):
    _neutralize_side_effects(monkeypatch)
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": "plan_review_failed:2"}))
    _failing_plan_reviews(prd, (1, 2))
    backend = _passing_backend()

    process_task(tmp_path, _TaskStub(), 1, _flow_config(), backend=backend, alerts=common_settings(), tree=(Repository(directory=tmp_path, folder=None),))

    revision, review = backend.calls[0], backend.calls[1]
    assert revision.role is AgentRole.PLANNER
    assert "## Plan review" in revision.prompt
    assert review.role is AgentRole.PLAN_REVIEWER
    assert (prd / f"{DMS_SEQ}-{DMS_SLUG}-plan-review-3.md").read_text() == "Fine\n\nPLAN_REVIEW_PASS"


def test_process_task_live_plan_review_exhaustion_is_a_work_failure(tmp_path, monkeypatch):
    _flow_repo(tmp_path)
    _neutralize_side_effects(monkeypatch)
    backend = _passing_backend(plan_review_passes=False)

    with pytest.raises(PipelineStopError):
        process_task(tmp_path, _TaskStub(), 1, _flow_config(), backend=backend, alerts=common_settings(), tree=(Repository(directory=tmp_path, folder=None),))

    assert [c.role for c in backend.calls] == [
        AgentRole.PLANNER, AgentRole.PLAN_REVIEWER,
        AgentRole.PLANNER, AgentRole.PLAN_REVIEWER,
        AgentRole.PLANNER, AgentRole.PLAN_REVIEWER,
    ]


def test_process_task_live_code_review_exhaustion_is_a_work_failure(tmp_path, monkeypatch):
    _neutralize_side_effects(monkeypatch)
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": "plan_reviewed"}))
    (prd / f"{DMS_SEQ}-{DMS_SLUG}-plan-review-1.md").write_text("Fine\n\nPLAN_REVIEW_PASS")
    backend = _passing_backend(code_review_passes=False)

    with pytest.raises(PipelineStopError):
        process_task(tmp_path, _TaskStub(), 1, _flow_config(), backend=backend, alerts=common_settings(), tree=(Repository(directory=tmp_path, folder=None),))

    assert _read_sessions(plan_path)["step"] == "review_failed:3"
    implementer_calls = [c for c in backend.calls if c.role is AgentRole.IMPLEMENTER]
    assert "## Review\n\nFindings, no pass" in implementer_calls[1].prompt
    assert "## Review\n\nFindings, no pass" in implementer_calls[2].prompt
    for n in (1, 2, 3):
        assert (rv / f"{DMS_SEQ}-{DMS_SLUG}-implementer-{n}.md").read_text() == "fake output"


# ---------------------------------------------------------------------------
# The plan-review budget bounds the flow and resume
# ---------------------------------------------------------------------------


def test_process_task_budget_zero_goes_from_planner_to_implementer_without_plan_review(tmp_path, monkeypatch):
    """At a budget of 0 the planner's plan goes straight to the implementer: no review call, no plan-review file."""
    _neutralize_side_effects(monkeypatch)
    prd, rv, plan_path = _dms_dirs(tmp_path)
    backend = _passing_backend()
    config = _flow_config()
    config.plan_review_iterations = 0

    process_task(tmp_path, _TaskStub(), 1, config, backend=backend, alerts=common_settings(), tree=(Repository(directory=tmp_path, folder=None),))

    assert [c.role for c in backend.calls] == [
        AgentRole.PLANNER, AgentRole.IMPLEMENTER, AgentRole.CODE_REVIEWER,
    ]
    assert list(prd.glob(f"{DMS_SEQ}-{DMS_SLUG}-plan-review-*.md")) == []
    assert _read_sessions(plan_path)["step"] == "done"


@pytest.mark.parametrize("plan_review_iterations", [1])
def test_process_task_failing_reviews_keep_the_implement_cycle_at_max_iterations(
    tmp_path, monkeypatch, plan_review_iterations,
):
    """A non-zero plan-review budget never cuts the implement and verify cycle."""
    _neutralize_side_effects(monkeypatch)
    _flow_repo(tmp_path)
    backend = _passing_backend(code_review_passes=False)
    config = _flow_config()
    config.plan_review_iterations = plan_review_iterations

    with pytest.raises(PipelineStopError):
        process_task(tmp_path, _TaskStub(), 1, config, backend=backend, alerts=common_settings(), tree=(Repository(directory=tmp_path, folder=None),))

    assert [c.role for c in backend.calls].count(AgentRole.IMPLEMENTER) == config.max_iterations


def test_detect_exact_slug_ignores_broad_suffix_and_temp_decoys(tmp_path):
    prd, rv, plan = _dms_dirs(tmp_path)
    (plan.parent / f"1-other-{DMS_SLUG}.md").write_text("# Decoy")
    (plan.parent / f"2-{DMS_SLUG}.json.tmp").write_text("broken")
    assert _detect_task_step("01", DMS_SLUG, plan, prd, rv) == ("plan", 1, plan)


@pytest.mark.parametrize("pending", ["planning:02"])
@pytest.mark.parametrize("has_plan", [False, True])
def test_detect_tagged_pending_is_authoritative(tmp_path, pending, has_plan):
    prd, rv, plan = _dms_dirs(tmp_path)
    if has_plan:
        plan.write_text("# Plausible plan")
    plan.with_suffix(".json").write_text(json.dumps({"runtime": "codex", "step": pending}))
    (prd / f"{DMS_SEQ}-{DMS_SLUG}-plan-review-1.md").write_text("PLAN_REVIEW_PASS")
    result = _detect_step("02", DMS_SLUG, plan, prd, rv, REVIEW_VERIFY, max_iterations=3, runtimes=role_runtimes("codex"), plan_review_iterations=3)
    assert result == ("plan", int(pending.split(":")[1]), plan)


CODEX_UNAVAILABLE = "  [usage check: Codex quota precheck unavailable; continuing without quota protection]"


def _quota_window(percentage, duration):
    return {"usedPercent": percentage, "windowDurationMins": duration}


def _read_snapshot(snapshot, tmp_path, monkeypatch):
    """Read the snapshot through the Codex reader and return its readings."""
    calls = []
    monkeypatch.setattr(usage_module, "_read_rate_limits", lambda cwd: calls.append(cwd) or snapshot)
    readings = read_codex_usage(common_settings(), tmp_path)
    assert calls == [str(tmp_path)]
    return readings


def test_codex_authoritative_bucket_wins_over_legacy_and_other_limits(tmp_path, monkeypatch, capsys):
    snapshot = {
        "rateLimitsByLimitId": {
            "codex": {"limitId": "codex", "primary": _quota_window(12, 300)},
            "codex_other": {"primary": _quota_window(99, 10080)},
        },
        "rateLimits": {"primary": _quota_window(99, 300)},
    }
    assert _read_snapshot(snapshot, tmp_path, monkeypatch) == [Reading("five-hour", 12, 90.0)]
    assert capsys.readouterr().out == "  [Codex usage: five-hour 12%]\n"


@pytest.mark.parametrize("primary,secondary,is_reached,expected", [
    (_quota_window(95, 10080), None, True, "weekly 95%"),
    (_quota_window(93, 10080), _quota_window(90, 300), True, "five-hour 90%"),
    (_quota_window(100.5, 10080), None, True, "weekly 100%"),
    (_quota_window(89.999, 300), None, False, "five-hour 90%"),
])
def test_codex_duration_and_unrounded_threshold_decisions(tmp_path, monkeypatch, capsys, primary, secondary, is_reached, expected):
    snapshot = {"rateLimits": {"primary": primary, "secondary": secondary}}
    readings = _read_snapshot(snapshot, tmp_path, monkeypatch)
    assert (reached(readings) is not None) == is_reached
    output = capsys.readouterr().out
    assert expected in output
    assert CODEX_UNAVAILABLE not in output
    if secondary is None:
        assert ("weekly" in output) != ("five-hour" in output)


@pytest.mark.parametrize("invalid", [
    None, _quota_window("99", 300), _quota_window(float("nan"), 300),
    _quota_window(99, "300"), _quota_window(99, 0), _quota_window(99, 60),
])
@pytest.mark.parametrize("valid_slot", ["primary", "secondary"])
def test_codex_bad_sibling_never_hides_supported_breach(tmp_path, monkeypatch, capsys, invalid, valid_slot):
    other_slot = "secondary" if valid_slot == "primary" else "primary"
    snapshot = {"rateLimits": {valid_slot: _quota_window(95, 10080), other_slot: invalid}}
    assert reached(_read_snapshot(snapshot, tmp_path, monkeypatch)) == Reading("weekly", 95, 95.0)
    assert capsys.readouterr().out == "  [Codex usage: weekly 95%]\n"


@pytest.mark.parametrize("output,is_reached,expected", [
    ("Current session: 90%", True, "session 90%"),
    ("Current session: 89.999%", False, "session 90%"),
    ("Current session: 2%\\nCurrent week (all models): 95%", True, "week 95%"),
])
def test_claude_independent_unrounded_thresholds(monkeypatch, capsys, output, is_reached, expected):
    monkeypatch.setattr(usage_module, "_run_usage_probe", lambda: output)
    assert (reached(read_claude_usage(common_settings())) is not None) == is_reached
    log = capsys.readouterr().out
    assert expected in log


# ---------------------------------------------------------------------------
# Correlated terminal completion proof
# ---------------------------------------------------------------------------

COMPLETION_ID = "abcdef01-2345-4678-9abc-def012345678"


@pytest.fixture
def completion_env(tmp_path, monkeypatch):
    import signal

    project = tmp_path / "target"
    project.mkdir()
    subprocess.run(["git", "init", "-q", str(project)], check=True, capture_output=True)
    events, reports = [], []
    env = SimpleNamespace(
        project=project, proof=tmp_path / "completion.json", events=events,
        reports=reports, config=dataclasses.replace(_flow_config(), roadmap_path="ROADMAP.md"),
        process=None, scenario_settings=scenario_settings(),
    )
    for name, value in (
        ("queue_exhausted", False), ("stop_requested", False), ("run_started", None),
        ("tasks_done", 0), ("config", None), ("project_dir", None), ("sigint_presses", 0),
        ("usage_watcher", None), ("run_line", None),
    ):
        monkeypatch.setattr(state, name, value)
    old_handler = signal.getsignal(signal.SIGINT)

    def without_sleep_prevention(fn, *args, **kwargs):
        fn(*args, **kwargs)
        return "offline elapsed"

    def constructor(agents=None, tell_limits=None):
        events.append("constructor")
        return FakeAgentBackend()

    def process(project_dir, task, index, config, mode, **kwargs):
        events.append("process")
        assert config is env.config
        if env.process is not None:
            return env.process(project_dir, task, mode)
        print("FAIL: diagnostic text has no completion authority")
        mark_done(project_dir / ".ai-factory" / mode.roadmap_relpath, task)

    monkeypatch.setattr(main_module, "_with_caffeinate", without_sleep_prevention)
    monkeypatch.setattr(main_module, "load_common_settings", lambda project_dir, user_slug: common_settings())
    monkeypatch.setattr(main_module, "load_config", lambda project_dir, user_slug, hermes_instances: env.config)
    monkeypatch.setattr(
        main_module, "load_scenario_settings",
        lambda project_dir, user_slug, hermes_instances: env.scenario_settings,
    )
    monkeypatch.setattr(main_module, "ClaudeAgentBackend", constructor)
    monkeypatch.setattr(main_module, "CodexAgentBackend", constructor)
    monkeypatch.setattr(main_module, "UsageWatcher", fake_usage_watcher_class(events, "register:"))
    monkeypatch.setattr(claude_module, "resolve_claude", _unexpected_runtime)
    monkeypatch.setattr(codex_module, "_resolve_codex", _unexpected_runtime)
    monkeypatch.setattr(usage_module, "_run_usage_probe", _unexpected_runtime)
    monkeypatch.setattr(usage_module, "_read_rate_limits", _unexpected_runtime)
    monkeypatch.setattr(main_module, "process_task", process)
    monkeypatch.setattr(pipeline_module, "report", lambda c, outcome, *a: reports.append(outcome))
    monkeypatch.setattr(main_module, "report", lambda c, outcome, *a: reports.append(outcome))
    try:
        yield env
    finally:
        signal.signal(signal.SIGINT, old_handler)


def _completion_roadmap(env, mode="implement", named=False, content=""):
    relpath = "roadmaps/developer.md" if named else "ROADMAP.md"
    env.config = dataclasses.replace(env.config, roadmap_path=relpath)
    if mode == "test":
        relpath = _tests_sibling(relpath)
    path = env.project / ".ai-factory" / relpath
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    return path


def _completion_cli(env, monkeypatch, mode="implement", proof=None, lock_fds=()):
    argv = [
        "orchestrator", mode, str(env.project),
        "--completion-file", str(proof or env.proof), "--invocation-id", COMPLETION_ID,
    ]
    for descriptor in lock_fds:
        argv += ["--lock-fd", str(descriptor)]
    monkeypatch.setattr(sys, "argv", argv)
    return main_module.cli()


def _assert_completion(env, outcome, proof=None):
    path = proof or env.proof
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "invocation_id": COMPLETION_ID, "outcome": outcome,
    }
    assert not path.with_name(path.name + ".tmp").exists()


@pytest.mark.parametrize("mode", ["implement", "test"])
@pytest.mark.parametrize("named", [False, True])
@pytest.mark.parametrize("queue", ["completed", "pending", "breakpoint"])
def test_cli_real_effective_queue_proves_exhaustion(completion_env, monkeypatch, capsys, mode, named, queue):
    env = completion_env
    content = "" if queue == "empty" else "- [x] **Finished** — already complete\n" if queue == "completed" else "- [ ] **First** — finish first\n"
    if queue == "pending":
        content += "- [ ] **Second** — finish second\n"
    if queue == "breakpoint":
        content += "---STOP---\n- [ ] **Later** — leave pending\n"
    roadmap = _completion_roadmap(env, mode, named, content)
    # A different queue remains pending; only the selected queue establishes proof.
    other = env.project / ".ai-factory" / ("ROADMAP.md" if named or mode == "test" else "ROADMAP_TESTS.md")
    other.write_text("- [ ] **Other queue** — leave pending\n")
    assert _completion_cli(env, monkeypatch, mode) is None
    assert main_module.state.queue_exhausted is True
    _assert_completion(env, "SUCCESS")
    count = 0 if queue in ("empty", "completed") else 2 if queue == "pending" else 1
    assert env.events == ["constructor", "register:claude"] + ["process"] * count
    assert env.reports == ([Outcome.RUN_DONE] if count else [])
    assert "[ ] **Other queue**" in other.read_text()
    if queue == "breakpoint":
        assert "[ ] **Later**" in roadmap.read_text()
    if count:
        assert "FAIL: diagnostic text" in capsys.readouterr().out


@pytest.mark.parametrize("mode", ["implement"])
@pytest.mark.parametrize("finish_last", [False, True])
def test_cli_real_manual_stop_never_proves_exhaustion(completion_env, monkeypatch, capsys, mode, finish_last):
    env = completion_env
    content = "- [ ] **First** — finish first\n"
    if not finish_last:
        content += "- [ ] **Remaining** — leave pending\n"
    roadmap = _completion_roadmap(env, mode, content=content)

    def stop(project, task, effective_mode):
        mark_done(roadmap, task)
        main_module.state.stop_requested = True
        print("SUCCESS: misleading task console output")

    env.process = stop
    assert _completion_cli(env, monkeypatch, mode) is None
    assert main_module.state.queue_exhausted is False
    assert env.events == ["constructor", "register:claude", "process"]
    assert env.reports == [Outcome.MANUAL_STOP]
    _assert_completion(env, "FAIL")
    assert "SUCCESS: misleading" in capsys.readouterr().out
    assert ("[ ] **Remaining**" in roadmap.read_text()) is not finish_last


@pytest.mark.parametrize("mode", ["implement"])
def test_cli_clears_previous_exhaustion_on_next_run(completion_env, monkeypatch, mode):
    env = completion_env
    roadmap = _completion_roadmap(env, mode)
    _completion_cli(env, monkeypatch, mode)
    _assert_completion(env, "SUCCESS")
    roadmap.write_text("- [ ] **Pending** — leave pending\n")
    main_module.state.stop_requested = True
    _completion_cli(env, monkeypatch, mode)
    _assert_completion(env, "FAIL")
    assert main_module.state.queue_exhausted is False


@pytest.mark.parametrize("mode", ["implement", "test"])
def test_cli_escalation_of_the_script_engine_proves_failure(completion_env, monkeypatch, mode):
    env = completion_env
    _completion_roadmap(env, mode, content="- [ ] **Pending** — unfinished\n")

    def escalate(project, task, effective_mode):
        raise EscalationError("planner: pick A or B")

    env.process = escalate
    with pytest.raises(SystemExit) as caught:
        _completion_cli(env, monkeypatch, mode)

    assert caught.value.code == 0
    assert env.reports == [Outcome.ESCALATED]
    _assert_completion(env, "FAIL")


def _directory_is_held(directory):
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    finally:
        os.close(descriptor)
    return False


def _handed_lock(path, flags=os.O_RDONLY):
    """Open and lock `path` and leave the descriptor inheritable, as `pass_fds`
    leaves it in the process it is handed to."""
    descriptor = os.open(path, flags, 0o666)
    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    os.set_inheritable(descriptor, True)
    return descriptor


@pytest.mark.parametrize("mode", ["implement", "test"])
def test_cli_of_the_script_engine_holds_the_handed_directory_past_the_proof(completion_env, monkeypatch, tmp_path, mode):
    env = completion_env
    _completion_roadmap(env, mode, content="- [ ] **Pending** — finish it\n")
    directory = tmp_path / "invocation"
    directory.mkdir()
    descriptor = _handed_lock(directory)
    inheritable, held = [], []

    def process(project_dir, task, effective_mode):
        inheritable.append(os.get_inheritable(descriptor))
        mark_done(project_dir / ".ai-factory" / effective_mode.roadmap_relpath, task)

    env.process = process
    write_proof = main_module.write_proof

    def checking(completion_path, invocation_id, word):
        # Recorded and asserted afterwards: `cli()` swallows what is raised here.
        held.append(_directory_is_held(directory))
        write_proof(completion_path, invocation_id, word)

    monkeypatch.setattr(main_module, "write_proof", checking)

    # Finishing beside a held tree shows that no tree's lock is taken.
    with held_tree_lock(env.project):
        _completion_cli(env, monkeypatch, mode, lock_fds=(descriptor,))

    assert inheritable == [False]
    assert held == [True]
    with pytest.raises(OSError):
        os.fstat(descriptor)
    assert not _directory_is_held(directory)
    _assert_completion(env, "SUCCESS")


def test_completion_path_resolves_caller_relative_paths_and_target_subdirectory(completion_env, monkeypatch):
    env = completion_env
    env.project = env.project / "subdirectory"
    env.project.mkdir()
    _completion_roadmap(env)
    monkeypatch.chdir(env.project.parent.parent)
    monkeypatch.setattr(sys, "argv", [
        "orchestrator", "implement", "target/subdirectory",
        "--completion-file", "completion.json", "--invocation-id", COMPLETION_ID,
    ])
    main_module.cli()
    _assert_completion(env, "SUCCESS")


def _stub_no_runtime(monkeypatch):
    monkeypatch.setattr(main_module, "load_common_settings", _unexpected_runtime)
    monkeypatch.setattr(main_module, "load_config", _unexpected_runtime)
    monkeypatch.setattr(main_module, "write_proof", _unexpected_runtime)


def test_cli_adopt_records_the_install_surface(monkeypatch, capsys, tmp_path):
    (tmp_path / ".ai-factory").mkdir()
    monkeypatch.setattr(sys, "argv", ["orchestrator", "adopt", str(tmp_path)])
    _stub_no_runtime(monkeypatch)
    assert main_module.cli() is None
    captured = capsys.readouterr()
    install = surface_module.install_surface()
    assert captured.out == f"Recorded surface {install}: the project held none.\n"
    assert captured.err == ""


def test_completion_writer_publishes_exact_json_by_sibling_replace(completion_env, monkeypatch):
    env = completion_env
    _completion_roadmap(env)
    env.proof.write_text("previous record", encoding="utf-8")
    real_replace = main_module.os.replace
    observed = []

    def replace(source, destination):
        assert source == env.proof.with_name("completion.json.tmp")
        assert destination == env.proof
        assert destination.read_text(encoding="utf-8") == "previous record"
        observed.append(json.loads(source.read_text(encoding="utf-8")))
        real_replace(source, destination)

    monkeypatch.setattr(main_module.os, "replace", replace)
    _completion_cli(env, monkeypatch)
    assert observed == [{"invocation_id": COMPLETION_ID, "outcome": "SUCCESS"}]
    _assert_completion(env, "SUCCESS")


@pytest.mark.parametrize("scenario", ["exhausted", "handled", "escaping"])
@pytest.mark.parametrize("publication_fault", ["write", "replace"])
@pytest.mark.parametrize("existing_success", [False, True])
def test_completion_publication_failure_preserves_primary_outcome(completion_env, monkeypatch, capsys, scenario, publication_fault, existing_success):
    env = completion_env
    content = "" if scenario == "exhausted" else "- [ ] **Pending** — unfinished\n"
    _completion_roadmap(env, content=content)
    if existing_success:
        env.proof.write_text(json.dumps({"invocation_id": COMPLETION_ID, "outcome": "SUCCESS"}))
    primary = HaltError("original halt") if scenario == "handled" else RuntimeError("original error")
    if scenario != "exhausted":
        def fail(*a):
            raise primary
        env.process = fail
    temporary = env.proof.with_name(env.proof.name + ".tmp")
    observed = []
    real_write_text = Path.write_text

    if publication_fault == "write":
        def partial_write(path, data, *a, **kw):
            if path == temporary:
                real_write_text(path, "partial unpublished data", encoding="utf-8")
                raise OSError("injected write failure")
            return real_write_text(path, data, *a, **kw)
        monkeypatch.setattr(Path, "write_text", partial_write)
    else:
        def fail_replace(source, destination):
            assert source == temporary
            assert destination == env.proof
            observed.append(json.loads(source.read_text(encoding="utf-8")))
            raise OSError("injected replace failure")
        monkeypatch.setattr(main_module.os, "replace", fail_replace)

    if scenario == "exhausted":
        assert _completion_cli(env, monkeypatch) is None
        assert main_module.state.queue_exhausted is True
        assert env.reports == []
    elif scenario == "handled":
        with pytest.raises(SystemExit) as caught:
            _completion_cli(env, monkeypatch)
        assert caught.value.code == 0
        assert env.reports == [Outcome.HALTED]
    else:
        with pytest.raises(RuntimeError) as caught:
            _completion_cli(env, monkeypatch)
        assert caught.value is primary
        assert env.reports == [Outcome.ERRORED]
    if publication_fault == "replace":
        assert observed == [{"invocation_id": COMPLETION_ID, "outcome": "SUCCESS" if scenario == "exhausted" else "FAIL"}]
    assert "Could not publish completion proof:" in capsys.readouterr().err
    assert not env.proof.exists()
    assert not temporary.exists()


# ---------------------------------------------------------------------------
# A head as a runtime a role takes

def _executable_answer_command(monkeypatch, tmp_path):
    """Stand the answer command in for an executable file of the test's own."""
    command = tmp_path / "bin" / "orchestrator-answer"
    command.parent.mkdir()
    command.write_text("#!/bin/sh\n", encoding="utf-8")
    command.chmod(0o755)
    monkeypatch.setattr(main_module, "answer_command", lambda: command)
    return command


def test_every_role_reaches_its_own_backend_through_one_routed_assembly(tmp_path, monkeypatch):
    """A run whose roles take a Claude, a Codex, a Hermes instance and a head
    builds one backend per distinct key, under `backend_key` alone, and each
    role reaches its own backend — the head's through the real HeadAgentBackend
    with a send stand-in that deposits the head's answer for the message. The
    head's send carries the held watcher's `told`."""
    _executable_answer_command(monkeypatch, tmp_path)
    repository = tmp_path / "the-project"
    (repository / ".ai-factory" / "architects" / "max" / "r-d").mkdir(parents=True)
    (repository / ".ai-factory" / "architects" / "max" / "r-d" / "address.json").write_text(
        json.dumps({"session-id": "tid", "runtime": "claude", "session-name": "the head",
                    "permission-mode": "bypassPermissions"}),
        encoding="utf-8",
    )
    from orchestrator.ports import RoleSetting

    built = {}

    class _Marked:
        def __init__(self, kind, name):
            self.kind, self.name = kind, name

        def run(self, **kwargs):
            return (f"{self.kind}:{self.name}", self.name)

        role_settings = {role: RoleSetting("model", "effort") for role in AgentRole}

    def _builder(kind):
        def _make(*args, **kwargs):
            name = f"{kind}{len(built)}"
            backend = _Marked(kind, name)
            built[kind] = backend
            return backend
        return _make

    monkeypatch.setattr(main_module, "ClaudeAgentBackend", _builder("claude"))
    monkeypatch.setattr(main_module, "CodexAgentBackend", _builder("codex"))
    monkeypatch.setattr(main_module, "HermesAgentBackend", _builder("hermes"))

    from orchestrator.courier import SendResult
    from orchestrator.exchange import deposit, exchange_paths, exchange_root, standing_id
    from orchestrator.head_backend import HeadAgentBackend
    from foundation.locator import HeadIdentity
    from tests.conftest import bounded_sleep

    head_identity = HeadIdentity(repository=repository, owner="max", folder="r-d")

    class _DepositingSend:
        def __init__(self):
            self.calls = []

        def __call__(self, identity, text, tell_limits):
            self.calls.append((identity, tell_limits))
            # The assembly below is given `tmp_path` as the project, whose root the head's calls lie under.
            root, name = exchange_root(tmp_path), "reviews/john-doe/code_reviewer-01-slug-review-1"
            paths = exchange_paths(root, name, standing_id(root, name))
            deposit(paths.answer, "the head's answer")
            return SendResult(sent=True, reason=None)

    sender = _DepositingSend()
    monkeypatch.setattr(main_module, "send", sender)
    monkeypatch.setattr(
        main_module, "HeadAgentBackend",
        lambda identity, root, settings_file, *, send: HeadAgentBackend(
            identity, root, settings_file, send=send, sleep=bounded_sleep()),
    )
    head_entry = {"runtime": "head", "head": {
        "repository": str(repository), "owner": "max", "folder": "r-d"}}
    hermes_entry = {"runtime": "hermes", "instance": "main"}
    config = dataclasses.replace(
        _flow_config(), roles={
            "planner": {"runtime": "claude"},
            "plan_reviewer": {"runtime": "codex"},
            "implementer": hermes_entry,
            "code_reviewer": head_entry,
        },
    )
    common = common_settings(hermes_instances={"main": {"server": "https://hermes.invalid", "port": 443,
                                                       "key_file": str(tmp_path / "k.pem")}})

    registered = _hold_usage_watcher(monkeypatch)

    backend = main_module._make_runtime(config, common, tmp_path, tuple(AgentRole))

    assert sorted(built) == ["claude", "codex", "hermes"]  # the head's backend needs no constructor here
    assert registered == ["claude", "codex", "claude"]  # Hermes registers none; the head's address names claude
    for role, kind in ((AgentRole.PLANNER, "claude"), (AgentRole.PLAN_REVIEWER, "codex"),
                       (AgentRole.IMPLEMENTER, "hermes")):
        text, _session = backend.run(exchange="plans/01-slug", role=role, prompt="p", cwd="c", instructions="i")
        assert text.startswith(kind)

    text, session = backend.run(role=AgentRole.CODE_REVIEWER, prompt="p", cwd=str(repository),
                                instructions="i", exchange="reviews/john-doe/code_reviewer-01-slug-review-1")
    # The call reached the head's backend, once, and its send carried the watcher's `told`.
    assert sender.calls == [(head_identity, state.usage_watcher.told)]
    assert text == "the head's answer"
    assert session == "max/r-d"


# ---------------------------------------------------------------------------
# `run` — a declared scenario of steps
# ---------------------------------------------------------------------------


def _scenario_cli(env, monkeypatch, name, proof=None, roadmap="ROADMAP", args=(), from_start=False, lock_fds=()):
    """Run `name` through `cli()`; `roadmap` names the declared `roadmap`
    argument's value and is given as any declared argument is, before `args`."""
    argv = [
        "orchestrator", "run", name, str(env.project),
        "--completion-file", str(proof or env.proof), "--invocation-id", COMPLETION_ID,
    ]
    if roadmap is not None:
        argv += ["--arg", f"roadmap={roadmap}"]
    for text in args:
        argv += ["--arg", text]
    if from_start:
        argv += ["--from-start"]
    for descriptor in lock_fds:
        argv += ["--lock-fd", str(descriptor)]
    monkeypatch.setattr(sys, "argv", argv)
    return main_module.cli()


def _write_scenario(env, name, text):
    path = env.project / ".ai-factory" / "scenarios" / f"{name}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


# A scenario the tests write with a step that reads the roadmap declares
# `roadmap`, as the shipped ones do: the step's kind reads the declared argument.
_DECLARE_ROADMAP = "arguments: [roadmap]\n"


def _head_roles(env):
    """The scenario settings' roles with the builder and the razor played by heads.

    Each head's address is readable and names Codex, a runtime the roles of
    `_attempt_roles` do not take, so a Codex registration can only come from a head's
    locator."""
    for word in ("builder", "razor"):
        folder = env.project / ".ai-factory" / "architects" / "o" / word
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "address.json").write_text(
            json.dumps({"session-id": f"{word}-sid", "runtime": "codex", "session-name": word}),
            encoding="utf-8",
        )
    return scenario_settings({
        word: {"runtime": "head", "head": {"repository": str(env.project), "owner": "o", "folder": word}}
        for word in ("builder", "razor")
    })


@pytest.mark.parametrize("ending", ["ends-well", "stop-with-a-finished-run", "stopped", "ends-abnormally"])
def test_run_proof_follows_the_scenarios_end_not_a_queues_exhaustion(completion_env, monkeypatch, ending):
    env = completion_env
    _write_scenario(env, "plain", _DECLARE_ROADMAP + "steps:\n  - command: next-task\n")
    _completion_roadmap(env)

    def scenario_ends(scenario, kinds, record, start, stop_requested, bounds, arguments, kinds_by_call, tell_values):
        # Returns how the run ended: a stop requested during the last step
        # leaves a finished run.
        if ending == "ends-abnormally":
            raise RuntimeError("scenario broke")
        if ending != "ends-well":
            main_module.state.stop_requested = True
        return ScenarioEnd.STOPPED if ending == "stopped" else ScenarioEnd.FINISHED

    monkeypatch.setattr(main_module, "run_scenario", scenario_ends)
    if ending == "ends-abnormally":
        with pytest.raises(RuntimeError, match="scenario broke"):
            _scenario_cli(env, monkeypatch, "plain")
    elif ending == "stopped":
        with pytest.raises(SystemExit) as caught:
            _scenario_cli(env, monkeypatch, "plain")
        assert caught.value.code == 0
    else:
        assert _scenario_cli(env, monkeypatch, "plain") is None
    assert main_module.state.queue_exhausted is False
    _assert_completion(env, "SUCCESS" if ending in ("ends-well", "stop-with-a-finished-run") else "FAIL")


@pytest.mark.parametrize("values, task", [
    ({"task": "1.2"}, "1.2"),
    ({}, "none"),
], ids=["a-task-held", "no-task-held"])
def test_run_exhausted_fails_the_run_and_removes_the_call_of_the_standing_step(
    completion_env, monkeypatch, capsys, values, task,
):
    env = completion_env
    _write_scenario(env, "plain", _DECLARE_ROADMAP + "steps:\n  - command: next-task\n")
    _completion_roadmap(env)
    left = []

    def exhausted(scenario, kinds, record, start, stop_requested, bounds, arguments, kinds_by_call, tell_values):
        position = ["0-cycle", "3", "1-reviewer"]
        record.write(position, {}, values)
        call = exchange_paths(record.calls, "/".join(position), "0123456789abcdef0123456789abcdef")
        copy = record.deposit_path(position)
        copy.parent.mkdir(parents=True, exist_ok=True)
        for path in (*call, copy):
            path.write_text("x", encoding="utf-8")
        left.extend((call, copy, record.path))
        main_module.state.stop_requested = True
        return ScenarioEnd.EXHAUSTED

    monkeypatch.setattr(main_module, "run_scenario", exhausted)
    with pytest.raises(SystemExit) as caught:
        _scenario_cli(env, monkeypatch, "plain")

    assert caught.value.code == 0
    assert env.reports == [Outcome.UNCONVERGED]
    _assert_completion(env, "FAIL")
    call, copy, record_path = left
    assert (
        "STOPPED — A cycle spent its bound\n"
        f"plain, task {task}, at 0-cycle/3/1-reviewer\n"
        f"{record_path}\n"
    ) in capsys.readouterr().out
    assert [path.exists() for path in call] == [False, False, False]
    assert copy.exists()
    assert record_path.exists()


@pytest.mark.parametrize("report_raises", [False, True], ids=["reported", "report-raises"])
def test_run_escalated_reports_the_deposit_and_removes_the_standing_steps_files(
    completion_env, monkeypatch, capsys, report_raises,
):
    env = completion_env
    _write_scenario(env, "plain", _DECLARE_ROADMAP + "steps:\n  - command: next-task\n")
    _completion_roadmap(env)
    left = []

    def escalated(scenario, kinds, record, start, stop_requested, bounds, arguments, kinds_by_call, tell_values):
        position = ["0-cycle", "3", "1-plan-reviewer"]
        record.write(position, {}, {})
        call = exchange_paths(record.calls, "/".join(position), "0123456789abcdef0123456789abcdef")
        copy = record.deposit_path(position)
        copy.parent.mkdir(parents=True, exist_ok=True)
        for path in call:
            path.write_text("x", encoding="utf-8")
        copy.write_text("## Escalation\n\nWhich door?\n\nESCALATION\n", encoding="utf-8")
        left.extend((call, copy, record.path))
        main_module.state.stop_requested = True
        return ScenarioEnd.ESCALATED

    monkeypatch.setattr(main_module, "run_scenario", escalated)
    if report_raises:
        def failing_report(common, outcome, *args):
            env.reports.append(outcome)
            raise RuntimeError("alert broke")

        monkeypatch.setattr(main_module, "report", failing_report)
        with pytest.raises(RuntimeError, match="alert broke"):
            _scenario_cli(env, monkeypatch, "plain")
    else:
        with pytest.raises(SystemExit) as caught:
            _scenario_cli(env, monkeypatch, "plain")
        assert caught.value.code == 0

    assert env.reports == [Outcome.ESCALATED]
    _assert_completion(env, "ESCALATION")
    assert "ESCALATED — plan-reviewer (0-cycle/3/1-plan-reviewer): Which door?" in capsys.readouterr().out
    call, copy, record_path = left
    assert [path.exists() for path in call] == [False, False, False]
    assert not copy.exists()
    assert record_path.exists()


def _record_paths(monkeypatch):
    """The paths of the records `run` builds, the engine replaced by a stand-in."""
    paths = []
    monkeypatch.setattr(main_module, "run_scenario", lambda scenario, kinds, record, start, stop_requested, bounds, arguments, kinds_by_call, tell_values: paths.append(record.path))
    return paths


def test_run_scenario_keys_the_record_by_the_arguments_in_declared_order(completion_env, monkeypatch):
    env = completion_env
    _write_scenario(env, "two-args", "arguments: [first, second, roadmap]\nsteps:\n  - command: next-task\n")
    _completion_roadmap(env)
    paths = _record_paths(monkeypatch)
    _scenario_cli(env, monkeypatch, "two-args", args=["second=b", "first=a"])
    assert [path.parts[-5:] for path in paths] == [("two-args", "a", "b", "ROADMAP", "record.json")]


def _start_points(monkeypatch):
    """The start points `run` hands the engine, the engine replaced by a stand-in."""
    starts = []
    monkeypatch.setattr(main_module, "run_scenario", lambda scenario, kinds, record, start, stop_requested, bounds, arguments, kinds_by_call, tell_values: starts.append(start))
    return starts


def _kept_record(env, scenario):
    """The record `run` keys for `scenario` given the default roadmap's name."""
    return RunRecord(env.project, scenario, ("ROADMAP",))


_TWO_STEPS = _DECLARE_ROADMAP + "steps:\n  - command: next-task\n  - command: next-task\n"


def test_run_scenario_with_a_kept_record_starts_at_its_position(completion_env, monkeypatch):
    env = completion_env
    _write_scenario(env, "two", _TWO_STEPS)
    _completion_roadmap(env)
    _kept_record(env, "two").write(["1-next-task"], {"plan": ["0-next-task"]}, {"task": "1.1"})
    starts = _start_points(monkeypatch)
    _scenario_cli(env, monkeypatch, "two")
    assert starts == [StartPoint(1, None, None, deposits={"plan": ["0-next-task"]}, values={"task": "1.1"})]


def test_run_scenario_with_a_recorded_target_starts_there_with_what_its_step_was_handed(completion_env, monkeypatch):
    env = completion_env
    _write_scenario(env, "two", _TWO_STEPS)
    _completion_roadmap(env)
    record = _kept_record(env, "two")
    record.write(["0-next-task"], {"plan": ["0-earlier"]}, {"task": "1.1"})
    record.write(["1-next-task"], {"plan": ["0-next-task"]}, {"task": "1.2"})
    record.set_target(["0-next-task"])
    starts = _start_points(monkeypatch)
    _scenario_cli(env, monkeypatch, "two")
    assert starts == [StartPoint(0, None, None, deposits={"plan": ["0-earlier"]}, values={"task": "1.1"})]
    assert record.standing_target() is None


def test_run_scenario_with_a_target_no_step_holds_halts_as_a_position_does(completion_env, monkeypatch, capsys):
    env = completion_env
    _write_scenario(env, "two", _TWO_STEPS)
    _completion_roadmap(env)
    record = _kept_record(env, "two")
    record.write(["5-gone"], {}, {})
    record.write(["1-next-task"], {}, {})
    record.set_target(["5-gone"])
    starts = _start_points(monkeypatch)
    with pytest.raises(SystemExit) as caught:
        _scenario_cli(env, monkeypatch, "two")
    assert caught.value.code == 0
    assert env.reports == [Outcome.HALTED]
    assert starts == []
    output = capsys.readouterr().out
    assert "The run's record names a step the scenario file no longer holds" in output
    assert str(record.path) in output
    assert "5-gone" in output


def test_run_scenario_halts_on_a_position_missed_inside_the_run(completion_env, monkeypatch, capsys):
    env = completion_env
    _write_scenario(env, "two", _TWO_STEPS)
    _completion_roadmap(env)

    def misses(scenario, kinds, record, start, stop_requested, bounds, arguments, kinds_by_call, tell_values):
        raise PositionMiss("5-gone")

    monkeypatch.setattr(main_module, "run_scenario", misses)
    with pytest.raises(SystemExit) as caught:
        _scenario_cli(env, monkeypatch, "two")
    assert caught.value.code == 0
    assert env.reports == [Outcome.HALTED]
    output = capsys.readouterr().out
    assert "The run's record names a step the scenario file no longer holds" in output
    assert str(_kept_record(env, "two").path) in output
    assert "5-gone" in output


def test_run_scenario_given_from_start_removes_the_kept_record_and_starts_at_the_top(completion_env, monkeypatch):
    env = completion_env
    _write_scenario(env, "two", _TWO_STEPS)
    _completion_roadmap(env)
    _kept_record(env, "two").write(["1-next-task"], {}, {})
    # The record's existence is read as the engine is handed it: the engine
    # removes the record at a normal end, which a read after the call could
    # not tell apart from the removal.
    handed = []
    monkeypatch.setattr(
        main_module, "run_scenario",
        lambda scenario, kinds, record, start, stop_requested, bounds, arguments, kinds_by_call, tell_values: handed.append((start, record.path.exists())),
    )
    _scenario_cli(env, monkeypatch, "two", from_start=True)
    assert handed == [(StartPoint(0, None, None), False)]


def test_run_from_start_refused_by_the_settings_leaves_no_record(completion_env, monkeypatch):
    env = completion_env
    _write_scenario(env, "two", _TWO_STEPS)
    _completion_roadmap(env)
    record = _kept_record(env, "two")
    record.write(["1-next-task"], {}, {})

    def refused(project_dir, user_slug):
        raise SystemExit("the settings are refused")

    # The first settings a run loads: the record goes before any are read.
    monkeypatch.setattr(main_module, "load_common_settings", refused)
    with pytest.raises(SystemExit, match="the settings are refused"):
        _scenario_cli(env, monkeypatch, "two", from_start=True)
    assert not record.path.exists()


def test_run_from_start_of_a_scenario_that_cannot_be_loaded_keeps_the_record(completion_env, monkeypatch):
    env = completion_env
    record = _kept_record(env, "two")
    record.write(["1-next-task"], {}, {})
    kept = record.path.read_bytes()

    with pytest.raises(SystemExit) as caught:
        _scenario_cli(env, monkeypatch, "two", from_start=True)

    assert caught.value.code == 1
    assert record.path.read_bytes() == kept


def test_run_names_the_projects_template_that_runs_in_place_of_a_shipped_one(completion_env, monkeypatch, capsys):
    env = completion_env
    env.scenario_settings = _head_roles(env)
    monkeypatch.setattr(main_module, "_check_heads_reachable", lambda identities: None)
    _write_scenario(env, "closing", _DECLARE_ROADMAP + "steps:\n" + _role("builder", "closure.md"))
    _completion_roadmap(env)
    template = env.project / ".ai-factory" / "scenarios" / "templates" / "closure.md"
    template.parent.mkdir(parents=True, exist_ok=True)
    template.write_text("Close the phase.\n")
    _record_paths(monkeypatch)
    _scenario_cli(env, monkeypatch, "closing")
    assert f"Template 'closure.md': {template}" in capsys.readouterr().out.splitlines()


def test_a_role_step_may_name_the_steps_before_it_and_those_of_its_own_cycle():
    def role(value, name=None):
        return Step("role", value, {"template": "t.md"}, name)

    before, first, second, after = role("a", "before"), role("b", "first"), role("c", "second"), role("d", "after")
    scenario = Scenario(steps=(before, Cycle("done", (first, second)), after))

    assert main_module._step_names(scenario) == [
        (before, ()),
        (first, ("before", "first", "second")),
        (second, ("before", "first", "second")),
        (after, ("before", "first", "second")),
    ]


def test_a_role_step_may_name_what_the_steps_before_it_and_of_its_own_cycle_print():
    def command(*prints):
        return Step("command", "c", prints=prints)

    before, own, later = command("before"), command("own"), command("later")
    role = Step("role", "r", {"template": "t.md"})
    scenario = Scenario(steps=(before, Cycle("done", (role, own)), later))

    assert main_module._step_names(scenario) == [
        (before, ()),
        (role, ("before", "own")),
        (own, ("before", "own")),
        (later, ("before", "own")),
    ]


def _named_role(value, name, on=None):
    return Step("role", value, {"template": "t.md"}, name, on=on or {})


def test_an_answering_role_step_may_name_the_step_it_answers_and_a_later_step_the_branch_s_names():
    before = _named_role("a", "before")
    answer = _named_role("c", "answer")
    answered = _named_role("b", "answered", {"done": (answer,)})
    after = _named_role("d", "after")
    scenario = Scenario(steps=(before, answered, after))

    assert main_module._step_names(scenario) == [
        (before, ()),
        (answered, ("before",)),
        (answer, ("before", "answered")),
        (after, ("before", "answered", "answer")),
    ]


def test_every_role_step_of_a_cycle_may_name_the_members_answering_steps():
    one = _named_role("c", "one")
    two = _named_role("d", "two")
    first = _named_role("a", "first", {"done": (one,)})
    second = _named_role("b", "second", {"done": (two,)})
    scenario = Scenario(steps=(Cycle("done", (first, second)),))

    whole = ("first", "one", "second", "two")
    assert main_module._step_names(scenario) == [
        (first, whole),
        (one, whole),
        (second, whole),
        (two, whole),
    ]


def test_run_hands_a_programs_output_to_the_role_step_after_it(completion_env, monkeypatch):
    env = completion_env
    env.scenario_settings = scenario_settings(_attempt_roles())
    slicer = env.project / "tools" / "slicer"
    slicer.parent.mkdir()
    slicer.write_text('#!/bin/sh\necho "sliced for $1"\n')
    slicer.chmod(0o755)
    _write_template(env, "t.md", "Read {slice}.\n")
    _write_scenario(
        env, "sliced", "steps:\n  - program: [tools/slicer, tidy]\n    name: slice\n" + _role(),
    )
    deposit = RunRecord(env.project, "sliced", ()).calls / "0-program.answer"
    read = []

    def play(call):
        # Read here: a run that ends removes its record, the deposits with it.
        read.append((call.prompt, deposit.read_bytes()))
        return "A plain answer."

    backend = FakeAgentBackend(on_call=play)
    monkeypatch.setattr(main_module, "_build_players", lambda *args, **kwargs: backend)

    _scenario_cli(env, monkeypatch, "sliced", roadmap=None)

    ((prompt, written),) = read
    assert f"Read {shlex.quote(str(deposit))}." in prompt
    assert written == b"sliced for tidy\n"


def test_run_fills_a_called_programs_words_with_a_callers_name_and_its_own_argument(completion_env, monkeypatch):
    env = completion_env
    tools = env.project / "tools"
    tools.mkdir()
    for name, script in (
        ("slicer", '#!/bin/sh\necho "sliced for $1"\n'),
        ("keep", '#!/bin/sh\ncat "$1" > "$2"\n'),
    ):
        (tools / name).write_text(script)
        (tools / name).chmod(0o755)
    _write_scenario(
        env, "inner", "arguments: [target]\nsteps:\n" + _program("{project}/tools/keep", "{slice}", "{target}"),
    )
    _write_scenario(
        env, "top",
        "steps:\n" + _program("tools/slicer", "tidy", name="slice") + _calls("inner", "{target: billing}"),
    )

    _scenario_cli(env, monkeypatch, "top", roadmap=None)

    assert (env.project / "billing").read_bytes() == b"sliced for tidy\n"


# ---------------------------------------------------------------------------
# The tree locks of `run`
# ---------------------------------------------------------------------------


def _tree_is_held(toplevel):
    try:
        with held_tree_lock(toplevel):
            return False
    except BlockingIOError:
        return True


def test_run_beside_a_held_tree_lock_is_refused_before_it_touches_anything(completion_env, monkeypatch, capsys):
    env = completion_env
    # A role step, so a run that is not refused builds a backend.
    env.scenario_settings = scenario_settings(_attempt_roles())
    _completion_roadmap(env)
    _write_template(env, "t.md", "Work in {project}.\n")
    _write_scenario(env, "one", _DECLARE_ROADMAP + "steps:\n" + _role())
    record = _kept_record(env, "one")
    record.write(["0-planner"], {}, {})
    kept = record.path.read_bytes()

    with held_tree_lock(env.project):
        with pytest.raises(SystemExit) as stopped:
            _scenario_cli(env, monkeypatch, "one", from_start=True)

    assert stopped.value.code == 1
    assert capsys.readouterr().err == f"Another run holds the tree {env.project.resolve()}\n"
    assert env.reports == []
    assert env.events == []
    assert record.path.read_bytes() == kept
    _assert_completion(env, "FAIL")


def test_run_in_no_repository_is_refused_as_not_lockable(completion_env, monkeypatch, capsys, tmp_path):
    env = completion_env
    project = tmp_path / "outside"
    (project / ".ai-factory").mkdir(parents=True)
    # No completion options: the check of the evidence paths would refuse such a
    # project before the lock is asked for.
    monkeypatch.setattr(sys, "argv", ["orchestrator", "run", "one", str(project)])

    with pytest.raises(SystemExit) as stopped:
        main_module.cli()

    assert stopped.value.code == 1
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 1
    assert "cannot be locked" in lines[0]
    assert "Another run" not in lines[0]
    assert env.reports == []


def test_run_twice_in_one_process_holds_its_tree_each_time(completion_env, monkeypatch):
    env = completion_env
    _write_scenario(env, "plain", _DECLARE_ROADMAP + "steps:\n  - command: next-task\n")
    _completion_roadmap(env)
    held = []

    def recorded(scenario, kinds, record, start, stop_requested, bounds, arguments, kinds_by_call, tell_values):
        held.append(_tree_is_held(env.project))
        return ScenarioEnd.FINISHED

    monkeypatch.setattr(main_module, "run_scenario", recorded)

    _scenario_cli(env, monkeypatch, "plain")
    _scenario_cli(env, monkeypatch, "plain")

    assert held == [True, True]


def test_run_holds_its_tree_while_the_proof_is_written(completion_env, monkeypatch):
    env = completion_env
    _write_scenario(env, "plain", _DECLARE_ROADMAP + "steps:\n  - command: next-task\n")
    _completion_roadmap(env)
    _start_points(monkeypatch)
    write_proof = main_module.write_proof
    held = []

    def checking(completion_path, invocation_id, word):
        # Recorded and asserted afterwards: `cli()` swallows what is raised here.
        held.append(_tree_is_held(env.project))
        write_proof(completion_path, invocation_id, word)

    monkeypatch.setattr(main_module, "write_proof", checking)

    _scenario_cli(env, monkeypatch, "plain")

    assert held == [True]
    assert not _tree_is_held(env.project)
    _assert_completion(env, "SUCCESS")


def test_run_handed_its_lock_starts_and_keeps_it_from_what_it_starts(completion_env, monkeypatch):
    env = completion_env
    _write_scenario(env, "plain", _DECLARE_ROADMAP + "steps:\n  - command: next-task\n")
    _completion_roadmap(env)
    # Locked and inheritable, as `pass_fds` leaves it in the run it is handed to.
    descriptor = os.open(env.project / ".git" / "orchestrator-run", os.O_RDONLY | os.O_CREAT, 0o666)
    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    os.set_inheritable(descriptor, True)
    seen = []

    def recorded(scenario, kinds, record, start, stop_requested, bounds, arguments, kinds_by_call, tell_values):
        seen.append((os.get_inheritable(descriptor), _tree_is_held(env.project)))
        return ScenarioEnd.FINISHED

    monkeypatch.setattr(main_module, "run_scenario", recorded)

    # Starting at all shows it takes no lock of its own: a second open would
    # meet this one as held.
    _scenario_cli(env, monkeypatch, "plain", lock_fds=(descriptor,))

    assert seen == [(False, True)]
    with pytest.raises(OSError):
        os.fstat(descriptor)
    assert not _tree_is_held(env.project)
    _assert_completion(env, "SUCCESS")


def test_run_handed_a_number_that_is_not_open_is_refused(completion_env, monkeypatch, capsys):
    env = completion_env
    _write_scenario(env, "plain", _DECLARE_ROADMAP + "steps:\n  - command: next-task\n")
    _completion_roadmap(env)
    # Far above any open number, so nothing the process opens reuses it.
    absent = 1_000_000

    with pytest.raises(SystemExit) as stopped:
        _scenario_cli(env, monkeypatch, "plain", lock_fds=(absent,))

    assert stopped.value.code == 1
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 1
    assert str(absent) in lines[0]
    assert env.reports == []
    assert env.events == []
    _assert_completion(env, "FAIL")


def test_run_lets_the_tree_go_before_the_invocation_directory(completion_env, monkeypatch, tmp_path):
    env = completion_env
    _write_scenario(env, "plain", _DECLARE_ROADMAP + "steps:\n  - command: next-task\n")
    _completion_roadmap(env)
    directory = tmp_path / "invocation"
    directory.mkdir()
    tree = _handed_lock(env.project / ".git" / "orchestrator-run", os.O_RDONLY | os.O_CREAT)
    invocation = _handed_lock(directory)
    monkeypatch.setattr(
        main_module, "run_scenario",
        lambda scenario, kinds, record, start, stop_requested, bounds, arguments, kinds_by_call, tell_values: ScenarioEnd.FINISHED,
    )
    real_close = os.close
    record = []

    def close(descriptor):
        # Once only: the number is reused after it is closed.
        if descriptor == invocation and not record:
            record.append((_tree_is_held(env.project), _directory_is_held(directory)))
        real_close(descriptor)

    monkeypatch.setattr(os, "close", close)

    _scenario_cli(env, monkeypatch, "plain", lock_fds=(tree, invocation))

    assert record == [(False, True)]
    assert not _tree_is_held(env.project)
    assert not _directory_is_held(directory)


def test_show_answers_while_the_tree_lock_is_held(completion_env, monkeypatch, capsysbinary):
    env = completion_env
    _completion_roadmap(env, content="- [ ] **First** — finish first\n")
    monkeypatch.setattr(sys, "argv", [
        "orchestrator", "show", "--project-dir", str(env.project), "--roadmap", "ROADMAP", "First",
    ])

    with held_tree_lock(env.project):
        assert main_module.cli() is None

    assert json.loads(capsysbinary.readouterr().out)


# ---------------------------------------------------------------------------
# A run assembles every called scenario
# ---------------------------------------------------------------------------


def _attempt_roles():
    """Entries for the roles these scenarios name, which start a fresh session on
    every call; the names are ones the fake backend holds."""
    entry = {"runtime": "claude", "model": "opus", "effort": "high", "session": "attempt"}
    return {name: dict(entry) for name in ("planner", "implementer")}


def _team_settings(env, teams):
    """The settings of a run whose role steps are played by Claude and whose
    teams `teams` gives by scenario."""
    heads = _head_roles(env)
    return dataclasses.replace(heads, roles={**heads.roles, **_attempt_roles()}, teams=teams)


def _write_template(env, name, text):
    path = env.project / ".ai-factory" / "scenarios" / "templates" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _role(role="planner", template="t.md", name=None):
    """One `role` step as a scenario file writes it."""
    step = f"  - role: {role}\n    template: {template}\n"
    return step if name is None else f"{step}    name: {name}\n"


def _program(*words, name=None):
    """One `program` step as a scenario file writes it."""
    step = f"  - program: {json.dumps(list(words))}\n"
    return step if name is None else f"{step}    name: {name}\n"


def _calls(name, arguments=None):
    """One step that calls the scenario `name` as a scenario file writes it."""
    step = f"  - scenario: {name}\n"
    return step if arguments is None else f"{step}    arguments: {arguments}\n"


def _recording_role_steps(monkeypatch):
    """The role and team of each role step run, the step class replaced by a recorder."""
    teams = []

    class RecordingRole:
        def __init__(self, *, team, **kwargs):
            self.team = list(team)

        def __call__(self, call):
            teams.append((call.value, self.team))
            return StepResult("done")

    monkeypatch.setattr(main_module, "RoleStep", RecordingRole)
    return teams


def _head(env, word):
    from foundation.locator import HeadIdentity

    return HeadIdentity(env.project, "o", word)


@pytest.mark.parametrize("callee_has_a_team", [True, False])
def test_run_gives_a_role_step_the_team_of_the_scenario_that_holds_it(completion_env, monkeypatch, callee_has_a_team):
    env = completion_env
    teams = {"top": ["builder"], **({"inner": ["razor"]} if callee_has_a_team else {})}
    env.scenario_settings = _team_settings(env, teams)
    monkeypatch.setattr(main_module, "_check_heads_reachable", lambda identities: None)
    _write_template(env, "t.md", "Work in {project} with {team}.\n")
    _write_scenario(env, "inner", "steps:\n" + _role("implementer"))
    _write_scenario(env, "top", "steps:\n" + _role("planner") + _calls("inner"))
    handed = _recording_role_steps(monkeypatch)

    _scenario_cli(env, monkeypatch, "top", roadmap=None)

    assert handed == [
        ("planner", [_head(env, "builder")]),
        ("implementer", [_head(env, "razor")] if callee_has_a_team else []),
    ]


def test_run_prints_the_team_of_each_scenario_that_holds_a_heads_step_once(completion_env, monkeypatch, capsys):
    """`top` holds no step a head plays though `teams` names it, `paired` is
    called twice, and `lone` has no entry in `teams`."""
    env = completion_env
    env.scenario_settings = _team_settings(env, {"top": ["builder"], "paired": ["razor", "builder"]})
    monkeypatch.setattr(main_module, "_check_heads_reachable", lambda identities: None)
    _write_template(env, "t.md", "Work in {project}.\n")
    _write_scenario(env, "paired", "steps:\n" + _role("builder"))
    _write_scenario(env, "lone", "steps:\n" + _role("razor"))
    _write_scenario(env, "top", "steps:\n" + _role("planner") + _calls("paired") + _calls("lone") + _calls("paired"))
    _recording_role_steps(monkeypatch)

    _scenario_cli(env, monkeypatch, "top", roadmap=None)

    lines = capsys.readouterr().out.splitlines()
    assert [line for line in lines if line.startswith("Team of ")] == [
        "Team of 'paired': razor, builder",
        "Team of 'lone': alone",
    ]


def test_run_reaches_a_head_that_stands_in_two_teams_once(completion_env, monkeypatch):
    env = completion_env
    env.scenario_settings = _team_settings(env, {"top": ["builder"], "inner": ["builder"]})
    reached = []
    monkeypatch.setattr(main_module, "_check_heads_reachable", lambda identities: reached.append(list(identities)))
    _write_template(env, "t.md", "Work in {project}.\n")
    _write_scenario(env, "inner", "steps:\n" + _role("implementer"))
    _write_scenario(env, "top", "steps:\n" + _role("planner") + _calls("inner"))
    _recording_role_steps(monkeypatch)

    _scenario_cli(env, monkeypatch, "top", roadmap=None)

    # The first check is the loop's, the second the players', which are no heads.
    assert reached == [[_head(env, "builder")], []]
    assert env.events.count("register:codex") == 1


def test_run_hands_every_role_step_the_players_of_the_roles_whose_session_goes_on(completion_env, monkeypatch):
    """The role `code_reviewer` is written with an underscore, a name the fake
    backend holds."""
    env = completion_env
    heads = _head_roles(env)
    claude = {"runtime": "claude", "model": "opus", "effort": "high"}
    env.scenario_settings = dataclasses.replace(heads, roles={
        **heads.roles,
        "planner": {**claude, "session": "scenario"},
        "implementer": {**claude, "session": "attempt"},
        "code_reviewer": {"runtime": "codex", "model": "gpt", "effort": "high", "session": "scenario"},
    })
    monkeypatch.setattr(main_module, "_check_heads_reachable", lambda identities: None)
    _write_template(env, "t.md", "Work in {project}.\n")
    _write_scenario(env, "inner", "steps:\n" + _role("code_reviewer"))
    _write_scenario(
        env, "top",
        "steps:\n" + _role("planner") + _role("implementer") + _role("builder") + _calls("inner"),
    )
    handed = []

    class RecordingRole:
        def __init__(self, *, sessions, session_keys, **kwargs):
            handed.append((sessions, dict(session_keys)))

        def __call__(self, call):
            return StepResult("done")

    monkeypatch.setattr(main_module, "RoleStep", RecordingRole)

    _scenario_cli(env, monkeypatch, "top", roadmap=None)

    assert [keys for _, keys in handed] == [{"planner": "claude", "code_reviewer": "codex"}] * 2
    sessions = handed[0][0]
    assert handed[1][0] is sessions
    assert isinstance(sessions, RunRecord)
    assert sessions.path == RunRecord(env.project, "top", ()).path


def test_run_hands_the_round_keeper_to_the_role_steps_of_a_call_that_declares_a_roadmap(completion_env, monkeypatch):
    env = completion_env
    env.scenario_settings = scenario_settings(_attempt_roles())
    _completion_roadmap(env)
    _write_template(env, "t.md", "Work in {project}.\n")
    _write_scenario(env, "inner", "steps:\n" + _role("implementer"))
    _write_scenario(env, "top", _DECLARE_ROADMAP + "steps:\n" + _role("planner") + _calls("inner"))
    handed = []

    class RecordingRole:
        def __init__(self, *, rounds, **kwargs):
            self.rounds = rounds

        def __call__(self, call):
            handed.append((call.value, type(self.rounds)))
            return StepResult("done")

    monkeypatch.setattr(main_module, "RoleStep", RecordingRole)

    _scenario_cli(env, monkeypatch, "top")

    assert handed == [("planner", RoundKeeper), ("implementer", type(None))]


def _recording_command_steps(monkeypatch):
    """The roadmap of each command step run, the step class replaced by a recorder."""
    roadmaps = []

    class RecordingCommand:
        def __init__(self, *, roadmap, **kwargs):
            self.roadmap = roadmap

        def __call__(self, call):
            roadmaps.append(self.roadmap)
            return StepResult("no-task")

    monkeypatch.setattr(main_module, "CommandStep", RecordingCommand)
    return roadmaps


def _write_calling_scenarios(env, roadmap):
    """A scenario `top` of a step that reads the roadmap, calling another such
    one on the roadmap `roadmap`."""
    _write_scenario(env, "inner", _DECLARE_ROADMAP + "steps:\n  - command: next-task\n")
    _write_scenario(
        env, "top",
        _DECLARE_ROADMAP + "steps:\n  - command: next-task\n" + _calls("inner", f"{{roadmap: {roadmap}}}"),
    )


def test_run_builds_the_kinds_of_each_call_on_its_own_roadmap(completion_env, monkeypatch):
    env = completion_env
    _completion_roadmap(env)
    _write_named_roadmap(env.project, "alice")
    _write_calling_scenarios(env, "alice")
    handed = _recording_command_steps(monkeypatch)

    _scenario_cli(env, monkeypatch, "top")

    assert handed == ["ROADMAP.md", "roadmaps/alice.md"]


@pytest.mark.parametrize("from_start", [False, True])
def test_run_halts_on_a_calls_missing_roadmap_and_keeps_the_record_unless_started_from_the_top(
    completion_env, monkeypatch, from_start,
):
    env = completion_env
    _completion_roadmap(env)
    _write_calling_scenarios(env, "nobody")
    handed = _recording_command_steps(monkeypatch)
    record = _kept_record(env, "top")
    record.write(["1-inner", "0-next-task"], {}, {})
    kept = record.path.read_bytes()

    with pytest.raises(SystemExit) as caught:
        _scenario_cli(env, monkeypatch, "top", from_start=from_start)

    assert caught.value.code == 0
    assert env.reports == [Outcome.HALTED]
    assert handed == []
    if from_start:
        assert not record.path.exists()
    else:
        assert record.path.read_bytes() == kept


def test_run_is_not_stopped_by_a_malformed_run_settings_file_that_stops_implement(completion_env, monkeypatch, tmp_path):
    env = completion_env
    # The fixture stubs the loader of the run settings; the file is read by the real one.
    monkeypatch.setattr(main_module, "load_config", load_config)
    monkeypatch.setattr(main_module, "user_slug", lambda project_dir: "alice")
    settings = env.project / ".ai-factory" / "run-settings" / "alice.json"
    settings.parent.mkdir(parents=True)
    settings.write_text("{")
    _completion_roadmap(env)
    _write_scenario(env, "plain", _DECLARE_ROADMAP + "steps:\n  - command: next-task\n")

    assert _scenario_cli(env, monkeypatch, "plain") is None
    _assert_completion(env, "SUCCESS")

    proof = tmp_path / "implement-completion.json"
    with pytest.raises(SystemExit, match=r"not valid JSON: .*alice\.json"):
        _completion_cli(env, monkeypatch, "implement", proof=proof)
    _assert_completion(env, "FAIL", proof=proof)


def _checked_texts(env, name):
    """The texts the checks of a run of `name` read."""
    loaded = main_module._load_run(env.project, name, [])
    return main_module._check_run(
        env.project, common_settings(skills_folder=env.project / "skills"), loaded,
        scenario_settings(_attempt_roles()), env.project / "settings.json",
    )


def test_run_reads_the_texts_of_each_call_by_its_values_and_a_shared_one_once(tmp_path, monkeypatch):
    env = SimpleNamespace(project=tmp_path)
    texts = tmp_path / ".ai-factory" / "scenarios" / "texts"
    texts.mkdir(parents=True)
    for name in ("one", "two", "shared"):
        (texts / f"{name}.md").write_text(f"The text {name}.\n")
    _write_template(env, "t.md", "Work in {project}.\n")
    _write_scenario(env, "lensed", 'arguments: [lens]\nsteps:\n' + _role() + '    texts: ["{lens}", shared]\n')
    _write_scenario(env, "top", "steps:\n" + _calls("lensed", "{lens: one}") + _calls("lensed", "{lens: two}"))
    resolved = []
    real_resolve_text = main_module.resolve_text

    def resolve_text(project_dir, skills_folder, name, where):
        resolved.append(name)
        return real_resolve_text(project_dir, skills_folder, name, where)

    monkeypatch.setattr(main_module, "resolve_text", resolve_text)

    assert list(_checked_texts(env, "top")) == ["one", "shared", "two"]
    assert resolved == ["one", "shared", "two"]


def test_the_shipped_implement_is_refused_on_the_shipped_roles_until_builder_is_added(tmp_path):
    loaded = main_module._load_run(tmp_path, "implement", ["roadmap=ROADMAP"])
    common = common_settings(skills_folder=tmp_path / "skills")
    settings_file = tmp_path / "settings.json"

    with pytest.raises(ScenarioRefusal) as caught:
        main_module._check_run(tmp_path, common, loaded, scenario_settings(), settings_file)

    assert "'builder'" in str(caught.value)
    assert str(settings_file) in str(caught.value)
    builder = {"runtime": "head", "head": {"repository": str(tmp_path), "owner": "o", "folder": "builder"}}
    main_module._check_run(tmp_path, common, loaded, scenario_settings({"builder": builder}), settings_file)


def test_the_shipped_task_answers_each_stop_with_its_alert_and_then_a_rescue(tmp_path):
    loaded = main_module._load_run(tmp_path, "implement", ["roadmap=ROADMAP"])
    scenarios = {entry.name: entry.scenario for entry in loaded.scenarios}

    calls = {step.value: step for step in scenarios["task"].steps if step.call is not None}
    for called in ("planning", "build"):
        answered = {
            outcome: [(answer.kind, answer.value) for answer in answers]
            for outcome, answers in calls[called].on.items()
        }
        assert answered == {
            "exhausted": [("alert", "task-fail"), ("scenario", "rescue")],
            "ESCALATION": [("alert", "escalation"), ("scenario", "rescue")],
        }, called

    assert scenarios["rescue"].arguments == ("roadmap",)
    assert scenarios["rescue"].steps == (
        Step("role", "builder", {"template": "rescue.md"}),
        Step("command", "commit"),
    )


# The atom's steps of the shipped `decompose`, in its order.
_DECOMPOSE_STEPS = (
    "roadmap-outline", "aif-docs", "roadmap-decompose", "roadmap-outline-fine",
    "roadmap-decompose-skeleton",
)
_DECOMPOSE_PLACES = tuple(f"{index}-atom" for index in range(len(_DECOMPOSE_STEPS)))


def _decompose_settings():
    """The settings of a person who names the atom's three roles and the
    retrospective's `refactorer`, each a fresh Claude session on every call."""
    entry = {"runtime": "claude", "model": "opus", "effort": "high", "session": "attempt"}
    return scenario_settings({name: dict(entry) for name in ("builder", "razor", "architect", "refactorer")})


def test_the_shipped_decompose_loads_with_the_atom_and_its_templates_and_lays_no_text(tmp_path):
    loaded = main_module._load_run(tmp_path, "decompose", ["roadmap=ROADMAP", "target=phase-12"])
    texts = main_module._check_run(
        tmp_path, common_settings(skills_folder=tmp_path / "skills"), loaded,
        _decompose_settings(), tmp_path / "settings.json",
    )

    assert [entry.name for entry in loaded.scenarios] == ["decompose", "atom"]
    assert loaded.templates == {
        name: TEMPLATES_DIR / name for name in ("brief.md", "reading.md", "reconcile.md", "write.md")
    }
    assert texts == {}


def _run_over_stand_ins(env, monkeypatch, name, args, ran, answer, outcome_of,
                        printed_of=lambda call: {}):
    """Run the shipped scenario `name` over one stand-in player and stand-in
    commands, and return the player.

    The caller gives the run's arguments in `args`, as `NAME=VALUE` texts. The
    player answers each call by `answer`, and each command ends in the
    outcome `outcome_of` gives for its call and prints the values `printed_of`
    gives for it. `ran` takes the places of the role calls and of the commands
    in the order they run, also where the run does not return. Neither the
    project nor the skills folder holds a lens."""
    env.scenario_settings = _decompose_settings()
    _write_named_roadmap(env.project, "alice")

    def play(call):
        ran.append(call.exchange)
        return answer(call)

    class RecordingCommand:
        def __init__(self, **kwargs):
            pass

        def __call__(self, call):
            ran.append("/".join(call.place))
            return StepResult(outcome_of(call), printed_of(call))

    backend = FakeAgentBackend(on_call=play)
    monkeypatch.setattr(main_module, "_build_players", lambda *args, **kwargs: backend)
    monkeypatch.setattr(main_module, "CommandStep", RecordingCommand)
    monkeypatch.setattr(
        main_module, "load_common_settings",
        lambda project_dir, user_slug: common_settings(skills_folder=env.project / "skills"),
    )

    _scenario_cli(env, monkeypatch, name, roadmap=None, args=args)
    return backend


def _run_decompose(env, monkeypatch, nothing_at, ran):
    """Run the shipped `decompose` over the stand-ins and return the player.

    The decision of each atom whose place is in `nothing_at` finds nothing to
    write."""

    def answer(call):
        place, _, seat = call.exchange.rpartition("/")
        if seat == "3-builder" and place in nothing_at:
            return "What stands answers it.\nPLAN_REVIEW_PASS"
        return "A plain answer."

    return _run_over_stand_ins(
        env, monkeypatch, "decompose", ["roadmap=alice", "target=phase-12"], ran, answer,
        lambda call: "committed",
    )


def _atom_places(place, writes=True):
    """The places of the role calls of the atom at `place`: the brief, the two
    readings and the decision, then the write where the decision holds one."""
    seats = ("0-builder", "1-razor", "2-architect", "3-builder")
    write = [f"{place}/3-builder/done/0-builder"] if writes else []
    return [*(f"{place}/{seat}" for seat in seats), *write]


@pytest.mark.parametrize("nothing_at", [
    set(),
    set(_DECOMPOSE_PLACES),
    {"3-atom", "4-atom"},
], ids=[
    "every-step-writes",
    "every-step-finds-nothing",
    "the-finer-outline-and-the-skeleton-find-nothing",
])
def test_the_shipped_decompose_asks_each_step_once_then_commits(completion_env, monkeypatch, nothing_at):
    env = completion_env
    ran = []

    _run_decompose(env, monkeypatch, nothing_at, ran)

    assert ran == [
        *(
            call
            for place in _DECOMPOSE_PLACES
            for call in _atom_places(place, writes=place not in nothing_at)
        ),
        "5-commit",
    ]
    _assert_completion(env, "SUCCESS")


def test_the_shipped_decompose_names_each_steps_skill_in_every_call_and_the_target_in_each_brief(
    completion_env, monkeypatch,
):
    env = completion_env

    backend = _run_decompose(env, monkeypatch, set(), [])

    briefs = [call.prompt for call in backend.calls if call.exchange.endswith("-atom/0-builder")]
    assert len(briefs) == len(_DECOMPOSE_STEPS)
    for step, prompt in zip(_DECOMPOSE_STEPS, briefs):
        assert f"The step to be thought through is `{step}`," in prompt
        assert "the target `phase-12` of the roadmap `alice`" in prompt

    checked = 0
    for place, step in zip(_DECOMPOSE_PLACES, _DECOMPOSE_STEPS):
        calls = [call for call in backend.calls if call.exchange.startswith(f"{place}/")]
        assert calls, place
        for call in calls:
            assert f"Use the skill `{step}`." in call.prompt, call.exchange
        checked += len(calls)
    assert checked == len(backend.calls)


def test_the_shipped_ticket_loads_with_every_scenario_and_template_it_calls(tmp_path):
    loaded = main_module._load_run(tmp_path, "ticket", ["roadmap=ROADMAP", "target=issue-45"])
    main_module._check_run(
        tmp_path, common_settings(skills_folder=tmp_path / "skills"), loaded,
        _decompose_settings(), tmp_path / "settings.json",
    )

    assert {entry.name for entry in loaded.scenarios} == {
        "ticket", "decompose", "atom", "implement", "task", "planning", "build", "rescue", "close-phase",
    }
    assert loaded.templates == {
        name: TEMPLATES_DIR / name for name in (
            "ticket-branch.md", "ticket-pull-request.md", "brief.md", "reading.md", "reconcile.md",
            "write.md", "planner.md", "plan-review.md", "implementer.md", "reviewer.md",
            "closure.md", "rescue.md",
        )
    }


def _run_ticket(env, monkeypatch, ran, phases, branch_answer="The branch is ticket-45."):
    """Run the shipped `ticket` over the stand-ins and return the player.

    Each look for a waiting phase takes its outcome from the iterator `phases`,
    and `implement` finds no open task. `branch_answer` is what the builder
    answers at the branch."""

    def answer(call):
        return branch_answer if call.exchange == "0-builder" else "A plain answer."

    def outcome_of(call):
        if call.value == "next-phase":
            return next(phases)
        return {"commit": "committed", "next-task": "no-task"}[call.value]

    return _run_over_stand_ins(
        env, monkeypatch, "ticket", ["roadmap=alice", "target=issue-45"], ran, answer, outcome_of,
    )


def _ticket_pass_places(number):
    """The places of the role calls and commands of one pass over a ticket's
    phase: it is decomposed, built, and the next one is looked for."""
    under = f"1-cycle/{number}"
    return [
        *(
            call
            for place in _DECOMPOSE_PLACES
            for call in _atom_places(f"{under}/0-decompose/{place}")
        ),
        f"{under}/0-decompose/5-commit",
        f"{under}/1-implement/0-cycle/1/0-next-task",
        f"{under}/2-next-phase",
    ]


def test_the_shipped_ticket_goes_over_its_phases_until_none_waits_then_opens_the_pull_request(
    completion_env, monkeypatch,
):
    env = completion_env
    ran = []

    backend = _run_ticket(env, monkeypatch, ran, iter(["phase", "no-phase"]))

    assert ran == ["0-builder", *_ticket_pass_places(1), *_ticket_pass_places(2), "2-builder", "3-commit"]
    _assert_completion(env, "SUCCESS")
    prompts = {call.exchange: call.prompt for call in backend.calls}
    for place in ("0-builder", "2-builder"):
        assert "the target `issue-45` of the roadmap `alice`" in prompts[place], place


def test_the_shipped_ticket_whose_phases_never_end_is_exhausted_after_the_shipped_bound(
    completion_env, monkeypatch,
):
    env = completion_env
    ran = []

    with pytest.raises(SystemExit) as caught:
        _run_ticket(env, monkeypatch, ran, itertools.repeat("phase"))

    assert caught.value.code == 0
    passes = range(1, env.scenario_settings.bounds["phases"] + 1)
    assert ran == ["0-builder", *(place for number in passes for place in _ticket_pass_places(number))]
    assert env.reports == [Outcome.UNCONVERGED]
    _assert_completion(env, "FAIL")


def test_an_escalated_branch_ends_the_shipped_ticket_before_decompose(completion_env, monkeypatch):
    env = completion_env
    ran = []

    with pytest.raises(SystemExit) as caught:
        _run_ticket(
            env, monkeypatch, ran, iter([]),
            branch_answer="## Escalation\n\nThe project's instructions name no base branch.\n\nESCALATION\n",
        )

    assert caught.value.code == 0
    assert ran == ["0-builder"]
    assert env.reports == [Outcome.ESCALATED]
    _assert_completion(env, "ESCALATION")


def test_the_shipped_retrospective_calls_each_head_once_measures_after_them_and_prunes(
    completion_env, monkeypatch,
):
    env = completion_env
    ran = []
    # Without a printed value every template would be filled with an empty text.
    retro = "/sentinel/retrospectives/alice/0042"
    outcomes = {"commit": "committed", "start-retrospective": "started",
                "measure": "measured", "prune": "pruned"}

    backend = _run_over_stand_ins(
        env, monkeypatch, "retrospective", [], ran,
        lambda call: "A plain answer.",
        lambda call: outcomes[call.value],
        lambda call: {"retro": retro} if call.value == "start-retrospective" else {},
    )

    heads = [f"2-retro-heads/{seat}" for seat in ("0-builder", "1-razor", "2-architect", "3-refactorer")]
    assert ran == [
        "0-commit",
        "1-start-retrospective",
        *heads,
        "3-measure",
        "4-builder",
        "5-prune/0-builder",
        "5-prune/1-prune",
    ]
    _assert_completion(env, "SUCCESS")

    closed = str(RunRecord(env.project, "retrospective", ()).deposit_path(["1-start-retrospective"]))
    checked = [call for call in backend.calls if call.exchange in (*heads, "4-builder")]
    assert len(checked) == 5
    for call in checked:
        assert retro in call.prompt, call.exchange
        assert closed in call.prompt, call.exchange


def test_the_shipped_prune_asks_the_builder_and_prunes(completion_env, monkeypatch):
    env = completion_env
    ran = []

    _run_over_stand_ins(
        env, monkeypatch, "prune", [], ran,
        lambda call: "A plain answer.",
        lambda call: {"prune": "pruned"}[call.value],
    )

    assert ran == ["0-builder", "1-prune"]
    _assert_completion(env, "SUCCESS")


def test_a_called_role_step_may_name_what_stands_before_the_calls_up_the_chain(tmp_path):
    env = SimpleNamespace(project=tmp_path)
    _write_template(env, "t.md", "Work in {project}.\n")
    _write_template(env, "leaf.md", "Read {first} and {second}.\n")
    _write_scenario(env, "leaf", "steps:\n" + _role(template="leaf.md"))
    _write_scenario(env, "middle", "steps:\n" + _role(name="second") + _calls("leaf"))
    _write_scenario(env, "top", "steps:\n" + _role(name="first") + _calls("middle"))

    loaded = main_module._load_run(tmp_path, "top", [])

    assert set(loaded.templates) == {"t.md", "leaf.md"}


def _refused_load(env, argument_texts=()):
    """The refusal of loading the scenario `top`."""
    with pytest.raises(ScenarioRefusal) as caught:
        main_module._load_run(env.project, "top", list(argument_texts))
    return str(caught.value)


def test_a_called_role_step_may_not_name_what_its_own_scenario_fills_later(tmp_path):
    env = SimpleNamespace(project=tmp_path)
    _write_template(env, "t.md", "Work in {project}.\n")
    _write_template(env, "uses.md", "Read {shared}.\n")
    _write_scenario(env, "inner", "steps:\n" + _role(template="uses.md") + _role(name="shared"))
    _write_scenario(env, "top", "steps:\n" + _role(name="shared") + _calls("inner"))

    assert "{shared}" in _refused_load(env)


def test_a_called_role_step_may_name_a_value_that_runs_on_though_its_own_scenario_prints_it_later(tmp_path):
    env = SimpleNamespace(project=tmp_path)
    _write_template(env, "uses.md", "Landed so far: {tasks}.\n")
    _write_scenario(
        env, "inner", _DECLARE_ROADMAP + "steps:\n" + _role(template="uses.md") + "  - command: land\n",
    )
    _write_scenario(env, "top", _DECLARE_ROADMAP + "steps:\n  - command: next-task\n" + _calls("inner"))

    loaded = main_module._load_run(tmp_path, "top", ["roadmap=ROADMAP"])

    assert set(loaded.templates) == {"uses.md"}


def test_a_called_role_step_may_not_name_an_argument_only_its_caller_declares(tmp_path):
    env = SimpleNamespace(project=tmp_path)
    _write_template(env, "uses.md", "Read {lens}.\n")
    _write_scenario(env, "inner", "steps:\n" + _role(template="uses.md"))
    _write_scenario(env, "top", "arguments: [lens]\nsteps:\n" + _calls("inner"))

    assert "{lens}" in _refused_load(env, ["lens=x"])


def test_a_template_is_checked_at_every_place_its_scenario_is_called_from(tmp_path):
    """The first call of `inner` has `held` before it; the second, inside a
    scenario that fills `held` itself, has not."""
    env = SimpleNamespace(project=tmp_path)
    _write_template(env, "t.md", "Work in {project}.\n")
    _write_template(env, "uses.md", "Read {held}.\n")
    _write_scenario(env, "inner", "steps:\n" + _role(template="uses.md"))
    _write_scenario(env, "filler", "steps:\n" + _calls("inner") + _role(name="held"))
    _write_scenario(env, "top", "steps:\n" + _role(name="held") + _calls("inner") + _calls("filler"))

    assert "{held}" in _refused_load(env)


@pytest.mark.parametrize(("word", "placeholder"), [
    ("{later}", "{later}"),
    ("--to={team}", "{team}"),
], ids=["a-later-step", "the-team"])
def test_a_called_programs_word_outside_the_closed_set_is_refused_by_its_place(tmp_path, word, placeholder):
    env = SimpleNamespace(project=tmp_path)
    inner = _write_scenario(
        env, "inner",
        "steps:\n" + _program("tidy") + _program("slicer", "next", word) + _program("tidy", name="later"),
    )
    _write_scenario(env, "top", "steps:\n" + _calls("inner"))

    assert _refused_load(env) == (
        f"The scenario file is refused: {inner}: steps[1].program[2] "
        f"holds a placeholder outside the closed set: {placeholder}"
    )


def test_a_role_step_after_a_call_may_name_what_the_call_leaves():
    def call(name, scenario):
        return Step("scenario", name, call=ScenarioCall(name, Path(f"{name}.yaml"), scenario))

    deepest = Scenario(steps=(_named_role("a", "deep"), Step("command", "c", prints=("task",))))
    inner = Scenario(steps=(_named_role("b", "near"), call("deepest", deepest)))
    after = Step("role", "r", {"template": "t.md"})
    scenario = Scenario(steps=(call("inner", inner), after))

    assert main_module._step_names(scenario)[-1] == (after, ("near", "deep", "task"))


@pytest.mark.parametrize("inner", [
    "steps:\n  - cycle:\n      until: done\n      bound: absent\n      steps:\n"
    "        - role: planner\n          template: t.md\n",
    "steps:\n" + _role() + "    texts: [no-such-text]\n",
], ids=["bound", "text"])
def test_a_check_after_the_settings_names_the_called_file(tmp_path, inner):
    env = SimpleNamespace(project=tmp_path)
    _write_template(env, "t.md", "Work in {project}.\n")
    path = _write_scenario(env, "inner", inner)
    _write_scenario(env, "top", "steps:\n" + _calls("inner"))

    with pytest.raises(ScenarioRefusal) as caught:
        _checked_texts(env, "top")

    assert str(path) in str(caught.value)


def test_run_announces_a_called_scenario_that_shadows_a_shipped_one_once(tmp_path, capsys):
    env = SimpleNamespace(project=tmp_path)
    _write_template(env, "t.md", "Work in {project}.\n")
    path = _write_scenario(env, "test", "steps:\n" + _role())
    _write_scenario(env, "top", "steps:\n" + _calls("test") + _calls("test"))

    main_module._load_run(tmp_path, "top", [])

    line = f"Scenario 'test': the project's {path} runs in place of the shipped one"
    assert capsys.readouterr().out.splitlines() == [line]


# ---------------------------------------------------------------------------
# What an alert of a run says of the run
# ---------------------------------------------------------------------------


def _alert_texts(monkeypatch):
    """The texts the run's alerts are given, in order, with a fixed elapsed time.
    Called after `completion_env`, whose own recorders it lies over."""
    texts = []

    def record(common, outcome, project, detail, run_summary):
        texts.append(compose(outcome, project, detail, run_summary))

    monkeypatch.setattr(main_module, "report", record)
    monkeypatch.setattr(alert_step_module, "report", record)
    monkeypatch.setattr(runtime_module, "report", record)
    monkeypatch.setattr(runtime_module, "_fmt_elapsed", lambda seconds: "41m 10s")
    return texts


def test_an_alert_of_a_called_scenario_says_the_scenario_the_run_was_started_with(completion_env, monkeypatch):
    env = completion_env
    texts = _alert_texts(monkeypatch)
    _write_named_roadmap(env.project, "alice")
    _write_scenario(
        env, "inner",
        _DECLARE_ROADMAP + "steps:\n  - command: next-task\n  - alert: task\n  - alert: done\n",
    )
    _write_scenario(env, "top", "arguments: [source]\nsteps:\n" + _calls("inner", "{roadmap: alice}"))

    class TaskCommand:
        def __init__(self, **kwargs):
            pass

        def __call__(self, call):
            return StepResult("task", {"task": "1.2"})

    monkeypatch.setattr(main_module, "CommandStep", TaskCommand)

    _scenario_cli(env, monkeypatch, "top", roadmap=None, args=["source=billing"])

    assert texts == [
        "Completed: target\nalice 1.2\nRan for 41m 10s",
        "Finished: target\ntop, source=billing · Ran for 41m 10s",
    ]


def test_a_halt_of_a_run_says_the_scenario_and_its_arguments_and_no_count(completion_env, monkeypatch):
    env = completion_env
    texts = _alert_texts(monkeypatch)
    _write_scenario(env, "plain", _DECLARE_ROADMAP + "steps:\n  - command: next-task\n")

    with pytest.raises(SystemExit) as caught:
        _scenario_cli(env, monkeypatch, "plain")

    assert caught.value.code == 0
    assert texts == ["Halted: target\nThe roadmap does not exist\nplain, roadmap=ROADMAP · Ran for 41m 10s"]


def test_the_shipped_implement_with_no_open_task_says_that_none_was_done(completion_env, monkeypatch):
    env = completion_env
    env.scenario_settings = _head_roles(env)
    texts = _alert_texts(monkeypatch)
    _completion_roadmap(env, content="- [x] **Finished** — already complete\n")
    monkeypatch.setattr(main_module, "_build_players", lambda *args, **kwargs: FakeAgentBackend())

    _scenario_cli(env, monkeypatch, "implement")

    assert texts == ["Finished: target\nimplement, roadmap=ROADMAP · Ran for 41m 10s · 0 tasks done"]


_COUNTING = _DECLARE_ROADMAP + 'summary: "{tasks} tasks done"\nsteps:\n  - command: next-task\n'


def test_a_halt_before_the_first_step_says_the_count_the_kept_record_holds(completion_env, monkeypatch):
    env = completion_env
    texts = _alert_texts(monkeypatch)
    _write_scenario(env, "plain", _COUNTING)
    _kept_record(env, "plain").write(["0-next-task"], {}, {"tasks": "3"})

    with pytest.raises(SystemExit) as caught:
        _scenario_cli(env, monkeypatch, "plain")

    assert caught.value.code == 0
    assert texts == [
        "Halted: target\nThe roadmap does not exist\nplain, roadmap=ROADMAP · Ran for 41m 10s · 3 tasks done",
    ]


def test_a_record_that_cannot_be_read_halts_ahead_of_a_missing_roadmap_and_with_no_count(completion_env, monkeypatch):
    env = completion_env
    texts = _alert_texts(monkeypatch)
    _write_scenario(env, "plain", _COUNTING)
    path = _kept_record(env, "plain").path
    path.parent.mkdir(parents=True)
    path.write_text("{", encoding="utf-8")

    with pytest.raises(SystemExit) as caught:
        _scenario_cli(env, monkeypatch, "plain")

    assert caught.value.code == 0
    assert texts == [
        "Halted: target\nThe run's record could not be read\nplain, roadmap=ROADMAP · Ran for 41m 10s",
    ]


def test_a_force_quit_says_the_scenario_and_the_count_the_run_holds_then(completion_env, monkeypatch):
    env = completion_env
    texts = _alert_texts(monkeypatch)
    _write_scenario(env, "plain", _COUNTING)
    _completion_roadmap(env)

    def pressed_twice(scenario, kinds, record, start, stop_requested, bounds, arguments, kinds_by_call, tell_values):
        tell_values({"tasks": "2"})
        # Called and not signalled: with no handler installed a signal would end
        # the test run.
        runtime_module._handle_sigint(None, None)
        runtime_module._handle_sigint(None, None)

    monkeypatch.setattr(main_module, "run_scenario", pressed_twice)

    with pytest.raises(SystemExit) as caught:
        _scenario_cli(env, monkeypatch, "plain")

    assert caught.value.code == 1
    assert texts == ["Force-quit: target\nplain, roadmap=ROADMAP · Ran for 41m 10s · 2 tasks done"]


def test_a_halt_of_the_script_engine_says_the_time_and_the_tasks_done(completion_env, monkeypatch):
    env = completion_env
    texts = _alert_texts(monkeypatch)
    _completion_roadmap(env, content="- [ ] **Pending** — unfinished\n")

    def halt(project, task, effective_mode):
        raise HaltError("original halt")

    env.process = halt
    with pytest.raises(SystemExit) as caught:
        _completion_cli(env, monkeypatch)

    assert caught.value.code == 0
    assert texts == ["Halted: target\noriginal halt\nRan for 41m 10s · 0 tasks done"]
