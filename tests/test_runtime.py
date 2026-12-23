"""Unit tests for _run_summary formatting, _fmt_elapsed, _with_caffeinate,
and _handle_sigint."""

import re
import signal
import time
from unittest.mock import Mock

import pytest

from orchestrator import state
from orchestrator.notify import Outcome
from orchestrator.runtime import _fmt_elapsed, _handle_sigint, _run_summary, _with_caffeinate
import orchestrator.runtime as runtime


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
# _fmt_elapsed — format branches and hour boundary
# ---------------------------------------------------------------------------


def test_fmt_elapsed_one_hour_or_more():
    """Should return 'Xh Ym Zs' format when seconds is one hour or more."""
    assert _fmt_elapsed(3661) == "1h 1m 1s"


def test_fmt_elapsed_lower_boundary_3599():
    """Should format '59m 59s' without hours at the 3599 lower boundary."""
    assert _fmt_elapsed(3599) == "59m 59s"


# ---------------------------------------------------------------------------
# _with_caffeinate — success paths (caffeinate unavailable vs available)
# ---------------------------------------------------------------------------

_ELAPSED_RE = re.compile(r"^(\d+h )?\d+m \d+s$")


def test_with_caffeinate_available_wraps_and_cleans_up_on_success(monkeypatch):
    """Should wrap func with a caffeinate Popen + SIGTERM cleanup and return formatted
    elapsed when caffeinate is available and func succeeds."""
    fake_proc = Mock(spec=["send_signal", "wait"])
    monkeypatch.setattr(runtime.subprocess, "Popen", Mock(return_value=fake_proc))
    func = Mock()

    result = _with_caffeinate(func)

    func.assert_called_once()
    fake_proc.send_signal.assert_called_once_with(signal.SIGTERM)
    fake_proc.wait.assert_called_once()
    assert _ELAPSED_RE.match(result)


# ---------------------------------------------------------------------------
# _handle_sigint — first Ctrl+C sets stop_requested without exiting
# ---------------------------------------------------------------------------


def test_handle_sigint_first_press_sets_stop_requested(capsys):
    """Should set state.stop_requested to True and print a warning without exiting
    on first Ctrl+C."""
    saved_stop, saved_presses = state.stop_requested, state.sigint_presses
    try:
        state.stop_requested = False
        state.sigint_presses = 0
        _handle_sigint(signal.SIGINT, None)
        assert state.stop_requested is True
        assert state.sigint_presses == 1
        out = capsys.readouterr().out
        assert "Will stop after the current task finishes." in out
    finally:
        state.stop_requested, state.sigint_presses = saved_stop, saved_presses


# ---------------------------------------------------------------------------
# _handle_sigint — second Ctrl+C force-quits, with and without the
# report guard
# ---------------------------------------------------------------------------


def test_handle_sigint_second_press_reports_when_config_and_project_dir_set(monkeypatch):
    """Should call kill_active_child, send a force-quit report, and sys.exit(1) on
    second Ctrl+C when state.config and state.project_dir are both set."""
    saved_stop, saved_config, saved_dir = state.stop_requested, state.config, state.project_dir
    saved_presses = state.sigint_presses
    kill_mock = Mock()
    report_mock = Mock()
    monkeypatch.setattr(runtime, "kill_active_child", kill_mock)
    monkeypatch.setattr(runtime, "report", report_mock)
    try:
        state.sigint_presses = 0
        state.stop_requested = False
        _handle_sigint(signal.SIGINT, None)
        state.config = Mock()
        state.project_dir = Mock(name="project_dir")
        state.project_dir.name = "myproject"

        with pytest.raises(SystemExit) as exc_info:
            _handle_sigint(signal.SIGINT, None)

        assert exc_info.value.code == 1
        kill_mock.assert_called_once()
        report_mock.assert_called_once()
        call_args = report_mock.call_args
        assert call_args[0][0] is state.config
        assert call_args[0][1] is Outcome.FORCE_QUIT
        assert call_args[0][2] == "myproject"
    finally:
        state.stop_requested, state.config, state.project_dir = saved_stop, saved_config, saved_dir
        state.sigint_presses = saved_presses
