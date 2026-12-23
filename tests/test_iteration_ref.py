"""The iteration's state as a commit on the run's ref, against real git."""

import json

import pytest

from orchestrator import landing as landing_module
from orchestrator import pipeline as pipeline_module
from orchestrator.errors import PipelineStopError
from orchestrator.iteration_ref import (
    make_iteration_commit,
    ref_name_of,
    remove_iteration_refs,
)
from orchestrator.pipeline import IMPLEMENT_MODE
from orchestrator.ports import Repository
from orchestrator.repositories import commit_task, find_run_tree
from tests.conftest import git_in
from tests.fakes import FakeAgentBackend, common_settings, orchestrator_config


def _repo(tmp_path):
    """A project repository at a base commit: tracked work, a tracked file that
    .gitignore matches, and a plan under .ai-factory."""
    project = tmp_path / "project"
    project.mkdir()
    (project / "tracked.txt").write_text("base\n")
    (project / "ignored-tracked.txt").write_text("tracked though ignored\n")
    (project / ".gitignore").write_text("*.log\nignored-tracked.txt\n")
    factory = project / ".ai-factory"
    (factory / "plans").mkdir(parents=True)
    (factory / "plans" / "01-slug.md").write_text("# Plan\n")
    git_in(project, "init", "-q", "-b", "main", ".")
    git_in(project, "config", "user.email", "test@example.com")
    git_in(project, "config", "user.name", "Test")
    git_in(project, "add", "tracked.txt", ".gitignore", ".ai-factory/")
    git_in(project, "add", "-f", "ignored-tracked.txt")  # tracked from the start, though ignored after
    git_in(project, "commit", "-q", "-m", "the base")
    base = git_in(project, "rev-parse", "HEAD").strip()
    origin = project.parent / f"{project.name}-origin.git"
    git_in(project.parent, "init", "--bare", "-b", "main", str(origin))
    git_in(project, "remote", "add", "origin", str(origin))
    git_in(project, "push", "-q", "origin", "HEAD:refs/heads/main")
    return project, base, origin


def _tree(project):
    """The run's tree where the project's repository is the only one."""
    return (Repository(directory=project, folder=None),)


def _repository(project):
    """The project's repository of the run's tree."""
    return Repository(directory=project, folder=None)


def _paths_of(project, commit):
    tree = git_in(project, "rev-parse", f"{commit}^{{tree}}").strip()
    listed = git_in(project, "ls-tree", "-r", "--name-only", "-z", tree)
    return {path for path in listed.split("\0") if path}


def _parents_of(project, commit):
    return git_in(project, "rev-list", "--parents", "-n", "1", commit).split()


def test_the_commit_s_parent_is_the_base_and_its_tree_holds_what_the_add_stages(tmp_path):
    project, base, origin = _repo(tmp_path)
    git_in(project, "rm", "-q", "tracked.txt")  # a deletion the add stages
    (project / "new.txt").write_text("an untracked file until the add\n")
    (project / "scratch.log").write_text("untracked and ignored, never staged\n")
    (project / ".ai-factory" / "plans" / "01-slug.json").write_text("{}")
    git_in(project, "add", "-A")

    state = make_iteration_commit(_repository(project), "01-slug", 1, base)

    assert state.base == base
    assert state.ref == "refs/orchestrator-iteration/01-slug"
    assert state.commit
    assert _parents_of(project, state.commit) == [state.commit, base]
    paths = _paths_of(project, state.commit)
    assert "new.txt" in paths  # the untracked file the add staged
    assert "ignored-tracked.txt" in paths  # tracked, though .gitignore matches it
    assert ".ai-factory/plans/01-slug.md" in paths  # the run's artifacts are held beside the code
    assert ".ai-factory/plans/01-slug.json" in paths
    assert "tracked.txt" not in paths  # the deletion the add staged
    assert "scratch.log" not in paths  # untracked and ignored, never staged
    assert git_in(project, "rev-parse", "HEAD").strip() == base  # HEAD does not move


def test_a_second_iteration_moves_the_ref_to_a_commit_whose_parent_is_still_the_base(tmp_path):
    project, base, origin = _repo(tmp_path)
    (project / "first.txt").write_text("one\n")
    git_in(project, "add", "-A")
    first = make_iteration_commit(_repository(project), "01-slug", 1, base)

    (project / "second.txt").write_text("two\n")
    git_in(project, "add", "-A")
    second = make_iteration_commit(_repository(project), "01-slug", 2, base)

    assert second.commit != first.commit
    assert _parents_of(project, second.commit) == [second.commit, base]
    assert git_in(project, "rev-parse", "refs/orchestrator-iteration/01-slug").strip() == second.commit
    paths = _paths_of(project, second.commit)
    assert "first.txt" in paths and "second.txt" in paths  # each holds the whole state since the base


def test_a_named_roadmap_s_plan_carries_its_segment_in_the_ref(tmp_path):
    project, base, origin = _repo(tmp_path)
    (project / ".ai-factory" / "plans" / "john-doe").mkdir()
    plan = project / ".ai-factory" / "plans" / "john-doe" / "01-slug.md"
    plan.write_text("# Plan\n")
    (project / "work.txt").write_text("work\n")
    git_in(project, "add", "-A")

    state = make_iteration_commit(_repository(project), ref_name_of(project, plan), 1, base)

    assert state.ref == "refs/orchestrator-iteration/john-doe/01-slug"
    assert git_in(project, "rev-parse", state.ref).strip() == state.commit


class _TaskStub:
    slug = "slug"
    title = "Some task"
    description = "Some description"
    line_number = 0


class _RecordingVerifier:
    """Records verify calls and passes."""

    def __init__(self):
        self.calls = []

    def verify(self, plan_path, out_path, prev_out_path, implementer_answer_path, iteration_states):
        self.calls.append(("verify", plan_path, out_path, prev_out_path, implementer_answer_path, iteration_states))
        return True


def _flow_at_implemented(tmp_path, monkeypatch):
    """A project resumed at implemented:1, with the flow's side effects neutralized."""
    project, base, origin = _repo(tmp_path)
    monkeypatch.setattr(landing_module, "mark_done", lambda *a, **k: None)
    monkeypatch.setattr(landing_module, "commit_task", lambda *a, **k: None)
    monkeypatch.setattr(pipeline_module, "report", lambda *a, **k: None)
    plan = project / ".ai-factory" / "plans" / "01-slug.md"
    plan.with_suffix(".json").write_text(json.dumps({"runtime": "claude", "step": "implemented:1"}))
    (project / ".ai-factory" / "plan-reviews").mkdir()
    (project / ".ai-factory" / "plan-reviews" / "01-slug-plan-review-1.md").write_text("PLAN_REVIEW_PASS")
    (project / ".ai-factory" / "reviews").mkdir()
    config = orchestrator_config(max_iterations=3, enable_phase_sessions=False)
    return project, plan, config, base


def test_a_resume_at_implemented_makes_the_commit_and_passes_the_state_to_verify(tmp_path, monkeypatch):
    project, plan, config, base = _flow_at_implemented(tmp_path, monkeypatch)
    verifier = _RecordingVerifier()
    mode = IMPLEMENT_MODE._replace(verify=IMPLEMENT_MODE.verify._replace(make_verifier=lambda reviewer, project_dir: verifier))

    pipeline_module.process_task(
        project, _TaskStub(), 1, config, mode,
        backend=FakeAgentBackend(), alerts=common_settings(), tree=_tree(project),
    )

    (kind, *call) = verifier.calls[-1]
    assert kind == "verify"
    states = call[-1]
    assert isinstance(states, tuple)
    state, = states  # the tree is one repository: the tuple holds its state alone
    assert state.base == base
    assert state.ref == "refs/orchestrator-iteration/01-slug"
    assert _parents_of(project, state.commit) == [state.commit, base]
    # The task ended, so the ref is gone from the clone.
    listed = git_in(project, "for-each-ref", "--format=%(refname)", "refs/orchestrator-iteration/")
    assert listed.split() == []


# ---------------------------------------------------------------------------
# The ref is removed when the task ends
# ---------------------------------------------------------------------------


def test_the_removal_takes_the_task_s_iteration_ref(tmp_path, capsys):
    project, base, origin = _repo(tmp_path)
    (project / "work.txt").write_text("work\n")
    git_in(project, "add", "-A")
    state = make_iteration_commit(_repository(project), "01-slug", 1, base)
    listed = git_in(project, "for-each-ref", "--format=%(refname)", "refs/orchestrator-iteration/")
    assert listed.split() == [state.ref]

    remove_iteration_refs(project, _tree(project), project / ".ai-factory" / "plans" / "01-slug.md")

    listed = git_in(project, "for-each-ref", "--format=%(refname)", "refs/orchestrator-iteration/")
    assert listed.split() == []
    assert capsys.readouterr().out == ""  # nothing failed, no line


def test_a_task_that_stops_before_it_ends_leaves_its_refs(tmp_path, monkeypatch):
    project, plan, config, base = _flow_at_implemented(tmp_path, monkeypatch)

    class _FailingVerifier:
        def verify(self, plan_path, out_path, prev_out_path, implementer_answer_path, iteration_states):
            out_path.write_text("The work failed the review.")
            return False

    mode = IMPLEMENT_MODE._replace(
        verify=IMPLEMENT_MODE.verify._replace(make_verifier=lambda reviewer, project_dir: _FailingVerifier()),
    )
    config = orchestrator_config(max_iterations=1, plan_review_iterations=1, enable_phase_sessions=False)

    with pytest.raises(PipelineStopError):
        pipeline_module.process_task(
            project, _TaskStub(), 1, config, mode,
            backend=FakeAgentBackend(), alerts=common_settings(), tree=_tree(project),
        )

    listed = git_in(project, "for-each-ref", "--format=%(refname)", "refs/orchestrator-iteration/")
    assert listed.split() == ["refs/orchestrator-iteration/01-slug"]  # the local ref stays


# ---------------------------------------------------------------------------
# The run's own git calls run through the scrubbed runner
# ---------------------------------------------------------------------------


def _linked_project(tmp_path):
    """A project whose `.ai-factory` is a link into another repository that
    holds a second project's folder beside it: the run's tree is both."""
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "README.md").write_text("shared\n")
    git_in(shared, "init", "-q", "-b", "main", ".")
    git_in(shared, "config", "user.email", "shared@example.com")
    git_in(shared, "config", "user.name", "Shared")
    (shared / "ai" / "p1" / "plans").mkdir(parents=True)
    (shared / "ai" / "p1" / "plans" / "01-slug.md").write_text("# Plan\n")
    (shared / "ai" / "p1" / "notes.md").write_text("a folder file an attempt deletes\n")
    (shared / "ai" / "p2").mkdir(parents=True)
    git_in(shared, "add", "-A")
    git_in(shared, "commit", "-q", "-m", "the shared base")
    shared_base = git_in(shared, "rev-parse", "HEAD").strip()
    shared_origin = shared.parent / "shared-origin.git"
    git_in(shared.parent, "init", "--bare", "-b", "main", str(shared_origin))
    git_in(shared, "remote", "add", "origin", str(shared_origin))
    git_in(shared, "push", "-q", "origin", "HEAD:refs/heads/main")

    project = tmp_path / "project"
    project.mkdir()
    (project / "code.txt").write_text("base\n")
    project.joinpath(".ai-factory").symlink_to(shared / "ai" / "p1")
    git_in(project, "init", "-q", "-b", "main", ".")
    git_in(project, "config", "user.email", "test@example.com")
    git_in(project, "config", "user.name", "Test")
    git_in(project, "add", "-A")
    git_in(project, "commit", "-q", "-m", "the base")
    origin = project.parent / "project-origin.git"
    git_in(project.parent, "init", "--bare", "-b", "main", str(origin))
    git_in(project, "remote", "add", "origin", str(origin))
    git_in(project, "push", "-q", "origin", "HEAD:refs/heads/main")
    return project, shared, shared_base, shared_origin


def test_a_foreign_staged_change_outside_the_folder_stays_out_of_the_commit_and_stays_staged(tmp_path, capsys):
    """The other repository's index is shared with the other projects it
    holds: with another head's `ai/p2/y` staged and the folder holding the
    task's own artifact, the task's commit takes the folder alone, the
    foreign change stays staged, and both repositories commit and push, the
    project's first."""
    project, shared, _base, shared_origin = _linked_project(tmp_path)
    (project / "work.txt").write_text("work\n")
    (shared / "ai" / "p2" / "y").write_text("another head's change\n")
    git_in(shared, "add", "ai/p2/y")  # staged by another head, outside the folder
    (project / ".ai-factory" / "plans" / "01-slug.json").write_text("{}")  # the task's artifact, inside the folder

    commit_task(find_run_tree(project), "The task's title")

    assert capsys.readouterr().out.splitlines() == [">>> COMMITTED: The task's title"] * 2
    assert git_in(project, "log", "-1", "--format=%s").strip() == "The task's title"
    assert git_in(shared, "log", "-1", "--format=%s").strip() == "The task's title"
    paths = _paths_of(shared, git_in(shared, "rev-parse", "HEAD").strip())
    assert "ai/p1/plans/01-slug.json" in paths  # the folder's change is the task's commit
    assert "ai/p2/y" not in paths  # the foreign staged change is not
    assert "A  ai/p2/y" in git_in(shared, "status", "--porcelain").splitlines()  # it stays staged, untouched
    assert git_in(shared, "rev-parse", "HEAD").strip() in git_in(shared, "ls-remote", str(shared_origin), "refs/heads/main")


def test_the_flow_makes_and_removes_the_iteration_s_state_in_each_repository(tmp_path, monkeypatch):
    """A run whose tree is two repositories: the verify loop stages and commits
    the iteration's state in each, the verifier reads the states of both — the
    project's first, the other's after — and the task's end removes the ref in
    each — the other repository's name carrying the folder, its commit holding
    the folder's state alone."""
    project, shared, _shared_base, _shared_origin = _linked_project(tmp_path)
    factory = project / ".ai-factory"
    (factory / "plans" / "01-slug.json").write_text(json.dumps({"runtime": "claude", "step": "implemented:1"}))
    (factory / "plan-reviews").mkdir()
    (factory / "plan-reviews" / "01-slug-plan-review-1.md").write_text("PLAN_REVIEW_PASS")
    (factory / "reviews").mkdir()
    (shared / "ai" / "p2" / "y").write_text("another head's change\n")
    git_in(shared, "add", "ai/p2/y")  # staged by another head, outside the folder

    monkeypatch.setattr(landing_module, "mark_done", lambda *a, **k: None)
    monkeypatch.setattr(landing_module, "commit_task", lambda *a, **k: None)
    monkeypatch.setattr(pipeline_module, "report", lambda *a, **k: None)

    class _CapturingVerifier:
        def __init__(self):
            self.states = []
            self.other_commit = ""

        def verify(self, plan_path, out_path, prev_out_path, implementer_answer_path, iteration_states):
            self.states.append(iteration_states)
            self.other_commit = git_in(shared, "rev-parse", "refs/orchestrator-iteration/ai/p1/01-slug").strip()
            return True

    verifier = _CapturingVerifier()
    mode = IMPLEMENT_MODE._replace(
        verify=IMPLEMENT_MODE.verify._replace(make_verifier=lambda reviewer, project_dir: verifier),
    )
    config = orchestrator_config(max_iterations=3, enable_phase_sessions=False)

    pipeline_module.process_task(
        project, _TaskStub(), 1, config, mode,
        backend=FakeAgentBackend(), alerts=common_settings(), tree=find_run_tree(project),
    )

    states = verifier.states[-1]
    assert [s.repository.folder for s in states] == [None, "ai/p1/"]  # each repository's state, the project's first
    assert states[0].ref == "refs/orchestrator-iteration/01-slug"
    assert states[1].ref == "refs/orchestrator-iteration/ai/p1/01-slug"
    assert _paths_of(shared, verifier.other_commit) == {
        "README.md", "ai/p1/notes.md", "ai/p1/plans/01-slug.md", "ai/p1/plans/01-slug.json",
        "ai/p1/plan-reviews/01-slug-plan-review-1.md",
    }  # the folder's staged state alone; ai/p2/y never enters
    assert "A  ai/p2/y" in git_in(shared, "status", "--porcelain").splitlines()  # it stays staged
    # The task ended: each repository's iteration ref is gone.
    assert git_in(project, "for-each-ref", "--format=%(refname)", "refs/orchestrator-iteration/").split() == []
    assert git_in(shared, "for-each-ref", "--format=%(refname)", "refs/orchestrator-iteration/").split() == []


def test_a_push_an_origin_refuses_prints_the_one_warning_and_raises_nothing(tmp_path, capsys):
    project, base, origin = _repo(tmp_path)
    hook = origin / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    (project / "work.txt").write_text("work\n")

    commit_task(_tree(project), "The task's title")

    lines = capsys.readouterr().out.splitlines()
    assert lines[-1] == ">>> WARNING: git push failed, continuing anyway."
    assert git_in(project, "rev-parse", "HEAD").strip() != base  # the commit stands


def test_a_branch_with_no_upstream_is_pushed_where_there_is_nothing_to_commit(tmp_path, capsys):
    project, base, origin = _repo(tmp_path)
    hook = origin / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    (project / "work.txt").write_text("work\n")
    commit_task(_tree(project), "The task's title")  # the commit stands, the push is refused
    assert git_in(project, "ls-remote", str(origin), "refs/heads/main").split()[0] == base

    hook.unlink()
    capsys.readouterr()
    commit_task(_tree(project), "The task's title")

    head = git_in(project, "rev-parse", "HEAD").strip()
    assert git_in(project, "ls-remote", str(origin), "refs/heads/main").split()[0] == head
    assert capsys.readouterr().out.splitlines() == [">>> Nothing to commit, skipping."]


def test_a_branch_ahead_of_its_upstream_is_pushed_where_there_is_nothing_to_commit(tmp_path, capsys):
    project, base, origin = _repo(tmp_path)
    (project / "first.txt").write_text("one\n")
    commit_task(_tree(project), "The first title")  # accepted, which sets the upstream
    first = git_in(project, "rev-parse", "HEAD").strip()
    assert git_in(project, "rev-parse", "@{u}").strip() == first

    hook = origin / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    (project / "second.txt").write_text("two\n")
    commit_task(_tree(project), "The second title")
    assert git_in(project, "ls-remote", str(origin), "refs/heads/main").split()[0] == first

    hook.unlink()
    capsys.readouterr()
    commit_task(_tree(project), "The second title")

    head = git_in(project, "rev-parse", "HEAD").strip()
    assert git_in(project, "ls-remote", str(origin), "refs/heads/main").split()[0] == head
    assert capsys.readouterr().out.splitlines() == [">>> Nothing to commit, skipping."]
