"""The instructions of a call — the shared execution instructions, then the role's prompt, then the escalation instructions."""

from __future__ import annotations

from pathlib import Path

SHARED_PROMPTS_DIR = Path(__file__).parent / "prompts"

_SEPARATOR = "\n\n---\n\n"


def load_shared_prompt(name: str) -> str:
    return (SHARED_PROMPTS_DIR / f"{name}.md").read_text()


def compose_instructions(role_prompt: str) -> str:
    """The instructions of a call: the shared execution instructions, the role's prompt, the escalation instructions."""
    return _SEPARATOR.join((load_shared_prompt("execution"), role_prompt, load_shared_prompt("escalation")))
