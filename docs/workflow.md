# Workflow

The orchestrator is an executor, not a planner. Before running it, the roadmap must be ready: tasks are atomic, described precisely, and grouped in the right order. This document describes the established working pattern from an empty roadmap to a pruned `ARCHITECTURE.md`.

## Phases

### 1. Filling the roadmap

Work starts with a dialogue in Claude Code: `/roadmap-outline` explores the codebase and discusses what needs to be done. Candidate tasks emerge from the discussion.

`/roadmap-decompose` takes these tasks and decomposes them to an atomic level — each task should do one thing and describe it precisely enough that the planner does not have to guess intent. The `/roadmap-outline` → `/roadmap-decompose` cycle repeats a few times, until the tasks are atomic and self-contained.

A good task looks like this:

```
- [ ] **Name** — a specific description with file names, types, behavior.
  More detail means a more precise plan.
```

### 2. The implement flow

Once the roadmap is ready:

```bash
orchestrator implement /path/to/project
```

The orchestrator processes tasks one at a time: plan → plan review → implementation → code review → commit, the stages a project sets ([Pipeline](pipeline.md#planning-is-a-stage-a-project-can-switch-off)). Each task is marked `[x]` after it completes. `orchestrator run implement /path/to/project` runs the same flow as the one step of a scenario, and a project's own scenarios add steps around it ([The scenario engine](features/scenario-engine.md)).

If the reviewer's signature does not appear within the iteration limit, the orchestrator stops with artifacts left on disk — what that means and how to work through it is described in [non-convergence.md](concepts/non-convergence.md).

#### The scenario run, the closure and the rescue

`orchestrator run implement /path/to/project` runs the implement flow as the scenario the orchestrator ships ([The scenario engine](features/scenario-engine.md)). Where `orchestrator implement` goes on to the next task, the scenario first calls the builder, with the razor, to close a phase whose tasks are all done and whose deferred observations are not yet disposed ([The closure of a phase](features/phase-closure.md)). A scenario takes its roadmap by slug ([A run takes a roadmap by slug](features/named-roadmaps.md#a-run-takes-a-roadmap-by-slug)).

A run that stops, or a task shown wrong in its spec or its phase, is repaired through a rescue ([After a stop](concepts/non-convergence.md#what-to-read-after-a-stop)): the head reads what the run left ([A run's data is reached through commands](features/run-data.md)), repairs to the depth of the cause and sets the task back to a position, and the run goes on from there; a task that is done has no position and is never fixed, and what it got wrong is repaired by a new phase ([Rolling a task back](features/run-data.md#rolling-a-task-back)).

### 3. Test coverage

Once enough tasks have accumulated, it is worth addressing test coverage. `/roadmap-test-coverage` explores the codebase and identifies what is worth covering — which files, classes, behaviors.

`/roadmap-decompose` in test mode writes test tasks into `ROADMAP_TESTS.md` — a separate file that does not clutter the main roadmap.

Then:

```bash
orchestrator test /path/to/project
```

See [test-mode.md](features/test-mode.md) for what makes this final check different from the implement flow.

### 4. Pruning the roadmap

Once the roadmap accumulates many completed `[x]` tasks, `/roadmap-prune` groups them into named features, records a summary in `ARCHITECTURE.md` anchored to commit hashes, and deletes the completed tasks from the roadmap.

After pruning, the roadmap is short again — only pending tasks.

## Diagram

```
/roadmap-outline      ← exploration + discussion
/roadmap-decompose    ← breaking tasks down into ROADMAP.md
   (repeat a few times)
        │
        ▼
orchestrator implement
        │
        ▼
/roadmap-test-coverage  ← what's worth covering with tests
/roadmap-decompose      ← test tasks into ROADMAP_TESTS.md
        │
        ▼
orchestrator test
        │
        ▼
/roadmap-prune          ← summary into ARCHITECTURE.md, roadmap cleanup
```
