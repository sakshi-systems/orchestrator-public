"""The script engine's vocabulary: the four roles its flow calls."""

from __future__ import annotations

from enum import StrEnum


class AgentRole(StrEnum):
    """A role of the script engine's flow; its value is the name the role
    goes by in a settings block and on the invocation port."""

    PLANNER = "planner"
    PLAN_REVIEWER = "plan_reviewer"
    IMPLEMENTER = "implementer"
    CODE_REVIEWER = "code_reviewer"
