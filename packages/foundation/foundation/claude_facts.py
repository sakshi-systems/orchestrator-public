"""What is a fact of the Claude CLI itself: where its binary lies, the flags and
variables that end background work with a turn, the switch of its compaction and
the class of a finished result."""

from __future__ import annotations

import shutil
from pathlib import Path


# A turn is the process's whole life, so these end background work with the
# turn.
TURN_DISALLOWED_TOOLS = "Monitor,ScheduleWakeup,CronCreate"
TURN_ENVIRONMENT = {"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"}

# Claude's own variable for switching a session's compaction off.
COMPACTION_SWITCH = "DISABLE_AUTO_COMPACT"


def is_overloaded(result_text: str) -> bool:
    """True if result_text names an API overload."""
    return "overloaded" in result_text.lower() or "529" in result_text


_TRANSPORT_MARKERS = (
    "connection closed mid-response",
    "connection error",
    "connection reset",
    "econnreset",
    "fetch failed",
    "socket hang up",
)


def _is_transport_fault(result_text: str) -> bool:
    """True if result_text names a transport failure, case-insensitively, as a substring."""
    lowered = result_text.lower()
    return any(marker in lowered for marker in _TRANSPORT_MARKERS)


def classify_result(parsed_final: dict, result_text: str, returncode: int,
                    is_error: bool, attempt: int, max_retries: int) -> str:
    """Classify a finished invocation of the Claude CLI into the action it
    calls for.

    Returns one of the literals `"retry" | "ratelimit" | "network_halt" |
    "error" | "ok"`, deciding in this precedence — what outranks what:

    - An overloaded result text retries while `attempt < max_retries`;
      past the budget it falls through to the rules below.
    - A transport-fault text on a nonzero exit retries while the budget
      lasts, and once the budget is spent halts as a network fault
      (`"network_halt"`).
    - A missing `result` event (`not parsed_final`) on a nonzero exit is
      an infra death, not a task outcome, and goes the same way: retry
      while the budget lasts, then `"network_halt"`.
    - A rate-limit text ("hit your limit" / "resets") outranks a
      task-level error both on a nonzero exit and on a zero-exit
      `is_error` result (`"ratelimit"`).
    - What is left is a task-level `"error"` or `"ok"`.
    """
    no_result = not parsed_final

    if is_overloaded(result_text) and attempt < max_retries:
        return "retry"
    if _is_transport_fault(result_text) and returncode != 0 and attempt < max_retries:
        return "retry"
    if _is_transport_fault(result_text) and returncode != 0:
        return "network_halt"
    if no_result and returncode != 0 and attempt < max_retries:
        return "retry"
    if no_result and returncode != 0:
        return "network_halt"
    if returncode != 0 and ("hit your limit" in result_text.lower() or "resets" in result_text.lower()):
        return "ratelimit"
    if returncode != 0:
        return "error"
    if is_error and ("hit your limit" in result_text.lower() or "resets" in result_text.lower()):
        return "ratelimit"
    if is_error:
        return "error"
    return "ok"


def _sorted_nvm_node_dirs(dirs: list[Path]) -> list[Path]:
    """Sort nvm version directories highest-version-first, semver-aware.

    Parses each `Path.name` by stripping a leading "v" and taking the
    leading run of all-decimal ("." separated) segments into an int tuple
    (e.g. "v18.20.4" -> (18, 20, 4)). Directories with at least one
    parseable leading segment always outrank ones with none; unparseable
    names (e.g. "system", "lts", a stray file) sort last, ordered among
    themselves by their string name. Never raises, including on an empty
    list or names with mixed/trailing non-integer segments.
    """

    def parse_version(d: Path) -> tuple[int, ...] | None:
        name = d.name[1:] if d.name.startswith("v") else d.name
        version: list[int] = []
        for segment in name.split("."):
            if not segment.isdecimal():
                break
            version.append(int(segment))
        return tuple(version) if version else None

    parseable: list[tuple[tuple[int, ...], Path]] = []
    unparseable: list[Path] = []
    for d in dirs:
        version = parse_version(d)
        if version is not None:
            parseable.append((version, d))
        else:
            unparseable.append(d)

    parseable.sort(key=lambda pair: pair[0], reverse=True)
    unparseable.sort(key=lambda d: d.name)
    return [d for _, d in parseable] + unparseable


def resolve_claude() -> str:
    """Return the absolute path to the claude CLI, or raise if not found."""
    path = shutil.which("claude")
    if path:
        return path
    # nvm installs into a versioned directory that may not be in a subprocess PATH
    nvm_base = Path.home() / ".nvm" / "versions" / "node"
    if nvm_base.is_dir():
        for node_dir in _sorted_nvm_node_dirs(list(nvm_base.iterdir())):
            candidate = node_dir / "bin" / "claude"
            if candidate.exists():
                return str(candidate)
    raise FileNotFoundError(
        "claude CLI not found. Install it with: npm install -g @anthropic-ai/claude-code"
    )
