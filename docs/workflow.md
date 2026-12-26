# Workflow

The orchestrator judges nothing about a roadmap itself. Before a run implements a phase, the phase is ready: its tasks are atomic, precisely described and in order. This page follows a project's work from an empty roadmap to a pruned one.

A project also holds the version of the surface it is written for, and every command that takes it refuses until that matches the install's. A new project records it by `orchestrator adopt` before its first run; when the install moves to a release that asked something of projects, the project's head reads the public repository's `CHANGELOG.md` from the project's value, makes the steps marked the project's and runs `adopt` again ([A project at the install's surface](command-line.md#a-project-at-the-installs-surface)).

## Filling the roadmap

Work starts in conversation with the team's heads, through the skills of the planning chain:
- `/roadmap-outline` lays out phases, one capability each;
- the docs step writes the governing spec each phase is built against;
- `/roadmap-decompose` cuts a phase into atomic tasks, each a contract line in the roadmap and a task spec beside it.

A task is decomposed precisely enough that the planner never guesses intent ([Target project](shared-services/reference/target-project.md#task-format)). The whole of it can also be run through the team, from the question whether the phase is one capability to its tasks and their skeleton ([The decompose scenario](scenario-engine/decompose-scenario.md)), and so can one step alone, the builder briefing it, the peers reading the brief apart and the builder writing only after it reconciles them ([The atom scenario](scenario-engine/atom-scenario.md)).

## Running it

The implement scenario needs `builder` in the person's scenario settings ([The scenario engine's settings — Roles](scenario-engine/settings.md#roles)).

```bash
orchestrator run implement /path/to/project --arg roadmap=ROADMAP
```

The orchestrator holds two engines, and `run` is the scenario engine's. Its implement scenario takes the open tasks one after another and carries each to a commit:
- **a task** is planned, its plan reviewed, it is built and its code reviewed, then it is landed;
- **a task that does not converge, or whose role escalates,** goes to a rescue by the head the scenario engine's settings name, and the run goes on from where the head leaves the task, by the rollback target the engine moves its position to ([Where a run stands](scenario-engine/scenario-engine.md#where-a-run-stands));
- **a phase whose last task has landed** is closed by the builder and its team, who dispose of the phase's deferred observations.

[The implement scenario](scenario-engine/implement-scenario.md) states all of it. A `---STOP---` marker in the roadmap ends the run where it stands ([Breakpoint](shared-services/reference/target-project.md#breakpoint)).

The script engine's `orchestrator implement` carries a task through plan, plan review, implement, verify and commit in a flow of its own, written in code, with no rescue and no closure ([The script engine](script-engine/flow.md)). A task that one engine began is resumed only by that engine.

## Test coverage

Test tasks live in a test roadmap, `ROADMAP_TESTS.md` or `roadmaps/<slug>-tests.md`, which has phases like any roadmap, each task decomposed like any task with the targets it covers named. A test run names it:

```bash
orchestrator run test /path/to/project --arg roadmap=ROADMAP_TESTS
```

Their verification is a real test run, not a model's review ([The test scenario](scenario-engine/implement-scenario.md#the-test-scenario)); the script engine's `orchestrator test` is [Test mode](script-engine/test-mode.md).

## Pruning

When closed phases have gathered in the roadmaps, or snapshots with the heads, the team makes a retrospective, and it ends with a prune ([The retrospective scenario](scenario-engine/retrospective-scenario.md)): what is worth keeping is named as features in `.ai-factory/FEATURES.md`, each by the commits that closed it, and the closed phases go with all that belongs to them ([The prune scenario](scenario-engine/prune-scenario.md)). The roadmap is short again, holding only what is still to do.
