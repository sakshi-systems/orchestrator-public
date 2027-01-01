"""The orchestrator's one peer send, with a typed result either way: a line goes
to a head by Sakshi's command, as the run's active child and with no bound of
time, and to a Codex thread by Codex's own command, bounded, for the launcher's
waiter. Besides its sends, the courier asks Sakshi whether he holds a head.

Neither a send nor that question raises its own fault: what either command can
meet is a non-send, or an answer with no runtime, whose reason is the whole
account.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

from foundation.locator import HeadIdentity, folder_of

from .process_control import run_active_child

SEND_TIMEOUT = 30  # seconds


class SendResult(NamedTuple):
    """A send or a non-send: `reason` is None for a send, the whole account for a non-send."""

    sent: bool
    reason: str | None


class HeldAnswer(NamedTuple):
    """Whether Sakshi holds a head, exactly one field set: the head's `runtime`
    where he does, and otherwise the `reason`, the whole account."""

    runtime: str | None
    reason: str | None


class _SakshiAnswer(NamedTuple):
    """What a command of Sakshi's answered: `reason` is None where it ended with
    status 0, and `printed` then holds its standard output."""

    printed: str
    reason: str | None


def send_codex(thread_id: str, text: str) -> SendResult:
    """Send `text` to a Codex thread by its id, `codex` unresolved on PATH."""
    try:
        subprocess.run(
            ["codex", "queue", "--thread", thread_id, "--message", text],
            timeout=SEND_TIMEOUT, check=True,
            stdin=subprocess.DEVNULL, stdout=sys.stdout, stderr=subprocess.STDOUT,
        )
    except subprocess.TimeoutExpired:
        return SendResult(sent=False, reason=f"codex send timed out after {SEND_TIMEOUT} seconds")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return SendResult(sent=False, reason=str(exc))
    return SendResult(sent=True, reason=None)


def _run_sakshi(arguments: Sequence[str]) -> _SakshiAnswer:
    """Run `sakshi` with `arguments`, found by the PATH, as the run's active
    child and with no bound of time.

    For a status other than 0 the reason is what the command wrote on standard
    error, or names the status where it wrote nothing; for a command that cannot
    be started it is the system's error. A stop raised out of the wait passes
    through, the child ended.
    """
    argv = ["sakshi", *arguments]
    with tempfile.TemporaryDirectory() as directory:
        # Files and not pipes: a pipe ends with its last holder, so a process
        # the command left running would hold the wait open.
        out_path = Path(directory) / "stdout"
        err_path = Path(directory) / "stderr"
        with open(out_path, "wb") as out, open(err_path, "wb") as err:
            try:
                status = run_active_child(argv, Path.cwd(), out, err)
            except BrokenPipeError:
                # Never the start's: the run's own output has lost its reader,
                # met by a line the Ctrl+C handler printed during the wait.
                raise
            except (OSError, ValueError) as exc:  # an absent sakshi, an argument the system cannot take
                return _SakshiAnswer(printed="", reason=str(exc))
        if status == 0:
            printed = out_path.read_bytes().decode("utf-8", errors="replace").strip()
            return _SakshiAnswer(printed=printed, reason=None)
        reason = err_path.read_bytes().decode("utf-8", errors="replace").strip()
    return _SakshiAnswer(printed="", reason=reason or f"sakshi ended with status {status}")


def send(identity: HeadIdentity, text: str) -> SendResult:
    """Give `text` to a head by `sakshi tell --run`.

    A send is the command's exit status 0: the line handed over, never the
    head's answer. The wait for it has no bound of time.
    """
    answer = _run_sakshi(["tell", "--run", str(folder_of(identity)), text])
    return SendResult(sent=answer.reason is None, reason=answer.reason)


def ask_held(identity: HeadIdentity) -> HeldAnswer:
    """Ask Sakshi by `sakshi held` whether he holds a head; where he does, he
    prints its runtime."""
    answer = _run_sakshi(["held", str(folder_of(identity))])
    if answer.reason is not None:
        return HeldAnswer(runtime=None, reason=answer.reason)
    return HeldAnswer(runtime=answer.printed, reason=None)
