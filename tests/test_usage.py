"""The usage watcher: what it reads at a registration, when it requests the stop and what it never does after."""

from __future__ import annotations

import pytest

from orchestrator import usage as usage_module
from orchestrator.usage import Reading, UsageWatcher
from tests.fakes import common_settings

OVER = [Reading("five-hour", 91.0, 90.0)]
UNDER = [Reading("five-hour", 12.0, 90.0)]


def _watcher(monkeypatch, readers):
    """A watcher over fake readers and a recording stop; no thread is started."""
    stops = []
    monkeypatch.setattr(usage_module, "request_stop", lambda: stops.append("stop"))
    watcher = UsageWatcher(common_settings(), None)
    watcher._readers = readers
    return watcher, stops


def test_a_registration_reads_at_once(monkeypatch):
    reads = []
    watcher, stops = _watcher(monkeypatch, {"claude": lambda: reads.append("claude") or UNDER})

    watcher.register("claude")

    assert reads == ["claude"]
    assert stops == []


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


def test_a_runtime_registered_twice_is_kept_once_and_read_once(monkeypatch):
    reads = []
    watcher, _ = _watcher(monkeypatch, {"claude": lambda: reads.append("claude") or UNDER})

    watcher.register("claude")
    watcher.register("claude")

    assert reads == ["claude"]
    assert list(watcher._held) == ["claude"]


def test_a_runtime_without_a_reader_is_refused_loudly(monkeypatch):
    watcher, _ = _watcher(monkeypatch, {"claude": lambda: UNDER})

    with pytest.raises(ValueError, match="hermes"):
        watcher.register("hermes")


def test_a_reading_in_progress_when_the_watcher_stops_requests_no_stop(monkeypatch, capsys):
    """The reader stops the watcher itself and then returns a reading at its threshold:
    only the re-check of the stopped flag under the lock holds the stop back."""
    watchers = []

    def reader():
        watchers[0].stop()
        return OVER

    watcher, stops = _watcher(monkeypatch, {"claude": reader})
    watchers.append(watcher)

    watcher.register("claude")

    assert stops == []
    assert capsys.readouterr().out == ""


def test_a_read_after_the_watcher_stops_calls_no_reader_and_requests_no_stop(monkeypatch):
    reads = []
    watcher, stops = _watcher(monkeypatch, {"claude": lambda: reads.append("claude") or OVER})

    watcher.stop()
    watcher._read("claude")

    assert reads == []
    assert stops == []
