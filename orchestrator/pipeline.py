"""The flow: the per-task pipeline and the roadmap loop."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Callable

from foundation.alert_send import NotificationSettingsProtocol

from .agents import CodeReviewer, Implementer, Planner, PlanReviewer
from .artifact_layout import (
    PLAN_REVIEWS_DIRNAME,
    PLANS_DIRNAME,
    REVIEWS_DIRNAME,
    artifact_dir,
    implementer_answer_name,
    next_number,
    plan_name,
    plan_review_name,
    review_name,
    sidecar_path,
    task_call_prefixes,
)
from .config import _ALL_ROLES, OrchestratorConfig, role_runtimes
from .errors import EscalationError, PipelineStopError
from .exchange import remove_task
from .iteration_ref import share_iteration_state
from .landing import land_task
from .layout import _artifact_subdir
from .notify import Outcome, report
from .ports import AgentBackendProtocol, PlannerProtocol, Repository
from .roles import AgentRole
from .repositories import require_matching_bases, task_bases
from .protocol import _read_artifact, _read_sessions, _write_session, _write_sessions
from .resume import _attempt_budget, _check_attempt, _detect_step, _interpret_step, _validate_sidecar_step
from .roadmap import parse_roadmap
from .runtime import _run_elapsed
from . import state


def _run_summary() -> str:
    """What the script engine says of a run in an alert's last line."""
    return f"Ran for {_run_elapsed()} · {state.tasks_done} tasks done"


def _record_planning(plan_path: Path, runtimes: dict[str, dict[str, str]], attempt: int, session_id: str | None, bases: tuple[str, ...]) -> None:
    """Persist pending intent and the effective continuation before invoking planning."""
    updates = {"runtime": runtimes, "step": f"planning:{attempt}", "bases": list(bases)}
    if session_id is not None:
        updates["planner"] = session_id
    _write_sessions(plan_path, updates)


def process_task(project_dir: Path, task, task_index: int, config: OrchestratorConfig, phase_session_id: str | None = None, *, make_planner: Callable[[Path, AgentBackendProtocol], PlannerProtocol] = Planner, roles: tuple[AgentRole, ...] = _ALL_ROLES, backend: AgentBackendProtocol, tree: tuple[Repository, ...], alerts: NotificationSettingsProtocol) -> str | None:
    """Plan → implement → review loop for a single task."""
    max_iterations = config.max_iterations
    runtimes = role_runtimes(config.runtime, config.roles, roles)
    segment = _artifact_subdir(config.roadmap_path)
    plans_dir = artifact_dir(project_dir, PLANS_DIRNAME, segment)
    plan_reviews_dir = artifact_dir(project_dir, PLAN_REVIEWS_DIRNAME, segment)
    reviews_dir = artifact_dir(project_dir, REVIEWS_DIRNAME, segment)
    plans_dir.mkdir(parents=True, exist_ok=True)
    plan_reviews_dir.mkdir(parents=True, exist_ok=True)
    reviews_dir.mkdir(parents=True, exist_ok=True)

    roadmap_path = project_dir / ".ai-factory" / config.roadmap_path
    seq = f"{task_index:02d}"
    plan_path = plans_dir / plan_name(seq, task.slug)
    print(f"\n{'='*60}")
    print(f"TASK: {task.title}")
    print(f"{'='*60}")

    step, counter, plan_path = _detect_step(
        seq, task.slug, plan_path, plan_reviews_dir, reviews_dir,
        max_iterations=max_iterations, runtimes=runtimes,
        plan_review_iterations=config.plan_review_iterations, planning=config.planning,
    )
    seq = plan_path.stem.split("-", 1)[0]

    sessions = _read_sessions(plan_path)
    if not sessions:
        # A task started afresh never meets an earlier attempt's message,
        # marker or answer under the same plan stem; a resume keeps its files.
        remove_task(project_dir, plan_path, task_call_prefixes(plan_path.stem))
    elapsed_offset = int(sessions.get("elapsed", "0"))
    task_start = time.monotonic() - elapsed_offset

    if step != "plan":
        print(f">>> Resuming from step '{step}' (counter={counter})")

    if step == "escalated":
        raise EscalationError(sessions.get("escalation", "(no escalation detail recorded)"))

    _check_attempt(step, counter, *_attempt_budget(step, max_iterations, config.plan_review_iterations, config.planning))

    # The task's base in each repository: what the record holds, or the
    # commit each repository is at now where it holds none — a task begun
    # by an older run taking its base as a start does — written with the
    # record's first write below and through every iteration kept as it is.
    # One commit per repository of the tree, in its order: a record whose
    # count no longer matches the tree — a task whose `.ai-factory` link
    # changed beneath it among them — halts here, before any work is spent.
    recorded = sessions.get("bases")
    bases = tuple(recorded) if recorded is not None else task_bases(tree)
    require_matching_bases(bases, tree, sidecar_path(plan_path))

    raw_boundary = sessions.get("step", "")
    valid_boundary = _interpret_step(raw_boundary) is not None and _validate_sidecar_step(
        raw_boundary, seq, task.slug, plan_reviews_dir, reviews_dir,
    ) == raw_boundary
    boundary = raw_boundary if valid_boundary else {
        "plan": f"planning:{counter}",
        "plan_review": f"planned:{counter}",
        "implement": "plan_reviewed",
    }[step]
    # Inferred planning is adopted by the pending write immediately before its call.
    if ("runtime" not in sessions or boundary != raw_boundary) and not (step == "plan" and not valid_boundary):
        _write_sessions(plan_path, {"runtime": runtimes, "step": boundary, "bases": list(bases)})
    elif "runtime" in sessions and "bases" not in sessions:
        # A record this run found holding no bases: it takes them on its own
        # write, merged into the runtime it already holds. A record without
        # runtime never takes the bases alone here — the runtime write above
        # carries them, so this flow never writes a record with bases alone.
        _write_sessions(plan_path, {"bases": list(bases)})

    # Create agents
    planner = make_planner(project_dir, backend)
    code_reviewer = CodeReviewer(project_dir, backend)
    implementer = Implementer(project_dir, backend)

    planner.session_id = sessions["planner"] if "planner" in sessions else phase_session_id
    implementer.session_id = sessions.get("implementer")
    code_reviewer.session_id = sessions.get("code-reviewer")

    # Step 1: Plan
    if step == "plan":
        print("\n>>> PLANNING...")
        _record_planning(plan_path, runtimes, counter, planner.session_id, bases)
        if counter > 1:
            prev_plan_review = plan_reviews_dir / plan_review_name(seq, task.slug, counter - 1)
            planner.plan(task.title, task.description, plan_path, roadmap_path=roadmap_path, line_number=task.line_number, plan_review_path=prev_plan_review)
        else:
            planner.plan(task.title, task.description, plan_path, roadmap_path=roadmap_path, line_number=task.line_number)

        step = "plan_review"
        _write_session(plan_path, "step", f"planned:{counter}")
        _write_session(plan_path, "elapsed", str(int(time.monotonic() - task_start)))

    # Step 1.5: Iterative plan review
    if step in ("plan", "plan_review"):
        budget = config.plan_review_iterations
        for attempt in range(counter, budget + 1):
            print(f"\n>>> REVIEWING PLAN (attempt {attempt})...")
            plan_reviewer = PlanReviewer(project_dir, backend)
            plan_review_path = plan_reviews_dir / plan_review_name(seq, task.slug, attempt)
            plan_passed = plan_reviewer.review_plan(plan_path, plan_review_path, attempt)
            _write_session(plan_path, "elapsed", str(int(time.monotonic() - task_start)))

            if plan_passed:
                print(f">>> Plan review passed — see {plan_review_path}")
                _write_session(plan_path, "step", "plan_reviewed")
                break

            if attempt == budget:
                # The record stays at `planned:<N>`, so a resume makes this same
                # call again and would otherwise read the rejected answer.
                remove_task(project_dir, plan_path, task_call_prefixes(plan_path.stem))
                raise PipelineStopError(
                    f"Plan failed\n\n"
                    f"Last review: {plan_review_path}\n\n{_read_artifact(plan_review_path)}"
                )

            _check_attempt("plan", attempt + 1, *_attempt_budget("plan", max_iterations, config.plan_review_iterations, config.planning))
            print(">>> Plan has issues — revising plan...")
            _write_session(plan_path, "step", f"plan_review_failed:{attempt}")
            _record_planning(plan_path, runtimes, attempt + 1, planner.session_id, bases)
            planner.plan(
                task.title, task.description, plan_path,
                plan_review_path=plan_review_path,
                roadmap_path=roadmap_path, line_number=task.line_number,
            )
            _write_session(plan_path, "step", f"planned:{attempt + 1}")

    # Step 2-3: Implement → Review loop
    impl_start = counter if step in ("implement", "review") else 1
    for iteration in range(impl_start, max_iterations + 1):
        if step == "review" and iteration == counter:
            # Resuming mid-review: implementation already done, go straight to review
            pass
        else:
            print(f"\n>>> IMPLEMENTING (iteration {iteration})...")
            feedback_path = reviews_dir / review_name(seq, task.slug, iteration - 1) if iteration > 1 else None
            answer_path = reviews_dir / implementer_answer_name(seq, task.slug, iteration)
            implementer.implement(plan_path, answer_path, feedback_path=feedback_path, roadmap_path=roadmap_path, line_number=task.line_number)
            _write_session(plan_path, "step", f"implemented:{iteration}")
            _write_session(plan_path, "elapsed", str(int(time.monotonic() - task_start)))

        print(f"\n>>> REVIEWING (iteration {iteration})...")
        iteration_states = share_iteration_state(tree, plan_path, iteration, bases)
        review_path = reviews_dir / review_name(seq, task.slug, iteration)
        prev_review_path = None
        if iteration > 1:
            prev = reviews_dir / review_name(seq, task.slug, iteration - 1)
            if prev.exists():
                prev_review_path = prev
        implementer_answer = reviews_dir / implementer_answer_name(seq, task.slug, iteration)
        passed = code_reviewer.review(
            plan_path, review_path,
            prev_review_path=prev_review_path,
            implementer_answer_path=implementer_answer if implementer_answer.exists() else None,
            iteration_states=iteration_states,
        )
        _write_session(plan_path, "elapsed", str(int(time.monotonic() - task_start)))

        if passed:
            print(f">>> REVIEW PASSED — see {review_path}")
            break
        else:
            print(f">>> Review found issues — see {review_path}")
            _write_session(plan_path, "step", f"review_failed:{iteration}")
            if iteration == max_iterations:
                raise PipelineStopError(
                    f"Implement failed\n\nLast review: {review_path}\n\n{_read_artifact(review_path)}"
                )

    # Step 4: Mark done + commit
    elapsed = int(time.monotonic() - task_start)
    land_task(tree, roadmap_path, task, plan_path, elapsed)
    state.tasks_done += 1  # a landing that raised leaves the task uncounted
    remove_task(project_dir, plan_path, task_call_prefixes(plan_path.stem))  # a sweep of the files of all the task's calls, answered or not
    report(alerts, Outcome.TASK_DONE, project_dir.name, task.title, _run_summary())

    mins, secs = divmod(elapsed, 60)
    print(f">>> Task done [{mins}m {secs}s]")
    return planner.session_id


def _run_dynamic_loop(
    project_dir: Path, config: OrchestratorConfig, process_fn, *,
    alerts: NotificationSettingsProtocol,
) -> None:
    """Dynamically re-scan the roadmap before each task, always running the first unchecked one.

    Ends when the queue is empty, setting `queue_exhausted`, or at a requested
    stop, a person's or the usage watcher's, which outranks an empty queue.
    """
    roadmap_path = project_dir / ".ai-factory" / config.roadmap_path
    plans_dir = artifact_dir(project_dir, PLANS_DIRNAME, _artifact_subdir(config.roadmap_path))
    plans_dir.mkdir(parents=True, exist_ok=True)
    phase_sessions_enabled = config.enable_phase_sessions

    # Startup summary (printed once)
    result = parse_roadmap(roadmap_path)
    pending = [m for m in result.tasks if not m.done]
    if not pending and not state.stop_requested:
        state.queue_exhausted = True
        print("All tasks are done!")
        return
    if pending:
        if result.breakpoint_hit:
            total = len(result.tasks) + result.tasks_after_breakpoint
            print(f"Found {len(pending)} pending tasks out of {total} total (stopped at breakpoint — {result.tasks_after_breakpoint} tasks after marker not queued).")
        else:
            print(f"Found {len(pending)} pending tasks out of {len(result.tasks)} total.")

    current_section: str | None = None
    phase_session_id: str | None = None
    last_signature: tuple[str, str] | None = None

    while not state.stop_requested:
        result = parse_roadmap(roadmap_path)
        pending = [m for m in result.tasks if not m.done]
        if not pending:
            if state.stop_requested:
                break
            state.queue_exhausted = True
            report(alerts, Outcome.RUN_DONE, project_dir.name, None, _run_summary())
            return

        task = pending[0]
        signature = (task.title, task.description)
        if signature == last_signature:
            raise PipelineStopError(
                f"Task '{task.title}' checkbox is still unchecked after processing. "
                f"Refusing to re-run the same task forever — check mark_done."
            )
        last_signature = signature

        i = next_number(plans_dir)

        if task.section != current_section:
            current_section = task.section
            phase_session_id = None
        elif not phase_sessions_enabled:
            phase_session_id = None

        phase_session_id = process_fn(task, i, phase_session_id)

    if state.stop_requested:
        print("\n>>> Stop requested — halting.")
        report(alerts, Outcome.MANUAL_STOP, project_dir.name, None, _run_summary())
