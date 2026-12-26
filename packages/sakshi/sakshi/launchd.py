"""Read a launchd job through the target supplied by its service adapter."""

from __future__ import annotations

import re
import subprocess

from .service import CommandRunnerProtocol, ObservationFailure, ServiceObservation


def observe_job(
    run: CommandRunnerProtocol, target: str, *, timeout: float | None = None
) -> ServiceObservation | ObservationFailure:
    argv = ["launchctl", "print", target]
    try:
        status, output = run(argv) if timeout is None else run(argv, timeout=timeout)
    except subprocess.TimeoutExpired as error:
        return ObservationFailure(f"launchctl print {target} timed out: {error}")

    if status == 0:
        return ServiceObservation(registered=True, pid=_first_level_pid(output))
    if status == 113:
        return ServiceObservation(registered=False)
    diagnostic = f"launchctl print {target} ended with {status}\n{output}".rstrip()
    return ObservationFailure(diagnostic)


def _first_level_pid(output: str) -> int | None:
    for line in output.splitlines():
        match = re.fullmatch(r"\tpid = ([0-9]+)", line)
        if match is None:
            continue
        try:
            pid = int(match[1])
        except ValueError:
            continue
        if pid > 0:
            return pid
    return None
