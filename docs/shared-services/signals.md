# What a role answers: signals and files

A role returns its result as an answer, and what the answer ends with tells the engine that called it how it went. Both engines read the same signals and write the same files, so they are stated once, here. The order of the calls and what follows a failing review is each engine's own ([the script engine's flow](../script-engine/flow.md), [the scenario engine](../scenario-engine/scenario-engine.md)). How a call reaches its player is [A role and who plays it](agent-runtime.md).

## Completion signals

A signal is the last line of a role's answer, and the engine reads it from that answer.

The script engine's signals are its own:
- `PLAN_REVIEW_PASS` ends a plan review that passes;
- `REVIEW_PASS` ends a code review that passes.

In the scenario engine the words are those the role's step declares ([Role answers](../scenario-engine/reference.md#role-answers)). The shipped scenarios declare `PLAN_REVIEW_PASS` for a plan review that passes and for a decision of [the atom](../scenario-engine/atom-scenario.md#the-write) that holds nothing to write, and `REVIEW_PASS` for a code review that passes.

Both engines share the rest:
- `TEST_PASS` ends a test run's output when the test command exits 0;
- `ESCALATION` ends the answer of any role that stops on a decision outside its authority ([Escalation](escalation.md)), and so does the answer of a head a scenario calls.

A reader recognises a signal when it stands as an exact line among the answer's last five lines, so stray text after it does not hide it. A review without its pass is a review with findings. An empty answer is no answer at all: the run halts rather than count it ([Fault handling](../concepts/fault-handling.md)).

A plan review and a code review pass only when they have no finding at all. That strictness is intended, and no layer routes around it ([The reviewers' strictness is intended](../concepts/non-convergence.md#the-reviewers-strictness-is-intended)).

## Deferred observations

A review may carry, before its signal, a section headed `## Deferred observations`. The section ends at the next heading, at a signal, `PLAN_REVIEW_PASS`, `REVIEW_PASS` or `ESCALATION`, or with the answer, so in a review a scenario [keeps](../scenario-engine/scenario-engine.md#a-role) any other closing word is read into the last remark. It holds remarks that are verified but deliberately not blocking, outside the task's own scope, each a line of the form the [run data reference](reference/run-data.md#what-an-agent-writes) gives. The section does not affect the verdict: the signal alone decides it. Whoever holds the project's work disposes of these remarks at the phase's closure ([A run's data is reached through commands](run-data.md#disposing-of-deferred-observations)).

## The file protocol

Roles never talk to each other. Every result of the script engine, and every answer a scenario's step keeps, is an answer the engine writes as a file of its own under `.ai-factory/`, as UTF-8, and the next role receives what it needs in its message, inline in the script engine and by the file's path in a scenario. A client outside the run, a skill included, reaches these files only through [the run's commands](run-data.md) and never reads or writes them. Where they lie is in [Named roadmaps](named-roadmaps.md#where-a-roadmaps-artifacts-lie).
