"""Shared mutable state for the orchestrator process."""
from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from pathlib import Path

    from .common_settings import CommonSettings
    from .usage import UsageWatcher

stop_requested: bool = False
sigint_presses: int = 0  # written only by the Ctrl+C handler, which counts its own presses
queue_exhausted: bool = False
active_proc: subprocess.Popen | None = None
run_started: float | None = None
tasks_done: int = 0
config: "CommonSettings | None" = None
project_dir: "Path | None" = None
run_line: Callable[[], str] | None = None  # what the run says of itself in an alert's last lines
usage_watcher: "UsageWatcher | None" = None  # filled by the run's lifecycle, emptied when it ends
