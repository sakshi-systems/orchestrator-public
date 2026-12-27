"""What each model role actually sends the backend: the composed instructions on initial and
continuing calls, and the re-review assignment's current-file obligations. Offline — a fake
backend records every call and writes the assigned artifacts."""

from pathlib import Path

import pytest

from orchestrator import agents
from orchestrator import instructions as shared_instructions
from orchestrator.agents import CodeReviewer, PlanReviewer, Planner
from orchestrator.ports import IterationState, Repository
from orchestrator.roles import AgentRole
from orchestrator.protocol import _read_sessions
from tests.fakes import BackendCall, FakeAgentBackend

_PROMPT_NAMES = ("execution", "planner", "test-planner", "reviewer", "implementer", "escalation")


_ITERATION = IterationState(repository=Repository(directory=Path("project"), folder=None), base="0" * 40, commit="1" * 40, ref="refs/orchestrator-iteration/01-slug")
_ITERATIONS = (_ITERATION,)

def _canary(name: str) -> str:
    return f"<<canary:{name}>>"


@pytest.fixture
def canary_prompts(tmp_path, monkeypatch):
    """Point both prompt loaders, the role prompts' and the shared prompts', at one distinguishable canary file per prompt name."""
    prompts_dir = tmp_path / "canary-prompts"
    prompts_dir.mkdir()
    for name in _PROMPT_NAMES:
        (prompts_dir / f"{name}.md").write_text(_canary(name))
    monkeypatch.setattr(agents, "PROMPTS_DIR", prompts_dir)
    monkeypatch.setattr(shared_instructions, "SHARED_PROMPTS_DIR", prompts_dir)


@pytest.fixture
def project_dir(tmp_path):
    path = tmp_path / "project"
    path.mkdir()
    return path


@pytest.fixture(autouse=True)
def _factory_dir(project_dir):
    (project_dir / ".ai-factory").mkdir(exist_ok=True)


def _assert_composition(instructions: str, expected: list[str]) -> None:
    """Exactly the expected canaries once each, in order, and no other, the execution one included."""
    for name in _PROMPT_NAMES:
        assert instructions.count(_canary(name)) == (1 if name in expected else 0), name
    positions = [instructions.index(_canary(name)) for name in expected]
    assert positions == sorted(set(positions))


def _artifact_backend() -> FakeAgentBackend:
    """A fake that answers the reviewers and writes the artifact each other
    assignment names, as the real roles' agents do."""

    def on_call(call: BackendCall) -> str | None:
        if call.role is AgentRole.IMPLEMENTER:
            return None
        if call.role is AgentRole.PLAN_REVIEWER:
            return "ok\n\nPLAN_REVIEW_PASS"
        if call.role is AgentRole.CODE_REVIEWER:
            return "ok\n\nREVIEW_PASS"
        return "# Plan"

    return FakeAgentBackend(on_call=on_call)


def test_planner_instructions_are_the_whole_string_in_order_with_separators(canary_prompts, project_dir):
    backend = _artifact_backend()
    plan = project_dir / ".ai-factory" / "plan.md"

    Planner(project_dir, backend).plan("Title", "Description", plan)

    assert backend.calls[0].instructions == (
        "<<canary:planner>>\n\n---\n\n<<canary:escalation>>"
    )


def test_instructions_of_a_call_with_no_role_prompt_are_the_escalation_alone(canary_prompts):
    assert shared_instructions.compose_instructions(None) == _canary("escalation")


def test_code_reviewer_carries_reviewer_composition_across_review_and_re_review(
    canary_prompts, project_dir, tmp_path
):
    backend = _artifact_backend()
    role = CodeReviewer(project_dir, backend)
    plan = project_dir / ".ai-factory" / "plan.md"
    plan.write_text("# Plan")
    review_1 = project_dir / ".ai-factory" / "x-review-1.md"
    review_2 = project_dir / ".ai-factory" / "x-review-2.md"

    role.review(plan, review_1, iteration_states=_ITERATIONS)
    role.review(plan, review_2, prev_review_path=review_1, iteration_states=_ITERATIONS)

    assert len(backend.calls) == 2
    for call in backend.calls:
        assert call.role is AgentRole.CODE_REVIEWER
        assert call.cwd == str(project_dir)
        _assert_composition(call.instructions, ["reviewer", "escalation"])
    assert [c.session_id for c in backend.calls] == [None, backend.returned[0]]
    assert str(review_1) not in backend.calls[0].prompt and str(review_2) not in backend.calls[0].prompt
    assert str(review_2) not in backend.calls[1].prompt and str(review_1) not in backend.calls[1].prompt
    assert "## The previous review" in backend.calls[1].prompt


def test_plan_reviews_are_independent_fresh_sessions_with_reviewer_composition(
    canary_prompts, project_dir, tmp_path
):
    backend = _artifact_backend()
    plan = project_dir / ".ai-factory" / "plan.md"
    plan.write_text("# Plan")

    for attempt in (1, 2):
        PlanReviewer(project_dir, backend).review_plan(plan, project_dir / ".ai-factory" / f"pr-{attempt}.md", attempt)

    assert len(backend.calls) == 2
    for call in backend.calls:
        assert call.role is AgentRole.PLAN_REVIEWER
        assert call.session_id is None
        assert call.cwd == str(project_dir)
        _assert_composition(call.instructions, ["reviewer", "escalation"])
    sessions = _read_sessions(plan)
    assert sessions["plan-reviewer-1"] == backend.returned[0]
    assert sessions["plan-reviewer-2"] == backend.returned[1]
