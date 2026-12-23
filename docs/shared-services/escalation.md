# Escalation

## When it fires

A role — planner, plan reviewer, implementer or code reviewer — returns the outcome `ESCALATION` at once, before its cycle's bound is spent, when its own mandated output cannot honestly be produced without a decision outside its authority: the scope of a neighbouring task, the ratified spec above the current phase, or a deadlock between two agents that no document resolves. A head that a step calls to a closure or a rescue returns it the same way, its answer ending in `ESCALATION` ([The implement scenario](../scenario-engine/implement-scenario.md#how-it-runs)).

## What it is not

Escalation is not a failure — no verdict is made about the work; it may be entirely correct. It is not a halt either — the cause is not an external resource or an infrastructure fault, but the agent's own honest recognition of the boundary of its authority. The failure/halt distinction lives in [outcomes.md](../concepts/outcomes.md); escalation is a third outcome alongside them.

## What it must carry

The escalating agent names the missing decision and its options; it never picks one — the choice is exactly the authority it does not have.

## How it is signalled

The role ends its answer with `ESCALATION` as the last line, and the run writes the answer as the artifact it is already producing — the plan file for the planner, the implementer's answer file for the implementer, the plan-review or review file for the two reviewers ([Completion signals](signals.md#completion-signals) states the shared signal protocol). A head called to a closure or a rescue signals it in the answer it deposits ([A head](agent-runtime.md#a-head)). The section above that line carries the missing decision and its options in full.

## What happens next

What follows an escalation is each engine's own.

In the scenario engine an escalation is an outcome a scenario may answer ([The scenario engine](../scenario-engine/scenario-engine.md#outcomes-and-ends)), and who takes it up the chain tells the two cases apart. A task role's escalation is taken by the head through the rescue: the implement scenario answers it with the alert `escalation` and a rescue, whose repair puts the task back where its next pass resumes it, and the run goes on. The escalation of a head, in a rescue or a closure, is taken by the person: the decision is not the head's either, no step answers it, and the run ends on it with the alert `escalation`, the run's own ([The scenario engine](../scenario-engine/scenario-engine.md#outcomes-and-ends)).

In the script engine an escalation ends the run ([A stop](../script-engine/flow.md#a-stop)).

The task's record keeps the escalation, and a start of the script engine on it stops at once until a rollback clears it ([Steps](../script-engine/resume.md#steps)).

## Notification

An escalation carries its own alert kind, `escalation`, in its own colour, listed in the alert table of [the common settings](settings.md#alerts). The alert is sent at the moment the escalation occurs: by the script engine at its fixed moment, by the scenario engine from the alert step its scenario answers the escalation with, and by the run itself where no step answers it and the run ends on it.
