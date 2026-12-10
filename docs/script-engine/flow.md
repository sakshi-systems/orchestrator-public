# The script engine

The script engine runs `orchestrator implement` and `orchestrator test`. Its flow is written in code: it takes the open tasks of a roadmap one after another and carries each through plan, plan review, implement, verify, mark done and commit. It is one of the orchestrator's two engines, the other being [the scenario engine](../scenario-engine/scenario-engine.md), whose flow is a declared file. The two run beside each other over shared services, and neither reads the other's settings or follows the other's flow. The script engine's settings are its own, a person's run settings ([The script engine's settings](settings.md)), beside [the settings common to both](../shared-services/settings.md).

## The flow

Before each task the engine reads the roadmap again and takes the first open task above the `---STOP---` marker ([Breakpoint](../shared-services/reference/target-project.md#breakpoint)). A task that was started before resumes from where its record stands ([The script engine's resume](resume.md)), and a task that the scenario engine holds is refused at the start, naming that engine ([Who holds the task](../shared-services/resume.md#who-holds-the-task)). Then the task goes through these steps, each after the one before it:

1. **Plan.** The planner writes the plan from the task's contract line and its spec. With `planning` off in `orchestrator implement` no planner is called: the task's spec, found by the contract line's `Spec:` tag, is laid as the plan, and a task without the tag halts the run. `orchestrator test` always plans, whatever `planning` holds ([The test planner](test-mode.md#the-test-planner)).
2. **Plan review.** The plan reviewer reads the plan before any code exists. A review that does not pass goes back to the planner, who revises in the same session, for as many reviews as the plan review's budget allows. With `planning` off the plan review is off with it; a test run, which always plans, reviews its plan as `plan_review_iterations` allows.
3. **Implement.** The implementer builds the plan in the project's tree.
4. **Verify.** The engine stages the tree and hands its state to the verifier as a commit on the task's own ref, never in the branch's history ([How the code travels](../shared-services/agent-runtime.md#how-the-code-travels)). In `orchestrator implement` the verifier is the code reviewer; in `orchestrator test` it is a real test run ([Test mode](test-mode.md)). A verification that does not pass sends its output to the implementer, which builds again, until the verification passes or the budget is spent.
5. **Mark done and commit.** The task is marked done in the roadmap and committed with its mark in the same commit, then pushed ([Git repository](../shared-services/reference/target-project.md#git-repository)). The task's refs are cleared and the alert `task` is sent.

When no task is open the run ends and the alert `done` is sent, unless a stop is pending: a pending stop outranks an empty queue, and the run ends as a stop with the alert `stop`.

## The budget

Each of the two review cycles has a budget, a number of rounds. The code review, or the test run in `test`, gets `max_iterations` rounds, and the plan review gets `plan_review_iterations` ([The keys](settings.md#the-keys)). A cycle that spends its budget without a pass is a failure, a verdict on the work ([Outcomes](../concepts/outcomes.md)).

## A stop

The script engine answers nothing: whatever stops a task ends the run.

- **A failure,** a review cycle that spent its budget, ends the run with the task not marked done and every round's artifacts left on disk, and sends the alert `task-fail`.
- **An escalation,** a role's answer ending in `ESCALATION`, ends the run and sends the alert `escalation` ([Escalation](../shared-services/escalation.md)).
- **A halt,** a fault outside the work, ends the run and sends the alert `stop` ([Fault handling](../concepts/fault-handling.md)).
- **The person's stop** lets the task in progress finish, then ends the run and sends the alert `stop`. A second stop ends it at once. The usage watcher's stop at a threshold is the same first stop ([Usage limits](../shared-services/usage-limits.md#the-watcher)).
- **An unrecognised error** sends the alert `stop` and ends the run with the error.

The task's record stays, so the next run of the project continues from where it stood. Repairing a task that did not converge is a person's or a head's own act on the project, outside the run ([When the loop does not converge](../concepts/non-convergence.md)).

## The alerts

The alerts are sent at the moments above and at no other: a task landed (`task`), the tasks ran out (`done`), a failure (`task-fail`), an escalation (`escalation`), and a halt, the person's stop or an unrecognised error (`stop`). Which kinds reach Telegram is the machine's choice, and the send is the one both engines use ([Alerts](../shared-services/settings.md#alerts)).

## The four roles

A task passes through four roles. Who plays each is the script engine's `roles` setting, and how a call reaches its player is [A role and who plays it](../shared-services/agent-runtime.md).

- **The planner** reads the task's contract line and its spec, explores the code and returns a plan. On a revision it gets the plan review in its message and returns the revised plan. It never reviews code.
- **The plan reviewer** reads the plan before any code exists, in a fresh session on every attempt, so it reads with none of the author's reasoning. It returns its review, ending with `PLAN_REVIEW_PASS` when it has no finding.
- **The implementer** builds the plan in the project's tree and returns its answer. The answer carries its `DEVIATION:` notes, where it departed from the plan and why, and the engine writes it beside the reviews. On a fix round it gets the review in its message and continues its own session.
- **The code reviewer** reads the change, the plan and the implementer's answer, in a session of its own, never the planner's. It returns its review, ending with `REVIEW_PASS` when it has no finding. Its session is fresh per task and continues across the task's fix rounds.

What each answer ends with, and the files the answers are written to, are the same for both engines ([What a role answers: signals and files](../shared-services/signals.md)).

## Beside the implement scenario

[The implement scenario](../scenario-engine/implement-scenario.md) has three acts the script engine does not: a task that stops goes to a rescue instead of ending the run, a phase whose last task has landed is closed, and a task's first start needs a clean tree. `orchestrator implement` has no rescue and no closure and checks no tree, so whatever the tree holds rides into the next task's commit.
