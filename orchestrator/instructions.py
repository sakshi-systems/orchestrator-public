"""The instructions of a call — the role's prompt where the call has one, then the escalation instructions —, the shared execution instructions an adapter lays before them, the sentence that opens a role's call, and the assignment composed of that sentence, the texts laid into the call and what the call asks."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

SHARED_PROMPTS_DIR = Path(__file__).parent / "prompts"

_SEPARATOR = "\n\n---\n\n"


def load_shared_prompt(name: str) -> str:
    return (SHARED_PROMPTS_DIR / f"{name}.md").read_text()


def role_opening(role: str, project: str) -> str:
    """The sentence that opens a role's call, naming the role and the project."""
    return f"This is the {role} turn of the project at {project}."


def compose_assignment(opening: str, texts: Sequence[tuple[str, str]], assignment: str) -> str:
    """The prompt of a role's call: the opening sentence, each text of `texts`, a
    `(name, text)` pair, under the heading of its name, and the assignment.

    With no text the opening and the assignment stand a blank line apart. With
    texts, the separator stands between each two parts. Nothing is stripped."""
    if not texts:
        return f"{opening}\n\n{assignment}"
    return _SEPARATOR.join(
        (opening, *(f"# {name}\n\n{text}" for name, text in texts), assignment)
    )


def compose_instructions(role_prompt: str | None) -> str:
    """What every player shares: the role's prompt where there is one, then the escalation instructions.

    Given `None` for the role's prompt, the escalation instructions stand
    alone, with no separator."""
    escalation = load_shared_prompt("escalation")
    if role_prompt is None:
        return escalation
    return _SEPARATOR.join((role_prompt, escalation))


def with_execution_instructions(instructions: str) -> str:
    """The shared execution instructions laid before `instructions`, for an adapter whose player's answer is read from its turn."""
    return _SEPARATOR.join((load_shared_prompt("execution"), instructions))
