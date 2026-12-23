"""The usage watcher: what it reads at a registration, when it requests the stop and what it never does after."""

from __future__ import annotations

from orchestrator import usage as usage_module
from orchestrator.usage import Reading, UsageWatcher
from tests.fakes import common_settings

OVER = [Reading("five-hour", 91.0, 90.0)]
def _watcher(monkeypatch, readers):
    """A watcher over fake readers and a recording stop; no thread is started."""
    stops = []
    monkeypatch.setattr(usage_module, "request_stop", lambda: stops.append("stop"))
    watcher = UsageWatcher(common_settings(), None)
    watcher._readers = readers
    return watcher, stops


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
