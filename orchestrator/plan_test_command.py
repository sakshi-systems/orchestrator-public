"""The plan's test command: reading `## Test Command` from a plan and running it
through the shell in the project's directory, and the text a test run is kept
as, for both engines.
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path
from typing import NamedTuple

from .protocol import TEST_PASS, _read_artifact


class PlanTestRun(NamedTuple):
    """Whether the plan's test command passed, and the output of its run."""

    passed: bool
    output: str


def extract_test_command(plan_path: Path) -> str | None:
    """Read `## Test Command` section from the plan and return the command string."""
    lines = _read_artifact(plan_path).splitlines()
    in_section = False
    for line in lines:
        if line.strip() == "## Test Command":
            in_section = True
            continue
        if in_section:
            stripped = line.strip()
            if stripped.startswith("#"):
                break
            if stripped.startswith("`") and stripped.endswith("`"):
                return stripped.strip("`")
            if stripped:
                return stripped
    return None


def run_plan_test_command(project_dir: Path, plan_path: Path) -> PlanTestRun:
    """Run the plan's test command in `project_dir`. It passed on exit status 0.

    The output holds the command, its exit status, the elapsed time and what it
    printed, or an error line where the plan has no test command. It never holds
    a pass line, nor the newline that would precede one: `kept_text` adds both
    for the kept file.
    """
    cmd = extract_test_command(plan_path)
    if not cmd:
        return PlanTestRun(False, "ERROR: No '## Test Command' section found in plan.\n")

    print(f"\n--- TestRunner: {cmd} ---")
    start = time.monotonic()
    result = subprocess.run(
        cmd, shell=True, cwd=str(project_dir),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    elapsed = time.monotonic() - start
    output = (
        f"$ {cmd}\n"
        f"exit code: {result.returncode}\n"
        f"elapsed: {elapsed:.1f}s\n\n"
        f"{result.stdout}"
    )
    passed = result.returncode == 0
    status = "PASSED" if passed else "FAILED"
    print(f"--- TestRunner: {status} (exit {result.returncode}, {elapsed:.1f}s) ---")
    return PlanTestRun(passed, output)


def kept_text(run: PlanTestRun) -> str:
    """The text a test run is kept as: its output and, where the command passed,
    a line break and the pass line."""
    return f"{run.output}\n{TEST_PASS}" if run.passed else run.output
