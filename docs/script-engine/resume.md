# The script engine's resume

A task the script engine began is continued from its record ([A task's record and its resume](../shared-services/resume.md)). How far the task has got is the record's `step`, which only the script engine reads; allocating the numbers of new records and detecting the boundaries are its own, in `pipeline.py` and `resume.py`, while which group is the task's belongs to the record and the artifact layout, and the commands over a run's data find it the same way.

## Steps

`step` is one of these tokens. `N` is the round, an ASCII decimal integer above zero.

| `step` | Meaning | The next run |
|---|---|---|
| `planning:N` | The planner's round N is pending | Repeats round N, whatever artifacts exist |
| `planned:N` | Round N's plan is ready, not yet reviewed | Reviews it at attempt N; with plan review off, starts the build: `plan_review_iterations` is `0`, or, in `orchestrator implement` only, `planning` is false. `orchestrator test` always plans and reviews its plan by `plan_review_iterations` |
| `plan_review_failed:N` | Round N's plan review failed | Plans round N + 1 |
| `plan_reviewed` | The plan passed | Starts the build at round 1 |
| `implemented:N` | Round N's code is ready, not yet verified | Verifies round N; a head's answer already deposited for it is read before the head is called again |
| `review_failed:N` | Round N's review failed | Builds round N + 1 |
| `test_run_failed:N` | Round N's test run failed | Builds round N + 1 |
| `escalated` | The task stopped on a decision outside its roles' authority | Stops at once, restoring nothing |
| `done` | The task landed | The task is not continued |

Before every planner call the engine records `planning:N` with the planner's known session. A planner call that fails or does not finish therefore leaves `planning:N` standing, and the next run repeats the round, using the saved session where there is one. With `planning` off, laying the spec is the planner's round: the record passes from `planning:1` to `planned:1`, and a crash between them repeats the laying.

## The budget

Before a role is called, the engine checks the step it is about to take against its cycle's budget ([The budget](flow.md#the-budget)). A record whose next step lies past the budget halts the run, naming the budget and its value. That is a resume past the budget, a halt. A cycle that spends its budget while it runs is something else: a failure, which ends the run ([A stop](flow.md#a-stop)). With `planning` off, a record whose plan step lies past its first round halts, naming `planning`. The task continues from a rollback to its start, or with `planning` turned on.

## Which record is continued

The engine looks for the task's record among the artifacts of the current roadmap, grouped by the task's plan stem: a numeric prefix and the task's slug. Records that are `done` are set aside first. If two unfinished records share a number, the run halts as ambiguous. Otherwise it continues the lowest-numbered unfinished one. A new task takes the number one above the highest in use.

A plan file from before records existed is adopted under Claude, its step inferred from the plan reviews on disk. A record whose step is missing or unknown halts, and pending planning never falls back to artifacts. A step whose artifact is gone is the one inference left, and only a record within its budget reaches it, since a recorded step is checked against its budget first and one past the budget halts ([The budget](#the-budget)): `plan_review_failed:N` with no plan review N, `plan_reviewed` with no passing plan review, and `review_failed:N` or `test_run_failed:N` with no review or test run N are cleared, and the next dispatch is derived from the plan reviews on disk.

## Rollback positions

A rollback takes a script engine task back to one of the positions in [Positions](../shared-services/reference/run-data.md#positions), each a boundary in the steps above.
