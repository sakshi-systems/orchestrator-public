"""What a held head is where it is a Claude head."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from foundation.claude_facts import COMPACTION_SWITCH

from .head_address import HeadAddress
from .held_runtime import LetterQueueProtocol, StartScriptsProtocol
from .session_reader import SessionReader


class ClaudeRuntime:
    """Claude Code as the runtime of a held head.  Satisfies
    ``HeldRuntimeProtocol``."""

    name = "claude"
    name_command = "/rename"
    start_scripts: StartScriptsProtocol | None = None
    letters: LetterQueueProtocol | None = None
    loaded_at_start = False
    gets_tools = True

    def role_start(self, skill: str, line: str) -> str:
        # The session-start hook tells the head its line.
        return f"/{skill}"

    def address(self, session_id: str, name: str) -> HeadAddress:
        # sakshi-acp opens every Claude session in this mode.
        return HeadAddress(runtime=self.name, session_id=session_id,
                           session_name=name,
                           permission_mode="bypassPermissions")

    def command(self) -> Sequence[str] | None:
        return None

    def environment(self, base: Mapping[str, str]) -> dict[str, str]:
        # Claude's own compaction is off: the context cycle above the head
        # decides when a session is compacted.
        return {**base, COMPACTION_SWITCH: "1"}

    def reader(self) -> SessionReader:
        return SessionReader()
