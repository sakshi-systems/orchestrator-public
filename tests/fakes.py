"""Test doubles for the agent-runtime port, where no LLM and no native CLI ever runs, and the settings tests start from."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from orchestrator.common_settings import CommonSettings, shipped_config
from orchestrator.config import OrchestratorConfig
from orchestrator.ports import RoleSetting
from orchestrator.roles import AgentRole
from orchestrator.scenario_settings import ScenarioSettings


def common_settings(**overrides) -> CommonSettings:
    """The common settings of a machine with no base, with the fields the test names replaced."""
    values = shipped_config("common")
    for key in ("usage_threshold_5h", "usage_threshold_weekly", "usage_interval_seconds"):
        values[key] = float(values[key])
    values["skills_folder"] = Path.home() / values["skills_folder"].removeprefix("~/")
    values.update(overrides)
    return CommonSettings(**values)


def orchestrator_config(**overrides) -> OrchestratorConfig:
    """The script engine's settings of a person with no file, on the roadmap `roadmaps/dana.md`, with the fields
    the test names replaced."""
    return OrchestratorConfig(**{**shipped_config("script"), "roadmap_path": "roadmaps/dana.md", **overrides})


def scenario_settings(roles: dict | None = None) -> ScenarioSettings:
    """The scenario engine's settings of a person with no file, with the roles the test names replaced by name."""
    shipped = shipped_config("scenario")
    return ScenarioSettings(
        roles={**shipped["roles"], **(roles or {})}, teams=shipped["teams"], bounds=shipped["bounds"],
    )


def shipped_agents(runtime: str) -> dict:
    """The shipped model and effort block of one runtime, `claude` or `codex`, a fresh copy on every call."""
    return shipped_config("script")[f"{runtime}_agents"]


@dataclass
class BackendCall:
    role: str
    prompt: str
    cwd: str
    instructions: str
    session_id: str | None
    exchange: str


class FakeAgentBackend:
    """Records every call, runs `on_call`, and returns identities.

    Without `sid` each call returns a distinct identity; with it, every call returns `sid`.
    The answer is what `on_call` returns — the string when it returns one, `"fake output"`
    otherwise. `returned` lists exactly the identities handed back.
    """

    def __init__(self, on_call: Callable[[BackendCall], str | None] | None = None, sid: str | None = None) -> None:
        self.on_call = on_call
        self.sid = sid
        self.calls: list[BackendCall] = []
        self.returned: list[str] = []
        self.role_settings = {
            str(role): RoleSetting(f"fake-{role.value}", "fake-effort") for role in AgentRole
        }

    def run(
        self,
        *,
        role: str,
        prompt: str,
        cwd: str,
        instructions: str,
        session_id: str | None = None,
        exchange: str,
    ) -> tuple[str, str]:
        call = BackendCall(role, prompt, cwd, instructions, session_id, exchange)
        self.calls.append(call)
        new_sid = self.sid or f"{role}-sid-{len(self.calls)}"
        self.returned.append(new_sid)
        result = self.on_call(call) if self.on_call is not None else None
        answer = result if isinstance(result, str) else "fake output"
        return answer, new_sid


class FakeUsageWatcher:
    """Stands where the run's usage watcher does: starts and stops nothing and records each registration.

    A registration is appended, with `prefix` in front, to the list given — so a test
    that keeps one events list for the whole run sees the order of its registrations
    against everything else.
    """

    def __init__(self, registered: list[str] | None = None, prefix: str = "") -> None:
        self.registered = [] if registered is None else registered
        self.prefix = prefix

    def register(self, runtime: str) -> None:
        self.registered.append(f"{self.prefix}{runtime}")

    def told(self, limits: Iterable[Mapping[str, object]]) -> None:
        pass

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass


def fake_usage_watcher_class(registered: list[str], prefix: str = "") -> Callable[..., FakeUsageWatcher]:
    """A stand-in for the `UsageWatcher` class: called as the lifecycle calls it, it returns a recording fake."""
    return lambda common, project_dir: FakeUsageWatcher(registered, prefix)
