"""The program step of a scenario: it runs a program of the project's, keeps
what the program wrote on its standard output as the step's deposit, and ends
in an outcome its step declares or `done`.

The behaviour is docs/scenario-engine/scenario-engine.md, in its section
"A program".
"""

from __future__ import annotations

import tempfile
from collections.abc import Mapping
from pathlib import Path

from foundation.whole_file import write_whole

from .errors import HaltError
from .exchange import answer_copy
from .ports import StepCall, StepResult
from .process_control import run_active_child
from .scenario_lookup import fill_placeholders
from .step_outcomes import declared_outcomes, outcome_of

# The engine's own names a program's word may hold.
PROGRAM_PLACEHOLDERS = ("project",)


def _as_text(written: bytes) -> str:
    """What a program wrote, as the run's output and a halt show it: what is
    not UTF-8 is replaced."""
    return written.decode("utf-8", errors="replace")


def _last_line(written: bytes) -> str:
    """The last line that holds more than whitespace, with the whitespace round
    it taken off; the empty text where there is none."""
    lines = _as_text(written).strip().splitlines()
    return lines[-1].strip() if lines else ""


def _both_streams(stdout: bytes, stderr: bytes) -> str:
    """All a program wrote, each stream under its label, as a halt shows it."""
    return (
        f"Standard output:\n{_as_text(stdout)}\n"
        f"Standard error:\n{_as_text(stderr)}"
    )


def _print_errors(written: bytes) -> None:
    """Print what a program wrote on its standard error, nothing where it wrote
    nothing."""
    text = _as_text(written)
    if text:
        print(text, end="" if text.endswith("\n") else "\n")


class ProgramStep:
    """The step kind `program`: starts the program the step's words call, in
    the project's folder and with no shell, waits for it, and on exit status 0
    lays its standard output, byte for byte, as the step's deposit. What it
    wrote on standard error is printed when it has ended, a stop by force that
    ended it included.

    Each word is filled over the call's `named`, the deposits' paths and the
    printed values, then the declared arguments, then `project`: an argument of
    the scenario holding the step is filled over a held name or value of the
    same word. No value is quoted, and one word stays one argument whatever a
    value holds, an empty one kept in its place.

    The step ends in the declared outcome that stands alone on the last line of
    the standard output that holds more than whitespace, and in `done` where no
    declared one stands there and the step declares `done` or declares none.

    A program that cannot be started, one that ends with any other status, and
    one that ends in no outcome its step declares raise `HaltError`: the first
    line names the program by the last component of its filled first word, and
    the place, the filled words and what the program wrote stand below. Nothing
    is laid then, nor after a stop by force."""

    def __init__(self, *, project_dir: Path, calls: Path, arguments: Mapping[str, str]) -> None:
        self._project_dir = project_dir
        self._calls = calls
        self._arguments = arguments

    def __call__(self, call: StepCall) -> StepResult:
        values = {**call.named, **self._arguments, "project": str(self._project_dir)}
        words = tuple(fill_placeholders(word, values) for word in call.options["program"])
        name = Path(words[0]).name
        place = "/".join(call.place)
        step = f"Step {place}: {list(words)!r}"
        print(f"\n--- Program {name!r} ({self._project_dir}) ---")
        with tempfile.TemporaryDirectory() as directory:
            # Files and not pipes: a pipe ends with its last holder, so a
            # process the program left running would hold the step open. They
            # are read by their paths, since the offset of the handed ones is
            # shared with every process that holds them.
            out_path = Path(directory) / "stdout"
            err_path = Path(directory) / "stderr"
            with open(out_path, "wb") as out, open(err_path, "wb") as err:
                try:
                    status = run_active_child(words, self._project_dir, out, err)
                except BrokenPipeError:
                    # Never the start's: the run's own output has lost its
                    # reader, met by a line the Ctrl+C handler printed during
                    # the wait.
                    raise
                except OSError as exc:
                    raise HaltError(
                        f"The program {name!r} could not be started\n"
                        f"{step}\n"
                        f"The system's error:\n{exc}"
                    ) from None
                except BaseException:
                    _print_errors(err_path.read_bytes())
                    raise
            stdout = out_path.read_bytes()
            stderr = err_path.read_bytes()
        if status != 0:
            raise HaltError(
                f"The program {name!r} exited with status {status}\n"
                f"{step}\n"
                f"{_both_streams(stdout, stderr)}"
            )
        outcomes = declared_outcomes(call.options)
        outcome = outcome_of(outcomes, _last_line(stdout))
        if outcome is None:
            raise HaltError(
                f"The program {name!r} ended in no outcome its step declares\n"
                f"{step}\n"
                f"Declared outcomes: {list(outcomes)!r}\n"
                f"{_both_streams(stdout, stderr)}"
            )
        _print_errors(stderr)
        write_whole(answer_copy(self._calls, place), stdout)
        return StepResult(outcome)
