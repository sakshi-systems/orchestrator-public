# Test mode

`orchestrator test` is the script engine's way of writing tests for a roadmap's test tasks and checking them by running them. It follows [the script engine's flow](flow.md) with two differences:
- the planner plans tests;
- the code reviewer's place is taken by a real test run.

The scenario engine's counterpart, which `orchestrator run test` takes, is [the test scenario](../scenario-engine/implement-scenario.md#the-test-scenario).

## Why a real test run

A test can compile and look plausible to a reviewer, yet fail at runtime because of a wrong mock or a wrong invariant. A model reading the test by eye does not see that, and running the test does. So the build cycle ends on the test command's exit status, not on a review.

## The test planner

The test planner reads the full source of the task's targets. It starts from what the task names: the target files, the target test file, the test command and the scope, which win wherever the task states them. Where the task leaves something open, the planner reads the project's own test conventions: the tests beside the target and the project's test configuration, whatever the language and the runner. Where neither the task nor the project says how the tests are run, it escalates.

Its plan has one group of related cases per unit of the target's own grouping, such as a `describe` block or a test class, with each case named in the project's convention. The plan's required section is `## Test Command`, the exact command that runs them.

`orchestrator test` always plans, whatever `planning` holds, because the test run reads its command from the plan.

## The test run

The run executes the plan's `## Test Command` through the shell and writes its output and exit status as the round's artifact. Exit status 0 writes `TEST_PASS` as the output's last line, and the task lands. Any other status sends the output to the implementer as the next round's feedback, within the budget `max_iterations` ([The budget](flow.md#the-budget)).

## The test roadmap

Test tasks live in the roadmap's test sibling, apart from the main roadmap: `ROADMAP_TESTS.md` for the default roadmap, `roadmaps/<slug>-tests.md` for a named one ([Named roadmaps](../shared-services/named-roadmaps.md)). A test task names what it tests:

```text
- [ ] **Tests: PriceFormatter** — Write unit tests for `app/format/price_formatter.py`.
  Target test file: `tests/test_price_formatter.py`.
```

Each task is marked done in the test roadmap in the commit that lands it.
