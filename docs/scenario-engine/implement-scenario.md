# The implement scenario

The implement scenario takes a roadmap's open tasks one after another and carries each to a commit. It plans the task, reviews the plan, builds it, reviews the code and lands it. It closes each phase whose last task has landed. A task that does not converge, or whose role escalates, goes to a rescue as part of the scenario, and the run carries on.

It is written only in the [scenario engine](scenario-engine.md)'s constructs. It carries every act of the script engine's `orchestrator implement` and the alerts of its work, at the same moments; the alerts of how a run ends are the run's own ([Outcomes and ends](scenario-engine.md#outcomes-and-ends)). Who plays each role, who comes to a closure or a rescue and how many rounds each cycle gets are the scenario engine's settings, not the file's.

The script engine's `orchestrator implement` stands beside it, and [its page](../script-engine/flow.md#beside-the-implement-scenario) states how the two differ.

## The files

The scenario is six files, each one call deep, so that every part can be read alone and reused.

`implement`: the tasks.

```yaml
# implement: every open task, one after another; the task scenario closes a phase when its last task has landed
arguments: [roadmap]
summary: "{tasks} tasks done"
steps:
  - cycle:
      until: no-task
      steps:
        - command: next-task            # prints task or no-task
        - scenario: task
  - alert: done
```

`task`: one task, from a clean tree to its commit, and its phase's closure when it was the phase's last.

```yaml
# task: one task, from a clean tree to its commit
arguments: [roadmap]
steps:
  - command: start-task                 # a first start commits what the heads left in the memory, then needs a clean tree, or halts; records its base
  - scenario: planning
    arguments: {planner: planner}
    on: &stopped
      exhausted:
        - alert: task-fail
        - scenario: rescue
      ESCALATION:
        - alert: escalation
        - scenario: rescue
  - scenario: build
    on: *stopped
  - command: land                       # marks the task done in the same commit, commits, pushes, clears the task's refs; prints phase-done where the task was its phase's last
    on:
      phase-done:
        - alert: task
        - scenario: close-phase
  - alert: task
```

`planning`: the plan, and its review until it passes.

```yaml
# planning: the planner writes the plan, and the plan reviewer reads it until it passes
arguments: [roadmap, planner]
steps:
  - cycle:
      until: PLAN_REVIEW_PASS
      bound: plan-review
      steps:
        - role: planner                 # writes the plan, then revises it in its own session
          template: planner.md
          texts: ["{planner}"]
          name: plan
          keeps: plan
        - role: plan-reviewer
          template: plan-review.md
          texts: [reviewer]
          name: planreview
          keeps: plan-review
          outcomes: [PLAN_REVIEW_PASS, done]
```

`build`: the code, and its review until it passes.

```yaml
# build: the implementer builds and the code reviewer reads, until the review passes
arguments: [roadmap]
steps:
  - cycle:
      until: REVIEW_PASS
      bound: build
      steps:
        - role: implementer
          template: implementer.md
          texts: [implementer]
          name: answer
          keeps: implement
        - command: share-state          # the tree's state, new files too, as the task's iteration commit, for the reviewer
          name: state
        - role: code-reviewer
          template: reviewer.md
          texts: [reviewer]
          name: verdict
          keeps: review
          outcomes: [REVIEW_PASS, done]
```

`rescue` and `close-phase`: a call to a head and its team, and a commit of what they leave.

```yaml
# rescue: a task stopped; its rounds were spent, or a role escalated
arguments: [roadmap]
steps:
  - role: builder                       # comes with the rescue's team from the settings
    template: rescue.md
  - command: commit                     # commits the repair in the project's memory before the next pass
```

```yaml
# close-phase: a phase's last task has landed; its deferred observations are closed
arguments: [roadmap]
steps:
  - role: builder                       # comes with the closure's team from the settings
    template: closure.md
  - command: commit                     # commits the dispositions in the project's memory before the next pass
```

## How it runs

**The templates.** A template names each path it needs, `{plan}`, `{planreview}`, `{answer}` and `{verdict}` among them, and says to read the file whole. Where the step that leaves a file has not run yet the path is empty, and the template says what that means, a first round. The shipped prompts speak of the plan and the review as being in the message, and the template says which file each of them is.

**The task.** `next-task` takes the first open task of the roadmap, before its `---STOP---` marker. A run that stops mid-task goes on from the position the run's record holds, and `next-task` is asked again only once that task has ended ([Where a run stands](scenario-engine.md#where-a-run-stands)). A task's first start needs a clean tree, because whatever the tree held at the start would ride into the task's commit and into the iteration the reviewer reads. A tree that is not clean halts the run, so a first start commits what the heads left in the project's memory itself, a head's own buffer among it, and only then checks the tree: a head's write at any moment before the start is taken, and a run started again at the start repairs it. A changed product still halts the run, since it is no head's write and a task started over it would carry into its commit what the run did not make. A resume commits nothing. Where [the project's memory](../shared-services/reference/target-project.md#git-repository) is a link into a repository of its own, the tree is both repositories, for the check and for every commit.

**The plan.** The planner writes the plan from the task's spec, and the plan reviewer reads it, the two in one cycle that ends when a review passes. A review that does not pass begins the next pass, in which the planner revises in the same session, for as many passes as the bound `plan-review` allows; the last pass ends on a review, never on a revision nobody read. The scenario always plans and reviews the plan: a team that wants no plan review, or no planning, writes its own scenario without that step, and for no planning a template that builds from the spec.

**The build.** The implementer builds. The task's tree is then handed to the code reviewer as a commit on the task's own ref, never in the branch's history. The reviewer reads it, and a review that does not pass goes back to the implementer, for as many rounds as the bound `build` allows.

**The landing.** A task whose review passes is marked done in the roadmap and committed with its mark in the same commit, then pushed. Its refs are cleared and the alert `task` is sent, and where the task was the last of its phase, the landing says so and the closure follows.

**A stop.** A task stops when either cycle spends its bound (`exhausted`) or any role returns `ESCALATION`. The alert of that stop, `task-fail` or `escalation`, is sent at that moment. Then `rescue` calls the builder with the rescue's team. The template names the stopped task, the run's roadmap, the project and the team, and tells how the task's records and reviews are read, through `show`, how it is taken back, through `rollback`, what a step gone back to is handed, which positions are the rescue's own and what a phase that comes from a ticket asks besides ([What the ticket is told](ticket-scenario.md#what-the-ticket-is-told)) ([A run's data is reached through commands](../shared-services/run-data.md)). How to rescue a task is the lens of the skill `task-rescue`, which the template names to the builder, and the builder to each head that comes with it. The head repairs to the depth of the root cause, then takes one of three ends:
- it rolls the task back to a position ([Rollback positions](reference.md#rollback-positions)), and the engine takes the rollback's target as [Where a run stands](scenario-engine.md#where-a-run-stands) states;
- it removes the task or its phase, after a rollback to `start`, since the commands find the task by its line, and the run goes on with the next open task;
- it answers `ESCALATION` when the decision is not its to take, and the run ends with the alert `escalation`.

From the rollback on, a restart goes on from the position without waiting for the head's answer, so the spec is repaired before the rollback, and a decision that is not the head's is asked for before it too, while a removed task's line goes after it. What the rescue repaired in the project's memory, the spec, the contract line, its report and the heads' writes, is committed before the next pass, so that the repair stands in a commit of its own and the task's commit holds only what the task made; a restart between the answer and the `commit` goes on without it, and what stands uncommitted goes into a later commit. The product's working diff is not committed: a rescue that keeps the attempt's code leaves it for the task's own landing, and the resumed task carries it to the reviewer by the iteration ref, as any round does. This is why the clean tree is the condition of a task's first start and not of its resume.

Nothing bounds the rescues of one task: the head judges each time whether it can still land, its `ESCALATION` is the end, and the person hears of every stop by its alert. A head that takes none of the three ends gets the same open task again.

**The closure.** When a landed task was the last of its phase, `land` says so with the phase's number, and `close-phase` calls the builder with the closure's team to close that phase's deferred observations. How to dispose of them, whether they are pinned to a new phase or an existing one, is the lens of the builder's skill. The dispositions are committed before the next task, and the run reads nothing back: an observation a head leaves undisposed is for the readers of the next retrospective to find. A head that cannot dispose because the decision is not its own answers `ESCALATION`. A stop after `land` and before the call loses nothing, the position being inside the task; a start with `--from-start` gives the pending closure up, and what it left undisposed is for the readers of the next retrospective to find ([Interruption](phase-closure.md#interruption)).

**The end.** When no task is open, the cycle ends and the alert `done` is sent. How a run ends otherwise, and the alerts of it, are the run's own ([Outcomes and ends](scenario-engine.md#outcomes-and-ends)). Which alerts reach Telegram is the common setting `telegram_alerts` ([Alerts](../shared-services/settings.md#alerts)).

## Its settings

Everything here varies by team, and the files above do not change. This is an example of the scenario engine's settings; the keys and their shipped values are in [The scenario engine's settings](settings.md):

```json
{
  "roles": {
    "planner":       { "runtime": "claude", "model": "opus", "effort": "medium", "session": "scenario" },
    "plan-reviewer": { "runtime": "claude", "model": "opus", "effort": "high", "session": "attempt" },
    "implementer":   { "runtime": "claude", "model": "sonnet", "effort": "high", "session": "scenario" },
    "code-reviewer": { "runtime": "claude", "model": "opus", "effort": "high", "session": "scenario" },
    "builder":       { "runtime": "head", "head": { "repository": "/path/to/repo", "owner": "alice", "folder": "01" } },
    "razor":         { "runtime": "head", "head": { "repository": "/path/to/repo", "owner": "alice", "folder": "02" } },
    "navigator":     { "runtime": "head", "head": { "repository": "/path/to/skills", "owner": "alice", "folder": "09" } }
  },
  "teams": {
    "rescue":      ["navigator", "razor"],
    "close-phase": ["razor"]
  },
  "bounds": { "plan-review": 2, "build": 2 }
}
```

- **A role can move.** It can go from a session to Hermes, a head or the person without the scenario changing.
- **A call's team is chosen per call.** Asking a closure not to call the razor, or a rescue to call the navigator alone, is one line.
- **A project that wants another flow writes its own file.** For example, a builder who checks the remaining tasks after every task writes its own `task` or `implement` under its `.ai-factory/scenarios/`, and the engine is the same.

## The test scenario

The `test` scenario is the same shape over the test roadmap its declared `roadmap` argument names, in files of its own where the shape differs: `test`, `test-task` and `test-build`, beside the `planning` and the `close-phase` it shares with `implement`:
- `test-task` calls `planning` with `arguments: {planner: test-planner}`, so the test planner's prompt is the planner's text;
- `test-build` runs the plan's test command as the command `run-test-command` with `name: verdict`, until it prints `TEST_PASS`, in place of `share-state` and the code reviewer, and its implementer keeps the same keys as `build`'s, so one `implementer.md` serves both;
- a test roadmap has phases like any roadmap, and `test-task` lands as `task` does, so `test` closes a phase as `implement` does, with `close-phase`.
- a stop there ends the run: `test-task` answers neither `exhausted` nor `ESCALATION`, so a spent bound ends it with the alert `task-fail` and a role's escalation with the alert `escalation` ([Outcomes and ends](scenario-engine.md#outcomes-and-ends)).

The script engine's `orchestrator test` is described in [Test mode](../script-engine/test-mode.md).
