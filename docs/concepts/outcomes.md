# Outcomes

Four things can stop the work: a **failure**, a **halt**, an **escalation** and the person's stop. A failure is a review cycle that spent its budget, and an escalation is a role's answer, `ESCALATION`. A halt ends the run at once. What the other two do is each engine's own. The script engine answers nothing, so a failure, an escalation, a halt and the person's stop each end its run ([A stop](../script-engine/flow.md#a-stop)). In the scenario engine a failure is the cycle's outcome `exhausted`, and a scenario may answer it and an escalation, as the implement scenario answers both with a rescue and goes on, so each ends a run only where no step answers it; a halt is no outcome there either ([The scenario engine — Outcomes and ends](../scenario-engine/scenario-engine.md#outcomes-and-ends)). Failure and halt are different in kind, and that difference is the semantic core of all failure-handling behaviour.

## Failure ≠ halt

**Failure** — a cycle reached its bound without its result: a review cycle without a PASS signal. Each review cycle is bounded by a finite attempt budget; if a PASS signal does not appear within it, the task is declared unconverged. This is a **judgment about the work**: the orchestrator gave it its allotted attempts, and it did not converge.

**Halt** — the run stops for a reason unrelated to the correctness of the work: an external resource is exhausted, an infrastructure fault could not be absorbed, or an operator stopped the run by hand. This is **not a judgment about the work** — the current task may have been in perfectly good shape.

The same stoppage falls into one of these two categories by a single criterion: did the orchestrator reach a verdict about the work, or did it stop before reaching one.

## Invariants

1. **The attempt budget is finite.** The review cycle — plan and code — has a fixed budget, each engine's own setting: the script engine's `max_iterations` and `plan_review_iterations` ([The budget](../script-engine/flow.md#the-budget)), the scenario engine's `bounds` ([Bounds](../scenario-engine/settings.md#bounds)). Exhausting it without a PASS signal is a failure, a verdict on the work, notified red as `task-fail`. There is no other way to "fail" a task: a verification always follows the implementer's turn, the code review, or the test run in `orchestrator test` and the test scenario ([Test mode](../script-engine/test-mode.md), [The test scenario](../scenario-engine/implement-scenario.md#the-test-scenario)).
2. **Failure, halt, and escalation are signalled differently to the operator.** The outcome is visible from the operator notification colour, not merely from the fact that the run ended. The colour-to-event binding, and how to enable notifications, live in [the common settings](../shared-services/settings.md#alerts).
3. **Transient faults are absorbed.** Recoverable failures — an API overload, a brief network error — are not surfaced immediately: the call is retried a bounded number of times. Only a persistent fault surfaces outward as a halt.
4. **Any halt is resumable.** An interrupted run — for any reason — leaves state on disk sufficient for the next run to continue from the last completed step, not from the start of the task. Resume mechanics are described in [resume.md](../shared-services/resume.md).
5. **Side effects are fail-safe.** A failed notification send, or any other send that only reports, never changes the run's outcome. A send that a stage depends on, such as the message to a head playing a role of the run, is not one that reports: when it cannot be made the run halts ([A head](../shared-services/agent-runtime.md#a-head)). What delivery itself guarantees is described in [fault-handling.md](fault-handling.md).
6. **On failure, nothing is lost.** An unconverged task is not marked done, and every round's artifacts stay on disk for review. Reading that record is the `task-rescue` skill's, and [non-convergence.md](non-convergence.md) holds what a non-converging loop is.

## Causes of a halt

A halt makes no judgment about the work, so its causes lie outside the review cycle. Every cause is enumerated in [fault-handling.md](fault-handling.md)'s catalogue.

In operator notifications, every halt case is yellow: the work is recognized as neither successful nor failed.

## Escalation

An agent returns the outcome `ESCALATION` immediately, before its cycle's bound is spent, when its own mandated output cannot honestly be produced without a decision outside its authority. Escalation is not a failure — no verdict is made about the work — and not a halt — the cause is the agent's own recognition of the boundary of its authority, not an external resource or infrastructure fault. In the scenario engine a step's `on` may answer it, and unanswered it ends the run; in the script engine every escalation ends it. The implement scenario routes a task role's escalation to the head's rescue, after which the run goes on, and the escalation of a head in a rescue or a closure to the person, on which the run ends; the test scenario answers none, so a task role's escalation ends its run. Like a halt, it is resumable (invariant 4 extends to it), and it carries its own notification colour, distinct from failure's and halt's. What triggers it, what it must carry, and what a resumed run does are described in full on [escalation.md](../shared-services/escalation.md).
