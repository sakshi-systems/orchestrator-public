"""Role settings resolution from a complete block, without native runtime dependencies."""

from copy import deepcopy

import pytest

from orchestrator.ports import AgentRole, RoleSetting, resolve_role_settings


@pytest.fixture
def block():
    return {
        "plan_reviewer": {"model": "review-model", "effort": "review-effort"},
        "implementer": {"model": "implement-model", "effort": "implement-effort"},
        "planner": {"model": " plan-model ", "effort": " plan-effort "},
        "code_reviewer": {"model": "code-model", "effort": "code-effort"},
    }


_RESOLVED = {
    AgentRole.PLANNER: RoleSetting(" plan-model ", " plan-effort "),
    AgentRole.PLAN_REVIEWER: RoleSetting("review-model", "review-effort"),
    AgentRole.IMPLEMENTER: RoleSetting("implement-model", "implement-effort"),
    AgentRole.CODE_REVIEWER: RoleSetting("code-model", "code-effort"),
}


def test_resolve_role_settings_returns_enum_order_independent_of_inputs(block):
    resolved = resolve_role_settings(block)

    assert list(resolved) == list(AgentRole)
    assert resolved == _RESOLVED


def test_resolve_role_settings_preserves_inputs_and_returns_independent_results(block):
    original = deepcopy(block)

    first = resolve_role_settings(block)
    second = resolve_role_settings(block)

    assert block == original
    assert first == second == _RESOLVED
    assert first is not second

    first[AgentRole.IMPLEMENTER] = RoleSetting("other", "other")
    assert second == _RESOLVED
    block["implementer"]["model"] = "later"
    assert second == _RESOLVED


@pytest.mark.parametrize("role", list(AgentRole))
def test_resolve_role_settings_refuses_a_block_missing_a_role(block, role):
    del block[role.value]

    with pytest.raises(KeyError):
        resolve_role_settings(block)
