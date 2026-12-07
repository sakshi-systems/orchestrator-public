"""Shared mutable state for the orchestrator process."""
from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    from .common_settings import CommonSettings

stop_requested: bool = False
queue_exhausted: bool = False
active_proc: subprocess.Popen | None = None
run_started: float | None = None
tasks_done: int = 0
config: "CommonSettings | None" = None
project_dir: "Path | None" = None
