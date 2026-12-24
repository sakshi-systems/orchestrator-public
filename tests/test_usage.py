"""The usage watcher: what it reads at a registration, when it requests the stop and what it never does after."""

from __future__ import annotations

import pytest

from orchestrator import usage as usage_module
from orchestrator.usage import Reading, UsageWatcher
from tests.fakes import common_settings

OVER = [Reading("five-hour", 91.0, 90.0)]


def _watcher(monkeypatch, readers=None):
    """A watcher over a recording stop, and over fake readers where given, else its own; no thread is started."""
    stops = []
    monkeypatch.setattr(usage_module, "request_stop", lambda: stops.append("stop"))
    watcher = UsageWatcher(common_settings(), None)
    if readers is not None:
        watcher._readers = readers
    return watcher, stops


def _limit(**shares):
    """One object a Claude turn told, naming each given window with its share."""
    return {"unifiedWindows": {name: {"utilization": share} for name, share in shares.items()}}


def test_a_reading_at_its_threshold_requests_the_stop_once_and_nothing_is_read_after(monkeypatch, capsys):
    reads = []
    watcher, stops = _watcher(monkeypatch, {"claude": lambda: reads.append("claude") or OVER})

    watcher.register("claude")
    watcher._read("claude")

    assert stops == ["stop"]
    assert reads == ["claude"]
    out = capsys.readouterr().out
    assert out == "  [usage: the five-hour window is at 91%, threshold 90%; requesting the stop]\n"


def test_a_reader_that_raises_is_logged_and_the_next_read_still_requests_the_stop(monkeypatch, capsys):
    outcomes = [RuntimeError("private-error-payload"), OVER]

    def reader():
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    watcher, stops = _watcher(monkeypatch, {"claude": reader})

    watcher.register("claude")
    assert stops == []
    first = capsys.readouterr().out
    assert first == "  [usage check: claude reading failed: RuntimeError; continuing]\n"
    assert "private-error-payload" not in first

    watcher._read("claude")
    assert stops == ["stop"]


def test_a_told_week_at_its_threshold_requests_the_stop_once_and_nothing_follows(monkeypatch, capsys):
    reads = []
    watcher, stops = _watcher(monkeypatch, {"claude": lambda: reads.append("claude") or OVER})

    watcher.told([_limit(seven_day=0.95)])

    assert stops == ["stop"]
    assert capsys.readouterr().out == (
        "  [usage: week 95%]\n"
        "  [usage: the weekly window is at 95%, threshold 95%; requesting the stop]\n"
    )

    watcher.told([_limit(seven_day=0.95)])
    watcher._read("claude")

    assert stops == ["stop"]
    assert reads == []
    assert capsys.readouterr().out == ""


def test_told_figures_below_both_thresholds_are_printed_and_request_nothing(monkeypatch, capsys):
    watcher, stops = _watcher(monkeypatch)

    watcher.told([_limit(five_hour=0.26, seven_day=0.52)])

    assert stops == []
    assert capsys.readouterr().out == "  [usage: session 26% · week 52%]\n"


def test_the_last_told_object_gives_a_windows_figure(monkeypatch, capsys):
    """An earlier share over the threshold is not compared once a later one stands below it."""
    watcher, stops = _watcher(monkeypatch)

    watcher.told([_limit(seven_day=0.97), _limit(seven_day=0.5)])

    assert stops == []
    assert capsys.readouterr().out == "  [usage: week 50%]\n"


@pytest.mark.parametrize("malformed", [
    "no object",
    {},
    {"utilization": "0.99"},
    {"utilization": True},
    {"utilization": float("nan")},
    {"utilization": -0.01},
    {"utilization": 10**400},
], ids=["no-object", "no-utilization", "string", "boolean", "nan", "negative", "no-float"])
def test_a_malformed_told_window_leaves_the_other_its_figure(monkeypatch, capsys, malformed):
    watcher, stops = _watcher(monkeypatch)

    watcher.told([{"unifiedWindows": {"five_hour": malformed, "seven_day": {"utilization": 0.52}}}])

    assert stops == []
    assert capsys.readouterr().out == "  [usage: week 52%]\n"


@pytest.mark.parametrize("limits", [
    [],
    [{"status": "allowed"}],
    [{"unifiedWindows": "no object"}],
    [_limit(another_window=1.0)],
], ids=["empty", "no-windows", "windows-no-object", "another-window"])
def test_a_told_list_that_names_no_window_prints_and_requests_nothing(monkeypatch, capsys, limits):
    watcher, stops = _watcher(monkeypatch)

    watcher.told(limits)

    assert stops == []
    assert capsys.readouterr().out == ""


def test_readings_of_claude_with_no_figure_say_so_once_and_go_on_asking(monkeypatch, capsys):
    probes = []
    monkeypatch.setattr(usage_module, "_run_usage_probe", lambda: probes.append("probe") or "no figure here")
    watcher, stops = _watcher(monkeypatch)

    watcher.register("claude")
    watcher._read("claude")

    assert probes == ["probe", "probe"]
    assert stops == []
    assert capsys.readouterr().out == "  [usage check: could not parse output, continuing]\n"
