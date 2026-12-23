"""The role-routed backend: each role's call reaches the backend of that role's runtime."""

from orchestrator.config import role_runtimes
from orchestrator.roles import AgentRole
from orchestrator.role_backend import RoleRoutedBackend
from tests.fakes import FakeAgentBackend


def _routed():
    claude = FakeAgentBackend()
    codex = FakeAgentBackend(sid="codex-sid")
    runtimes = role_runtimes("claude", {"implementer": {"runtime": "codex"}})
    return RoleRoutedBackend({"claude": claude, "codex": codex}, runtimes), claude, codex


def test_each_role_runs_on_the_backend_of_its_runtime():
    backend, claude, codex = _routed()

    returns = {
        role: backend.run(exchange="plans/01-slug", role=role, prompt=f"p-{role.value}", cwd="c", instructions="i", session_id="sid-in")
        for role in AgentRole
    }

    assert [call.role for call in claude.calls] == [
        AgentRole.PLANNER, AgentRole.PLAN_REVIEWER, AgentRole.CODE_REVIEWER,
    ]
    assert [call.role for call in codex.calls] == [AgentRole.IMPLEMENTER]
    for call in [*claude.calls, *codex.calls]:
        assert call.prompt == f"p-{call.role.value}"
        assert call.cwd == "c" and call.instructions == "i" and call.session_id == "sid-in"
    assert returns[AgentRole.PLANNER] == ("fake output", "planner-sid-1")
    assert returns[AgentRole.IMPLEMENTER] == ("fake output", "codex-sid")


def test_a_hermes_role_routes_to_its_instance_backend():
    local = FakeAgentBackend()
    main = FakeAgentBackend(sid="main-sid")
    second = FakeAgentBackend(sid="second-sid")
    runtimes = role_runtimes("claude", {
        "planner": {"runtime": "hermes", "instance": "main"},
        "code_reviewer": {"runtime": "hermes", "instance": "second"},
    })
    backend = RoleRoutedBackend(
        {"claude": local, "hermes:main": main, "hermes:second": second}, runtimes,
    )

    returns = {
        role: backend.run(exchange="plans/01-slug", role=role, prompt="p", cwd="c", instructions="i")
        for role in AgentRole
    }

    assert [call.role for call in local.calls] == [AgentRole.PLAN_REVIEWER, AgentRole.IMPLEMENTER]
    assert [call.role for call in main.calls] == [AgentRole.PLANNER]
    assert [call.role for call in second.calls] == [AgentRole.CODE_REVIEWER]
    assert returns[AgentRole.PLANNER][1] == "main-sid"
    assert returns[AgentRole.CODE_REVIEWER][1] == "second-sid"
    assert [backend.runtime_of(role) for role in AgentRole] == [
        "hermes", "claude", "claude", "hermes",
    ]


def test_two_heads_whose_values_collide_under_a_separator_give_two_keys():
    import json
    from orchestrator.role_backend import backend_key

    def head(repository, owner, folder):
        return {"runtime": "head", "head": {"repository": repository, "owner": owner, "folder": folder}}

    one = head("/a:x", "y", "z")
    other = head("/a", "x:y", "z")
    assert backend_key(one) != backend_key(other)
    assert backend_key(one) == "head:" + json.dumps(["/a:x", "y", "z"])
    assert backend_key(other) == "head:" + json.dumps(["/a", "x:y", "z"])
