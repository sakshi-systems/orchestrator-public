"""What a held head is where it is a Hermes head."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from .head_address import HeadAddress
from .held_runtime import LetterQueueProtocol, StartScriptsProtocol
from .hermes_profile import PROFILE
from .hermes_reader import HermesReader


class HermesRuntime:
    """Hermes as the runtime of a held head.  Satisfies
    ``HeldRuntimeProtocol``."""

    name = "hermes"
    # Hermes refuses a name that another session has, so a session gets none.
    name_command = None
    letters: LetterQueueProtocol | None = None
    # Its turns run in the gateway whether Sakshi looks or not.
    loaded_at_start = True
    gets_tools = False

    def __init__(self, start_scripts: StartScriptsProtocol | None = None) -> None:
        self.start_scripts = start_scripts

    def role_start(self, skill: str, line: str) -> str:
        # No hook of Sakshi's runs in a Hermes head, so the start carries the
        # line.
        return f"/{skill} {line}"

    def address(self, session_id: str, name: str) -> HeadAddress:
        return HeadAddress(runtime=self.name, session_id=session_id,
                           session_name=None, permission_mode=None)

    def command(self) -> Sequence[str]:
        return ["hermes", "-p", PROFILE, "acp"]

    def environment(self, base: Mapping[str, str]) -> dict[str, str]:
        # Hermes's gateway keeps the environment of whoever started it, for
        # every session it serves. Keep Sakshi's head and state paths out of it.
        return {
            name: value for name, value in base.items()
            if name not in {"SAKSHI_HEAD", "SAKSHI_STATE_DIR"}
        }

    def reader(self) -> HermesReader:
        return HermesReader()
