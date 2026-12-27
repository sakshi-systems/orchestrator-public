"""Behavioral evidence for runtime-owned records and continuation through the shared flow."""

import io
import json
import os
import subprocess
import dataclasses
from pathlib import Path
from types import SimpleNamespace

import pytest

from orchestrator.artifact_layout import next_number
from orchestrator.errors import HaltError
from orchestrator.protocol import _read_sessions, _write_artifact, _write_session
from orchestrator import landing, pipeline
from orchestrator.agents import SpecLayer, _load_prompt
from orchestrator.instructions import load_shared_prompt
from orchestrator.config import role_runtimes
from orchestrator.errors import EscalationError
from orchestrator.layout import _artifact_subdir, _tests_sibling
from orchestrator.pipeline import IMPLEMENT_MODE, TEST_MODE, _artifact_dir, process_task
from orchestrator.ports import Repository
from orchestrator.roles import AgentRole
from orchestrator.roadmap import parse_roadmap
from tests.fakes import FakeAgentBackend, common_settings, orchestrator_config


INVALID_FIELDS = [
    ("runtime", value) for value in (
        None, "", "CLAUDE", " codex", "other", 1, [],
        {"planner": "claude"},
        {"planner": {}},
        {"planner": {"runtime": "other"}},
        {"planner": {"runtime": 1}},
        {"planner": {"runtime": "hermes"}},
        {"planner": {"runtime": "hermes", "instance": 5}},
        {"planner": {"runtime": "hermes", "instance": ""}},
        {"planner": {"runtime": "head"}},
        {"planner": {"runtime": "head", "head": {}}},
        {"planner": {"runtime": "head", "head": {"repository": "/r", "owner": "m"}}},
        {"planner": {"runtime": "head", "head": {"repository": "", "owner": "m", "folder": "f"}}},
        {"planner": {"runtime": "head", "head": {"repository": "/r", "owner": 3, "folder": "f"}}},
    )
] + [
    (key, value)
    for key in ("planner", "implementer", "code-reviewer", "plan-reviewer-2")
    for value in (None, "", " \t\n", 0, {}, [])
] + [
    ("elapsed", value) for value in (None, 0, "", "-1", "+1", "1.0", " 1", "١", "²")
] + [("step", value) for value in (None, 0, [], {})] + [
    ("bases", value) for value in (
        None, "", "claude", 5, {}, [], [""], ["a", ""], ["a", 5], [5], ["a", None], [["a"]], {"a": "b"},
    )
] + [("engine", value) for value in (None, "", "script", "SCENARIO", 1, [])] + [
    ("rounds", value) for value in (
        None, "", [], {"review": None}, {"review": "0-a"}, {"review": []}, {"review": ["0-a"]},
        {"review": [[]]}, {"review": [[""]]}, {"review": [["0-a", 5]]},
    )
]


@pytest.mark.parametrize("elapsed", ["00"])
@pytest.mark.parametrize("owner", [
    "codex",
    {"planner": {"runtime": "codex"}, "code_reviewer": {"runtime": "codex"}},
    {"planner": {"runtime": "codex"}, "architect": {"runtime": "codex"}},
    {
        "planner": {"runtime": "hermes", "instance": "main"},
        "code_reviewer": {"runtime": "hermes", "instance": "second"},
    },
])
def test_valid_record_keeps_opaque_identities_and_optional_json(tmp_path, elapsed, owner):
    plan = tmp_path / "01-work.md"
    data = {
        "runtime": owner, "planner": "  opaque planner\n", "implementer": "not-a-uuid",
        "code-reviewer": " opaque reviewer ", "plan-reviewer-2": " audit ", "elapsed": elapsed,
        "step": "unknown boundary",
        "optional": {"nested": [None, 1, True]},
    }
    plan.with_suffix(".json").write_text(json.dumps(data))
    assert _read_sessions(plan) == data
    _write_session(plan, "step", "done")
    assert _read_sessions(plan) == {**data, "step": "done"}
    assert not plan.with_suffix(".json.tmp").exists()


@pytest.fixture
def flow(tmp_path, monkeypatch):
    """Real task parsing and roles; external effects are isolated from the flow."""
    monkeypatch.setattr(landing, "commit_task", lambda *args: None)
    monkeypatch.setattr(pipeline, "report", lambda *args: None)
    monkeypatch.setattr(pipeline.state, "tasks_done", 0)
    # The iteration's commit is real git: the flow's directory is a repository
    # of its own, with an identity set — so the in-loop `git add -A` runs there
    # too, against the real index.
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(tmp_path), check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(tmp_path), check=True)
    (tmp_path / ".gitkeep").write_text("")
    subprocess.run(["git", "add", ".gitkeep"], cwd=str(tmp_path), check=True)
    subprocess.run(["git", "commit", "-q", "-m", "initial"], cwd=str(tmp_path), check=True)

    def prepare(*, runtime="claude", named=False, test_mode=False, prefix="1"):
        base = TEST_MODE if test_mode else IMPLEMENT_MODE
        roadmap_relpath = "roadmaps/developer.md" if named else "ROADMAP.md"
        if test_mode:
            roadmap_relpath = _tests_sibling(roadmap_relpath)
        mode = base._replace(roadmap_relpath=roadmap_relpath, artifact_subdir=_artifact_subdir(roadmap_relpath))
        roadmap = tmp_path / ".ai-factory" / roadmap_relpath
        roadmap.parent.mkdir(parents=True, exist_ok=True)
        roadmap.write_text("# Work\n\n- [ ] **Runtime task** — Complete task context\n")
        task = parse_roadmap(roadmap).tasks[0]
        plans = _artifact_dir(tmp_path, mode, "plans")
        prd = _artifact_dir(tmp_path, mode, "plan-reviews")
        output = _artifact_dir(tmp_path, mode, mode.verify.output_dirname)
        for directory in (plans, prd, output):
            directory.mkdir(parents=True, exist_ok=True)
        config = orchestrator_config(runtime=runtime)
        return SimpleNamespace(project=tmp_path, task=task, mode=mode, roadmap=roadmap,
                               plan=plans / f"{prefix}-{task.slug}.md", prd=prd, output=output,
                               config=config)

    return prepare


def _seed(flow, record=None, *, markdown=True):
    if markdown:
        flow.plan.write_text("# Plan\n\n## Test Command\n`true`\n")
    if record is not None:
        flow.plan.with_suffix(".json").write_text(json.dumps(record))


def _bases(flow):
    """The task's bases as a start writes them: the commit the flow fixture's
    single repository is at."""
    return [subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(flow.project),
                           capture_output=True, text=True).stdout.strip()]


def _review(flow, number=1, *, passed=True, prefix=None):
    stem = flow.plan.stem if prefix is None else f"{prefix}-{flow.task.slug}"
    path = flow.prd / f"{stem}-plan-review-{number}.md"
    path.write_text("PLAN_REVIEW_PASS" if passed else "Actual findings")
    return path


def _backend(flow):
    def write(call):
        if call.role is AgentRole.IMPLEMENTER:
            return None
        if call.role is AgentRole.PLAN_REVIEWER:
            return "PLAN_REVIEW_PASS"
        if call.role is AgentRole.CODE_REVIEWER:
            return "REVIEW_PASS"
        return "# Plan\n\n## Test Command\n`true`\n"
    return FakeAgentBackend(on_call=write)


def _run(flow, backend, *, phase=None):
    return process_task(flow.project, flow.task, next_number(flow.plan.parent), flow.config,
                        flow.mode, phase_session_id=phase, backend=backend, alerts=common_settings(),
                        tree=(Repository(directory=flow.project, folder=None),))


def _snapshot(flow):
    return {str(p.relative_to(flow.project)): p.read_bytes()
            for p in flow.project.rglob("*")
            if p.is_file() and ".git" not in p.relative_to(flow.project).parts}


def _assert_planner_assignment(call, flow):
    assert call.role is AgentRole.PLANNER
    assert flow.task.title in call.prompt
    assert flow.task.description in call.prompt
    assert f"Roadmap: {flow.roadmap.relative_to(flow.project).as_posix()} (line {flow.task.line_number + 1})" in call.prompt
    assert "Return the plan as your answer." in call.prompt
    assert str(flow.plan) not in call.prompt
    fragments = [
        _load_prompt(flow.mode.planner_prompt_name),
        load_shared_prompt("escalation"),
    ]
    assert all(call.instructions.count(fragment) == 1 for fragment in fragments)
    positions = [call.instructions.index(fragment) for fragment in fragments]
    assert positions == sorted(positions)
    assert load_shared_prompt("execution") not in call.instructions


@pytest.fixture
def replacements(monkeypatch):
    """Observe complete temporary records at the actual atomic replacement boundary."""
    records = []
    real_replace = os.replace

    def inspect(src, dst):
        record = json.loads(Path(src).read_text())
        if "runtime" in record:
            assert isinstance(record.get("step"), str) and record["step"]
        records.append((Path(dst), record))
        real_replace(src, dst)

    monkeypatch.setattr("orchestrator.protocol.os.replace", inspect)
    return records


@pytest.mark.parametrize("raw,review,expected", [
    (raw, review, expected)
    for raw in (None, "", "unknown boundary")
    for review, expected in ((None, "planned:1"), (True, "plan_reviewed"), (False, "planning:2"))
] + [
    ("plan_reviewed", None, "planned:1"),
    ("plan_review_failed:2", True, "plan_reviewed"),
    ("review_failed:1", False, "planning:2"),
    ("plan_reviewed", True, "plan_reviewed"),
    ("plan_review_failed:01", False, "planning:2"),
])
def test_legacy_inference_and_stale_boundaries_normalize_atomically_before_calls(flow, replacements, raw, review, expected):
    f = flow(named=True)
    record = {"planner": " saved planner ", "implementer": "unused impl", "elapsed": "007",
              "plan-reviewer-1": "audit", "optional": {"nested": [None, {"ok": True}]}}
    if raw is not None:
        record["step"] = raw
    _seed(f, record)
    if review is not None:
        _review(f, passed=review)

    def inspect(call):
        data = _read_sessions(f.plan)
        assert data == {**record, "runtime": role_runtimes("claude"), "step": expected, "bases": _bases(f)}
        if expected.startswith("planning:"):
            _assert_planner_assignment(call, f)
            assert call.session_id == record["planner"]
        elif expected.startswith("planned:"):
            assert call.role is AgentRole.PLAN_REVIEWER and call.session_id is None
        else:
            assert call.role is AgentRole.IMPLEMENTER and call.session_id == record["implementer"]
        raise RuntimeError("observed normalization")

    with pytest.raises(RuntimeError, match="observed normalization"):
        _run(f, FakeAgentBackend(on_call=inspect), phase="competing phase")
    records = [data for _, data in replacements]
    retained = raw == "plan_review_failed:01"
    assert records[0] == {**record, "runtime": role_runtimes("claude"), "step": raw if retained else expected, "bases": _bases(f)}
    assert records[-1]["step"] == expected
    assert all(data["optional"] == record["optional"] and data["elapsed"] == "007" for data in records)


@pytest.mark.parametrize("passed,role", [(True, AgentRole.IMPLEMENTER), (False, AgentRole.PLANNER)])
def test_resume_reads_a_non_ascii_plan_review_as_written(flow, monkeypatch, passed, role):
    """A resume signal read of a non-ASCII plan review decides the boundary under a default
    text encoding that is not UTF-8: a passing review resumes at the implementer with the
    plan's exact text in its message, a failing one revises the plan carrying the review's
    exact text."""
    f = flow()
    _seed(f, {"runtime": "claude", "step": "plan_reviewed", "planner": "saved", "implementer": "impl-saved"},
          markdown=False)
    _write_artifact(f.plan, "# План: работа ✓\n\n## Test Command\n`true`\n")
    review_text = "Проблемы — не хватает шага."
    if passed:
        review_text += "\n\nPLAN_REVIEW_PASS\n"
    _write_artifact(f.prd / f"1-{f.task.slug}-plan-review-1.md", review_text)

    def inspect(call):
        assert call.role is role
        if passed:
            assert call.session_id == "impl-saved"
            assert "## Plan\n\n# План: работа ✓" in call.prompt
        else:
            assert "## Plan review\n\nПроблемы — не хватает шага." in call.prompt
        raise RuntimeError("observed first role")

    monkeypatch.setattr(io, "text_encoding", lambda enc, *a, **k: "latin-1" if enc is None else enc)
    with pytest.raises(RuntimeError, match="observed first role"):
        _run(f, FakeAgentBackend(on_call=inspect))


@pytest.mark.parametrize("runtime", ["claude"])
@pytest.mark.parametrize("saved_planner,phase,expected", [
    ("  opaque planner\n", "phase", "  opaque planner\n"),
    (None, "phase", "phase"), (None, None, None),
])
@pytest.mark.parametrize("saved_impl", [None, " opaque implementer "])
def test_matching_owner_restores_only_continuing_ids_by_presence(flow, runtime, saved_planner, phase, expected, saved_impl):
    f = flow(runtime=runtime)
    record = {"runtime": runtime, "step": "review_failed:1", "plan-reviewer-1": "audit-only",
              "optional": {"nested": [True, None]}, "elapsed": "7"}
    if saved_planner is not None:
        record["planner"] = saved_planner
    if saved_impl is not None:
        record["implementer"] = saved_impl
    _seed(f, record)
    _review(f)
    (f.output / f"{f.plan.stem}-review-1.md").write_text("findings")
    backend = _backend(f)
    _run(f, backend, phase=phase)
    impl, review = backend.calls
    assert impl.role is AgentRole.IMPLEMENTER and impl.session_id == saved_impl
    assert review.role is AgentRole.CODE_REVIEWER and review.session_id is None
    assert all(call.session_id != "audit-only" for call in backend.calls)
    updated = _read_sessions(f.plan)
    assert updated["plan-reviewer-1"] == "audit-only"
    assert updated["optional"] == record["optional"]
    assert int(updated["elapsed"]) >= 7


@pytest.mark.parametrize("runtime,owner", [("codex", "claude"), ("codex", None)])
def test_owner_mismatch_precedes_restore_and_artifact_fallback(flow, runtime, owner):
    f = flow(runtime=runtime)
    record = {"step": "planned:1", "planner": "saved"}
    if owner is not None:
        record["runtime"] = owner
    _seed(f, record)
    _review(f)
    backend = _backend(f)
    before = _snapshot(f)
    with pytest.raises(HaltError, match="runtime does not match") as caught:
        _run(f, backend, phase="phase")
    lines = str(caught.value).splitlines()
    recorded = owner if owner is not None else "claude"
    assert lines[1] == str(f.plan.with_suffix(".json"))
    assert lines[2:] == [
        f"Role: {role}; recorded: {{'runtime': '{recorded}'}}; selected: {{'runtime': '{runtime}'}}"
        for role in ("planner", "plan_reviewer", "implementer", "code_reviewer")
    ]
    assert backend.calls == []
    assert _snapshot(f) == before


def test_an_instance_mismatch_halts_naming_the_role(flow):
    """A role that would continue an identity under another Hermes instance halts
    before any call, the message naming the role and both instances."""
    f = flow()
    f.config.roles = {"planner": {"runtime": "hermes", "instance": "this-one"}}
    _seed(f, {"runtime": {"planner": {"runtime": "hermes", "instance": "other-one"}},
              "step": "planned:1", "planner": "saved"})
    _review(f)
    backend = _backend(f)
    before = _snapshot(f)

    with pytest.raises(HaltError, match="runtime does not match") as caught:
        _run(f, backend)

    message = str(caught.value)
    assert "Role: planner" in message
    assert "'instance': 'other-one'" in message and "'instance': 'this-one'" in message
    assert backend.calls == []
    assert _snapshot(f) == before


@pytest.mark.parametrize("value", [None, "", "script", "SCENARIO"])
def test_another_value_of_engine_is_refused_as_an_invalid_field(tmp_path, value):
    plan = tmp_path / "01-task.md"
    plan.with_suffix(".json").write_text(json.dumps({"engine": value}), encoding="utf-8")

    with pytest.raises(HaltError) as halt:
        _read_sessions(plan)

    lines = str(halt.value).splitlines()
    assert lines[0] == "Sidecar has an invalid field value"
    assert lines[-1] == f"engine: {value!r}"


@pytest.mark.parametrize("key,value", INVALID_FIELDS)
def test_malformed_active_state_cannot_call_backend_or_rewrite(flow, key, value):
    f = flow()
    _seed(f, {"runtime": "claude", "step": "planned:1", key: value})
    _review(f)
    backend = _backend(f)
    before = _snapshot(f)
    with pytest.raises(HaltError):
        _run(f, backend, phase="phase-cannot-hide-invalid-planner")
    assert backend.calls == []
    assert _snapshot(f) == before


@pytest.mark.parametrize("runtime", ["claude"])
@pytest.mark.parametrize("owner", [None, "claude", "codex"])
def test_json_only_done_history_is_excluded_and_next_call_uses_fresh_group(flow, runtime, owner):
    f = flow(runtime=runtime)
    data = {"step": "done", "planner": "closed-identity"}
    if owner is not None:
        data["runtime"] = owner
    _seed(f, data, markdown=False)
    original = f.plan.with_suffix(".json").read_bytes()
    backend = _backend(f)
    _run(f, backend)
    first = backend.calls[0]
    assert first.session_id is None
    assert f.plan.with_name(f"02-{f.task.slug}.md").exists()
    assert f.plan.with_suffix(".json").read_bytes() == original


@pytest.mark.parametrize("runtime", ["claude"])
@pytest.mark.parametrize("owner", [None, "claude", "codex"])
def test_json_only_escalation_stops_without_restoring_ids(flow, runtime, owner):
    f = flow(runtime=runtime)
    data = {"step": "escalated", "planner": "saved", "escalation": "decision needed"}
    if owner is not None:
        data["runtime"] = owner
    _seed(f, data, markdown=False)
    before = _snapshot(f)
    backend = _backend(f)
    with pytest.raises(EscalationError, match="decision needed"):
        _run(f, backend, phase="phase")
    assert backend.calls == []
    assert _snapshot(f) == before


@pytest.mark.parametrize("json_only", [False, True])
def test_unfinished_numeric_collision_stops_flow_without_modifying_evidence(flow, json_only):
    f = flow()
    _seed(f, {"runtime": "claude", "step": "planning:1"}, markdown=not json_only)
    duplicate = f.plan.with_name(f"01-{f.task.slug}.md")
    duplicate.write_text("# Another unfinished group")
    backend = _backend(f)
    before = _snapshot(f)
    with pytest.raises(HaltError, match="ambiguous"):
        _run(f, backend)
    assert backend.calls == []
    assert _snapshot(f) == before


@pytest.mark.parametrize("runtime", ["claude"])
@pytest.mark.parametrize("named,test_mode", [(False, False), (True, True)])
@pytest.mark.parametrize("start,phase", [("fresh", " phase only on first invocation "),
                                        ("resumed", "competing phase")])


@pytest.mark.parametrize("plausible", [False, True])
def test_failed_planning_restarts_exact_group_round_and_known_incoming_identity(
    flow, monkeypatch, replacements, runtime, named, test_mode, start, phase, plausible,
):
    f = flow(runtime=runtime, named=named, test_mode=test_mode, prefix="1" if start == "resumed" else "01")
    data = {}
    round_number = 1
    incoming = phase
    if start == "resumed":
        round_number = 2
        incoming = " saved task identity "
        data = {"runtime": runtime, "step": "plan_review_failed:1", "planner": incoming,
                "implementer": "saved impl", "plan-reviewer-1": "old audit", "elapsed": "017",
                "optional": {"nested": [None, {"number": 3}]}}
        _seed(f, data)
        _review(f, passed=False)
    effects = []
    real_mark_done = landing.mark_done
    def observe_done(*args):
        effects.append("done")
        real_mark_done(*args)
    monkeypatch.setattr(landing, "mark_done", observe_done)
    monkeypatch.setattr(landing, "commit_task", lambda *args: effects.append("commit"))
    seen = []

    def fail(call):
        _assert_planner_assignment(call, f)
        assert call.session_id == incoming
        disk = _read_sessions(f.plan)
        expected = {**data, "runtime": role_runtimes(runtime), "step": f"planning:{round_number}", "bases": _bases(f)}
        if incoming is not None:
            expected["planner"] = incoming
        assert disk == expected
        seen.append(disk)
        assert ("## Plan review" in call.prompt) is (start == "resumed")
        if plausible:
            f.plan.write_text("# A plausible plan produced before the invocation fails\n")
        raise RuntimeError("planning did not return")

    failed_backend = FakeAgentBackend(on_call=fail)
    with pytest.raises(RuntimeError, match="planning did not return"):
        _run(f, failed_backend, phase=phase)
    assert effects == []
    assert len(failed_backend.calls) == 1
    assert not parse_roadmap(f.roadmap).tasks[0].done
    assert _read_sessions(f.plan) == seen[0]
    if start == "fresh" and not plausible:
        assert not f.plan.exists()
    assert next_number(f.plan.parent) == 2
    failed_bytes = f.plan.with_suffix(".json").read_bytes()
    replay = _backend(f)
    delegate = replay.on_call

    def inspect_replay(call):
        if len(replay.calls) == 1:
            _assert_planner_assignment(call, f)
            assert call.session_id == incoming
            assert _read_sessions(f.plan) == seen[0]
            assert ("## Plan review" in call.prompt) is (start == "resumed")
        elif call.role is AgentRole.PLAN_REVIEWER:
            assert call.session_id is None
            assert _read_sessions(f.plan)["step"] == f"planned:{round_number}"
            assert _read_sessions(f.plan)["planner"] == "planner-sid-1"
        return delegate(call)

    replay.on_call = inspect_replay
    _run(f, replay)
    assert (f.prd / f"{f.plan.stem}-plan-review-{round_number}.md").read_text() == "PLAN_REVIEW_PASS"
    assert effects == ["done", "commit"]
    assert parse_roadmap(f.roadmap).tasks[0].done
    assert f.plan.with_suffix(".json").read_bytes() != failed_bytes
    assert not f.plan.with_name(f"02-{f.task.slug}.json").exists()
    final = _read_sessions(f.plan)
    assert final["step"] == "done"
    assert final["planner"] == "planner-sid-1"
    assert ("code-reviewer" in final) is (not test_mode)
    if data:
        assert final["optional"] == data["optional"]
        assert final["plan-reviewer-1"] == data["plan-reviewer-1"]
        assert int(final["elapsed"]) >= 17
    pending_writes = [record for _, record in replacements if str(record.get("step", "")).startswith("planning:")]
    assert pending_writes[0]["step"] == f"planning:{round_number}"


def test_plan_review_budget_zero_flows_planner_to_implementer_without_review(flow):
    """With the plan-review budget at 0 the flow implements the plan with no review round and no plan-review file."""
    f = flow(prefix="01")
    f.config.plan_review_iterations = 0
    backend = _backend(f)

    _run(f, backend)

    assert [call.role for call in backend.calls] == [
        AgentRole.PLANNER, AgentRole.IMPLEMENTER, AgentRole.CODE_REVIEWER,
    ]
    assert list(f.prd.glob("*-plan-review-*.md")) == []
    assert _read_sessions(f.plan)["step"] == "done"


# ---------------------------------------------------------------------------
# Planning off: the spec is the plan, the record passes planning:1 -> planned:1
# ---------------------------------------------------------------------------

_PLANNING_OFF_SPEC = "# The task's spec\n\nBuild it — über plain, trailing newline\n"
_PLANNING_OFF_ROLES = (AgentRole.IMPLEMENTER, AgentRole.CODE_REVIEWER)


def _planning_off_flow(flow, *, description=None, spec_text=_PLANNING_OFF_SPEC):
    """A flow whose mode and configuration are wired as the implement loop wires
    them under planning false, over a task whose description carries the tag."""
    f = flow(prefix="01")
    if spec_text is not None:
        spec = f.project / ".ai-factory" / "specs" / "01-thing.md"
        spec.parent.mkdir(parents=True, exist_ok=True)
        spec.write_text(spec_text, encoding="utf-8")
    if description is None:
        description = "Do the work. Spec: `.ai-factory/specs/01-thing.md`."
    f.roadmap.write_text(f"# Work\n\n- [ ] **Runtime task** — {description}\n")
    task = parse_roadmap(f.roadmap).tasks[0]
    mode = f.mode._replace(
        make_planner=lambda project_dir, backend, prompt_name: SpecLayer(project_dir),
        roles=_PLANNING_OFF_ROLES,
    )
    config = dataclasses.replace(f.config, planning=False, plan_review_iterations=0)
    return SimpleNamespace(project=f.project, task=task, mode=mode, roadmap=f.roadmap,
                           plan=f.plan, prd=f.prd, output=f.output, config=config)


def test_a_fresh_task_under_planning_off_lays_the_spec_and_calls_two_roles(flow):
    """planning:1 and planned:1 are recorded, the spec is laid at the plan's path, no
    planner and no plan reviewer is called, no plan-review file exists, implementation
    starts at iteration 1 and no phase identity carries."""
    f = _planning_off_flow(flow)
    backend = _backend(f)
    records = []
    real_replace = os.replace

    def inspect(src, dst):
        records.append(json.loads(Path(src).read_text()))
        real_replace(src, dst)

    f.plan.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch_replace = pytest.MonkeyPatch()
    monkeypatch_replace.setattr("orchestrator.protocol.os.replace", inspect)
    try:
        result = _run(f, backend)
    finally:
        monkeypatch_replace.undo()

    assert result is None
    assert [call.role for call in backend.calls] == [AgentRole.IMPLEMENTER, AgentRole.CODE_REVIEWER]
    assert f.plan.read_bytes() == f"# Plan: Runtime task\n\n{_PLANNING_OFF_SPEC}".encode("utf-8")
    assert (f.output / f"{f.plan.stem}-review-1.md").exists()  # the reviewer's artifact
    assert list(f.prd.iterdir()) == []  # no plan-review file is written
    steps = [record["step"] for record in records if "step" in record]
    assert steps[:2] == ["planning:1", "planned:1"]
    final = _read_sessions(f.plan)
    assert final["step"] == "done"
    assert final["runtime"] == role_runtimes("claude", {}, _PLANNING_OFF_ROLES)
    assert "planner" not in final  # the laying holds no session


def test_a_crash_between_the_laying_and_the_record_repeats_the_laying(flow):
    """A record still at planning:1 lays the spec again, to the same bytes."""
    f = _planning_off_flow(flow)
    f.plan.parent.mkdir(parents=True, exist_ok=True)
    f.plan.write_text("stale bytes from the interrupted round")
    f.plan.with_suffix(".json").write_text(json.dumps({
        "runtime": role_runtimes("claude", {}, _PLANNING_OFF_ROLES),
        "step": "planning:1",
    }))
    backend = _backend(f)

    _run(f, backend)

    assert f.plan.read_bytes() == f"# Plan: Runtime task\n\n{_PLANNING_OFF_SPEC}".encode("utf-8")
    assert [call.role for call in backend.calls] == [AgentRole.IMPLEMENTER, AgentRole.CODE_REVIEWER]
    assert _read_sessions(f.plan)["step"] == "done"


# ---------------------------------------------------------------------------
# The task's base in each repository, recorded at the task's start
# ---------------------------------------------------------------------------


def test_a_start_records_the_task_s_base_before_any_role(flow):
    """A task begun afresh writes each repository's commit into `bases` with
    the record's first write of runtime, before any role is called, in the
    tree's order — the project's repository first."""
    f = flow()
    _seed(f, None)

    def inspect(call):
        assert _read_sessions(f.plan)["bases"] == _bases(f)
        raise RuntimeError("observed first role")

    with pytest.raises(RuntimeError, match="observed first role"):
        _run(f, FakeAgentBackend(on_call=inspect))


def test_a_resume_keeps_the_recorded_bases_whatever_the_head_now_is(flow, monkeypatch):
    """A record that already holds bases keeps them through the run, however
    far the repository's HEAD has moved since the task began, and the
    iteration's commit parents on the recorded base."""
    f = flow()
    recorded = _bases(f)
    _seed(f, {"runtime": "claude", "step": "implemented:1", "bases": recorded})
    _review(f)
    (f.project / "a-late-commit.txt").write_text("another actor's work\n")
    subprocess.run(["git", "add", "a-late-commit.txt"], cwd=str(f.project), check=True, capture_output=True)
    subprocess.run(["git", "-c", "user.email=other@example.com", "-c", "user.name=Other",
                    "commit", "-q", "-m", "another actor's commit"], cwd=str(f.project), check=True, capture_output=True)
    assert subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(f.project),
                          capture_output=True, text=True).stdout.strip() != recorded[0]

    observed = {}

    def inspect(call):
        observed["bases"] = _read_sessions(f.plan).get("bases")
        observed["iteration_parent"] = subprocess.run(
            ["git", "rev-list", "--parents", "-n", "1", "refs/orchestrator-iteration/1-runtime-task"],
            cwd=str(f.project), capture_output=True, text=True,
        ).stdout.split()[1:]
        raise RuntimeError("observed verify")

    with pytest.raises(RuntimeError, match="observed verify"):
        _run(f, FakeAgentBackend(on_call=inspect))
    assert observed["bases"] == recorded  # whatever the HEAD now is
    assert observed["iteration_parent"] == recorded  # the commit's parent is the recorded base
