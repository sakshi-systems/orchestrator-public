"""What a held head is where it is a Claude head."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from foundation.claude_facts import COMPACTION_SWITCH

from .session_reader import SessionReader


class ClaudeRuntime:
    """Claude Code as the runtime of a held head.  Satisfies
    ``HeldRuntimeProtocol``."""

    name = "claude"
    name_command = "/rename"

    def role_start(self, line: str) -> str:
        # The session-start hook tells the head its line.
        return "/agent-architect"

    def command(self) -> Sequence[str] | None:
        return None

    def environment(self, base: Mapping[str, str]) -> dict[str, str]:
        # Claude's own compaction is off: the context cycle above the head
        # decides when a session is compacted.
        return {**base, COMPACTION_SWITCH: "1"}

    def reader(self) -> SessionReader:
        return SessionReader()
