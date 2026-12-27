"""The Claude CLI adapter: ClaudeAgentBackend with its native role policy, the
launch of a role's turn and its retries, what a turn's stream says of the
login's limits, and the read of `/usage`."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Mapping
from types import MappingProxyType

from foundation.claude_facts import (
    COMPACTION_SWITCH,
    TURN_DISALLOWED_TOOLS,
    TURN_ENVIRONMENT,
    classify_result,
    is_overloaded,
    resolve_claude,
)

from . import state
from .errors import NetworkError, RateLimitError
from .instructions import with_execution_instructions
from .ports import RoleSetting, resolve_role_settings
from .process_control import (
    kill_active_child,
    kill_process_group,
    register_usage_read,
    unregister_usage_read,
)


MAX_RETRIES = 3
RETRY_DELAY = 30  # seconds

_CLAUDE_BIN: str | None = None


def _child_env() -> dict[str, str]:
    """The caller's environment without the compaction switch, with the turn's variables laid over it."""
    return {**{k: v for k, v in os.environ.items() if k != COMPACTION_SWITCH}, **TURN_ENVIRONMENT}


def turn_limits(lines: Iterable[str]) -> list[dict]:
    """The `rate_limit_info` objects of a Claude stream's `rate_limit_event` lines, in their order and as they came.

    A line that is no JSON object and an event whose `rate_limit_info` is no
    object are passed over, and nothing a line may hold raises. Which window
    of the login's limit an object names is its reader's to know.
    """
    limits: list[dict] = []
    for line in lines:
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            # Not JSONDecodeError alone: an integer over Python's digit limit
            # raises a plain ValueError, and deep nesting a RecursionError.
            continue
        if not isinstance(event, dict) or event.get("type") != "rate_limit_event":
            continue
        info = event.get("rate_limit_info")
        if isinstance(info, dict):
            limits.append(info)
    return limits


def _run_claude(
    prompt: str,
    cwd: str,
    tell_limits: Callable[[list[dict]], None],
    system_prompt: str | None = None,
    session_id: str | None = None,
    model: str | None = None,
    effort: str | None = None,
) -> tuple[str, str]:
    """Run claude CLI and return (output_text, session_id).

    `tell_limits` is called each time a process of the call has ended, a
    retried one's included, with what `turn_limits` gives of its lines, an
    empty list where the stream said nothing of the limit. It comes before the
    result is judged, so a turn that then raises has told.

    An exception raised while the turn's output is read ends the turn's process
    and goes on; `KeyboardInterrupt` alone becomes an exit with `130`. Such a
    turn tells nothing.
    """
    global _CLAUDE_BIN
    if _CLAUDE_BIN is None:
        _CLAUDE_BIN = resolve_claude()

    cmd = [
        _CLAUDE_BIN,
        "-p", prompt,
        "--output-format", "stream-json",
        "--verbose",
        "--dangerously-skip-permissions",
        "--disallowedTools", TURN_DISALLOWED_TOOLS,
    ]

    if model:
        cmd.extend(["--model", model])
    if effort:
        cmd.extend(["--effort", effort])

    if session_id:
        cmd.extend(["--resume", session_id])
    elif system_prompt:
        cmd.extend(["--system-prompt", system_prompt])

    env = _child_env()

    for attempt in range(1, MAX_RETRIES + 1):
        print(f"\n--- Claude agent ({cwd}) ---")
        start = time.monotonic()
        proc = subprocess.Popen(
            cmd, cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            start_new_session=True,
        )
        state.active_proc = proc

        lines: list[str] = []
        sid_seen: str = ""

        try:
            for line in proc.stdout:  # type: ignore[union-attr]
                line = line.rstrip("\n")
                lines.append(line)
                if not sid_seen and line:
                    try:
                        event = json.loads(line)
                        s = event.get("session_id", "")
                        if s:
                            sid_seen = s
                            print(f"  [session: {sid_seen}]")
                    except json.JSONDecodeError:
                        pass
        except KeyboardInterrupt:
            kill_active_child()
            if sid_seen:
                print(f"\n>>> Interrupted — session: {sid_seen}")
            else:
                print("\n>>> Interrupted (session_id not yet received).")
            sys.exit(130)
        except BaseException:
            kill_active_child()
            raise

        proc.wait()
        state.active_proc = None
        tell_limits(turn_limits(lines))
        stdout = "\n".join(lines)

        elapsed = int(time.monotonic() - start)
        mins, secs = divmod(elapsed, 60)

        # Find the final result event (last line with "result" key)
        parsed_final: dict = {}
        for line in reversed(lines):
            if not line:
                continue
            try:
                ev = json.loads(line)
                if "result" in ev:
                    parsed_final = ev
                    break
            except json.JSONDecodeError:
                continue

        result_text = parsed_final.get("result", "")
        is_error = parsed_final.get("is_error", False)

        verdict = classify_result(parsed_final, result_text, proc.returncode, is_error, attempt, MAX_RETRIES)

        if verdict == "retry":
            if not parsed_final:
                print(f">>> Network error / no result event, retrying in {RETRY_DELAY}s (attempt {attempt}/{MAX_RETRIES})...")
            elif is_overloaded(result_text):
                print(f">>> API overloaded, retrying in {RETRY_DELAY}s (attempt {attempt}/{MAX_RETRIES})...")
            else:
                print(f">>> Transport error, retrying in {RETRY_DELAY}s (attempt {attempt}/{MAX_RETRIES})...")
            time.sleep(RETRY_DELAY)
            continue

        if verdict == "network_halt":
            if not parsed_final:
                raise NetworkError(
                    f"Claude CLI died with no result event, exit code {proc.returncode}\n"
                    f"stdout: {stdout if stdout else '(empty)'}"
                )
            raise NetworkError(
                f"Claude CLI reported a transport failure, exit code {proc.returncode}\n"
                f"result: {result_text[:500]}"
            )

        if verdict == "ratelimit":
            raise RateLimitError(f"Agent reported a rate limit\n{result_text}")

        if verdict == "error":
            if proc.returncode != 0:
                raise RuntimeError(
                    f"Claude CLI failed with exit code {proc.returncode}\n"
                    f"stdout: {stdout if stdout else '(empty)'}"
                )
            raise RuntimeError(f"Claude returned error: {result_text[:500]}")

        # verdict == "ok"
        if not lines:
            raise RuntimeError(
                "Claude CLI exited 0 but stdout is empty"
            )

        sid = parsed_final.get("session_id", sid_seen)
        if not sid_seen:
            # session_id only in final event — print it now
            print(f"  [session: {sid}]")

        summary = result_text[:500] + ("..." if len(result_text) > 500 else "")
        print(f"{summary}\n  [{mins}m {secs}s]")

        return result_text, sid

    raise RuntimeError("All retry attempts exhausted")


class ClaudeAgentBackend:
    """Claude implementation of the agent-runtime port.

    Resolves model and effort at construction.
    Delivers instructions as the system prompt only on a fresh session, the
    shared execution instructions laid before them — a resumed session already
    carries them. Construction validates that the executable is available,
    without invoking it.

    `tell_limits` is told what each turn's stream said of the login's limits, as
    it came, every time a process of the turn ends and before its result is
    judged, a turn that then raises included.
    """

    def __init__(
        self,
        agents: Mapping[str, Mapping[str, str]],
        tell_limits: Callable[[list[dict]], None],
    ) -> None:
        global _CLAUDE_BIN
        if _CLAUDE_BIN is None:
            _CLAUDE_BIN = resolve_claude()
        self._role_settings = MappingProxyType(resolve_role_settings(agents))
        self._tell_limits = tell_limits

    @property
    def role_settings(self) -> Mapping[str, RoleSetting]:
        """The immutable snapshot of resolved settings for every role the block holds."""
        return self._role_settings

    def run(
        self,
        *,
        role: str,
        prompt: str,
        cwd: str,
        instructions: str,
        session_id: str | None = None,
        exchange: str,
    ) -> tuple[str, str]:
        """Carry out the role's turn. A role the block holds no settings for
        raises `ValueError` before any process starts."""
        if role not in self.role_settings:
            raise ValueError(f"Claude has no settings for the role {str(role)!r}")
        settings = self.role_settings[role]
        return _run_claude(
            prompt=prompt,
            cwd=cwd,
            tell_limits=self._tell_limits,
            system_prompt=with_execution_instructions(instructions) if not session_id else None,
            session_id=session_id,
            model=settings.model,
            effort=settings.effort,
        )


def _run_usage_probe() -> str:
    """Run the resolved claude CLI's /usage command and return its stdout.

    The probe is a process this call owns, in a session of its own, registered
    for its whole life so the run's exit ends it.
    """
    proc = subprocess.Popen(
        [resolve_claude(), "/usage"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        register_usage_read(proc)
        stdout, _ = proc.communicate(timeout=30)
        return stdout
    except BaseException:
        # Cleanup must not replace the original timeout or interruption, and
        # never communicates again: a descendant that left the session may
        # hold a pipe open.
        try:
            kill_process_group(proc)
            proc.wait()
            for pipe in (proc.stdout, proc.stderr):
                if pipe is not None:
                    try:
                        pipe.close()
                    except Exception:
                        pass
        except BaseException:
            pass
        raise
    finally:
        unregister_usage_read(proc)
