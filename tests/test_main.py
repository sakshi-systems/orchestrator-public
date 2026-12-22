"""Unit tests for the run's flow: resume and step detection, the task flow and its
printed choices, and the usage, layout and command-line helpers around them."""

import dataclasses
import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest
from pathlib import Path

from orchestrator import claude_cli as claude_module
from orchestrator import codex_cli as codex_module
from orchestrator import layout as layout_module
from orchestrator import main as main_module
from orchestrator import pipeline as pipeline_module
from orchestrator import state
from orchestrator import surface as surface_module
from orchestrator import usage as usage_module
from orchestrator import user_slug as user_slug_module
from orchestrator.agents import REVIEW_VERIFY, TEST_RUN_VERIFY, Planner, SpecLayer
from orchestrator.errors import EscalationError, HaltError, HeadNotReachedError, PipelineStopError, RateLimitError, RunStoppedError
from orchestrator.common_settings import load_common_settings
from orchestrator.config import OrchestratorConfig, load_config, role_runtimes
from orchestrator.layout import (
    _artifact_subdir,
    _resolve_run_roadmap_relpath,
    _roadmap_relpath,
    _tests_sibling,
)
from orchestrator.notify import Outcome
from orchestrator.protocol import _read_sessions
from orchestrator.pipeline import (
    CLOSURE_OWED,
    IMPLEMENT_MODE,
    NO_TASK,
    TEST_MODE,
    _artifact_dir,
    _next_number,
    process_task,
)
from orchestrator.resume import (
    _detect_step,
    _validate_sidecar_step,
)
from orchestrator.implementer_result import HermesResult, WorkingTreeResult
from orchestrator.role_backend import RoleRoutedBackend
from orchestrator.courier import non_send_reason
from orchestrator.locator import HeadIdentity, LocatorFault, read_address
from orchestrator.usage import Reading, _parse_pct, read_claude_usage, read_codex_usage, reached
from orchestrator.agents import _load_prompt
from orchestrator.instructions import load_shared_prompt
from orchestrator.ports import Repository, RoleSetting
from orchestrator.roles import AgentRole
from orchestrator.scenario_settings import load_scenario_settings as real_load_scenario_settings
from tests.conftest import git_in
from orchestrator.roadmap import mark_done, validate_roadmap_path
from orchestrator.run_record import RunRecord
from orchestrator.scenario_run import StartPoint
from tests.fakes import FakeAgentBackend, FakeUsageWatcher, common_settings, fake_usage_watcher_class, orchestrator_config, scenario_settings, shipped_agents
from tests.test_config import _write_config, _write_run_settings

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


def test_validate_empty_string_returns_empty(tmp_path):
    """Should return '' when step_value is '' (empty input short-circuits)."""
    prd, art = _dirs(tmp_path)
    assert _call("", prd, art) == ""


def test_validate_planned_n_returns_planned_n(tmp_path):
    """Should return 'planned:2' when step_value is 'planned:2'."""
    prd, art = _dirs(tmp_path)
    assert _call("planned:2", prd, art) == "planned:2"


def test_validate_implemented_n_returns_implemented_n(tmp_path):
    """Should return 'implemented:2' when step_value is 'implemented:2'."""
    prd, art = _dirs(tmp_path)
    assert _call("implemented:2", prd, art) == "implemented:2"


def test_validate_planned_malformed_n_halts(tmp_path):
    """Should halt when step_value is 'planned:abc' (a malformed counter never clears the marker)."""
    prd, art = _dirs(tmp_path)
    with pytest.raises(HaltError):
        _call("planned:abc", prd, art)


def test_validate_implemented_malformed_n_halts(tmp_path):
    """Should halt when step_value is 'implemented:abc' (a malformed counter never clears the marker)."""
    prd, art = _dirs(tmp_path)
    with pytest.raises(HaltError):
        _call("implemented:abc", prd, art)


def test_validate_unknown_value_passthrough(tmp_path):
    """Should return 'some_unknown_value' when step_value is unrecognized (pass-through to plan-review detection)."""
    prd, art = _dirs(tmp_path)
    assert _call("some_unknown_value", prd, art) == "some_unknown_value"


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


def test_validate_plan_review_failed_malformed_n_halts(tmp_path):
    """Should halt when step_value is 'plan_review_failed:abc' (a malformed counter never clears the marker)."""
    prd, art = _dirs(tmp_path)
    with pytest.raises(HaltError):
        _call("plan_review_failed:abc", prd, art)


MALFORMED_COUNTERS = ["", "0", "-1", "+1", " 1", "1_0", "1:2", "\u00b2", "\u0663"]


@pytest.mark.parametrize("prefix", ["planned:", "plan_review_failed:", "review_failed:"])
@pytest.mark.parametrize("suffix", MALFORMED_COUNTERS)
def test_validate_malformed_counters_halt(tmp_path, prefix, suffix):
    """A recognized marker with a non-positive, non-ASCII-digit or compound counter halts."""
    prd, art = _dirs(tmp_path)
    with pytest.raises(HaltError, match="malformed attempt counter"):
        _call(prefix + suffix, prd, art)


@pytest.mark.parametrize("suffix", MALFORMED_COUNTERS)
def test_detect_malformed_counter_halts_instead_of_falling_back(tmp_path, suffix):
    """A malformed counter on a recognized marker halts even with artifacts that would let inference proceed."""
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": "planned:" + suffix}))
    (prd / f"{DMS_SEQ}-{DMS_SLUG}-plan-review-1.md").write_text("Fine\n\nPLAN_REVIEW_PASS")
    with pytest.raises(HaltError, match="malformed attempt counter"):
        _detect_task_step(DMS_SEQ, DMS_SLUG, plan_path, prd, rv)


# ---------------------------------------------------------------------------
# _validate_sidecar_step — plan_reviewed requires a passing plan-review file
# ---------------------------------------------------------------------------


def test_validate_plan_reviewed_with_passing_file(tmp_path):
    """Should return 'plan_reviewed' when a plan-review file content ends with PLAN_REVIEW_PASS."""
    prd, art = _dirs(tmp_path)
    (prd / "01-slug-plan-review-1.md").write_text("Some review notes\n\nPLAN_REVIEW_PASS")
    assert _call("plan_reviewed", prd, art) == "plan_reviewed"


def test_validate_plan_reviewed_no_files(tmp_path):
    """Should return '' when step_value is 'plan_reviewed' but no plan-review files exist."""
    prd, art = _dirs(tmp_path)
    assert _call("plan_reviewed", prd, art) == ""


# ---------------------------------------------------------------------------
# _validate_sidecar_step — review_failed:N gated on the review artifact file
# ---------------------------------------------------------------------------


def test_validate_review_failed_file_present(tmp_path):
    """Should return 'review_failed:1' when reviews/01-slug-review-1.md exists."""
    prd, art = _dirs(tmp_path)
    (art / "01-slug-review-1.md").write_text("review content")
    assert _call("review_failed:1", prd, art) == "review_failed:1"


def test_validate_review_failed_file_missing(tmp_path):
    """Should return '' when step_value is 'review_failed:1' but the review file is missing."""
    prd, art = _dirs(tmp_path)
    assert _call("review_failed:1", prd, art) == ""


# ---------------------------------------------------------------------------
# _validate_sidecar_step — escalated is always valid — a terminal, unindexed step
# ---------------------------------------------------------------------------


def test_validate_escalated_always_valid(tmp_path):
    """Should return 'escalated' as-is, with no artifact to check against disk."""
    prd, art = _dirs(tmp_path)
    assert _call("escalated", prd, art) == "escalated"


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


def test_session_pattern_decimal_percentage():
    """Should return 12.3 when session pattern matches a decimal 'Current session: 12.3%'."""
    result = _parse_pct("Current session: 12.3%", SESSION_PATTERN)
    assert result == 12.3


def test_successful_match_returns_float_instance():
    """Should return a float instance (not a string) on a successful match."""
    result = _parse_pct("Current session: 50%", SESSION_PATTERN)
    assert isinstance(result, float)


# ---------------------------------------------------------------------------
# _parse_pct — non-matching input returns None
# ---------------------------------------------------------------------------


def test_no_match_unrelated_text():
    """Should return None when session pattern finds no match in unrelated text."""
    result = _parse_pct("No usage data available.", SESSION_PATTERN)
    assert result is None


def test_no_match_unrelated_digits():
    """Should return None when text contains unrelated digits 'used 5 tokens' and does not match the session pattern."""
    result = _parse_pct("used 5 tokens today", SESSION_PATTERN)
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

    origin = project.parent / f"{project.name}-origin.git"
    git_in(project.parent, "init", "--bare", "-b", "main", str(origin))
    git_in(project, "remote", "add", "origin", str(origin))
    git_in(project, "push", "-q", "origin", "HEAD:refs/heads/main")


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


def test_detect_task_step_sidecar_planned_2_returns_plan_review_2(tmp_path):
    """Should return ("plan_review", 2, plan_path) when sidecar step is "planned:2"."""
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": "planned:2"}))
    step, counter, returned_path = _detect_task_step(
        DMS_SEQ, DMS_SLUG, plan_path, prd, rv
    )
    assert step == "plan_review"
    assert counter == 2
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


def test_detect_task_step_sidecar_implemented_3_returns_review_3(tmp_path):
    """Should return ("review", 3, plan_path) when sidecar step is "implemented:3"."""
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": "implemented:3"}))
    step, counter, returned_path = _detect_task_step(
        DMS_SEQ, DMS_SLUG, plan_path, prd, rv
    )
    assert step == "review"
    assert counter == 3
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
# Fall-through to plan-review detection: latest plan-review not passing
# ---------------------------------------------------------------------------


def test_detect_task_step_plan_review_not_passing_returns_plan(tmp_path):
    """Should return ("plan", 2, plan_path) when no sidecar step and the latest plan-review does not end with PLAN_REVIEW_PASS."""
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    (prd / f"{DMS_SEQ}-{DMS_SLUG}-plan-review-1.md").write_text("Review notes, not passing")
    step, counter, returned_path = _detect_task_step(
        DMS_SEQ, DMS_SLUG, plan_path, prd, rv
    )
    assert step == "plan"
    assert counter == 2
    assert returned_path == plan_path


# ---------------------------------------------------------------------------
# Fall-through to plan-review detection: latest plan-review passing
# ---------------------------------------------------------------------------


def test_detect_task_step_passing_review_without_sidecar_step_returns_implement(tmp_path):
    """Should return ("implement", 1, plan_path) when no sidecar step and both a passing plan-review and a passing review sit on disk.
    Reading a verify output as completion would close a task whose implementation was never made."""
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    (prd / f"{DMS_SEQ}-{DMS_SLUG}-plan-review-1.md").write_text("Review notes\n\nPLAN_REVIEW_PASS")
    (rv / f"{DMS_SEQ}-{DMS_SLUG}-review-1.md").write_text("Review notes\n\nREVIEW_PASS")
    step, counter, returned_path = _detect_task_step(
        DMS_SEQ, DMS_SLUG, plan_path, prd, rv
    )
    assert (step, counter, returned_path) == ("implement", 1, plan_path)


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
# _detect_task_step — canonical slug/seq resolution on mismatch
# ---------------------------------------------------------------------------


def test_detect_task_step_canonical_path_resolution(tmp_path):
    """Should resolve canonical plan path to 01-slug.md and return ("plan_review", 1, that path) when caller passes seq="02" and plan_path=02-slug.md."""
    prd, rv, plan_path_01 = _dms_dirs(tmp_path)
    plan_path_01.write_text("# Plan content")
    # Only 01-slug.md exists; 02-slug.md does not
    plans_dir = plan_path_01.parent
    plan_path_02 = plans_dir / "02-slug.md"
    # No sidecar, no plan-review files → falls through to "plan_review"
    step, counter, returned_path = _detect_task_step(
        "02", DMS_SLUG, plan_path_02, prd, rv
    )
    assert step == "plan_review"
    assert counter == 1
    assert returned_path == plan_path_01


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


def test_detect_task_step_lowest_plan_without_done_is_adopted(tmp_path):
    """With a `done` plan below and two in-flight plans above, the lowest in-flight one is adopted."""
    prd, rv, plan_path_01 = _dms_dirs(tmp_path)
    plans_dir = plan_path_01.parent
    plan_path_02 = plans_dir / "02-slug.md"
    plan_path_03 = plans_dir / "03-slug.md"
    for path, step_value in (
        (plan_path_01, "done"), (plan_path_02, "planned:1"), (plan_path_03, "planned:1"),
    ):
        path.write_text("# Plan content")
        path.with_suffix(".json").write_text(json.dumps({"step": step_value}))
    step, counter, returned_path = _detect_task_step(
        "04", DMS_SLUG, plans_dir / "04-slug.md", prd, rv
    )
    assert (step, counter, returned_path) == ("plan_review", 1, plan_path_02)


# ---------------------------------------------------------------------------
# Attempt limits: explicit counters are checked against max_iterations
# ---------------------------------------------------------------------------


def _seed_sidecar(plan_path: Path, step: str) -> None:
    plan_path.write_text("# Plan")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": step}))


def test_detect_planned_leading_zero_read_by_value(tmp_path):
    prd, rv, plan_path = _dms_dirs(tmp_path)
    _seed_sidecar(plan_path, "planned:02")
    step, counter, _ = _detect_task_step(DMS_SEQ, DMS_SLUG, plan_path, prd, rv)
    assert (step, counter) == ("plan_review", 2)


def test_detect_planned_at_bound_resumes_plan_review(tmp_path):
    prd, rv, plan_path = _dms_dirs(tmp_path)
    _seed_sidecar(plan_path, "planned:3")
    step, counter, _ = _detect_task_step(DMS_SEQ, DMS_SLUG, plan_path, prd, rv)
    assert (step, counter) == ("plan_review", 3)


def test_detect_plan_review_failed_in_budget_resumes_revision(tmp_path):
    prd, rv, plan_path = _dms_dirs(tmp_path)
    _seed_sidecar(plan_path, "plan_review_failed:2")
    (prd / f"{DMS_SEQ}-{DMS_SLUG}-plan-review-2.md").write_text("Findings")
    step, counter, _ = _detect_task_step(DMS_SEQ, DMS_SLUG, plan_path, prd, rv)
    assert (step, counter) == ("plan", 3)


@pytest.mark.parametrize("step_value", ["planned:4", "implemented:4", "review_failed:3"])
def test_detect_explicit_counter_past_budget_halts(tmp_path, step_value):
    prd, rv, plan_path = _dms_dirs(tmp_path)
    _seed_sidecar(plan_path, step_value)
    (rv / f"{DMS_SEQ}-{DMS_SLUG}-review-3.md").write_text("Findings")
    with pytest.raises(HaltError, match="exceeds the attempt budget"):
        _detect_task_step(DMS_SEQ, DMS_SLUG, plan_path, prd, rv)


def test_detect_test_run_failed_at_bound_halts(tmp_path):
    prd, trd, plan_path = _dms_dirs(tmp_path)
    _seed_sidecar(plan_path, "test_run_failed:3")
    (trd / f"{DMS_SEQ}-{DMS_SLUG}-test-3.txt").write_text("FAIL")
    with pytest.raises(HaltError, match="exceeds the attempt budget"):
        _detect_test_task_step(DMS_SEQ, DMS_SLUG, plan_path, prd, trd)


def test_detect_plan_review_failed_at_bound_halts_even_when_review_missing(tmp_path):
    """The artifact fallback would return ('plan', 3); the explicit exhausted counter halts first."""
    prd, rv, plan_path = _dms_dirs(tmp_path)
    _seed_sidecar(plan_path, "plan_review_failed:3")
    for n in (1, 2):
        (prd / f"{DMS_SEQ}-{DMS_SLUG}-plan-review-{n}.md").write_text("Findings")
    with pytest.raises(HaltError, match="exceeds the attempt budget"):
        _detect_task_step(DMS_SEQ, DMS_SLUG, plan_path, prd, rv)


def test_detect_stale_in_budget_marker_still_falls_back_to_artifacts(tmp_path):
    prd, rv, plan_path = _dms_dirs(tmp_path)
    _seed_sidecar(plan_path, "plan_review_failed:2")
    (prd / f"{DMS_SEQ}-{DMS_SLUG}-plan-review-1.md").write_text("Findings")
    step, counter, _ = _detect_task_step(DMS_SEQ, DMS_SLUG, plan_path, prd, rv)
    assert (step, counter) == ("plan", 2)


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


def test_detect_test_task_step_no_plan_file_returns_plan(tmp_path):
    """Should return ("plan", 1, plan_path) when the plan file does not exist."""
    prd, trd, plan_path = _dtms_dirs(tmp_path)
    # plan_path intentionally not created on disk
    step, counter, returned_path = _detect_test_task_step(
        DTMS_SEQ, DTMS_SLUG, plan_path, prd, trd
    )
    assert step == "plan"
    assert counter == 1
    assert returned_path == plan_path


def test_detect_test_task_step_sidecar_plan_reviewed_returns_implement(tmp_path):
    """Should return ("implement", 1, plan_path) when sidecar step is "plan_reviewed" and a passing plan-review file is present."""
    prd, trd, plan_path = _dtms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": "plan_reviewed"}))
    (prd / f"{DTMS_SEQ}-{DTMS_SLUG}-plan-review-1.md").write_text(
        "Review notes\n\nPLAN_REVIEW_PASS"
    )
    step, counter, returned_path = _detect_test_task_step(
        DTMS_SEQ, DTMS_SLUG, plan_path, prd, trd
    )
    assert step == "implement"
    assert counter == 1
    assert returned_path == plan_path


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


def test_detect_test_task_step_sidecar_planned_returns_plan_review(tmp_path):
    """Should return ("plan_review", 1, plan_path) when sidecar step is "planned"."""
    prd, trd, plan_path = _dtms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": "planned"}))
    step, counter, returned_path = _detect_test_task_step(
        DTMS_SEQ, DTMS_SLUG, plan_path, prd, trd
    )
    assert step == "plan_review"
    assert counter == 1
    assert returned_path == plan_path


def test_detect_test_task_step_sidecar_plan_review_failed_returns_plan(tmp_path):
    """Should return ("plan", 3, plan_path) when sidecar step is "plan_review_failed:2" and plan-reviews/01-slug-plan-review-2.md is present."""
    prd, trd, plan_path = _dtms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": "plan_review_failed:2"}))
    (prd / f"{DTMS_SEQ}-{DTMS_SLUG}-plan-review-2.md").write_text("review content")
    step, counter, returned_path = _detect_test_task_step(
        DTMS_SEQ, DTMS_SLUG, plan_path, prd, trd
    )
    assert step == "plan"
    assert counter == 3
    assert returned_path == plan_path


# ---------------------------------------------------------------------------
# Fall-through to plan-review detection
# ---------------------------------------------------------------------------


def test_detect_test_task_step_no_plan_review_files_returns_plan_review(tmp_path):
    """Should return ("plan_review", 1, plan_path) when no sidecar step and no plan-review files exist."""
    prd, trd, plan_path = _dtms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    step, counter, returned_path = _detect_test_task_step(
        DTMS_SEQ, DTMS_SLUG, plan_path, prd, trd
    )
    assert step == "plan_review"
    assert counter == 1
    assert returned_path == plan_path


def test_detect_test_task_step_plan_review_not_passing_returns_plan(tmp_path):
    """Should return ("plan", 2, plan_path) when no sidecar step and the latest plan-review does not end with PLAN_REVIEW_PASS."""
    prd, trd, plan_path = _dtms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    (prd / f"{DTMS_SEQ}-{DTMS_SLUG}-plan-review-1.md").write_text("Review notes, not passing")
    step, counter, returned_path = _detect_test_task_step(
        DTMS_SEQ, DTMS_SLUG, plan_path, prd, trd
    )
    assert step == "plan"
    assert counter == 2
    assert returned_path == plan_path


def test_detect_test_task_step_passing_test_run_without_sidecar_step_returns_implement(tmp_path):
    """Should return ("implement", 1, plan_path) when no sidecar step and both a passing plan-review and a passing test run sit on disk.
    Reading a verify output as completion would close a task whose implementation was never made (a test run on an unimplemented tree can pass)."""
    prd, trd, plan_path = _dtms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    (prd / f"{DTMS_SEQ}-{DTMS_SLUG}-plan-review-1.md").write_text("Review notes\n\nPLAN_REVIEW_PASS")
    (trd / f"{DTMS_SEQ}-{DTMS_SLUG}-test-1.txt").write_text("Test output\n\nTEST_PASS")
    step, counter, returned_path = _detect_test_task_step(
        DTMS_SEQ, DTMS_SLUG, plan_path, prd, trd
    )
    assert (step, counter, returned_path) == ("implement", 1, plan_path)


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


def test_cli_generic_exception_routes_to_errored_and_reraises(monkeypatch):
    """Should record Outcome.ERRORED and re-raise a generic Exception."""
    recorded = _run_cli_with(monkeypatch, ValueError("boom"))
    with pytest.raises(ValueError):
        main_module.cli()
    assert recorded and recorded[-1][0] is Outcome.ERRORED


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


def test_a_claude_figure_over_its_threshold_is_reached_and_raises_nothing(monkeypatch):
    """`reached(read_claude_usage(common))` returns the over-threshold reading of the
    five-hour window, and the reader raises nothing for it."""
    common = common_settings(usage_threshold_5h=90, usage_threshold_weekly=95)

    monkeypatch.setattr(usage_module, "_run_usage_probe", lambda: "Current session: 99%")

    assert reached(read_claude_usage(common)) == Reading("five-hour", 99.0, 90.0)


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

    monkeypatch.setattr(pipeline_module, "mark_done", _fail_if_called)
    monkeypatch.setattr(pipeline_module, "commit_task", _fail_if_called)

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
        process_task(tmp_path, _TaskStub(), 1, config, backend=FakeAgentBackend(), alerts=common_settings(), implementer_result=WorkingTreeResult(), tree=(Repository(directory=tmp_path, folder=None),))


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

    monkeypatch.setattr(pipeline_module, "mark_done", _record)
    monkeypatch.setattr(pipeline_module, "commit_task", _record)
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

    process_task(tmp_path, _TaskStub(), 1, config, backend=FakeAgentBackend(), alerts=common_settings(), implementer_result=WorkingTreeResult(), tree=(Repository(directory=tmp_path, folder=None),))

    assert recorded == ["implemented:1", "done"]


def test_process_task_resume_past_max_iterations_raises_halt_error(tmp_path):
    """Resuming after an exhausted review cycle halts before any role runs and leaves the sidecar untouched."""
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    sidecar = plan_path.with_suffix(".json")
    sidecar.write_text(json.dumps({"step": "review_failed:3"}))
    (rv / f"{DMS_SEQ}-{DMS_SLUG}-review-3.md").write_text("review content")
    (prd / f"{DMS_SEQ}-{DMS_SLUG}-plan-review-1.md").write_text(
        "Review notes\n\nPLAN_REVIEW_PASS"
    )
    before = sidecar.read_bytes()

    config = orchestrator_config(
        max_iterations=3,
        enable_phase_sessions=False,
    )

    class _TaskStub:
        slug = DMS_SLUG
        title = "Some task"
        description = "Some description"
        line_number = 0

    backend = FakeAgentBackend()
    with pytest.raises(HaltError):
        process_task(tmp_path, _TaskStub(), 1, config, backend=backend, alerts=common_settings(), implementer_result=WorkingTreeResult(), tree=(Repository(directory=tmp_path, folder=None),))

    assert backend.calls == []
    assert sidecar.read_bytes() == before


# ---------------------------------------------------------------------------
# The roadmap guard's normalization of the default pair's dotted aliases
# ---------------------------------------------------------------------------


def _config_with_roadmap_path(roadmap_path):
    return orchestrator_config(
        max_iterations=3,
        enable_phase_sessions=False,
        roadmap_path=roadmap_path,
    )


def test_guard_normalizes_the_dotted_default_alias_to_the_flat_namespace():
    """Should normalize './ROADMAP.md' to 'ROADMAP.md', so the dotted alias and
    the plain spelling select the same roadmap, flat artifact namespace and
    test sibling."""
    relpath = validate_roadmap_path("./ROADMAP.md", Path("run-settings/alice.json"))
    assert relpath == "ROADMAP.md"
    assert _artifact_subdir(relpath) is None
    assert _tests_sibling(relpath) == "ROADMAP_TESTS.md"


def test_guard_normalizes_the_dotted_tests_alias_to_the_flat_namespace():
    """Should normalize the test pair's dotted alias the same way."""
    relpath = validate_roadmap_path("./ROADMAP_TESTS.md", Path("run-settings/alice.json"))
    assert relpath == "ROADMAP_TESTS.md"
    assert _artifact_subdir(relpath) is None


# ---------------------------------------------------------------------------
# _resolve_run_roadmap_relpath: the named file's existence
# ---------------------------------------------------------------------------


def _write_named_roadmap(project, slug, first_line="> Owner: alice@example.com"):
    path = project / ".ai-factory" / "roadmaps" / f"{slug}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{first_line}\n\n- [ ] **Task** — one\n")
    return path


def test_resolve_run_roadmap_relpath_returns_an_existing_roadmap_unchanged(tmp_path):
    _write_named_roadmap(tmp_path, "alice")
    assert _resolve_run_roadmap_relpath(tmp_path, "roadmaps/alice.md") == "roadmaps/alice.md"


def test_resolve_run_roadmap_relpath_with_missing_file_halts_naming_it(tmp_path):
    with pytest.raises(HaltError) as exc:
        _resolve_run_roadmap_relpath(tmp_path, "roadmaps/alice.md")
    assert str(exc.value).startswith("The roadmap does not exist")
    assert ".ai-factory/roadmaps/alice.md" in str(exc.value)


# ---------------------------------------------------------------------------
# _tests_sibling: derive the test-roadmap sibling from the roadmap in play
# ---------------------------------------------------------------------------


def test_tests_sibling_default_pair_is_special_cased():
    """Should map 'ROADMAP.md' to 'ROADMAP_TESTS.md' (not '-tests' suffixing)."""
    assert _tests_sibling("ROADMAP.md") == "ROADMAP_TESTS.md"


def test_tests_sibling_named_roadmap_uses_suffix():
    """Should map a named roadmap to its '-tests' suffixed sibling in the same directory."""
    assert _tests_sibling("roadmaps/john-doe.md") == "roadmaps/john-doe-tests.md"


# ---------------------------------------------------------------------------
# _artifact_subdir: key artifact dirs by the roadmap file's stem; default pair stays flat
# ---------------------------------------------------------------------------


def test_artifact_subdir_default_roadmap_is_flat():
    """Should return None for the default 'ROADMAP.md' (byte-stable flat layout)."""
    assert _artifact_subdir("ROADMAP.md") is None


def test_artifact_subdir_default_tests_roadmap_is_flat():
    """Should return None for the default 'ROADMAP_TESTS.md' (byte-stable flat layout)."""
    assert _artifact_subdir("ROADMAP_TESTS.md") is None


def test_artifact_subdir_named_roadmap_uses_stem():
    """Should key a named roadmap's artifacts by its stem."""
    assert _artifact_subdir("roadmaps/john-doe.md") == "john-doe"


def test_artifact_subdir_named_tests_roadmap_uses_stem():
    """Should key a named test-roadmap sibling by its main roadmap's stem (one stem per roadmap pair)."""
    assert _artifact_subdir("roadmaps/john-doe-tests.md") == "john-doe"


def test_artifact_subdir_explicit_path_tests_sibling_uses_stem():
    """Should key an explicit, non-'roadmaps/' roadmap's test sibling by its main roadmap's stem."""
    assert _artifact_subdir("custom-tests.md") == "custom"


def test_artifact_subdir_track_file_uses_stem():
    """Should key any other roadmap file (e.g. a track file) by its stem."""
    assert _artifact_subdir("ROADMAP.watch.md") == "ROADMAP.watch"


# ---------------------------------------------------------------------------
# _roadmap_relpath: a declared roadmap's name maps to its file
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name, relpath",
    [
        ("ROADMAP", "ROADMAP.md"),
        ("ROADMAP_TESTS", "ROADMAP_TESTS.md"),
        ("alice", "roadmaps/alice.md"),
        ("alice-tests", "roadmaps/alice-tests.md"),
    ],
)
def test_roadmap_relpath_maps_a_declared_name_to_its_file(name, relpath):
    """The default pair keeps its flat file; any other name is a roadmap under
    roadmaps/, a named test roadmap's slug among them."""
    assert _roadmap_relpath(name) == relpath


# ---------------------------------------------------------------------------
# _artifact_dir: one derivation for every artifact directory; pure, creates nothing
# ---------------------------------------------------------------------------


def test_artifact_dir_flat_mode_has_no_subdir(tmp_path):
    """Should place the directory directly under .ai-factory when the mode has no subdirectory."""
    result = _artifact_dir(tmp_path, IMPLEMENT_MODE, "plans")
    assert result == tmp_path / ".ai-factory" / "plans"
    assert not result.exists()


def test_artifact_dir_named_mode_appends_subdir(tmp_path):
    """Should append the mode's artifact subdirectory when it has one."""
    mode = IMPLEMENT_MODE._replace(artifact_subdir="john-doe")
    assert _artifact_dir(tmp_path, mode, "plans") == tmp_path / ".ai-factory" / "plans" / "john-doe"


def test_artifact_dir_test_mode_verify_dirname(tmp_path):
    """Should derive the test-run output directory from the verify kind's dirname."""
    result = _artifact_dir(tmp_path, TEST_MODE, TEST_MODE.verify.output_dirname)
    assert result == tmp_path / ".ai-factory" / "test-runs"


# ---------------------------------------------------------------------------
# _detect_task_step over subdir'd artifact dirs — dispatch unchanged one level deeper
# ---------------------------------------------------------------------------


def test_detect_task_step_subdird_dirs_dispatches_same_as_flat(tmp_path):
    """Should dispatch identically to the flat case when plans/plan-reviews/reviews are nested one level deeper under a per-roadmap subdir."""
    plans_dir = tmp_path / ".ai-factory" / "plans" / "john-doe"
    plan_reviews_dir = tmp_path / ".ai-factory" / "plan-reviews" / "john-doe"
    reviews_dir = tmp_path / ".ai-factory" / "reviews" / "john-doe"
    plans_dir.mkdir(parents=True)
    plan_reviews_dir.mkdir(parents=True)
    reviews_dir.mkdir(parents=True)
    plan_path = plans_dir / f"{DMS_SEQ}-{DMS_SLUG}.md"
    plan_path.write_text("# Plan content")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": "implemented:1"}))
    step, counter, returned_path = _detect_task_step(
        DMS_SEQ, DMS_SLUG, plan_path, plan_reviews_dir, reviews_dir
    )
    assert step == "review"
    assert counter == 1
    assert returned_path == plan_path


# ---------------------------------------------------------------------------
# _next_number: max-based numbering over well-formed files
# ---------------------------------------------------------------------------


def test_next_number_empty_directory_returns_one(tmp_path):
    """Should return 1 when the directory is empty (the `if not existing: return 1` branch)."""
    assert _next_number(tmp_path) == 1


def test_next_number_single_well_formed_file_returns_one_past(tmp_path):
    """Should return one past the number when a single well-formed file exists."""
    (tmp_path / "03-x.md").write_text("")
    assert _next_number(tmp_path) == 4


def test_next_number_gap_returns_one_past_highest(tmp_path):
    """Should return one past the highest number, not the count, when files exist with a gap
    (pinning max+1 vs. a naive count+1 that would return 4)."""
    (tmp_path / "01-a.md").write_text("")
    (tmp_path / "02-b.md").write_text("")
    (tmp_path / "05-c.md").write_text("")
    assert _next_number(tmp_path) == 6


# ---------------------------------------------------------------------------
# _next_number: mixed digit / non-digit stems
# ---------------------------------------------------------------------------


def test_next_number_skips_later_sorting_non_digit_stem(tmp_path):
    """Should ignore a non-digit stem regardless of position and take the digit stem's value
    into the max: only "01-a.md" contributes a number, so the result is 1 + 1 == 2."""
    (tmp_path / "01-a.md").write_text("")
    (tmp_path / "zz-notes.md").write_text("")
    assert _next_number(tmp_path) == 2


def test_next_number_skips_earlier_sorting_non_digit_stem(tmp_path):
    """Should ignore a non-digit stem regardless of position and take the digit stem's value
    into the max: only "02-b.md" contributes a number, so the result is 2 + 1 == 3.
    Deliberate complement to the zz-notes case above — exercises the opposite placement of
    the stray non-digit file, confirming non-digit stems are excluded irrespective of order."""
    (tmp_path / "aa-notes.md").write_text("")
    (tmp_path / "02-b.md").write_text("")
    assert _next_number(tmp_path) == 3


def test_next_number_no_digit_stems_falls_back_to_count_plus_one(tmp_path):
    """Should fall back to count + 1 when no file has a digit-prefixed stem (the loop exhausts
    without returning, hitting the `len(existing)+1` fallback line)."""
    (tmp_path / "notes.md").write_text("")
    (tmp_path / "readme.md").write_text("")
    assert _next_number(tmp_path) == 3


# ---------------------------------------------------------------------------
# _next_number: double-digit rollover and the lexicographic-sort boundary
# ---------------------------------------------------------------------------


def test_next_number_rolls_from_single_to_double_digit(tmp_path):
    """Should roll from single- to double-digit numbering: the max over the parsed values
    [8, 9] yields 10, independent of any sort order or digit width."""
    (tmp_path / "08-a.md").write_text("")
    (tmp_path / "09-b.md").write_text("")
    assert _next_number(tmp_path) == 10


def test_next_number_sole_double_digit_entry(tmp_path):
    """Should return the correct next number when the sole entry is already a double-digit file
    (guards an off-by-one specific to multi-character digit prefixes)."""
    (tmp_path / "10-c.md").write_text("")
    assert _next_number(tmp_path) == 11


def test_next_number_mixed_width_resolves_numerically(tmp_path):
    """Should resolve a mixed-width set by numeric value, not string order: "9-a.md" and
    "10-b.md" yield max(9, 10) + 1 == 11, regardless of how the stems would sort as strings."""
    (tmp_path / "9-a.md").write_text("")
    (tmp_path / "10-b.md").write_text("")
    assert _next_number(tmp_path) == 11


def test_next_number_three_digit_width_boundary(tmp_path):
    """Should resolve past the two-to-three-digit width boundary numerically: "99-x.md" and
    "100-y.md" yield max(99, 100) + 1 == 101, not the already-used 100 that a lexicographic
    (string-sort) comparison would collide on."""
    (tmp_path / "99-x.md").write_text("")
    (tmp_path / "100-y.md").write_text("")
    assert _next_number(tmp_path) == 101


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
    monkeypatch.setattr(pipeline_module, "mark_done", lambda *a, **k: None)
    monkeypatch.setattr(pipeline_module, "commit_task", lambda *a, **k: None)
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

    process_task(tmp_path, _TaskStub(), 1, _flow_config(), phase_session_id="phase-sid", backend=backend, alerts=common_settings(), implementer_result=WorkingTreeResult(), tree=(Repository(directory=tmp_path, folder=None),))

    impl_call, review_call = backend.calls
    assert impl_call.role is AgentRole.IMPLEMENTER
    assert impl_call.session_id == "saved-impl"
    assert "Apply the fixes of the review below." in impl_call.prompt
    assert "## Review\n\nFindings, no pass" in impl_call.prompt
    assert str(review_2.with_name(f"{DMS_SEQ}-{DMS_SLUG}-review-1.md")) not in impl_call.prompt
    assert _load_prompt("implementer") in impl_call.instructions
    assert load_shared_prompt("escalation") in impl_call.instructions
    assert impl_call.instructions.count(load_shared_prompt("execution")) == 1
    assert review_call.role is AgentRole.CODE_REVIEWER
    assert review_call.session_id == "saved-reviewer"
    assert _load_prompt("reviewer") in review_call.instructions
    assert load_shared_prompt("escalation") in review_call.instructions
    sessions = _read_sessions(plan_path)
    assert sessions["step"] == "done"
    assert sessions["planner"] == "saved-planner"
    assert sessions["code-reviewer"] == backend.returned[1]
    assert sessions["implementer"] == backend.returned[0]


def test_process_task_phase_session_never_reaches_the_code_reviewer(tmp_path, monkeypatch):
    """Without a saved planner the phase identity reaches no role that runs here, and the
    code reviewer opens a session of its own."""
    plan_path, review_2 = _seed_review_failed(
        tmp_path, {"implementer": "saved-impl", "step": "review_failed:1"}
    )
    _neutralize_side_effects(monkeypatch)
    backend = _review_writing_backend(review_2)

    process_task(tmp_path, _TaskStub(), 1, _flow_config(), phase_session_id="phase-sid", backend=backend, alerts=common_settings(), implementer_result=WorkingTreeResult(), tree=(Repository(directory=tmp_path, folder=None),))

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

    process_task(tmp_path, _TaskStub(), 1, _flow_config(), TEST_MODE, backend=backend, alerts=common_settings(), implementer_result=WorkingTreeResult(), tree=(Repository(directory=tmp_path, folder=None),))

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

    process_task(tmp_path, _TaskStub(), 1, config, backend=routed, alerts=common_settings(), implementer_result=WorkingTreeResult(), tree=(Repository(directory=tmp_path, folder=None),))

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


@pytest.mark.parametrize("loop_name, tests_roadmap", [("_implement_loop", False), ("_test_loop", True)])
@pytest.mark.parametrize("backend_name", [None, "claude", "codex"])
def test_loops_construct_one_backend_and_forward_it(tmp_path, monkeypatch, loop_name, tests_roadmap, backend_name):
    constructor_calls = []
    sentinel = FakeAgentBackend()
    selected = backend_name or "claude"

    def factory(agents=None):
        constructor_calls.append(sentinel)
        return sentinel

    captured = {}
    process_calls = []
    make_calls = []
    real_make_runtime = main_module._make_runtime
    config = _config_with_roadmap_path("ROADMAP.md")
    if backend_name is not None:
        config = dataclasses.replace(config, runtime=backend_name)
    monkeypatch.setattr(main_module, "ClaudeAgentBackend", factory if selected == "claude" else _unexpected_runtime)
    monkeypatch.setattr(main_module, "CodexAgentBackend", factory if selected == "codex" else _unexpected_runtime)
    registered = _hold_usage_watcher(monkeypatch)

    def make_runtime(c, cm, p, roles, tree):
        make_calls.append((c, p, roles, tree))
        return real_make_runtime(c, cm, p, roles, tree)

    def capture_loop(project_dir, roadmap_path, config, process_fn, mode, **k):
        captured.update(process_fn=process_fn, mode=mode)

    monkeypatch.setattr(main_module, "_make_runtime", make_runtime)
    monkeypatch.setattr(main_module, "_run_dynamic_loop", capture_loop)
    monkeypatch.setattr(main_module, "process_task", lambda *a, **k: process_calls.append((a, k)))
    _write_loop_roadmaps(tmp_path)

    common = common_settings()
    getattr(main_module, loop_name)(tmp_path, config, common)
    captured["process_fn"](_TaskStub(), 1, "sid")

    assert make_calls == [(config, tmp_path, tuple(AgentRole), (Repository(directory=tmp_path, folder=None),))]
    assert len(constructor_calls) == 1
    assert registered == [selected]
    (_, kwargs), = process_calls
    routed = kwargs["backend"]
    assert isinstance(routed, RoleRoutedBackend)
    assert routed.runtime_of(AgentRole.PLANNER) == selected
    assert routed.role_settings == sentinel.role_settings
    assert kwargs["phase_session_id"] == "sid"
    if tests_roadmap:
        assert captured["mode"].planner_prompt_name == "test-planner"
        assert captured["mode"].verify is TEST_RUN_VERIFY
    else:
        assert captured["mode"].verify is REVIEW_VERIFY


@pytest.mark.parametrize("loop_name", ["_implement_loop", "_test_loop"])
@pytest.mark.parametrize("selected", ["claude", "codex"])
@pytest.mark.parametrize("missing", [False, True])
def test_selected_constructor_preflights_without_probe(tmp_path, monkeypatch, capsys, loop_name, selected, missing):
    resolutions = []
    loops = []
    selected_module = claude_module if selected == "claude" else codex_module
    other_module = codex_module if selected == "claude" else claude_module
    monkeypatch.setattr(claude_module, "_CLAUDE_BIN", None)

    def resolve():
        resolutions.append(selected)
        if missing:
            raise RuntimeError("Selected executable missing")
        return "/offline/" + selected

    monkeypatch.setattr(selected_module, "_resolve_" + selected, resolve)
    other = "codex" if selected == "claude" else "claude"
    monkeypatch.setattr(other_module, "_resolve_" + other, _unexpected_runtime)
    monkeypatch.setattr(main_module, "CodexAgentBackend" if other == "codex" else "ClaudeAgentBackend", _unexpected_runtime)
    for module, name in ((usage_module, "_run_usage_probe"), (usage_module, "_read_rate_limits")):
        monkeypatch.setattr(module, name, _unexpected_runtime)
    _hold_usage_watcher(monkeypatch)
    monkeypatch.setattr(main_module, "_run_dynamic_loop", lambda *a, **k: loops.append(k))
    _write_loop_roadmaps(tmp_path)
    config = dataclasses.replace(_flow_config(), runtime=selected)

    if missing:
        with pytest.raises(RuntimeError, match="Selected executable missing"):
            getattr(main_module, loop_name)(tmp_path, config, common_settings())
        assert loops == []
    else:
        getattr(main_module, loop_name)(tmp_path, config, common_settings())
        assert len(loops) == 1
    assert resolutions == [selected]
    assert not (tmp_path / ".ai-factory" / "plans").exists()
    output = capsys.readouterr().out
    if missing:
        assert output == f"Agent runtime: {selected}\n"
    else:
        assert output.startswith(f"Agent runtime: {selected}\n")


@pytest.mark.parametrize("loop_name", ["_implement_loop", "_test_loop"])
@pytest.mark.parametrize("selected", ["claude", "codex"])
@pytest.mark.parametrize("overrides", [False, True])
def test_loops_apply_and_print_resolved_settings(tmp_path, monkeypatch, capsys, loop_name, selected, overrides):
    _write_loop_roadmaps(tmp_path)
    block = shipped_agents(selected)
    if overrides:
        block["planner"]["model"] = "operator-model"
        block["implementer"]["effort"] = "operator-effort"
    config = dataclasses.replace(
        _flow_config(), runtime=selected, **{f"{selected}_agents": block},
    )
    selected_module = claude_module if selected == "claude" else codex_module
    selected_name = "ClaudeAgentBackend" if selected == "claude" else "CodexAgentBackend"
    other_name = "CodexAgentBackend" if selected == "claude" else "ClaudeAgentBackend"
    real_backend = getattr(main_module, selected_name)
    constructed = []
    loops = []
    monkeypatch.setattr(claude_module, "_CLAUDE_BIN", None)
    monkeypatch.setattr(selected_module, "_resolve_" + selected, lambda: "/offline/" + selected)
    other_module = codex_module if selected == "claude" else claude_module
    monkeypatch.setattr(other_module, "_resolve_codex" if selected == "claude" else "_resolve_claude", _unexpected_runtime)
    monkeypatch.setattr(main_module, other_name, _unexpected_runtime)
    _hold_usage_watcher(monkeypatch)
    monkeypatch.setattr(main_module, "process_task", _unexpected_runtime)

    def construct(agents):
        constructed.append(agents)
        return real_backend(agents)

    monkeypatch.setattr(main_module, selected_name, construct)
    monkeypatch.setattr(main_module, "_run_dynamic_loop", lambda *a, **k: loops.append(k))

    getattr(main_module, loop_name)(tmp_path, config, common_settings())

    assert len(constructed) == 1
    assert constructed[0] is block
    assert len(loops) == 1
    if selected == "claude":
        role_lines = [
            "  planner: claude opus (high)",
            "  plan_reviewer: claude opus (high)",
            "  implementer: claude sonnet (high)",
            "  code_reviewer: claude opus (high)",
        ]
        if overrides:
            role_lines[0] = "  planner: claude operator-model (high)"
            role_lines[2] = "  implementer: claude sonnet (operator-effort)"
    else:
        role_lines = [
            "  planner: codex gpt-6.1-sol (high)",
            "  plan_reviewer: codex gpt-6.1-sol (high)",
            "  implementer: codex gpt-6.1-sol (high)",
            "  code_reviewer: codex gpt-6.1-sol (high)",
        ]
        if overrides:
            role_lines[0] = "  planner: codex operator-model (high)"
            role_lines[2] = "  implementer: codex gpt-6.1-sol (operator-effort)"
    assert capsys.readouterr().out == "\n".join(
        [f"Agent runtime: {selected}", *role_lines, "Planning: on", "Plan review iterations: 3"]
    ) + "\n"


# ---------------------------------------------------------------------------
# The loops' verify kinds and the run's printed choices
# ---------------------------------------------------------------------------


def _capture_loop_mode(monkeypatch, project_dir):
    captured = {}
    monkeypatch.setattr(main_module, "_make_runtime", lambda c, cm, p, roles, tree: FakeAgentBackend())
    monkeypatch.setattr(
        main_module, "_run_dynamic_loop",
        lambda project_dir, roadmap_path, config, process_fn, *, mode, **k: captured.update(mode=mode),
    )
    _write_loop_roadmaps(project_dir)
    return captured


def test_implement_loop_mode_carries_the_review_kind(tmp_path, monkeypatch):
    captured = _capture_loop_mode(monkeypatch, tmp_path)

    main_module._implement_loop(tmp_path, _flow_config(), common_settings())

    assert captured["mode"].verify is REVIEW_VERIFY


def test_test_loop_mode_carries_the_test_run_kind(tmp_path, monkeypatch):
    captured = _capture_loop_mode(monkeypatch, tmp_path)

    main_module._test_loop(tmp_path, _flow_config(), common_settings())

    assert captured["mode"].verify is TEST_RUN_VERIFY


@pytest.mark.parametrize("loop_name", ["_implement_loop", "_test_loop"])
@pytest.mark.parametrize("plan_review_iterations,expected_budget", [(0, 0), (5, 5)])
def test_loops_print_the_budget_after_the_agent_lines(
    tmp_path, monkeypatch, capsys, loop_name, plan_review_iterations, expected_budget,
):
    _capture_loop_mode(monkeypatch, tmp_path)
    config = _flow_config()
    config.plan_review_iterations = plan_review_iterations

    getattr(main_module, loop_name)(tmp_path, config, common_settings())

    assert capsys.readouterr().out == f"Planning: on\nPlan review iterations: {expected_budget}\n"


def _capture_loop_assembly(monkeypatch, project_dir):
    """Capture the loop's mode, the config it hands on and the runtimes the assembly registers."""
    captured = {"registered": _hold_usage_watcher(monkeypatch)}
    monkeypatch.setattr(main_module, "ClaudeAgentBackend", lambda agents=None: FakeAgentBackend())
    monkeypatch.setattr(main_module, "CodexAgentBackend", lambda agents=None: FakeAgentBackend())
    monkeypatch.setattr(
        main_module, "_run_dynamic_loop",
        lambda project_dir, roadmap_path, config, process_fn, *, mode, **k:
        captured.update(mode=mode, config=config),
    )
    _write_loop_roadmaps(project_dir)
    return captured


def test_implement_loop_with_planning_off_prints_off_and_no_budget_line(tmp_path, monkeypatch, capsys):
    """With planning false the run prints `Planning: off` and no plan-review budget."""
    _capture_loop_mode(monkeypatch, tmp_path)
    config = dataclasses.replace(_flow_config(), planning=False, plan_review_iterations=5)

    main_module._implement_loop(tmp_path, config, common_settings())

    assert capsys.readouterr().out == "Planning: off\n"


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


def test_test_loop_under_planning_false_prints_the_stage_it_runs(tmp_path, monkeypatch, capsys):
    """Test mode plans and reviews plans whatever the setting: it prints its four
    role lines, `Planning: on` and the budget, and hands the loop planning true."""
    captured = _capture_loop_assembly(monkeypatch, tmp_path)
    config = dataclasses.replace(_flow_config(), planning=False, plan_review_iterations=5)

    main_module._test_loop(tmp_path, config, common_settings())

    out = capsys.readouterr().out
    assert out.endswith("Planning: on\nPlan review iterations: 5\n")
    role_lines = [line for line in out.splitlines() if line.startswith("  ")]
    assert role_lines == [f"  {role.value}: claude fake-{role.value} (fake-effort)" for role in AgentRole]
    assert captured["config"].planning is True
    assert captured["config"].plan_review_iterations == 5
    assert config.planning is False  # the caller's configuration is untouched


def test_test_loop_keeps_its_test_planner_and_all_four_roles_under_planning_false(tmp_path, monkeypatch):
    """Test mode plans and reviews plans whatever the setting: the test-planner stays
    and the loop runs on the configuration with the stage it runs."""
    captured = _capture_loop_assembly(monkeypatch, tmp_path)
    config = dataclasses.replace(_flow_config(), planning=False, plan_review_iterations=5)

    main_module._test_loop(tmp_path, config, common_settings())

    planner = captured["mode"].make_planner(tmp_path, FakeAgentBackend(), "test-planner")
    assert isinstance(planner, Planner)
    assert captured["mode"].planner_prompt_name == "test-planner"
    assert captured["mode"].roles == tuple(AgentRole)
    assert captured["config"].planning is True
    assert captured["config"].plan_review_iterations == 5


def test_planning_off_registers_the_head_s_runtime_and_no_hermes_and_prints_two_role_lines(tmp_path, monkeypatch, capsys):
    """Claude as the default runtime with a Hermes implementer and a head code reviewer
    whose address names Claude: Hermes registers nothing, the one registration, `claude`,
    comes from the head's locator and from no role that takes Claude, and only the two
    roles the run has are printed."""
    captured = _capture_loop_assembly(monkeypatch, tmp_path)
    _executable_answer_command(monkeypatch, tmp_path)
    repository = tmp_path / "the-project"
    (repository / ".ai-factory" / "architects" / "max" / "r-d").mkdir(parents=True)
    (repository / ".ai-factory" / "architects" / "max" / "r-d" / "address.json").write_text(
        json.dumps({"session-id": "tid", "runtime": "claude", "session-name": "the head",
                    "permission-mode": "bypassPermissions"}), encoding="utf-8",
    )
    monkeypatch.setattr(main_module, "HermesAgentBackend",
                        lambda server, port, key_file, tree: FakeAgentBackend())
    monkeypatch.setattr(main_module, "_implementer_result", lambda *a: WorkingTreeResult())
    config = dataclasses.replace(
        _flow_config(), planning=False,
        roles={
            "implementer": {"runtime": "hermes", "instance": "main"},
            "code_reviewer": {"runtime": "head", "head": {
                "repository": str(repository), "owner": "max", "folder": "r-d"}},
        },
    )
    common = common_settings(hermes_instances={"main": {"server": "https://hermes.invalid", "port": 443,
                                                       "key_file": str(tmp_path / "k.pem")}})

    main_module._implement_loop(tmp_path, config, common)

    assert captured["registered"] == ["claude"]  # the head's address, and no role that takes Claude
    out = capsys.readouterr().out
    role_lines = [line for line in out.splitlines() if line.startswith("  ")]
    assert role_lines == [
        "  implementer: hermes main",
        f"  code_reviewer: head {repository} max r-d",
    ]


def test_a_head_named_only_as_the_planner_is_never_read_under_planning_off(tmp_path, monkeypatch):
    """The planner is not among the run's roles, so its head's address is never read."""
    captured = _capture_loop_assembly(monkeypatch, tmp_path)
    monkeypatch.setattr(main_module, "read_address", _unexpected_runtime)
    monkeypatch.setattr(main_module, "_implementer_result", lambda *a: WorkingTreeResult())
    config = dataclasses.replace(
        _flow_config(), planning=False,
        roles={"planner": {"runtime": "head", "head": {
            "repository": str(tmp_path / "nowhere"), "owner": "max", "folder": "r-d"}}},
    )

    main_module._implement_loop(tmp_path, config, common_settings())  # the unreadable address halts nothing
    assert set(captured["mode"].roles) == {AgentRole.IMPLEMENTER, AgentRole.CODE_REVIEWER}


@pytest.mark.parametrize("value", ["run", "head"])
def test_a_configuration_carrying_task_reviewer_is_retired(tmp_path, monkeypatch, value):
    base_path = _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    person_path = _write_run_settings(project_dir, "alice", {"task_reviewer": value})

    with pytest.raises(SystemExit) as exc:
        load_config(project_dir, "alice", {})

    message = str(exc.value)
    assert message == (
        f"Invalid 'task_reviewer' in {person_path}: "
        "the setting is retired; name who reviews a task as the runtime of 'roles.code_reviewer'"
    )
    assert str(base_path) not in message


def test_a_base_carrying_task_reviewer_is_refused_as_an_unknown_key(tmp_path, monkeypatch):
    """The base refuses a key it does not hold: the retired setting found in it is
    unknown there, and has no retirement message of its own."""
    base_path = _write_config(tmp_path, monkeypatch, {"task_reviewer": "run"})
    project_dir = tmp_path / "project"
    project_dir.mkdir()

    with pytest.raises(SystemExit) as exc:
        load_common_settings(project_dir, "alice")

    assert str(exc.value) == f"Invalid 'task_reviewer' in {base_path} (unknown key)"


def test_a_configuration_without_task_reviewer_loads_and_runs_the_review_as_before(tmp_path, monkeypatch):
    _write_config(tmp_path, monkeypatch)
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _write_run_settings(project_dir, "alice", {"max_iterations": 4})

    config = load_config(project_dir, "alice", {})

    assert config.max_iterations == 4  # the merge still works; no field names a reviewer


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


def test_settings_slug_is_none_where_neither_directory_exists(tmp_path, monkeypatch):
    """A project with neither settings directory derives no slug; the git identity is never read."""
    project = tmp_path / "project"
    project.mkdir()

    def _unexpected(*args, **kwargs):
        pytest.fail("the git identity was read where no settings directory exists")

    monkeypatch.setattr(main_module, "user_slug", _unexpected)

    assert main_module._settings_slug(project) is None


@pytest.mark.parametrize("directory", ["run-settings", "scenario-settings"])
def test_settings_slug_exits_with_the_shared_no_slug_text_where_none_derives(tmp_path, monkeypatch, directory):
    """Where a settings directory exists and no slug can be derived the run exits with the shared text."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    project = tmp_path / "project"
    project.mkdir()
    git_in(project, "init", "-q", "-b", "main", ".")
    (project / ".ai-factory" / directory).mkdir(parents=True)

    with pytest.raises(SystemExit) as exc:
        main_module._settings_slug(project)

    assert str(exc.value) == user_slug_module.USER_SLUG_MISSING
    assert "roadmap" not in str(exc.value)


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


def test_cli_hands_load_config_none_where_no_settings_directory_exists(monkeypatch, tmp_path):
    """Without either settings directory cli hands load_config None and no slug is derived."""
    project = tmp_path / "project"
    project.mkdir()
    recorded = []
    recorded_common = []

    def _load_config(project_dir, user_slug, hermes_instances):
        recorded.append(user_slug)
        return _cli_config()

    def _load_common_settings(project_dir, user_slug):
        recorded_common.append(user_slug)
        return common_settings()

    def _unexpected(*args, **kwargs):
        pytest.fail("the git identity was read where no settings directory exists")

    monkeypatch.setattr(main_module, "user_slug", _unexpected)
    monkeypatch.setattr(main_module, "load_common_settings", _load_common_settings)
    monkeypatch.setattr(main_module, "load_config", _load_config)
    monkeypatch.setattr(main_module, "run_implement", lambda project_dir, config, common: None)
    monkeypatch.setattr(main_module, "report", lambda *a, **k: None)
    monkeypatch.setattr(sys, "argv", ["orchestrator", "implement", str(project)])

    main_module.cli()

    assert recorded == [None]
    assert recorded_common == [None]


def test_cli_exits_with_the_shared_no_slug_text_before_the_configuration_loads(monkeypatch, tmp_path):
    """Where run-settings/ exists and no slug derives, cli exits at its start with the shared text."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    project = tmp_path / "project"
    project.mkdir()
    git_in(project, "init", "-q", "-b", "main", ".")
    (project / ".ai-factory" / "run-settings").mkdir(parents=True)
    monkeypatch.setattr(main_module, "load_common_settings", _unexpected_runtime)
    monkeypatch.setattr(main_module, "load_config", _unexpected_runtime)
    monkeypatch.setattr(sys, "argv", ["orchestrator", "implement", str(project)])

    with pytest.raises(SystemExit) as exc:
        main_module.cli()

    assert str(exc.value) == user_slug_module.USER_SLUG_MISSING
    assert "roadmap" not in str(exc.value)










@pytest.mark.parametrize("selected", ["claude", "codex"])
def test_runtime_reads_only_selected_block_and_prints_backend_mapping(tmp_path, monkeypatch, capsys, selected):
    block = {"planner": {"model": "raw-model", "effort": "raw-effort"}}

    class SelectedConfig:
        runtime = selected
        roles: dict[str, dict[str, str]] = {}

        @property
        def claude_agents(self):
            assert selected == "claude", "Unselected Claude block was read"
            return block

        @property
        def codex_agents(self):
            assert selected == "codex", "Unselected Codex block was read"
            return block

    backend = FakeAgentBackend()
    backend.role_settings = {
        AgentRole.PLANNER: RoleSetting("resolved-planner", "planner-effort"),
        AgentRole.PLAN_REVIEWER: RoleSetting("resolved-reviewer", "reviewer-effort"),
        AgentRole.IMPLEMENTER: RoleSetting("resolved-builder", "builder-effort"),
        AgentRole.CODE_REVIEWER: RoleSetting("resolved-code", "code-effort"),
    }
    constructed = []

    def construct(agents):
        constructed.append(agents)
        return backend

    monkeypatch.setattr(main_module, "ClaudeAgentBackend", construct if selected == "claude" else _unexpected_runtime)
    monkeypatch.setattr(main_module, "CodexAgentBackend", construct if selected == "codex" else _unexpected_runtime)
    registered = _hold_usage_watcher(monkeypatch)

    result = main_module._make_runtime(SelectedConfig(), common_settings(), tmp_path, tuple(AgentRole), (Repository(directory=tmp_path, folder=None),))

    assert isinstance(result, RoleRoutedBackend)
    assert result.runtime_of(AgentRole.PLANNER) == selected
    assert result.role_settings == backend.role_settings
    assert len(constructed) == 1
    assert constructed[0] is block
    assert registered == [selected]
    assert capsys.readouterr().out == (
        f"Agent runtime: {selected}\n"
        f"  planner: {selected} resolved-planner (planner-effort)\n"
        f"  plan_reviewer: {selected} resolved-reviewer (reviewer-effort)\n"
        f"  implementer: {selected} resolved-builder (builder-effort)\n"
        f"  code_reviewer: {selected} resolved-code (code-effort)\n"
    )


def test_make_runtime_builds_each_taken_runtime_and_registers_each_once(tmp_path, monkeypatch, capsys):
    """A roles object that splits the run's roles over two runtimes builds one backend
    per runtime, prints each role with its runtime, and registers `claude` and `codex`
    with the usage watcher once each, in role order; a runtime no role takes is built
    and registered by no one."""
    constructed = []
    claude_backend, codex_backend = FakeAgentBackend(), FakeAgentBackend()
    registered = _hold_usage_watcher(monkeypatch)

    def claude_factory(agents=None):
        constructed.append(("claude", agents))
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

    backend = main_module._make_runtime(config, common_settings(), tmp_path, tuple(AgentRole), (Repository(directory=tmp_path, folder=None),))

    assert constructed == [("claude", config.claude_agents), ("codex", config.codex_agents)]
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


def test_a_roles_runtime_missing_executable_fails_at_assembly(tmp_path, monkeypatch, capsys):
    """A project whose roles take two runtimes needs both executables: a missing one
    fails inside _make_runtime, before any task runs."""
    monkeypatch.setattr(claude_module, "_CLAUDE_BIN", None)
    monkeypatch.setattr(claude_module, "_resolve_claude", lambda: "/offline/claude")

    def missing():
        raise FileNotFoundError("codex CLI not found")

    monkeypatch.setattr(codex_module, "_resolve_codex", missing)
    config = dataclasses.replace(_flow_config(), roles={"implementer": {"runtime": "codex"}})
    registered = _hold_usage_watcher(monkeypatch)

    with pytest.raises(FileNotFoundError):
        main_module._make_runtime(config, common_settings(), tmp_path, tuple(AgentRole), (Repository(directory=tmp_path, folder=None),))
    assert registered == []
    assert capsys.readouterr().out == "Agent runtime: claude\n"


def test_make_runtime_builds_one_hermes_backend_per_named_instance_and_prints_his_roles(
    tmp_path, monkeypatch, capsys,
):
    """A role on Hermes gets one backend per named instance, the line `  <role>: hermes
    <instance>`, no registration of his own with the usage watcher, and dispatch to his
    backend: the only registration is the `claude` of the Claude roles."""
    constructed = []
    local = FakeAgentBackend()
    registered = _hold_usage_watcher(monkeypatch)

    def claude_factory(agents=None):
        constructed.append(("claude", agents))
        return local

    tree = (Repository(directory=tmp_path, folder=None),)

    def hermes_factory(server, port, key_file, handed_tree):
        constructed.append(("hermes", server, port, key_file, handed_tree))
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

    backend = main_module._make_runtime(config, common, tmp_path, tuple(AgentRole), (Repository(directory=tmp_path, folder=None),))

    assert constructed == [  # one backend per distinct key, in the roles' order, each handed the tree
        ("hermes", "127.0.0.1", 8801, "/stand/keys/main", tree),
        ("claude", config.claude_agents),
        ("hermes", "127.0.0.1", 8802, "/stand/keys/second", tree),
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


def test_the_implementer_s_result_follows_its_runtime_and_the_mode_s_routing(tmp_path):
    """A local implementer works in the run's tree; an implementer on Hermes lays his
    branch, with the run's own artifact paths for the roadmap in play preserved."""
    assert isinstance(
        main_module._implementer_result(_flow_config(), tmp_path, IMPLEMENT_MODE, (Repository(directory=tmp_path, folder=None),)),
        WorkingTreeResult,
    )

    config = dataclasses.replace(
        _flow_config(),
        roles={"implementer": {"runtime": "hermes", "instance": "main"}},
    )
    mode = IMPLEMENT_MODE._replace(artifact_subdir="john-doe")
    project = _tracked_factory_project(tmp_path)

    result = main_module._implementer_result(config, project, mode, (Repository(directory=project, folder=None),))

    assert isinstance(result, HermesResult)
    assert result.project_dir == project
    assert result.preserved == tuple(
        project / ".ai-factory" / name / "john-doe"
        for name in ("plans", "plan-reviews", "reviews", "test-runs", "dispositions")
    )


def _hermes_implementer_config():
    return dataclasses.replace(
        _flow_config(),
        roles={"implementer": {"runtime": "hermes", "instance": "main"}},
    )


def _tracked_factory_project(tmp_path):
    """A git repository whose .ai-factory is tracked, with the run's own files."""
    project = tmp_path / "project"
    project.mkdir()
    (project / ".ai-factory" / "plans").mkdir(parents=True)
    (project / ".ai-factory" / "plans" / "01-slug.md").write_text("# Plan\n")
    git_in(project, "init", "-q", "-b", "main", ".")
    git_in(project, "add", ".ai-factory/")
    git_in(project, "commit", "-q", "-m", "the factory")
    return project


def test_a_tracked_factory_passes_hermes_as_the_implementer(tmp_path):
    """His clone is git's own view of the project, so a .ai-factory the repository
    tracks reaches him and he can be the implementer."""
    project = _tracked_factory_project(tmp_path)

    result = main_module._implementer_result(_hermes_implementer_config(), project, IMPLEMENT_MODE, (Repository(directory=project, folder=None),))

    assert isinstance(result, HermesResult)
    assert result.project_dir == project


@pytest.mark.parametrize("kind", ["symlink", "gitignored", "untracked", "no repository"])
def test_an_untracked_factory_refuses_hermes_as_the_implementer(tmp_path, kind):
    """His clone holds only what commits hold, so a .ai-factory the repository
    it lies in tracks none of it never reaches him — gitignored, not tracked,
    a link whose folder lies in no repository or no repository at all — so
    naming him for the implementer is a startup error naming the role and the
    reason."""
    project = tmp_path / "project"
    project.mkdir()
    factory = project / ".ai-factory"
    if kind == "symlink":
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "plans").mkdir()
        factory.symlink_to(elsewhere, target_is_directory=True)
        git_in(project, "init", "-q", "-b", "main", ".")
        git_in(project, "add", ".ai-factory")  # a tracked symlink
        git_in(project, "commit", "-q", "-m", "the factory")
    elif kind == "gitignored":
        (factory / "plans").mkdir(parents=True)
        (project / ".gitignore").write_text(".ai-factory/\n")
        git_in(project, "init", "-q", "-b", "main", ".")
        git_in(project, "add", ".gitignore")
        git_in(project, "commit", "-q", "-m", "the ignore")
    elif kind == "untracked":
        (factory / "plans").mkdir(parents=True)
        (project / "readme.md").write_text("readme\n")
        git_in(project, "init", "-q", "-b", "main", ".")
        git_in(project, "add", "readme.md")
        git_in(project, "commit", "-q", "-m", "the project")
    else:  # no repository at all
        (factory / "plans").mkdir(parents=True)

    with pytest.raises(SystemExit) as exc:
        main_module._implementer_result(_hermes_implementer_config(), project, IMPLEMENT_MODE, (Repository(directory=project, folder=None),))

    message = str(exc.value)
    assert message == (
        "Invalid 'roles' role 'implementer': the repository .ai-factory lies in "
        "tracks none of it, so his clone holds none of it"
    )


def test_a_linked_factory_the_link_s_repository_tracks_passes(tmp_path):
    """A link is no refusal of its own: the repository the link's folder lies
    in is what counts, and where that repository tracks the folder's paths his
    clone holds them, whatever the project's own repository tracks."""
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "plans").mkdir(parents=True)
    (elsewhere / "plans" / "01-slug.md").write_text("# Plan\n")
    git_in(elsewhere, "init", "-q", "-b", "main", ".")
    git_in(elsewhere, "add", "-A")
    git_in(elsewhere, "commit", "-q", "-m", "the factory")
    project = tmp_path / "project"
    project.mkdir()
    (project / "readme.md").write_text("readme\n")
    (project / ".ai-factory").symlink_to(elsewhere, target_is_directory=True)
    git_in(project, "init", "-q", "-b", "main", ".")
    git_in(project, "add", "readme.md")
    git_in(project, "commit", "-q", "-m", "the project")

    result = main_module._implementer_result(_hermes_implementer_config(), project, IMPLEMENT_MODE, (Repository(directory=project, folder=None),))

    assert isinstance(result, HermesResult)
    assert result.project_dir == project


def test_a_factory_repository_of_its_own_that_tracks_it_passes(tmp_path):
    """A repository of its own is no refusal either: where it tracks the
    folder's paths his clone holds them, whatever the project's own repository
    tracks."""
    project = tmp_path / "project"
    project.mkdir()
    factory = project / ".ai-factory"
    (factory / "plans").mkdir(parents=True)
    (factory / "plans" / "01-slug.md").write_text("# Plan\n")
    (project / "readme.md").write_text("readme\n")
    git_in(project, "init", "-q", "-b", "main", ".")
    git_in(project, "add", "readme.md")
    git_in(project, "commit", "-q", "-m", "the project")
    git_in(factory, "init", "-q", "-b", "main", ".")
    git_in(factory, "add", "-A")
    git_in(factory, "commit", "-q", "-m", "the factory")

    result = main_module._implementer_result(_hermes_implementer_config(), project, IMPLEMENT_MODE, (Repository(directory=project, folder=None),))

    assert isinstance(result, HermesResult)
    assert result.project_dir == project


def test_a_factory_staged_and_never_committed_is_refused(tmp_path):
    """His clone is built from commits, so a .ai-factory the index holds but no
    commit does never reaches him, whatever the staged state says."""
    project = tmp_path / "project"
    project.mkdir()
    (project / "readme.md").write_text("readme\n")
    git_in(project, "init", "-q", "-b", "main", ".")
    git_in(project, "add", "readme.md")
    git_in(project, "commit", "-q", "-m", "the project")
    (project / ".ai-factory" / "plans").mkdir(parents=True)
    (project / ".ai-factory" / "plans" / "01-slug.md").write_text("# Plan\n")
    git_in(project, "add", ".ai-factory/")

    with pytest.raises(SystemExit) as exc:
        main_module._implementer_result(_hermes_implementer_config(), project, IMPLEMENT_MODE, (Repository(directory=project, folder=None),))

    assert str(exc.value) == (
        "Invalid 'roles' role 'implementer': the repository .ai-factory lies in "
        "tracks none of it, so his clone holds none of it"
    )


def test_a_factory_committed_in_a_project_s_subdirectory_passes(tmp_path):
    """A project at a subdirectory of its repository is asked from its own
    directory, and the commit it is at holds its .ai-factory."""
    repo = tmp_path / "repo"
    repo.mkdir()
    project = repo / "sub"
    (project / ".ai-factory" / "plans").mkdir(parents=True)
    (project / ".ai-factory" / "plans" / "01-slug.md").write_text("# Plan\n")
    git_in(repo, "init", "-q", "-b", "main", ".")
    git_in(repo, "add", "-A")
    git_in(repo, "commit", "-q", "-m", "the project")

    result = main_module._implementer_result(_hermes_implementer_config(), project, IMPLEMENT_MODE, (Repository(directory=project, folder=None),))

    assert isinstance(result, HermesResult)
    assert result.project_dir == project


@pytest.mark.parametrize("loop_name", ["_implement_loop", "_test_loop"])
def test_a_loop_with_hermes_as_the_implementer_of_an_untracked_factory_exits_before_any_call(
    tmp_path, monkeypatch, loop_name,
):
    """Both loops choose the implementer's result before a task is processed, so an
    untracked .ai-factory stops the run at startup with no backend call behind it."""
    _write_loop_roadmaps(tmp_path)
    backend = FakeAgentBackend()
    monkeypatch.setattr(main_module, "ClaudeAgentBackend", lambda agents=None: backend)
    monkeypatch.setattr(main_module, "CodexAgentBackend", _unexpected_runtime)
    loops = []
    registered = _hold_usage_watcher(monkeypatch)
    monkeypatch.setattr(main_module, "_run_dynamic_loop", lambda *a, **k: loops.append(a))

    with pytest.raises(SystemExit) as exc:
        getattr(main_module, loop_name)(
            tmp_path, _hermes_implementer_config(),
            common_settings(hermes_instances={"main": {"server": "s", "port": 1, "key_file": "/k"}}),
        )

    assert "the repository .ai-factory lies in tracks none of it" in str(exc.value)
    assert "'implementer'" in str(exc.value)
    assert loops == []
    assert backend.calls == []
    assert registered == ["claude"]  # the assembly registers before the implementer's result is chosen


@pytest.mark.parametrize("loop_name", ["_implement_loop", "_test_loop"])
@pytest.mark.parametrize("selected", ["claude", "codex"])
def test_mode_assembly_binds_merged_config(tmp_path, monkeypatch, loop_name, selected):
    _write_loop_roadmaps(tmp_path)
    base_path = tmp_path / "base.json"
    base_path.write_text(json.dumps({"telegram_chat_id": "chat", "usage_threshold_5h": 61, "usage_threshold_weekly": 72}))
    _write_run_settings(tmp_path, "alice", {"runtime": selected})
    monkeypatch.setenv("ORCHESTRATOR_CONFIG", str(base_path))
    common = load_common_settings(tmp_path, "alice")
    config = load_config(tmp_path, "alice", common.hermes_instances)
    registered = _hold_usage_watcher(monkeypatch)
    monkeypatch.setattr(main_module, "ClaudeAgentBackend", (lambda agents=None: FakeAgentBackend()) if selected == "claude" else _unexpected_runtime)
    monkeypatch.setattr(main_module, "CodexAgentBackend", (lambda agents=None: FakeAgentBackend()) if selected == "codex" else _unexpected_runtime)
    monkeypatch.setattr(main_module, "_run_dynamic_loop", lambda *a, **k: None)

    getattr(main_module, loop_name)(tmp_path, config, common)

    assert registered == [selected]
    assert config.runtime == selected
    assert (common.usage_threshold_5h, common.usage_threshold_weekly) == (61, 72)
    assert common.telegram_chat_id == "chat"


@pytest.mark.parametrize("loop_name", ["_implement_loop", "_test_loop"])
@pytest.mark.parametrize("selected", ["claude", "codex"])
@pytest.mark.parametrize("queue", ["pending", "empty", "completed"])
def test_real_loop_registers_the_selected_runtime_once_and_never_reads_per_task(tmp_path, monkeypatch, capsys, loop_name, selected, queue):
    """The selected runtime is registered with the usage watcher once, after its
    backend is constructed and before the first task is processed, and no reading is
    made per task: both usage readers are unreachable and no unavailable warning is printed."""
    events = []
    sentinel = FakeAgentBackend()
    content = "" if queue == "empty" else "## Work\n- [ ] **First** — do first\n- [ ] **Second** — do second\n"
    if queue == "completed":
        content = content.replace("[ ]", "[x]")
    _write_loop_roadmaps(tmp_path, content)
    monkeypatch.setattr(pipeline_module.state, "stop_requested", False)
    monkeypatch.setattr(pipeline_module, "report", lambda *a, **k: None)
    monkeypatch.setattr(pipeline_module, "_run_summary", lambda: "offline")
    config = dataclasses.replace(_flow_config(), runtime=selected)

    def construct(agents=None):
        events.append("constructor")
        return sentinel

    monkeypatch.setattr(main_module, "ClaudeAgentBackend", construct if selected == "claude" else _unexpected_runtime)
    monkeypatch.setattr(main_module, "CodexAgentBackend", construct if selected == "codex" else _unexpected_runtime)
    monkeypatch.setattr(claude_module, "_resolve_claude", _unexpected_runtime)
    monkeypatch.setattr(codex_module, "_resolve_codex", _unexpected_runtime)
    _hold_usage_watcher(monkeypatch, events, "register:")
    monkeypatch.setattr(usage_module, "_read_rate_limits", _unexpected_runtime)
    monkeypatch.setattr(usage_module, "_run_usage_probe", _unexpected_runtime)

    def process(project_dir, task, index, effective_config, mode, *, phase_session_id, backend, implementer_result, tree, alerts):
        assert isinstance(backend, RoleRoutedBackend)
        assert backend.runtime_of(AgentRole.IMPLEMENTER) == selected
        assert backend.role_settings == sentinel.role_settings
        assert isinstance(implementer_result, WorkingTreeResult)
        assert effective_config is config
        events.append("process")
        mark_done(project_dir / ".ai-factory" / mode.roadmap_relpath, task)
        return None

    monkeypatch.setattr(main_module, "process_task", process)
    getattr(main_module, loop_name)(tmp_path, config, common_settings())
    registration = f"register:{selected}"
    assert events == (
        ["constructor", registration] if queue in ("empty", "completed")
        else ["constructor", registration, "process", "process"]
    )
    assert events.count(registration) == 1
    assert "unavailable" not in capsys.readouterr().out


@pytest.mark.parametrize("loop_name", ["_implement_loop", "_test_loop"])
def test_a_stop_requested_by_the_first_reading_starts_no_task(tmp_path, monkeypatch, capsys, loop_name):
    """The registration reads at once, before the loop takes a task: a reading that
    requests the stop leaves the loop with no task processed."""
    _write_loop_roadmaps(tmp_path, "## Work\n- [ ] **First** — do first\n")
    monkeypatch.setattr(state, "stop_requested", False)
    reports = []
    monkeypatch.setattr(pipeline_module, "report", lambda c, outcome, *a: reports.append(outcome))
    monkeypatch.setattr(pipeline_module, "_run_summary", lambda: "offline")
    monkeypatch.setattr(main_module, "ClaudeAgentBackend", lambda agents=None: FakeAgentBackend())
    monkeypatch.setattr(main_module, "process_task", _unexpected_runtime)

    class StoppingWatcher(FakeUsageWatcher):
        def register(self, runtime):
            super().register(runtime)
            state.stop_requested = True

    watcher = StoppingWatcher()
    monkeypatch.setattr(state, "usage_watcher", watcher)

    outcome = getattr(main_module, loop_name)(tmp_path, _flow_config(), common_settings())

    assert outcome is None
    assert watcher.registered == ["claude"]
    assert reports == [Outcome.MANUAL_STOP]
    assert "Stop requested" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# Resume attempt limits through process_task
# ---------------------------------------------------------------------------


def _artifact_snapshot(tmp_path: Path) -> list[str]:
    return sorted(str(p) for p in (tmp_path / ".ai-factory").rglob("*") if p.is_file())


def _failing_plan_reviews(prd: Path, numbers) -> None:
    for n in numbers:
        (prd / f"{DMS_SEQ}-{DMS_SLUG}-plan-review-{n}.md").write_text("Findings, no pass")


@pytest.mark.parametrize("case", ["planned_4", "plan_review_failed_3_missing_review"])
def test_process_task_exhausted_resume_halts_without_effects(tmp_path, monkeypatch, case):
    _neutralize_side_effects(monkeypatch)
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    sidecar = plan_path.with_suffix(".json")
    if case == "planned_4":
        sidecar.write_text(json.dumps({"step": "planned:4"}))
    else:
        sidecar.write_text(json.dumps({"step": "plan_review_failed:3"}))
        _failing_plan_reviews(prd, (1, 2))
    before_bytes = sidecar.read_bytes()
    before_files = _artifact_snapshot(tmp_path)
    backend = FakeAgentBackend()

    with pytest.raises(HaltError):
        process_task(tmp_path, _TaskStub(), 1, _flow_config(), backend=backend, alerts=common_settings(), implementer_result=WorkingTreeResult(), tree=(Repository(directory=tmp_path, folder=None),))

    assert backend.calls == []
    assert sidecar.read_bytes() == before_bytes
    assert _artifact_snapshot(tmp_path) == before_files


def test_process_task_inferred_over_budget_halts_without_creating_sidecar(tmp_path, monkeypatch):
    _neutralize_side_effects(monkeypatch)
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    _failing_plan_reviews(prd, (1, 2, 3))
    before_files = _artifact_snapshot(tmp_path)
    backend = FakeAgentBackend()

    with pytest.raises(HaltError):
        process_task(tmp_path, _TaskStub(), 1, _flow_config(), backend=backend, alerts=common_settings(), implementer_result=WorkingTreeResult(), tree=(Repository(directory=tmp_path, folder=None),))

    assert backend.calls == []
    assert not plan_path.with_suffix(".json").exists()
    assert _artifact_snapshot(tmp_path) == before_files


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

    process_task(tmp_path, _TaskStub(), 1, _flow_config(), backend=backend, alerts=common_settings(), implementer_result=WorkingTreeResult(), tree=(Repository(directory=tmp_path, folder=None),))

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

    process_task(tmp_path, _TaskStub(), 1, _flow_config(), backend=backend, alerts=common_settings(), implementer_result=WorkingTreeResult(), tree=(Repository(directory=tmp_path, folder=None),))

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
        process_task(tmp_path, _TaskStub(), 1, _flow_config(), backend=backend, alerts=common_settings(), implementer_result=WorkingTreeResult(), tree=(Repository(directory=tmp_path, folder=None),))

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
        process_task(tmp_path, _TaskStub(), 1, _flow_config(), backend=backend, alerts=common_settings(), implementer_result=WorkingTreeResult(), tree=(Repository(directory=tmp_path, folder=None),))

    assert _read_sessions(plan_path)["step"] == "review_failed:3"
    implementer_calls = [c for c in backend.calls if c.role is AgentRole.IMPLEMENTER]
    assert "## Review\n\nFindings, no pass" in implementer_calls[1].prompt
    assert "## Review\n\nFindings, no pass" in implementer_calls[2].prompt
    for n in (1, 2, 3):
        assert (rv / f"{DMS_SEQ}-{DMS_SLUG}-implementer-{n}.md").read_text() == "fake output"


def test_process_task_live_test_run_exhaustion_is_a_work_failure(tmp_path, monkeypatch):
    _neutralize_side_effects(monkeypatch)
    _flow_repo(tmp_path)
    backend = _passing_backend()

    with pytest.raises(PipelineStopError):
        process_task(tmp_path, _TaskStub(), 1, _flow_config(), TEST_MODE, backend=backend, alerts=common_settings(), implementer_result=WorkingTreeResult(), tree=(Repository(directory=tmp_path, folder=None),))

    plan_path = _artifact_dir(tmp_path, TEST_MODE, "plans") / f"{DMS_SEQ}-{DMS_SLUG}.md"
    assert _read_sessions(plan_path)["step"] == "test_run_failed:3"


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

    process_task(tmp_path, _TaskStub(), 1, config, backend=backend, alerts=common_settings(), implementer_result=WorkingTreeResult(), tree=(Repository(directory=tmp_path, folder=None),))

    assert [c.role for c in backend.calls] == [
        AgentRole.PLANNER, AgentRole.IMPLEMENTER, AgentRole.CODE_REVIEWER,
    ]
    assert list(prd.glob(f"{DMS_SEQ}-{DMS_SLUG}-plan-review-*.md")) == []
    assert _read_sessions(plan_path)["step"] == "done"


def test_process_task_planned_1_at_budget_zero_resumes_into_implementer_without_halt(tmp_path, monkeypatch):
    """A record at planned:1 passes its check at a budget of 0 and meets the empty plan-review loop."""
    _neutralize_side_effects(monkeypatch)
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": "planned:1"}))
    backend = _passing_backend()
    config = _flow_config()
    config.plan_review_iterations = 0

    process_task(tmp_path, _TaskStub(), 1, config, backend=backend, alerts=common_settings(), implementer_result=WorkingTreeResult(), tree=(Repository(directory=tmp_path, folder=None),))

    assert backend.calls[0].role is AgentRole.IMPLEMENTER
    assert AgentRole.PLAN_REVIEWER not in [c.role for c in backend.calls]
    assert list(prd.glob(f"{DMS_SEQ}-{DMS_SLUG}-plan-review-*.md")) == []
    assert _read_sessions(plan_path)["step"] == "done"


def test_process_task_budget_above_max_iterations_runs_that_many_reviews_before_the_stop(tmp_path, monkeypatch):
    """A budget above the iteration limit is not cut by a check: every review runs, then the plan stop fires."""
    _neutralize_side_effects(monkeypatch)
    prd, _, _ = _dms_dirs(tmp_path)
    backend = _passing_backend(plan_review_passes=False)
    config = _flow_config()
    config.plan_review_iterations = 5

    with pytest.raises(PipelineStopError):
        process_task(tmp_path, _TaskStub(), 1, config, backend=backend, alerts=common_settings(), implementer_result=WorkingTreeResult(), tree=(Repository(directory=tmp_path, folder=None),))

    reviews = [c for c in backend.calls if c.role is AgentRole.PLAN_REVIEWER]
    assert len(reviews) == 5
    assert (prd / f"{DMS_SEQ}-{DMS_SLUG}-plan-review-5.md").read_text() == "Findings, no pass"


@pytest.mark.parametrize("raw,setting,label,attempt,named_setting,value", [
    ("planning:2", 0, "planning:2", 2, "plan_review_iterations", 0),
    ("plan_review_failed:1", 0, "plan", 2, "plan_review_iterations", 0),
    ("planned:2", 1, "planned:2", 2, "plan_review_iterations", 1),
    ("plan_review_failed:1", 1, "plan", 2, "plan_review_iterations", 1),
    ("plan_review_failed:2", 2, "plan", 3, "plan_review_iterations", 2),
    ("implemented:5", 2, "implemented:5", 5, "max_iterations", 3),
    ("implemented:5", 3, "implemented:5", 5, "max_iterations", 3),
])
def test_detect_halt_names_the_setting_that_gives_the_bound(tmp_path, raw, setting, label, attempt, named_setting, value):
    """The halt names the plan-review setting for the plan family and the iteration limit for the rest."""
    prd, rv, plan_path = _dms_dirs(tmp_path)
    _seed_sidecar(plan_path, raw)

    with pytest.raises(HaltError) as exc:
        _detect_step(
            DMS_SEQ, DMS_SLUG, plan_path, prd, rv,
            REVIEW_VERIFY, max_iterations=3, runtimes=role_runtimes("claude"),
            plan_review_iterations=setting,
        )

    assert str(exc.value) == (
        f"Resume exceeds the attempt budget\n"
        f"{label} attempt {attempt} exceeds {named_setting} ({value})\n"
        f"Raise {named_setting} in the run settings file to continue."
    )


def test_process_task_resume_plan_review_failed_above_max_iterations_revises_within_budget(tmp_path, monkeypatch):
    """A failed review past the iteration limit but within the plan-review budget resumes its revision."""
    _neutralize_side_effects(monkeypatch)
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": "plan_review_failed:4"}))
    _failing_plan_reviews(prd, (4,))
    backend = _passing_backend()
    config = _flow_config()
    config.max_iterations = 3
    config.plan_review_iterations = 6

    process_task(tmp_path, _TaskStub(), 1, config, backend=backend, alerts=common_settings(), implementer_result=WorkingTreeResult(), tree=(Repository(directory=tmp_path, folder=None),))

    revision, review = backend.calls[0], backend.calls[1]
    assert revision.role is AgentRole.PLANNER
    assert "## Plan review" in revision.prompt
    assert review.role is AgentRole.PLAN_REVIEWER
    assert (prd / f"{DMS_SEQ}-{DMS_SLUG}-plan-review-5.md").read_text() == "Fine\n\nPLAN_REVIEW_PASS"
    assert _read_sessions(plan_path)["step"] == "done"


def test_process_task_resume_plan_review_failed_past_budget_halts_naming_the_budget_setting(tmp_path, monkeypatch):
    """A failed review past the plan-review budget but within the iteration limit halts naming the setting."""
    _neutralize_side_effects(monkeypatch)
    prd, rv, plan_path = _dms_dirs(tmp_path)
    plan_path.write_text("# Plan content")
    plan_path.with_suffix(".json").write_text(json.dumps({"step": "plan_review_failed:4"}))
    _failing_plan_reviews(prd, (4,))
    backend = FakeAgentBackend()
    config = _flow_config()
    config.max_iterations = 5
    config.plan_review_iterations = 2

    with pytest.raises(HaltError) as exc:
        process_task(tmp_path, _TaskStub(), 1, config, backend=backend, alerts=common_settings(), implementer_result=WorkingTreeResult(), tree=(Repository(directory=tmp_path, folder=None),))

    assert str(exc.value) == (
        "Resume exceeds the attempt budget\n"
        "plan_review_failed:4 attempt 4 exceeds plan_review_iterations (2)\n"
        "Raise plan_review_iterations in the run settings file to continue."
    )
    assert backend.calls == []


@pytest.mark.parametrize("plan_review_iterations", [1, 2])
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
        process_task(tmp_path, _TaskStub(), 1, config, backend=backend, alerts=common_settings(), implementer_result=WorkingTreeResult(), tree=(Repository(directory=tmp_path, folder=None),))

    assert [c.role for c in backend.calls].count(AgentRole.IMPLEMENTER) == config.max_iterations


@pytest.mark.parametrize("suffix", [".md", ".json"])
def test_next_number_reserves_both_extensions_and_ignores_temporary_files(tmp_path, suffix):
    (tmp_path / f"9-closed{suffix}").write_text('{"step":"done"}')
    (tmp_path / "10-pending.json.tmp").write_text("temporary")
    (tmp_path / "20-pending.md.tmp").write_text("temporary")
    assert _next_number(tmp_path) == 10


def test_next_number_fallback_counts_only_markdown(tmp_path):
    (tmp_path / "notes.md").write_text("notes")
    (tmp_path / "other.md").write_text("notes")
    (tmp_path / "optional.json").write_text("{}")
    (tmp_path / "99-pending.json.tmp").write_text("temporary")
    assert _next_number(tmp_path) == 3


def test_detect_exact_slug_ignores_broad_suffix_and_temp_decoys(tmp_path):
    prd, rv, plan = _dms_dirs(tmp_path)
    (plan.parent / f"1-other-{DMS_SLUG}.md").write_text("# Decoy")
    (plan.parent / f"2-{DMS_SLUG}.json.tmp").write_text("broken")
    assert _detect_task_step("01", DMS_SLUG, plan, prd, rv) == ("plan", 1, plan)


def test_detect_keeps_nonpadded_prefix_for_review_lookup(tmp_path):
    prd, rv, plan = _dms_dirs(tmp_path)
    chosen = plan.with_name(f"1-{DMS_SLUG}.md")
    chosen.write_text("# Plan")
    (prd / f"1-{DMS_SLUG}-plan-review-1.md").write_text("PLAN_REVIEW_PASS")
    (prd / f"01-{DMS_SLUG}-plan-review-1.md").write_text("findings")
    assert _detect_task_step("02", DMS_SLUG, plan, prd, rv) == ("implement", 1, chosen)


def test_detect_rejects_equal_unfinished_numeric_prefixes(tmp_path):
    prd, rv, plan = _dms_dirs(tmp_path)
    plan.write_text("# Plan")
    (plan.parent / f"1-{DMS_SLUG}.md").write_text("# Plan")
    with pytest.raises(HaltError, match="ambiguous"):
        _detect_task_step("02", DMS_SLUG, plan, prd, rv)


def test_detect_excludes_closed_json_before_numeric_collision_check(tmp_path):
    prd, rv, plan = _dms_dirs(tmp_path)
    plan.write_text("# Plan")
    (plan.parent / f"1-{DMS_SLUG}.json").write_text('{"step":"done"}')
    assert _detect_task_step("02", DMS_SLUG, plan, prd, rv) == ("plan_review", 1, plan)


def test_detect_validates_closed_candidate_before_exclusion(tmp_path):
    prd, rv, plan = _dms_dirs(tmp_path)
    plan.write_text("# Plan")
    (plan.parent / f"2-{DMS_SLUG}.json").write_text('{"step":"done", "planner":null}')
    with pytest.raises(HaltError, match="invalid field"):
        _detect_task_step("03", DMS_SLUG, plan, prd, rv)


@pytest.mark.parametrize("pending", ["planning:1", "planning:02", "planning:3"])
@pytest.mark.parametrize("has_plan", [False, True])
def test_detect_tagged_pending_is_authoritative(tmp_path, pending, has_plan):
    prd, rv, plan = _dms_dirs(tmp_path)
    if has_plan:
        plan.write_text("# Plausible plan")
    plan.with_suffix(".json").write_text(json.dumps({"runtime": "codex", "step": pending}))
    (prd / f"{DMS_SEQ}-{DMS_SLUG}-plan-review-1.md").write_text("PLAN_REVIEW_PASS")
    result = _detect_step("02", DMS_SLUG, plan, prd, rv, REVIEW_VERIFY, max_iterations=3, runtimes=role_runtimes("codex"), plan_review_iterations=3)
    assert result == ("plan", int(pending.split(":")[1]), plan)


@pytest.mark.parametrize("pending", ["planning:", "planning:0", "planning:-1", "planning:+1", "planning:١", "planning:4"])
def test_detect_pending_counter_halts_before_fallback(tmp_path, pending):
    prd, rv, plan = _dms_dirs(tmp_path)
    plan.write_text("# Plausible plan")
    plan.with_suffix(".json").write_text(json.dumps({"runtime": "claude", "step": pending}))
    (prd / f"{DMS_SEQ}-{DMS_SLUG}-plan-review-1.md").write_text("PLAN_REVIEW_PASS")
    with pytest.raises(HaltError):
        _detect_task_step(DMS_SEQ, DMS_SLUG, plan, prd, rv)


@pytest.mark.parametrize("step", [None, "", "unknown"])
def test_detect_tagged_missing_or_unknown_progress_halts(tmp_path, step):
    prd, rv, plan = _dms_dirs(tmp_path)
    plan.write_text("# Plausible plan")
    data = {"runtime": "claude"}
    if step is not None:
        data["step"] = step
    plan.with_suffix(".json").write_text(json.dumps(data))
    with pytest.raises(HaltError, match="no usable explicit step"):
        _detect_task_step(DMS_SEQ, DMS_SLUG, plan, prd, rv)


@pytest.mark.parametrize("step", ["planned:1", "plan_reviewed", "implemented:1", "review_failed:1", "plan_review_failed:1"])
def test_detect_completed_tagged_boundary_needs_markdown(tmp_path, step):
    prd, rv, plan = _dms_dirs(tmp_path)
    plan.with_suffix(".json").write_text(json.dumps({"runtime": "claude", "step": step}))
    with pytest.raises(HaltError, match="no plan"):
        _detect_task_step(DMS_SEQ, DMS_SLUG, plan, prd, rv)


@pytest.mark.parametrize("runtime", ["claude", "codex"])
@pytest.mark.parametrize("step", ["done", "escalated"])
def test_detect_json_only_terminal_is_runtime_independent(tmp_path, runtime, step):
    prd, rv, plan = _dms_dirs(tmp_path)
    plan.with_suffix(".json").write_text(json.dumps({"runtime": "claude", "step": step}))
    fresh = plan.with_name(f"02-{DMS_SLUG}.md")
    result = _detect_step("02", DMS_SLUG, fresh, prd, rv, REVIEW_VERIFY, max_iterations=3, runtimes=role_runtimes(runtime), plan_review_iterations=3)
    assert result == (("plan", 1, fresh) if step == "done" else ("escalated", 0, plan))


@pytest.mark.parametrize("step", ["planning:2", "planned:1", "unknown", ""])
def test_detect_untagged_json_orphan_halts(tmp_path, step):
    prd, rv, plan = _dms_dirs(tmp_path)
    plan.with_suffix(".json").write_text(json.dumps({"step": step}))
    with pytest.raises(HaltError, match="no legacy plan"):
        _detect_task_step(DMS_SEQ, DMS_SLUG, plan, prd, rv)


@pytest.mark.parametrize("suffix", [".json", ".md"])
def test_flat_allocation_and_detection_ignore_named_segments_with_artifact_suffixes(tmp_path, suffix):
    prd, rv, plan = _dms_dirs(tmp_path)
    named_relpath = f"roadmaps/99-{DMS_SLUG}{suffix}.md"
    named_mode = IMPLEMENT_MODE._replace(artifact_subdir=_artifact_subdir(named_relpath))
    segment = _artifact_dir(tmp_path, named_mode, "plans")
    segment.mkdir()
    evidence = segment / f"01-{DMS_SLUG}.json"
    evidence.write_text('{"runtime":"codex", "step":"planning:2"}')
    original = evidence.read_bytes()
    assert segment.name == f"99-{DMS_SLUG}{suffix}"
    assert _next_number(plan.parent) == 1
    assert _detect_task_step(DMS_SEQ, DMS_SLUG, plan, prd, rv) == ("plan", 1, plan)
    assert evidence.read_bytes() == original


@pytest.mark.parametrize("suffix", [".json", ".md"])
def test_next_number_fallback_ignores_nonnumeric_artifact_segment_directories(tmp_path, suffix):
    named_mode = IMPLEMENT_MODE._replace(artifact_subdir=_artifact_subdir(f"roadmaps/notes{suffix}.md"))
    segment = _artifact_dir(tmp_path, named_mode, "plans")
    segment.mkdir(parents=True)
    (segment.parent / "local-notes.md").write_text("notes")
    assert _next_number(segment.parent) == 2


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


@pytest.mark.parametrize("buckets", [False, [], "codex", {}, {"codex_other": {}}, {"codex": None}, {"codex": []}, {"codex": 12}])
def test_codex_invalid_authoritative_map_never_falls_back(tmp_path, monkeypatch, capsys, buckets):
    snapshot = {"rateLimitsByLimitId": buckets, "rateLimits": {"primary": _quota_window(99, 10080)}}
    assert _read_snapshot(snapshot, tmp_path, monkeypatch) == []
    assert capsys.readouterr().out == CODEX_UNAVAILABLE + "\n"


@pytest.mark.parametrize("view", ["legacy", "null-map", "map"])
@pytest.mark.parametrize("identity", ["absent", None, "codex"])
def test_codex_accepts_compatible_bucket_identity(tmp_path, monkeypatch, capsys, view, identity):
    bucket = {"primary": _quota_window(0, 10080), "secondary": None}
    if identity != "absent":
        bucket["limitId"] = identity
    snapshot = {"rateLimitsByLimitId": {"codex": bucket}} if view == "map" else {"rateLimits": bucket}
    if view == "null-map":
        snapshot["rateLimitsByLimitId"] = None
    assert _read_snapshot(snapshot, tmp_path, monkeypatch) == [Reading("weekly", 0, 95.0)]
    assert capsys.readouterr().out == "  [Codex usage: weekly 0%]\n"


@pytest.mark.parametrize("view", ["legacy", "map"])
@pytest.mark.parametrize("identity", ["codex_other", "Codex", " codex", "codex ", "", False, 0, ["codex"], {"id": "codex"}])
def test_codex_foreign_or_malformed_identity_is_unavailable(tmp_path, monkeypatch, capsys, view, identity):
    bucket = {"limitId": identity, "limitName": "codex", "primary": _quota_window(99, 10080)}
    snapshot = {"rateLimitsByLimitId": {"codex": bucket}} if view == "map" else {"rateLimits": bucket}
    assert _read_snapshot(snapshot, tmp_path, monkeypatch) == []
    assert capsys.readouterr().out == CODEX_UNAVAILABLE + "\n"


@pytest.mark.parametrize("primary,secondary,is_reached,expected", [
    (_quota_window(93, 10080), None, False, "weekly 93%"),
    (_quota_window(95, 10080), None, True, "weekly 95%"),
    (_quota_window(93, 10080), _quota_window(90, 300), True, "five-hour 90%"),
    (_quota_window(89, 300), _quota_window(94, 10080), False, "weekly 94%"),
    (_quota_window(90, 300), _quota_window(2, 300), True, "five-hour 90%"),
    (_quota_window(2, 300), _quota_window(90, 300), True, "five-hour 90%"),
    (_quota_window(100.5, 10080), None, True, "weekly 100%"),
    (_quota_window(89.999, 300), None, False, "five-hour 90%"),
    (_quota_window(94.999, 10080), None, False, "weekly 95%"),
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
    None, [], "unknown", {},
    _quota_window(True, 300), _quota_window("99", 300),
    _quota_window(float("nan"), 300), _quota_window(float("inf"), 300),
    _quota_window(-1, 300), _quota_window(99, True), _quota_window(99, "300"),
    _quota_window(99, float("inf")), _quota_window(99, float("nan")),
    _quota_window(99, -300), _quota_window(99, 0), _quota_window(99, 60),
])
@pytest.mark.parametrize("valid_slot", ["primary", "secondary"])
def test_codex_bad_sibling_never_hides_supported_breach(tmp_path, monkeypatch, capsys, invalid, valid_slot):
    other_slot = "secondary" if valid_slot == "primary" else "primary"
    snapshot = {"rateLimits": {valid_slot: _quota_window(95, 10080), other_slot: invalid}}
    assert reached(_read_snapshot(snapshot, tmp_path, monkeypatch)) == Reading("weekly", 95, 95.0)
    assert capsys.readouterr().out == "  [Codex usage: weekly 95%]\n"


@pytest.mark.parametrize("snapshot", [
    None, [], {}, {"rateLimits": []}, {"rateLimits": {}},
    {"rateLimits": {"primary": _quota_window(99, 60)}},
    {"rateLimits": {"primary": _quota_window(False, 300)}},
    {"rateLimits": {"primary": _quota_window("99", 300)}},
    {"rateLimits": {"primary": _quota_window(float("nan"), 10080)}},
    {"rateLimits": {"primary": _quota_window(-0.1, 300)}},
    {"rateLimits": {"primary": None, "secondary": None}},
])
def test_codex_no_usable_observation_warns_without_invented_usage(tmp_path, monkeypatch, capsys, snapshot):
    assert _read_snapshot(snapshot, tmp_path, monkeypatch) == []
    assert capsys.readouterr().out == CODEX_UNAVAILABLE + "\n"


@pytest.mark.parametrize("error", [RuntimeError("private-error-payload"), TimeoutError("private-error-payload"),
                                        KeyboardInterrupt(), SystemExit(12)])
def test_codex_acquisition_fallback_preserves_interrupts(tmp_path, monkeypatch, capsys, error):
    def fail(cwd):
        assert cwd == str(tmp_path)
        raise error

    monkeypatch.setattr(usage_module, "_read_rate_limits", fail)
    if isinstance(error, Exception):
        assert read_codex_usage(common_settings(), tmp_path) == []
        assert capsys.readouterr().out == CODEX_UNAVAILABLE + "\n"
    else:
        with pytest.raises(type(error)):
            read_codex_usage(common_settings(), tmp_path)
        assert capsys.readouterr().out == ""


def test_codex_logs_only_observed_window_usage(tmp_path, monkeypatch, capsys):
    secret = "private-account-marker"
    snapshot = {"accountId": secret, "rateLimits": {
        "limitId": "codex", "limitName": secret, "credits": {"balance": secret},
        "primary": {**_quota_window(22.2, 10080), "resetsAt": secret},
        "secondary": None,
    }}
    assert _read_snapshot(snapshot, tmp_path, monkeypatch) == [Reading("weekly", 22.2, 95.0)]
    output = capsys.readouterr().out
    assert output == "  [Codex usage: weekly 22%]\n"
    assert secret not in output
    assert "five-hour" not in output


@pytest.mark.parametrize("output,is_reached,expected", [
    ("Current session: 90%", True, "session 90%"),
    ("Current week (all models): 95%", True, "week 95%"),
    ("Current session: 89.999%", False, "session 90%"),
    ("Current week (all models): 94.999%", False, "week 95%"),
    ("Current session: 2%\\nCurrent week (all models): 95%", True, "week 95%"),
    ("Current session: 90%\\nCurrent week (all models): 3%", True, "session 90%"),
])
def test_claude_independent_unrounded_thresholds(monkeypatch, capsys, output, is_reached, expected):
    monkeypatch.setattr(usage_module, "_run_usage_probe", lambda: output)
    assert (reached(read_claude_usage(common_settings())) is not None) == is_reached
    log = capsys.readouterr().out
    assert expected in log
    assert "could not parse" not in log


@pytest.mark.parametrize("raises", [True, False])
def test_claude_unavailable_fallback_is_unchanged(monkeypatch, capsys, raises):
    def probe():
        if raises:
            raise RuntimeError("private probe error")
        return "unrecognized"

    monkeypatch.setattr(usage_module, "_run_usage_probe", probe)
    assert read_claude_usage(common_settings()) == []
    assert capsys.readouterr().out == "  [usage check: could not parse output, continuing]\n"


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
        ("usage_watcher", None),
    ):
        monkeypatch.setattr(state, name, value)
    old_handler = signal.getsignal(signal.SIGINT)

    def without_sleep_prevention(fn, *args, **kwargs):
        fn(*args, **kwargs)
        return "offline elapsed"

    def constructor(agents=None):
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
    monkeypatch.setattr(claude_module, "_resolve_claude", _unexpected_runtime)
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


def _completion_cli(env, monkeypatch, mode="implement", proof=None):
    monkeypatch.setattr(sys, "argv", [
        "orchestrator", mode, str(env.project),
        "--completion-file", str(proof or env.proof), "--invocation-id", COMPLETION_ID,
    ])
    return main_module.cli()


def _assert_completion(env, outcome, proof=None):
    path = proof or env.proof
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "invocation_id": COMPLETION_ID, "outcome": outcome,
    }
    assert not path.with_name(path.name + ".tmp").exists()


@pytest.mark.parametrize("mode", ["implement", "test"])
@pytest.mark.parametrize("named", [False, True])
@pytest.mark.parametrize("queue", ["empty", "completed", "pending", "breakpoint"])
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


@pytest.mark.parametrize("mode", ["implement", "test"])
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


@pytest.mark.parametrize("mode", ["implement", "test"])
def test_direct_runs_clear_previous_exhaustion(completion_env, mode):
    env = completion_env
    roadmap = _completion_roadmap(env, mode)
    run = getattr(main_module, "run_" + mode)
    run(env.project, env.config, common_settings())
    assert main_module.state.queue_exhausted is True
    roadmap.write_text("- [ ] **Pending** — leave pending\n")
    main_module.state.stop_requested = True
    run(env.project, env.config, common_settings())
    assert main_module.state.queue_exhausted is False
    assert not env.proof.exists()


@pytest.mark.parametrize("mode", ["implement", "test"])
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


@pytest.mark.parametrize("failure", ["config", "parser"])
def test_cli_resets_exhaustion_before_startup_failure(completion_env, monkeypatch, failure):
    env = completion_env
    _completion_roadmap(env)
    _completion_cli(env, monkeypatch)
    _assert_completion(env, "SUCCESS")
    second_proof = env.proof.with_name("second.json")
    if failure == "config":
        error = SystemExit(9)

        def fail_config(project_dir, user_slug, hermes_instances):
            assert main_module.state.queue_exhausted is False
            raise error

        monkeypatch.setattr(main_module, "load_config", fail_config)
        with pytest.raises(SystemExit) as caught:
            _completion_cli(env, monkeypatch, proof=second_proof)
        assert caught.value is error
        _assert_completion(env, "FAIL", second_proof)
    else:
        monkeypatch.setattr(sys, "argv", ["orchestrator", "unknown-command"])
        with pytest.raises(SystemExit) as caught:
            main_module.cli()
        assert caught.value.code == 2
        assert not second_proof.exists()
    assert main_module.state.queue_exhausted is False


def test_cli_normal_return_without_exhaustion_is_negative(completion_env, monkeypatch, capsys):
    env = completion_env
    monkeypatch.setattr(main_module, "run_implement", lambda *a: print("All tasks are done! SUCCESS"))
    assert _completion_cli(env, monkeypatch) is None
    assert "SUCCESS" in capsys.readouterr().out
    _assert_completion(env, "FAIL")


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


@pytest.mark.parametrize("candidate_kind", ["root", "inside", "root-alias", "file-alias"])
def test_completion_path_rejects_resolved_target_worktree(completion_env, monkeypatch, candidate_kind):
    env = completion_env
    root = env.project
    subdir = root / "subdirectory"
    subdir.mkdir()
    if candidate_kind == "root":
        candidate = root
    elif candidate_kind == "inside":
        candidate = root / "evidence.json"
    elif candidate_kind == "root-alias":
        alias = root.parent / "alias"
        alias.symlink_to(root, target_is_directory=True)
        candidate = alias / "nested" / "evidence.json"
    else:
        target_file = root / "evidence.json"
        target_file.write_text("existing evidence")
        candidate = root.parent / "file-alias.json"
        candidate.symlink_to(target_file)
    monkeypatch.setattr(main_module, "load_common_settings", _unexpected_runtime)
    monkeypatch.setattr(main_module, "load_config", _unexpected_runtime)
    env.project = subdir
    with pytest.raises(SystemExit) as caught:
        _completion_cli(env, monkeypatch, proof=candidate)
    assert caught.value.code == 2
    assert env.events == []
    assert not env.proof.exists()


def test_completion_path_allows_destination_in_another_worktree(completion_env):
    env = completion_env
    other = env.project.parent / "other"
    subprocess.run(["git", "init", "-q", str(other)], check=True, capture_output=True)
    candidate = other / "evidence.json"
    assert layout_module._external_evidence_path(env.project, candidate) == candidate.resolve()
    assert not candidate.exists()


@pytest.mark.parametrize("missing", [False, True])
def test_completion_path_requires_available_git_target(completion_env, monkeypatch, missing):
    env = completion_env
    env.project = env.project.parent / "not-git"
    if not missing:
        env.project.mkdir()
    monkeypatch.setattr(main_module, "load_common_settings", _unexpected_runtime)
    monkeypatch.setattr(main_module, "load_config", _unexpected_runtime)
    with pytest.raises(SystemExit) as caught:
        _completion_cli(env, monkeypatch)
    assert caught.value.code == 2
    assert env.events == []
    assert not env.proof.exists()


@pytest.mark.parametrize("fault", ["exec", "empty", "failed", "timeout", "resolve"])
def test_external_evidence_check_converts_boundary_faults_to_value_error(tmp_path, monkeypatch, fault):
    if fault == "resolve":
        def resolve(*a, **kw):
            raise RuntimeError("symlink loop")
        monkeypatch.setattr(Path, "resolve", resolve)
    elif fault == "exec":
        def git(*a, **kw):
            raise FileNotFoundError("git unavailable")
        monkeypatch.setattr(layout_module, "run_git_sync", git)
    else:
        def git_answer(*a, **kw):
            if fault == "timeout":
                raise subprocess.TimeoutExpired(["git", "rev-parse", "--show-toplevel"], 120)
            return SimpleNamespace(returncode=1 if fault == "failed" else 0, stdout="", stderr="")
        monkeypatch.setattr(layout_module, "run_git_sync", git_answer)
    with pytest.raises(ValueError, match="Invalid external evidence path"):
        layout_module._external_evidence_path(tmp_path, tmp_path / "evidence")


@pytest.mark.parametrize("options", [
    ["--completion-file", "proof.json"],
    ["--completion-file", ""],
    ["--invocation-id", COMPLETION_ID],
    ["--invocation-id", ""],
    ["--completion-file", "proof.json", "--invocation-id", ""],
    ["--completion-file", "proof.json", "--invocation-id", COMPLETION_ID.upper()],
    ["--completion-file", "proof.json", "--invocation-id", COMPLETION_ID.replace("-", "")],
    ["--completion-file", "proof.json", "--invocation-id", "{" + COMPLETION_ID + "}"],
    ["--completion-file", "proof.json", "--invocation-id", " " + COMPLETION_ID],
    ["--completion-file", "proof.json", "--invocation-id", "invalid"],
])
@pytest.mark.parametrize("mode", ["implement", "test"])
def test_completion_arguments_reject_unpaired_or_noncanonical_identity(completion_env, monkeypatch, options, mode):
    env = completion_env
    monkeypatch.setattr(main_module, "load_common_settings", _unexpected_runtime)
    monkeypatch.setattr(main_module, "load_config", _unexpected_runtime)
    monkeypatch.setattr(main_module, "_external_evidence_path", _unexpected_runtime)
    monkeypatch.setattr(sys, "argv", ["orchestrator", mode, str(env.project), *options])
    with pytest.raises(SystemExit) as caught:
        main_module.cli()
    assert caught.value.code == 2
    assert not env.proof.exists()
    assert env.events == []


@pytest.mark.parametrize("command", ["implement", "test"])
def test_completion_options_absent_preserve_explicit_runs(completion_env, monkeypatch, command):
    env = completion_env
    _completion_roadmap(env, command)
    monkeypatch.setattr(sys, "argv", ["orchestrator", command, str(env.project)])
    monkeypatch.setattr(main_module, "_external_evidence_path", _unexpected_runtime)
    monkeypatch.setattr(main_module, "_write_completion_proof", _unexpected_runtime)
    assert main_module.cli() is None
    assert main_module.state.queue_exhausted is True
    assert env.events == ["constructor", "register:claude"]
    assert not env.proof.exists()


def test_cli_without_a_command_refuses_naming_the_commands(monkeypatch, capsys, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["orchestrator"])
    monkeypatch.setattr(main_module, "load_common_settings", _unexpected_runtime)
    monkeypatch.setattr(main_module, "load_config", _unexpected_runtime)
    monkeypatch.setattr(main_module, "run_implement", _unexpected_runtime)
    monkeypatch.setattr(main_module, "_write_completion_proof", _unexpected_runtime)
    with pytest.raises(SystemExit) as caught:
        main_module.cli()
    assert caught.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    first_line = captured.err.splitlines()[0]
    assert first_line == "A command is required: " + ", ".join(
        ["implement", "test", "run", "show", "rollback", "sweep", "dispose", "adopt"]
    )


def _stub_no_runtime(monkeypatch):
    monkeypatch.setattr(main_module, "load_common_settings", _unexpected_runtime)
    monkeypatch.setattr(main_module, "load_config", _unexpected_runtime)
    monkeypatch.setattr(main_module, "_write_completion_proof", _unexpected_runtime)


def test_cli_adopt_records_the_install_surface(monkeypatch, capsys, tmp_path):
    (tmp_path / ".ai-factory").mkdir()
    monkeypatch.setattr(sys, "argv", ["orchestrator", "adopt", str(tmp_path)])
    _stub_no_runtime(monkeypatch)
    assert main_module.cli() is None
    captured = capsys.readouterr()
    install = surface_module.install_surface()
    assert captured.out == f"Recorded surface {install}: the project held none.\n"
    assert captured.err == ""


def test_cli_adopt_refuses_a_newer_project_in_one_line(monkeypatch, capsys, tmp_path):
    (tmp_path / ".ai-factory").mkdir()
    install = surface_module.install_surface()
    newer = surface_module.SurfaceVersion(install.major + 1, 0, 0)
    path = surface_module.surface_path(tmp_path)
    path.write_bytes(surface_module.format_surface(newer))
    monkeypatch.setattr(sys, "argv", ["orchestrator", "adopt", str(tmp_path)])
    _stub_no_runtime(monkeypatch)
    with pytest.raises(SystemExit) as caught:
        main_module.cli()
    assert caught.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert len(captured.err.splitlines()) == 1
    assert str(newer) in captured.err and str(install) in captured.err
    assert path.read_bytes() == surface_module.format_surface(newer)


@pytest.mark.parametrize("extra", [[], ["--x"]])
def test_cli_adopt_malformed_call_refuses_in_one_line(monkeypatch, capsys, tmp_path, extra):
    argv = ["orchestrator", "adopt"] + ([str(tmp_path)] + extra if extra else [])
    monkeypatch.setattr(sys, "argv", argv)
    _stub_no_runtime(monkeypatch)
    with pytest.raises(SystemExit) as caught:
        main_module.cli()
    assert caught.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert len(captured.err.splitlines()) == 1


@pytest.mark.parametrize("argv", [
    ["orchestrator", "implement"],
    ["orchestrator", "test"],
    ["orchestrator", "run", "implement"],
])
def test_cli_without_the_project_path_refuses_naming_it(monkeypatch, capsys, tmp_path, argv):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(main_module, "load_common_settings", _unexpected_runtime)
    monkeypatch.setattr(main_module, "load_config", _unexpected_runtime)
    monkeypatch.setattr(main_module, "run_implement", _unexpected_runtime)
    monkeypatch.setattr(main_module, "_write_completion_proof", _unexpected_runtime)
    with pytest.raises(SystemExit) as caught:
        main_module.cli()
    assert caught.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "project_dir" in captured.err.splitlines()[0]


@pytest.mark.parametrize("mode", ["implement", "test"])
@pytest.mark.parametrize("error_type,outcome", [
    (PipelineStopError, Outcome.UNCONVERGED),
    (HaltError, Outcome.HALTED),
    (EscalationError, Outcome.ESCALATED),
])
def test_completion_handled_outcomes_retain_zero_exit_and_negative_proof(completion_env, monkeypatch, mode, error_type, outcome):
    env = completion_env
    roadmap = _completion_roadmap(env, mode, content="- [ ] **Pending** — remains unfinished\n")
    error = error_type("original reason")

    def fail(*a):
        raise error

    env.process = fail
    with pytest.raises(SystemExit) as caught:
        _completion_cli(env, monkeypatch, mode)
    assert caught.value.code == 0
    assert env.reports == [outcome]
    assert "[ ] **Pending**" in roadmap.read_text()
    _assert_completion(env, "FAIL")


@pytest.mark.parametrize("stage", ["config", "backend", "process", "finalization"])
@pytest.mark.parametrize("error_factory", [lambda: SystemExit(0), lambda: SystemExit(7),
                                          lambda: RuntimeError("original error"), KeyboardInterrupt, BaseException])
def test_completion_preserves_startup_and_escaping_errors(completion_env, monkeypatch, stage, error_factory):
    env = completion_env
    content = "- [ ] **Pending** — unfinished\n" if stage == "process" else ""
    _completion_roadmap(env, content=content)
    error = error_factory()

    def fail(*a, **kw):
        raise error

    if stage == "config":
        monkeypatch.setattr(main_module, "load_config", fail)
    elif stage == "backend":
        monkeypatch.setattr(main_module, "ClaudeAgentBackend", fail)
    elif stage == "process":
        env.process = fail
    else:
        def fail_after_loop(fn, *a, **kw):
            fn(*a, **kw)
            assert main_module.state.queue_exhausted is True
            raise error
        monkeypatch.setattr(main_module, "_with_caffeinate", fail_after_loop)
    with pytest.raises(type(error)) as caught:
        _completion_cli(env, monkeypatch)
    assert caught.value is error
    _assert_completion(env, "FAIL")
    assert env.reports == ([Outcome.ERRORED] if isinstance(error, Exception) and stage != "config" else [])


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


@pytest.mark.parametrize("scenario", ["exhausted", "handled", "escaping"])
@pytest.mark.parametrize("secondary_fault", ["diagnostic", "cleanup", "destination-cleanup"])
def test_completion_best_effort_diagnostics_and_cleanup_preserve_outcome(completion_env, monkeypatch, scenario, secondary_fault):
    env = completion_env
    _completion_roadmap(env, content="" if scenario == "exhausted" else "- [ ] **Pending** — unfinished\n")
    previous_proof = {"invocation_id": COMPLETION_ID, "outcome": "SUCCESS"}
    env.proof.write_text(json.dumps(previous_proof))
    primary = PipelineStopError("original stop") if scenario == "handled" else ValueError("original error")
    if scenario != "exhausted":
        def fail(*a):
            raise primary
        env.process = fail

    temporary = env.proof.with_name(env.proof.name + ".tmp")
    def fail_replace(*a):
        raise OSError("publication unavailable")
    monkeypatch.setattr(main_module.os, "replace", fail_replace)

    class BrokenStderr:
        def write(self, text):
            raise KeyboardInterrupt("diagnostic unavailable")

    cleanup_attempts = []
    real_unlink = Path.unlink
    def fail_cleanup(path, *a, **kw):
        if path == (env.proof if secondary_fault == "destination-cleanup" else temporary):
            cleanup_attempts.append(path)
            raise KeyboardInterrupt("cleanup unavailable")
        return real_unlink(path, *a, **kw)

    with monkeypatch.context() as patches:
        if secondary_fault == "diagnostic":
            patches.setattr(sys, "stderr", BrokenStderr())
        else:
            patches.setattr(Path, "unlink", fail_cleanup)
        if scenario == "exhausted":
            assert _completion_cli(env, patches) is None
        elif scenario == "handled":
            with pytest.raises(SystemExit) as caught:
                _completion_cli(env, patches)
            assert caught.value.code == 0
        else:
            with pytest.raises(ValueError) as caught:
                _completion_cli(env, patches)
            assert caught.value is primary
    if secondary_fault == "destination-cleanup":
        assert cleanup_attempts == [env.proof]
        assert json.loads(env.proof.read_text()) == previous_proof
    else:
        assert not env.proof.exists()
    if secondary_fault == "cleanup":
        assert cleanup_attempts == [temporary]
        assert temporary.exists()
    else:
        assert not temporary.exists()


def test_completion_missing_parent_preserves_exhausted_return(completion_env, monkeypatch, capsys):
    env = completion_env
    _completion_roadmap(env)
    env.proof = env.proof.parent / "unavailable" / "completion.json"
    assert _completion_cli(env, monkeypatch) is None
    assert main_module.state.queue_exhausted is True
    assert not env.proof.exists()
    assert "Could not publish completion proof:" in capsys.readouterr().err


@pytest.mark.parametrize("mode", ["implement", "test"])
def test_completion_initially_empty_queue_with_stop_is_negative(completion_env, monkeypatch, mode, capsys):
    env = completion_env
    _completion_roadmap(env, mode)
    main_module.state.stop_requested = True
    assert _completion_cli(env, monkeypatch, mode) is None
    assert main_module.state.queue_exhausted is False
    assert env.events == ["constructor", "register:claude"]
    assert env.reports == [Outcome.MANUAL_STOP]
    out = capsys.readouterr().out
    assert "Stop requested" in out
    assert "All tasks are done!" not in out
    _assert_completion(env, "FAIL")


@pytest.mark.parametrize("suffix", [" ", "\n", "\r", "\r\n"])
def test_external_evidence_check_preserves_worktree_path_characters(tmp_path, suffix):
    project = tmp_path / ("work tree" + suffix)
    subprocess.run(["git", "init", "-q", str(project)], check=True, capture_output=True)
    with pytest.raises(ValueError, match="outside target Git worktree"):
        layout_module._external_evidence_path(project, project / "evidence.json")
    external = tmp_path / "external.json"
    assert layout_module._external_evidence_path(project, external) == external.resolve()


# ---------------------------------------------------------------------------
# A head as a runtime a role takes

_HEAD_ROLES = {
    "planner": {"runtime": "head", "head": {"repository": "/repos/the-project", "owner": "max", "folder": "r-d"}},
    "plan_reviewer": {"runtime": "claude"},
    "implementer": {"runtime": "claude"},
    "code_reviewer": {"runtime": "claude"},
}


def _executable_answer_command(monkeypatch, tmp_path):
    """Stand the answer command in for an executable file of the test's own."""
    command = tmp_path / "bin" / "orchestrator-answer"
    command.parent.mkdir()
    command.write_text("#!/bin/sh\n", encoding="utf-8")
    command.chmod(0o755)
    monkeypatch.setattr(main_module, "answer_command", lambda: command)
    return command


def test_the_answer_command_must_exist_before_any_head_is_asked(tmp_path, monkeypatch):
    command = tmp_path / "bin" / "orchestrator-answer"
    command.parent.mkdir()
    monkeypatch.setattr(main_module, "answer_command", lambda: command)

    def _unexpected(*args, **kwargs):
        pytest.fail("no backend is built when the answer command does not exist")

    monkeypatch.setattr(main_module, "ClaudeAgentBackend", _unexpected)
    config = dataclasses.replace(_flow_config(), roles=dict(_HEAD_ROLES))
    registered = _hold_usage_watcher(monkeypatch)

    with pytest.raises(HeadNotReachedError) as caught:
        main_module._make_runtime(config, common_settings(), tmp_path, tuple(AgentRole), (Repository(directory=tmp_path, folder=None),))

    lines = str(caught.value).splitlines()
    assert lines[0] == "A head could not be reached"
    assert lines[1] == f"The answer command {command} does not exist or is not executable"
    assert registered == []


def test_an_answer_command_that_is_not_executable_halts_the_same(tmp_path, monkeypatch):
    command = tmp_path / "bin" / "orchestrator-answer"
    command.parent.mkdir()
    command.write_text("#!/bin/sh\n", encoding="utf-8")
    command.chmod(0o644)  # a file that exists and is not executable
    monkeypatch.setattr(main_module, "answer_command", lambda: command)
    monkeypatch.setattr(main_module, "ClaudeAgentBackend",
                        lambda agents=None: pytest.fail("no backend is built"))
    config = dataclasses.replace(_flow_config(), roles=dict(_HEAD_ROLES))
    registered = _hold_usage_watcher(monkeypatch)

    with pytest.raises(HeadNotReachedError) as caught:
        main_module._make_runtime(config, common_settings(), tmp_path, tuple(AgentRole), (Repository(directory=tmp_path, folder=None),))

    assert str(caught.value).splitlines()[1] == (
        f"The answer command {command} does not exist or is not executable"
    )
    assert registered == []


def test_a_run_with_no_head_role_makes_no_such_check(tmp_path, monkeypatch):
    command = tmp_path / "bin" / "orchestrator-answer"  # nothing is written here
    monkeypatch.setattr(main_module, "answer_command", lambda: command)
    monkeypatch.setattr(main_module, "ClaudeAgentBackend", lambda agents=None: FakeAgentBackend())
    config = dataclasses.replace(_flow_config())
    _hold_usage_watcher(monkeypatch)

    backend = main_module._make_runtime(config, common_settings(), tmp_path, tuple(AgentRole), (Repository(directory=tmp_path, folder=None),))

    assert backend.run(exchange="plans/01-slug", role=AgentRole.PLANNER, prompt="p", cwd="c", instructions="i")[0] != ""
    assert not command.exists()


def test_a_head_whose_address_cannot_be_read_halts_the_assembly_before_any_backend(tmp_path, monkeypatch):
    _executable_answer_command(monkeypatch, tmp_path)

    def _unexpected(*args, **kwargs):
        pytest.fail("no backend is built before the head's address is read")

    monkeypatch.setattr(main_module, "ClaudeAgentBackend", _unexpected)
    monkeypatch.setattr(main_module, "CodexAgentBackend", _unexpected)
    config = dataclasses.replace(_flow_config(), roles=dict(_HEAD_ROLES))
    registered = _hold_usage_watcher(monkeypatch)

    with pytest.raises(HeadNotReachedError) as caught:
        main_module._make_runtime(config, common_settings(), tmp_path, tuple(AgentRole), (Repository(directory=tmp_path, folder=None),))

    lines = str(caught.value).splitlines()
    assert lines[0] == "A head could not be reached"
    assert lines[1] == "/repos/the-project max r-d"
    assert "missing" in lines[2]  # the locator's fault text
    assert registered == []


def _write_head_address(repository, runtime, payload=None):
    folder = repository / ".ai-factory" / "architects" / "max" / "r-d"
    folder.mkdir(parents=True)
    if payload is None:
        payload = {"session-id": "tid", "runtime": runtime, "session-name": "the head"}
    (folder / "address.json").write_text(json.dumps(payload), encoding="utf-8")


@pytest.mark.parametrize("fields, named", [
    ({"session-name": "the head", "permission-mode": "plan"}, "'plan'"),
    ({"permission-mode": "bypassPermissions"}, "session-name"),
])
def test_a_claude_head_the_courier_would_not_send_to_is_not_reached(tmp_path, monkeypatch, fields, named):
    _executable_answer_command(monkeypatch, tmp_path)
    repository = tmp_path / "the-project"
    _write_head_address(repository, "claude", {"session-id": "tid", "runtime": "claude", **fields})
    identity = HeadIdentity(repository=repository, owner="max", folder="r-d")

    with pytest.raises(HeadNotReachedError) as caught:
        main_module._check_heads_reachable([identity])

    lines = str(caught.value).splitlines()
    assert lines == ["A head could not be reached", f"{repository} max r-d",
                     non_send_reason(identity, read_address(identity))]
    assert named in lines[2]


def test_a_codex_head_with_no_permission_mode_passes_the_check(tmp_path, monkeypatch):
    _executable_answer_command(monkeypatch, tmp_path)
    repository = tmp_path / "the-project"
    _write_head_address(repository, "codex")

    assert main_module._check_heads_reachable([HeadIdentity(repository=repository, owner="max", folder="r-d")]) is None


def _head_planner_config(repository):
    roles = {role: ({"runtime": "head", "head": {
        "repository": str(repository), "owner": "max", "folder": "r-d",
    }} if role == "planner" else entry) for role, entry in _HEAD_ROLES.items()}
    return dataclasses.replace(_flow_config(), roles=roles)


def test_a_head_role_registers_the_runtime_its_address_names(tmp_path, monkeypatch, capsys):
    """The other roles take Claude and the head's address names Codex, so `codex` can
    only come from the head's locator. The head is the planner and registration runs
    in role order: the registrations are `codex`, then the other roles' `claude`."""
    _executable_answer_command(monkeypatch, tmp_path)
    repository = tmp_path / "the-project"
    _write_head_address(repository, "codex")
    config = _head_planner_config(repository)
    registered = _hold_usage_watcher(monkeypatch)
    monkeypatch.setattr(main_module, "ClaudeAgentBackend", lambda agents=None: FakeAgentBackend())

    backend = main_module._make_runtime(config, common_settings(), tmp_path, tuple(AgentRole), (Repository(directory=tmp_path, folder=None),))

    assert registered == ["codex", "claude"]
    assert AgentRole.PLANNER not in backend.role_settings  # a head role carries no settings
    out = capsys.readouterr().out
    assert f"  planner: head {repository} max r-d\n" in out


def test_a_head_whose_address_fails_on_the_registration_read_is_not_reached(tmp_path, monkeypatch):
    """The registration reads the address a second time, after the reachability check;
    a locator fault on that read is the refusal `HeadNotReachedError`, and nothing is
    registered for the head."""
    _executable_answer_command(monkeypatch, tmp_path)
    repository = tmp_path / "the-project"
    _write_head_address(repository, "codex")
    config = _head_planner_config(repository)
    registered = _hold_usage_watcher(monkeypatch)
    monkeypatch.setattr(main_module, "ClaudeAgentBackend", lambda agents=None: FakeAgentBackend())
    real_read_address = main_module.read_address
    reads = []

    def read_once_then_fail(identity):
        reads.append(identity)
        if len(reads) > 1:
            raise LocatorFault("the locator went missing")
        return real_read_address(identity)

    monkeypatch.setattr(main_module, "read_address", read_once_then_fail)

    with pytest.raises(HeadNotReachedError) as caught:
        main_module._make_runtime(config, common_settings(), tmp_path, tuple(AgentRole), (Repository(directory=tmp_path, folder=None),))

    assert len(reads) == 2
    lines = str(caught.value).splitlines()
    assert lines[0] == "A head could not be reached"
    assert lines[1] == f"{repository} max r-d"
    assert lines[2] == "the locator went missing"
    assert registered == []


def test_every_role_reaches_its_own_backend_through_one_routed_assembly(tmp_path, monkeypatch):
    """A run whose roles take a Claude, a Codex, a Hermes instance and a head
    builds one backend per distinct key, under `backend_key` alone, and each
    role reaches its own backend — the head's through the real HeadAgentBackend
    with a send stand-in that deposits the head's answer for the message."""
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
    from orchestrator.exchange import deposit, exchange_paths
    from orchestrator.head_backend import HeadAgentBackend
    from orchestrator.locator import HeadIdentity
    from tests.conftest import bounded_sleep

    head_identity = HeadIdentity(repository=repository, owner="max", folder="r-d")
    answer_paths = exchange_paths(repository, "reviews/john-doe", "code_reviewer-01-slug-review-1")

    class _DepositingSend:
        def __init__(self):
            self.calls = []

        def __call__(self, identity, text):
            self.calls.append(identity)
            deposit(answer_paths.answer, "the head's answer")
            return SendResult(sent=True, reason=None)

    sender = _DepositingSend()
    monkeypatch.setattr(
        main_module, "HeadAgentBackend",
        lambda identity: HeadAgentBackend(identity, send=sender, sleep=bounded_sleep()),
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

    backend = main_module._make_runtime(config, common, tmp_path, tuple(AgentRole), (Repository(directory=tmp_path, folder=None),))

    assert sorted(built) == ["claude", "codex", "hermes"]  # the head's backend needs no constructor here
    assert registered == ["claude", "codex", "claude"]  # Hermes registers none; the head's address names claude
    for role, kind in ((AgentRole.PLANNER, "claude"), (AgentRole.PLAN_REVIEWER, "codex"),
                       (AgentRole.IMPLEMENTER, "hermes")):
        text, _session = backend.run(exchange="plans/01-slug", role=role, prompt="p", cwd="c", instructions="i")
        assert text.startswith(kind)

    text, session = backend.run(role=AgentRole.CODE_REVIEWER, prompt="p", cwd=str(repository),
                                instructions="i", exchange="reviews/john-doe/code_reviewer-01-slug-review-1")
    assert sender.calls == [head_identity]  # the call reached the head's backend, once
    assert text == "the head's answer"
    assert session == "max/r-d"


# ---------------------------------------------------------------------------
# `run` — a scenario of task walks
# ---------------------------------------------------------------------------


def _scenario_cli(env, monkeypatch, name, proof=None, roadmap="ROADMAP", args=(), from_start=False):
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
    monkeypatch.setattr(sys, "argv", argv)
    return main_module.cli()


def _write_scenario(env, name, text):
    path = env.project / ".ai-factory" / "scenarios" / f"{name}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


# A scenario the tests write with a walk or a close step declares `roadmap`, as
# the shipped ones do: the kinds read the declared argument.
_DECLARE_ROADMAP = "arguments: [roadmap]\n"


def _head_roles(env):
    """The scenario settings' roles with the builder and the razor played by heads.

    Each head's address is readable and names Codex, a runtime the walk's roles do
    not take, so a Codex registration can only come from a head's locator."""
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


def test_run_scenario_stop_in_first_walk_starts_no_second_walk(completion_env, monkeypatch, capsys):
    env = completion_env
    _write_scenario(env, "two", _DECLARE_ROADMAP + "steps:\n  - walk: implement\n  - walk: implement\n")
    roadmap = _completion_roadmap(env, content="- [ ] **First** — one\n- [ ] **Second** — two\n")

    def stop(project, task, mode):
        mark_done(roadmap, task)
        main_module.state.stop_requested = True

    env.process = stop
    with pytest.raises(SystemExit) as caught:
        _scenario_cli(env, monkeypatch, "two")
    assert caught.value.code == 0
    assert env.events == ["constructor", "register:claude", "process"]
    assert env.reports == [Outcome.MANUAL_STOP]
    _assert_completion(env, "FAIL")
    assert "SCENARIO DONE" not in capsys.readouterr().out


def test_run_scenario_notices_a_project_file_shadowing_a_shipped_one(completion_env, monkeypatch, capsys):
    env = completion_env
    path = _write_scenario(env, "implement", _DECLARE_ROADMAP + "steps:\n  - walk: implement\n")
    _completion_roadmap(env)
    _scenario_cli(env, monkeypatch, "implement")
    out = capsys.readouterr().out
    assert f"the project's {path} runs in place of the shipped one" in out


@pytest.mark.parametrize("refusal", ["invalid-key", "unknown-name"])
def test_run_scenario_refusal_starts_nothing(completion_env, monkeypatch, capsys, refusal):
    env = completion_env
    _completion_roadmap(env)
    loaded = []
    monkeypatch.setattr(main_module, "load_common_settings", lambda *a, **kw: loaded.append(1))
    monkeypatch.setattr(main_module, "load_config", lambda *a, **kw: loaded.append(1))
    if refusal == "invalid-key":
        path = _write_scenario(env, "bad", "steps:\n  - walk: deploy\n")
        name = "bad"
    else:
        name = "absent"
    with pytest.raises(SystemExit) as caught:
        _scenario_cli(env, monkeypatch, name)
    assert caught.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    lines = captured.err.splitlines()
    assert len(lines) == 1
    if refusal == "invalid-key":
        assert str(path) in lines[0] and "walk" in lines[0]
    else:
        assert "'absent'" in lines[0] and ".ai-factory" in lines[0]
    assert loaded == []
    assert env.events == []
    _assert_completion(env, "FAIL")


@pytest.mark.parametrize(
    ("body", "where"),
    [
        ("steps:\n  - walk: implement\n", "steps[0].walk"),
        ("steps:\n  - close: builder\n    peer: razor\n", "steps[0].close"),
    ],
    ids=["walk", "close"],
)
def test_run_scenario_reading_an_undeclared_roadmap_is_refused_before_the_configuration(
    completion_env, monkeypatch, capsys, body, where
):
    env = completion_env
    path = _write_scenario(env, "undeclared", body)
    loaded = []
    monkeypatch.setattr(main_module, "load_common_settings", lambda *a, **kw: loaded.append(1))
    monkeypatch.setattr(main_module, "load_config", lambda *a, **kw: loaded.append(1))

    def _no_runtime(*args, **kwargs):
        pytest.fail("a runtime was built for a refused scenario")

    monkeypatch.setattr(main_module, "HeadAgentBackend", _no_runtime)
    with pytest.raises(SystemExit) as caught:
        _scenario_cli(env, monkeypatch, "undeclared", roadmap=None)
    assert caught.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.splitlines() == [
        f"The scenario file is refused: {path}: {where}: the argument 'roadmap' is not declared"
    ]
    assert loaded == []
    assert env.events == []
    _assert_completion(env, "FAIL")


@pytest.mark.parametrize("mode", ["implement", "test"])
@pytest.mark.parametrize("stopped", [False, True])
def test_run_shipped_scenario_proof_follows_the_walk(completion_env, monkeypatch, capsys, mode, stopped):
    env = completion_env
    named_roadmap = "ROADMAP_TESTS" if mode == "test" else "ROADMAP"
    roadmap = _completion_roadmap(env, mode, content="- [ ] **First** — one\n- [ ] **Second** — two\n")
    if mode == "implement":
        env.scenario_settings = _head_roles(env)
        monkeypatch.setattr(main_module, "_check_heads_reachable", lambda identities: None)

    def finish(project, task, effective_mode):
        mark_done(roadmap, task)
        if stopped:
            main_module.state.stop_requested = True

    env.process = finish
    if stopped:
        with pytest.raises(SystemExit) as caught:
            _scenario_cli(env, monkeypatch, mode, roadmap=named_roadmap)
        assert caught.value.code == 0
        assert env.reports == [Outcome.MANUAL_STOP]
        _assert_completion(env, "FAIL")
        assert "SCENARIO DONE" not in capsys.readouterr().out
    else:
        assert _scenario_cli(env, monkeypatch, mode, roadmap=named_roadmap) is None
        assert env.reports == [Outcome.RUN_DONE]
        _assert_completion(env, "SUCCESS")
        assert "SCENARIO DONE" in capsys.readouterr().out
    if mode == "implement":
        # The close heads register before any step runs, each as the runtime its address names.
        assert env.events[:2] == ["register:codex"] * 2
        assert env.events.count("register:codex") == 2
        assert "register:claude" in env.events


@pytest.mark.parametrize("ending", ["ends-well", "stopped", "ends-abnormally"])
def test_run_proof_follows_the_scenarios_end_not_a_walks_exhaustion(completion_env, monkeypatch, ending):
    env = completion_env
    _write_scenario(env, "plain", _DECLARE_ROADMAP + "steps:\n  - walk: implement\n")
    _completion_roadmap(env)

    def scenario_ends(scenario, kinds, record, start):
        if ending == "stopped":
            main_module.state.stop_requested = True
        elif ending == "ends-abnormally":
            raise RuntimeError("scenario broke")

    monkeypatch.setattr(main_module, "run_scenario", scenario_ends)
    if ending == "ends-abnormally":
        with pytest.raises(RuntimeError, match="scenario broke"):
            _scenario_cli(env, monkeypatch, "plain")
    else:
        assert _scenario_cli(env, monkeypatch, "plain") is None
    assert main_module.state.queue_exhausted is False
    _assert_completion(env, "SUCCESS" if ending == "ends-well" else "FAIL")


def _record_paths(monkeypatch):
    """The paths of the records `run` builds, the engine replaced by a stand-in."""
    paths = []
    monkeypatch.setattr(main_module, "run_scenario", lambda scenario, kinds, record, start: paths.append(record.path))
    return paths


def test_run_scenario_keys_two_records_for_two_roadmaps(completion_env, monkeypatch):
    env = completion_env
    _write_scenario(env, "one", _DECLARE_ROADMAP + "steps:\n  - walk: implement\n")
    _write_named_roadmap(env.project, "alice")
    _write_named_roadmap(env.project, "bob")
    paths = _record_paths(monkeypatch)
    _scenario_cli(env, monkeypatch, "one", roadmap="alice")
    _scenario_cli(env, monkeypatch, "one", roadmap="bob")
    assert len(paths) == 2
    assert paths[0] != paths[1]
    assert paths[0].parts[-3:] == ("one", "alice", "record.json")
    assert paths[1].parts[-3:] == ("one", "bob", "record.json")


def test_run_scenario_keys_the_record_by_the_arguments_in_declared_order(completion_env, monkeypatch):
    env = completion_env
    _write_scenario(env, "two-args", "arguments: [first, second, roadmap]\nsteps:\n  - walk: implement\n")
    _completion_roadmap(env)
    paths = _record_paths(monkeypatch)
    _scenario_cli(env, monkeypatch, "two-args", args=["second=b", "first=a"])
    assert [path.parts[-5:] for path in paths] == [("two-args", "a", "b", "ROADMAP", "record.json")]


def _start_points(monkeypatch):
    """The start points `run` hands the engine, the engine replaced by a stand-in."""
    starts = []
    monkeypatch.setattr(main_module, "run_scenario", lambda scenario, kinds, record, start: starts.append(start))
    return starts


def _kept_record(env, scenario):
    """The record `run` keys for `scenario` given the default roadmap's name."""
    return RunRecord(env.project, scenario, ("ROADMAP",))


_TWO_WALKS = _DECLARE_ROADMAP + "steps:\n  - walk: implement\n  - walk: implement\n"


def test_run_scenario_with_a_kept_record_starts_at_its_position(completion_env, monkeypatch):
    env = completion_env
    _write_scenario(env, "two", _TWO_WALKS)
    _completion_roadmap(env)
    _kept_record(env, "two").write(["1-implement"])
    starts = _start_points(monkeypatch)
    _scenario_cli(env, monkeypatch, "two")
    assert starts == [StartPoint(1, None)]


def test_run_scenario_given_from_start_removes_the_kept_record_and_starts_at_the_top(completion_env, monkeypatch):
    env = completion_env
    _write_scenario(env, "two", _TWO_WALKS)
    _completion_roadmap(env)
    _kept_record(env, "two").write(["1-implement"])
    # The record's existence is read as the engine is handed it: the engine
    # removes the record at a normal end, which a read after the call could
    # not tell apart from the removal.
    handed = []
    monkeypatch.setattr(
        main_module, "run_scenario",
        lambda scenario, kinds, record, start: handed.append((start, record.path.exists())),
    )
    _scenario_cli(env, monkeypatch, "two", from_start=True)
    assert handed == [(StartPoint(0, None), False)]


@pytest.mark.parametrize(
    "text, top",
    [
        (_TWO_WALKS, StartPoint(0, None)),
        (_DECLARE_ROADMAP + "steps:\n  - cycle:\n      until: no-task\n      steps:\n        - walk: implement\n", StartPoint(0, 0)),
    ],
    ids=["plain-first", "cycle-first"],
)
def test_run_scenario_with_no_record_starts_at_the_top(completion_env, monkeypatch, text, top):
    env = completion_env
    _write_scenario(env, "top", text)
    _completion_roadmap(env)
    starts = _start_points(monkeypatch)
    _scenario_cli(env, monkeypatch, "top")
    assert starts == [top]


@pytest.mark.parametrize(
    "content, fixed, named",
    [
        (
            b'{"position": ["1-close"]}',
            "The run's record names a step the scenario file no longer holds",
            "1-close",
        ),
        (b"not json", "The run's record could not be read", "not valid JSON"),
    ],
    ids=["place-gone", "unreadable"],
)
def test_run_scenario_halts_on_a_record_it_cannot_trust_before_any_step(
    completion_env, monkeypatch, capsys, content, fixed, named,
):
    env = completion_env
    _write_scenario(env, "two", _TWO_WALKS)
    _completion_roadmap(env)
    record = _kept_record(env, "two")
    record.path.parent.mkdir(parents=True)
    record.path.write_bytes(content)
    starts = _start_points(monkeypatch)
    with pytest.raises(SystemExit) as caught:
        _scenario_cli(env, monkeypatch, "two")
    assert caught.value.code == 0
    assert env.reports == [Outcome.HALTED]
    out = capsys.readouterr().out
    assert fixed in out
    assert str(record.path) in out
    assert named in out
    assert starts == []
    assert record.path.read_bytes() == content
    _assert_completion(env, "FAIL")


def _recording_process(env, captured):
    def record(project, task, mode):
        captured.append(mode.roadmap_relpath)
        mark_done(project / ".ai-factory" / mode.roadmap_relpath, task)

    env.process = record


def test_run_scenario_roadmap_option_names_the_walks_roadmap(completion_env, monkeypatch):
    env = completion_env
    _write_scenario(env, "one", _DECLARE_ROADMAP + "steps:\n  - walk: implement\n")
    _write_named_roadmap(env.project, "alice")
    captured = []
    _recording_process(env, captured)
    assert _scenario_cli(env, monkeypatch, "one", roadmap="alice") is None
    assert captured == ["roadmaps/alice.md"]
    _assert_completion(env, "SUCCESS")


def test_run_scenario_test_walk_walks_the_named_test_roadmap(completion_env, monkeypatch):
    env = completion_env
    _write_scenario(env, "tests", _DECLARE_ROADMAP + "steps:\n  - walk: test\n")
    _write_named_roadmap(env.project, "alice-tests")
    captured = []
    _recording_process(env, captured)
    assert _scenario_cli(env, monkeypatch, "tests", roadmap="alice-tests") is None
    assert captured == ["roadmaps/alice-tests.md"]


def test_run_scenario_test_walk_walks_roadmap_tests_as_named(completion_env, monkeypatch):
    env = completion_env
    _write_scenario(env, "tests", _DECLARE_ROADMAP + "steps:\n  - walk: test\n")
    (env.project / ".ai-factory" / "ROADMAP_TESTS.md").write_text("- [ ] **Task** — one\n")
    captured = []
    _recording_process(env, captured)
    assert _scenario_cli(env, monkeypatch, "tests", roadmap="ROADMAP_TESTS") is None
    assert captured == ["ROADMAP_TESTS.md"]


def test_run_scenario_roadmap_option_reaches_the_close_step_and_the_walk_alike(completion_env, monkeypatch):
    env = completion_env
    env.scenario_settings = _head_roles(env)
    monkeypatch.setattr(main_module, "_check_heads_reachable", lambda identities: None)
    _write_scenario(env, "closing", _DECLARE_ROADMAP + "steps:\n  - walk: implement\n  - close: builder\n    peer: razor\n")
    _write_named_roadmap(env.project, "alice")
    captured, closed = [], []
    _recording_process(env, captured)

    class RecordingClose:
        def __init__(self, **kwargs):
            closed.append(kwargs["relpath"])

        def __call__(self, value, options):
            return "done"

    monkeypatch.setattr(main_module, "CloseStep", RecordingClose)
    assert _scenario_cli(env, monkeypatch, "closing", roadmap="alice") is None
    assert captured == ["roadmaps/alice.md"]
    assert closed == captured
    assert env.events[:2] == ["register:codex"] * 2  # one registration per close head, before the walk
    assert env.events.count("register:codex") == 2
    assert env.events.count("register:claude") == 1  # the walk's roles


@pytest.mark.parametrize("value", ["", "..", "a/b"])
def test_run_scenario_roadmap_value_outside_the_set_is_refused_naming_it_before_the_configuration(
    completion_env, monkeypatch, capsys, value,
):
    env = completion_env
    _write_scenario(env, "one", _DECLARE_ROADMAP + "steps:\n  - walk: implement\n")
    loaded = []
    monkeypatch.setattr(main_module, "load_common_settings", lambda *a, **kw: loaded.append(1))
    monkeypatch.setattr(main_module, "load_config", lambda *a, **kw: loaded.append(1))
    with pytest.raises(SystemExit) as caught:
        _scenario_cli(env, monkeypatch, "one", roadmap=value)
    assert caught.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    lines = captured.err.splitlines()
    assert len(lines) == 1
    assert repr(value) in lines[0] and "is not a single path component" in lines[0]
    assert loaded == []
    assert env.events == []


@pytest.mark.parametrize("with_project", [True, False])
def test_run_without_the_declared_roadmap_refuses_naming_it(tmp_path, monkeypatch, capsys, with_project):
    project = tmp_path / "target"
    project.mkdir()
    for name in ("load_common_settings", "load_config", "run_implement", "_write_completion_proof"):
        monkeypatch.setattr(main_module, name, _unexpected_runtime)
    argv = ["orchestrator", "run", "implement"] + ([str(project)] if with_project else [])
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(SystemExit) as caught:
        main_module.cli()
    assert caught.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    first_line = captured.err.splitlines()[0]
    if with_project:
        # The shipped scenario declares `roadmap`; a declared name given no value is refused.
        assert "'roadmap'" in first_line and "given no value" in first_line
    else:
        assert "project_dir" in first_line


def test_run_close_step_with_unresolvable_roadmap_reports_halted(completion_env, monkeypatch, capsys):
    env = completion_env
    env.scenario_settings = _head_roles(env)
    monkeypatch.setattr(main_module, "_check_heads_reachable", lambda identities: None)
    # A kept record the missing file never lets the run leave: given --from-start,
    # the run would remove it, and the halt rises from the kind build before that.
    record = RunRecord(env.project, "implement", ("missing",))
    record.write(["0-cycle", "0-implement"])
    with pytest.raises(SystemExit) as caught:
        _scenario_cli(env, monkeypatch, "implement", roadmap="missing", from_start=True)
    assert caught.value.code == 0
    assert env.reports == [Outcome.HALTED]
    out = capsys.readouterr().out
    assert "HALTED" in out
    assert "The roadmap does not exist: .ai-factory/roadmaps/missing.md" in out
    assert "A head could not be reached" not in out
    assert record.path.exists()  # the halt comes before the record is removed
    assert env.events == ["register:codex"] * 2  # the heads alone: the halt comes before any walk
    _assert_completion(env, "FAIL")


def _refused_close_run(env, monkeypatch, capsys):
    """Run a close scenario whose roles are refused; return the one stderr line."""
    path = _write_scenario(env, "closing", _DECLARE_ROADMAP + "steps:\n  - close: builder\n    peer: razor\n")

    def _no_runtime(*args, **kwargs):
        pytest.fail("a runtime was built for a refused scenario")

    monkeypatch.setattr(main_module, "HeadAgentBackend", _no_runtime)
    with pytest.raises(SystemExit) as caught:
        _scenario_cli(env, monkeypatch, "closing")
    assert caught.value.code == 1
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 1
    assert env.events == []
    return path, lines[0]


def test_run_close_step_role_not_held_by_roles_is_refused_naming_role_step_and_file(
    completion_env, monkeypatch, capsys,
):
    env = completion_env
    env.scenario_settings = scenario_settings({
        "builder": {"runtime": "head", "head": {"repository": str(env.project), "owner": "o", "folder": "builder"}},
    })
    path, line = _refused_close_run(env, monkeypatch, capsys)
    settings_file = env.project / ".ai-factory" / "scenario-settings" / "<slug>.json"
    assert line == (
        f"The scenario file is refused: {path}: steps[0].peer: role 'razor' is not held by 'roles' in {settings_file}"
    )


def test_run_close_step_role_not_played_by_a_head_is_refused_naming_role_step_and_file(
    completion_env, monkeypatch, capsys,
):
    env = completion_env
    env.scenario_settings = scenario_settings({
        "builder": {"runtime": "codex", "model": "m", "effort": "e"},
        "razor": {"runtime": "head", "head": {"repository": str(env.project), "owner": "o", "folder": "razor"}},
    })
    path, line = _refused_close_run(env, monkeypatch, capsys)
    settings_file = env.project / ".ai-factory" / "scenario-settings" / "<slug>.json"
    assert line == (
        f"The scenario file is refused: {path}: steps[0].close: role 'builder' is played by 'codex', "
        f"and a close step needs a head ({settings_file})"
    )


def test_run_close_step_refusal_names_the_settings_file_of_the_derived_slug(
    completion_env, monkeypatch, capsys,
):
    env = completion_env
    settings_dir = env.project / ".ai-factory" / "scenario-settings"
    settings_dir.mkdir(parents=True)
    (settings_dir / "alice.json").write_text(json.dumps({"roles": {
        "builder": {"runtime": "head", "head": {"repository": str(env.project), "owner": "o", "folder": "builder"}},
    }}))
    monkeypatch.setattr(main_module, "user_slug", lambda project_dir: "alice")
    monkeypatch.setattr(
        main_module, "load_scenario_settings", real_load_scenario_settings,
    )
    path, line = _refused_close_run(env, monkeypatch, capsys)
    assert line.endswith(f"role 'razor' is not held by 'roles' in {settings_dir / 'alice.json'}")


# The walk's closure check: where a phase owes a closure the walk ends
# `closure-owed` before it tests the queue for emptiness, so a run that
# resumes on, or finishes, the last task of a phase never ends `no-task`
# with the closure undone.


@pytest.fixture
def closure_walk(tmp_path, monkeypatch):

    project = tmp_path / "target"
    project.mkdir()
    subprocess.run(["git", "init", "-q", str(project)], check=True, capture_output=True)
    roadmap_path = project / ".ai-factory" / "ROADMAP.md"
    roadmap_path.parent.mkdir()
    reported = []
    monkeypatch.setattr(state, "stop_requested", False)
    monkeypatch.setattr(state, "queue_exhausted", False)
    monkeypatch.setattr(pipeline_module, "report", lambda config, outcome, *a: reported.append(outcome))

    def walk(roadmap, process_fn, closure_owed):
        roadmap_path.write_text(roadmap, encoding="utf-8")
        return pipeline_module._run_dynamic_loop(
            project, roadmap_path, _flow_config(), process_fn, IMPLEMENT_MODE,
            closure_owed=closure_owed, alerts=common_settings(),
        )

    return SimpleNamespace(walk=walk, roadmap_path=roadmap_path, reported=reported, state=state)


def test_a_walk_over_a_done_queue_ends_closure_owed_at_startup(closure_walk):
    calls = []

    result = closure_walk.walk(
        "## Phase 1 — the phase\n\n- [x] **1.1 — Alpha** — done\n",
        lambda *args: calls.append(args),
        lambda: True,
    )

    assert result == CLOSURE_OWED
    assert result != NO_TASK
    assert Outcome.RUN_DONE not in closure_walk.reported
    assert closure_walk.state.queue_exhausted is False
    assert calls == []


def test_a_walk_whose_last_task_leaves_a_closure_owed_ends_closure_owed(closure_walk):
    owed = {"now": False}
    calls = []

    def process(task, index, phase_session_id):
        calls.append(task.title)
        mark_done(closure_walk.roadmap_path, task)
        owed["now"] = True

    result = closure_walk.walk(
        "## Phase 1 — the phase\n\n- [ ] **1.1 — Alpha** — open\n",
        process,
        lambda: owed["now"],
    )

    assert result == CLOSURE_OWED
    assert calls == ["1.1 — Alpha"]
    assert Outcome.RUN_DONE not in closure_walk.reported
    assert closure_walk.state.queue_exhausted is False


def test_a_stop_set_while_the_roadmap_is_read_in_the_loop_outranks_the_empty_queue(closure_walk, monkeypatch):
    real_parse = pipeline_module.parse_roadmap

    def parse_then_stop(path):
        result = real_parse(path)
        if not [m for m in result.tasks if not m.done]:
            closure_walk.state.stop_requested = True
        return result

    monkeypatch.setattr(pipeline_module, "parse_roadmap", parse_then_stop)

    def process(task, index, phase_session_id):
        mark_done(closure_walk.roadmap_path, task)

    result = closure_walk.walk(
        "## Phase 1 — the phase\n\n- [ ] **1.1 — Alpha** — open\n",
        process,
        lambda: False,
    )

    assert result is None
    assert closure_walk.reported == [Outcome.MANUAL_STOP]
    assert closure_walk.state.queue_exhausted is False


def test_a_walk_over_an_empty_queue_with_a_stop_pending_reports_the_stop(closure_walk, capsys):
    closure_walk.state.stop_requested = True
    calls = []

    result = closure_walk.walk(
        "## Phase 1 — the phase\n\n- [x] **1.1 — Alpha** — done\n",
        lambda *args: calls.append(args),
        lambda: False,
    )

    assert result is None
    assert closure_walk.reported == [Outcome.MANUAL_STOP]
    assert closure_walk.state.queue_exhausted is False
    assert calls == []
    out = capsys.readouterr().out
    assert "Stop requested" in out
    assert "All tasks are done!" not in out
