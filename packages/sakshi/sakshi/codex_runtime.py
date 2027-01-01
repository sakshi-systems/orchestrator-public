"""What a held head is where it is a Codex head."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path

from .adapter import CODEX, adapter_folder, commands_folder, installed
from .codex_reader import CodexReader
from .head_address import HeadAddress
from .held_runtime import LetterQueueProtocol, StartScriptsProtocol

# The two hooks Sakshi gives a held head's Codex, each with the hash by which
# Codex trusts it.  Codex silently passes over a hook whose hash does not fit,
# and a hash belongs to the hook's text and to Codex's version.  So the texts,
# the hashes and the adapter's versions change as one, and
# `scripts/codex-hook-trust.py` asks an installed adapter about them.
CODEX_CONFIG = {
    "hooks": {
        "SessionStart": [{"hooks": [{
            "type": "command",
            "command": "sakshi hook session-start --held || true",
        }]}],
        "PreCompact": [{"matcher": "auto", "hooks": [{
            "type": "command",
            "command": (
                "echo '{\"continue\": false, \"stopReason\": \"The context "
                "is full, and Sakshi compacts a head only after its snapshot. "
                "To compact it now, send /compact.\"}'"),
        }]}],
        "state": {
            "/<session-flags>/config.toml:pre_compact:0:0": {
                "trusted_hash": "sha256:2a32cc4fbfba2b8ec09808125cea3e59"
                                "22afa3950514ee5458031cb2155a31cd",
            },
            "/<session-flags>/config.toml:session_start:0:0": {
                "trusted_hash": "sha256:e174f5d1ea6a5a37dc4e77a19892f5d3"
                                "7fb81dd5edcba3e5d9ba9c598bc55318",
            },
        },
    },
}


class CodexRuntime:
    """Codex as the runtime of a held head.  Satisfies
    ``HeldRuntimeProtocol``."""

    name = "codex"
    name_command = "/rename"
    start_scripts: StartScriptsProtocol | None = None
    loaded_at_start = False
    gets_tools = True

    def __init__(self, state: Path,
                 letters: LetterQueueProtocol | None = None) -> None:
        # Nothing is read here: the runtime is made on machines without Codex
        # too.
        self._folder = adapter_folder(CODEX, state)
        self.letters = letters

    def role_start(self, skill: str, line: str) -> str:
        # The session-start hook tells the head its line.
        return f"${skill}"

    def address(self, session_id: str, name: str) -> HeadAddress:
        return HeadAddress(runtime=self.name, session_id=session_id,
                           session_name=None, permission_mode=None)

    def command(self) -> Sequence[str]:
        # Asked at every call, so that a set-up run while Sakshi lives is seen
        # at the next opening.
        if not installed(CODEX, self._folder):
            raise FileNotFoundError(
                f"{self._folder} does not hold Codex's adapter at this "
                "release's versions; `sakshi setup` lays it")
        return [str(commands_folder(self._folder) / "codex-acp")]

    def environment(self, base: Mapping[str, str]) -> dict[str, str]:
        # `CODEX_PATH` would put another Codex under the adapter.
        environment = {
            name: value for name, value in base.items() if name != "CODEX_PATH"
        }
        environment["CODEX_CONFIG"] = json.dumps(CODEX_CONFIG)
        return environment

    def reader(self) -> CodexReader:
        return CodexReader()
