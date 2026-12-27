"""Run the configured scripts of one hook under a shared deadline."""

from __future__ import annotations

import json
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from functools import partial
from pathlib import Path

from foundation.locator import identity_of_folder
from foundation.outside_call import OutsideResult

from .failures import FailureCount, with_written, words_of
from .sakshi_settings import HookEntry, HookEvent, PARENT_SESSION_NAMES
from .team_record import roles_of

_BOUND = 10.0


class HookRunner:
    """Run scripts in settings order and count each entry's failures across heads."""

    def __init__(self, *, entries: Sequence[HookEntry],
                 call: Callable[..., Awaitable[OutsideResult]],
                 parent_environment: Mapping[str, str], state_dir: Path,
                 report_failure: Callable[[str], None],
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._entries = tuple((entry, FailureCount()) for entry in entries)
        self._call = call
        self._environment = {
            name: value for name, value in parent_environment.items()
            if name not in PARENT_SESSION_NAMES
        }
        self._state_dir = str(state_dir.absolute())
        self._report_failure = report_failure
        self._clock = clock

    async def run(self, event: HookEvent, folder: str, session_id: str,
                  **fields: str | int) -> str | None:
        entries = [(entry, failures) for entry, failures in self._entries
                   if entry.event == event]
        if not entries:
            return None
        identity = identity_of_folder(folder)
        payload = json.dumps({
            **fields,
            "hook_event_name": event,
            "session_id": session_id,
            "cwd": str(identity.repository),
            "folder": folder,
            "roles": roles_of(identity),
        }).encode("utf-8")
        environment = {**self._environment, "SAKSHI_HEAD": folder,
                       "SAKSHI_STATE_DIR": self._state_dir}
        outputs: list[str] = []
        deadline = self._clock() + _BOUND
        remaining = _BOUND
        for entry, failures in entries:
            if remaining <= 0:
                break
            try:
                result = await self._call(
                    ["/bin/sh", "-c", entry.command], cwd=identity.repository,
                    environment=environment, bound=remaining, stdin=payload)
            except (OSError, ValueError) as error:
                reason = words_of(error)
            else:
                if result.status == 0:
                    failures.went_right()
                    output = result.output.decode("utf-8", "replace")
                    output = output.strip("\r\n")
                    if output:
                        outputs.append(output)
                    remaining = deadline - self._clock()
                    continue
                reason = with_written(f"exit status {result.status}", result.errors)
            await failures.failed(
                f"Script {event} for {folder!r} ({entry.command!r}): {reason!r}",
                partial(self._report_failure, entry.command),
                f"Script {event}: the report was not sent for {entry.command!r}")
            remaining = deadline - self._clock()
        return "\n\n".join(outputs) or None
