"""Usage watching: the two readers of a runtime's usage windows, what a Claude turn told
of them, the one threshold comparison and the watcher that reads the runtimes a run
registers and requests the stop.

A reader returns what it saw, each window with its figure and its threshold, and
raises nothing about a threshold. Beside the two, the module reads what a Claude turn's
stream told of the login's limits. `reached` is the one comparison. The watcher reads
each registered runtime when it is registered and then at the common settings' interval
on a daemon thread of its own; it imports neither engine.
"""

from __future__ import annotations

import math
import re
import threading
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import NamedTuple

from .claude_cli import _run_usage_probe
from .codex_cli import _read_rate_limits
from .common_settings import CommonSettings
from .runtime import request_stop

SESSION_PATTERN = r"Current session:\s+(\d+(?:\.\d+)?)%"
WEEKLY_PATTERN = r"Current week \(all models\):\s+(\d+(?:\.\d+)?)%"


class Reading(NamedTuple):
    """One usage window as read: its name, its figure in percent and its threshold."""

    window: str
    figure: float
    threshold: float


def _is_quota_number(value: object) -> bool:
    """Accept finite JSON numbers without treating booleans as usage."""
    return type(value) is int or (type(value) is float and math.isfinite(value))


def read_codex_usage(common: CommonSettings, project_dir: Path) -> list[Reading]:
    """Read each supported observed Codex account window; empty when none is usable."""
    unavailable = "  [usage check: Codex quota precheck unavailable; continuing without quota protection]"
    try:
        snapshot = _read_rate_limits(str(project_dir))
    except Exception:
        print(unavailable)
        return []

    bucket = None
    if isinstance(snapshot, dict):
        buckets = snapshot.get("rateLimitsByLimitId")
        if buckets is None:
            bucket = snapshot.get("rateLimits")
        elif isinstance(buckets, dict):
            bucket = buckets.get("codex")

    observations: list[Reading] = []
    if isinstance(bucket, dict) and bucket.get("limitId") in (None, "codex"):
        for slot in ("primary", "secondary"):
            window = bucket.get(slot)
            if not isinstance(window, dict):
                continue
            percentage = window.get("usedPercent")
            duration = window.get("windowDurationMins")
            if not _is_quota_number(percentage) or percentage < 0:
                continue
            if not _is_quota_number(duration):
                continue
            if duration == 300:
                observations.append(Reading("five-hour", percentage, common.usage_threshold_5h))
            elif duration == 10080:
                observations.append(Reading("weekly", percentage, common.usage_threshold_weekly))

    if not observations:
        print(unavailable)
        return []

    parts = [f"{r.window} {r.figure if type(r.figure) is int else f'{r.figure:.0f}'}%" for r in observations]
    print(f"  [Codex usage: {' · '.join(parts)}]")
    return observations


def _parse_pct(text: str, pattern: str) -> float | None:
    """Return the first captured group of pattern as float, or None if no match."""
    m = re.search(pattern, text)
    return float(m.group(1)) if m else None


def _claude_usage_line(readings: Iterable[Reading]) -> str:
    """Claude's usage line: the five-hour window named `session`, the weekly one `week`, an absent one left out."""
    names = {"five-hour": "session", "weekly": "week"}
    parts = [f"{names[r.window]} {r.figure:.0f}%" for r in readings]
    return f"  [usage: {' · '.join(parts)}]"


def read_claude_usage(common: CommonSettings) -> list[Reading]:
    """Run `claude /usage` and log current usage.

    Empty when the probe fails or shows no figure, and then nothing is printed
    here: the watcher says so.
    """
    try:
        output = _run_usage_probe()
    except Exception:
        return []

    session_pct = _parse_pct(output, SESSION_PATTERN)
    weekly_pct = _parse_pct(output, WEEKLY_PATTERN)

    readings: list[Reading] = []
    if session_pct is not None:
        readings.append(Reading("five-hour", session_pct, common.usage_threshold_5h))
    if weekly_pct is not None:
        readings.append(Reading("weekly", weekly_pct, common.usage_threshold_weekly))
    if readings:
        print(_claude_usage_line(readings))
    return readings


def _told_readings(common: CommonSettings, limits: Iterable[Mapping[str, object]]) -> list[Reading]:
    """Read what a Claude turn told: the last sound share of the five-hour window and of the week, in percent.

    A share is a part of 1. One that is no finite number, is below 0 or has no
    float is passed over by itself: it neither replaces a sound share nor
    touches the other window. A window of another name is not read, and nothing
    the list may hold raises.
    """
    figures: dict[str, float] = {}
    for limit in limits:
        windows = limit.get("unifiedWindows")
        if not isinstance(windows, dict):
            continue
        for name in ("five_hour", "seven_day"):
            window = windows.get(name)
            if not isinstance(window, dict):
                continue
            utilization = window.get("utilization")
            if not _is_quota_number(utilization) or utilization < 0:
                continue
            try:
                figures[name] = float(utilization) * 100
            except OverflowError:  # JSON gives an integer of any length
                continue

    readings: list[Reading] = []
    if "five_hour" in figures:
        readings.append(Reading("five-hour", figures["five_hour"], common.usage_threshold_5h))
    if "seven_day" in figures:
        readings.append(Reading("weekly", figures["seven_day"], common.usage_threshold_weekly))
    return readings


def reached(readings: Iterable[Reading]) -> Reading | None:
    """The first reading at or over its threshold, compared without rounding; `None` when none is."""
    for reading in readings:
        if reading.figure >= reading.threshold:
            return reading
    return None


class UsageWatcher:
    """Reads the usage of the runtimes registered with it and requests the stop once a window reaches its threshold.

    A registration reads the runtime at once on the caller's thread; the thread
    `start` launches reads every held runtime again at each interval. Between the
    readings the end of a Claude turn tells it too, through `told`, on the
    engine's thread. The watcher knows runtimes by name alone — no role and no
    engine.
    """

    def __init__(self, common: CommonSettings, project_dir: Path) -> None:
        self._common = common
        self._readers: dict[str, Callable[[], list[Reading]]] = {
            "claude": self._read_claude,
            "codex": lambda: read_codex_usage(common, project_dir),
        }
        self._held: dict[str, None] = {}
        self._lock = threading.Lock()
        self._event = threading.Event()
        self._stopped = False
        self._unparsed_said = False
        self._interval = common.usage_interval_seconds

    def register(self, runtime: str) -> None:
        """Hold a runtime and read it now; a runtime already held is kept once and not read again."""
        if runtime not in self._readers:
            raise ValueError(f"no usage reader for runtime {runtime!r}")
        with self._lock:
            if runtime in self._held:
                return
            self._held[runtime] = None
        self._read(runtime)

    def told(self, limits: Iterable[Mapping[str, object]]) -> None:
        """Take what a Claude turn's stream said of the login's limits and do what a reading does.

        Prints the usage line of the windows named and requests the stop where
        one reached its threshold; a list that names no window prints nothing.
        It holds no runtime, and Claude need not be registered.
        """
        readings = _told_readings(self._common, limits)
        if not readings:
            return
        with self._lock:
            if self._stopped:
                return
            print(_claude_usage_line(readings))
            hit = reached(readings)
            if hit is not None:
                self._request_stop_for(hit)

    def _read_claude(self) -> list[Reading]:
        """Read Claude's usage; the first reading with no figure prints the could-not-parse line, once in a run."""
        readings = read_claude_usage(self._common)
        if not readings:
            with self._lock:
                if not self._unparsed_said:
                    self._unparsed_said = True
                    print("  [usage check: could not parse output, continuing]")
        return readings

    def _read(self, runtime: str) -> None:
        if self._stopped:
            return
        try:
            readings = self._readers[runtime]()
        except Exception as e:
            print(f"  [usage check: {runtime} reading failed: {type(e).__name__}; continuing]")
            return
        hit = reached(readings)
        if hit is None:
            return
        with self._lock:
            if self._stopped:
                return
            self._request_stop_for(hit)

    def _request_stop_for(self, hit: Reading) -> None:
        """Print the stop line and request the stop. The caller holds the lock and has seen
        `_stopped` unset: the lock is not reentrant, so this takes none itself."""
        self._stopped = True
        print(
            f"  [usage: the {hit.window} window is at {hit.figure:g}%, "
            f"threshold {hit.threshold:g}%; requesting the stop]"
        )
        request_stop()

    def start(self) -> None:
        threading.Thread(target=self._loop, daemon=True, name="usage-watcher").start()

    def _loop(self) -> None:
        while not self._event.wait(self._interval):
            with self._lock:
                held = list(self._held)
            for runtime in held:
                self._read(runtime)
            if self._stopped:
                break

    def stop(self) -> None:
        """End the watching: no reading after this requests the stop, and nothing told after it does either.
        The thread is never joined."""
        with self._lock:
            self._stopped = True
        self._event.set()
