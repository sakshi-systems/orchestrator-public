# The implement scenario

The implement scenario takes a roadmap's open tasks one after another and carries each to a commit. It plans the task, reviews the plan, builds it, reviews the code and lands it. It closes each phase whose last task has landed. A task that does not converge, or whose role escalates, goes to a rescue as part of the scenario, and the run carries on.

It is written only in the [scenario engine](scenario-engine.md)'s constructs. It carries every act and every alert of the script engine's `orchestrator implement`, at the same moments. Who plays each role, who comes to a closure or a rescue, how many rounds each cycle gets and the stages that run are the scenario engine's settings, not the file's.

The script engine's `orchestrator implement` stands beside it, and [its page](../script-engine/flow.md#beside-the-implement-scenario) states how the two differ.

## The files

The scenario is six files, each one call deep, so that every part can be read alone and reused.

`implement`: the tasks.

```yaml
# implement: every open task, one after another; the task scenario closes a phase when its last task has landed
steps:
  - cycle:
      until: no-task
      steps:
        - command: next-task            # prints task or no-task
        - scenario: task
  - alert: done
on:
  ESCALATION:
    - alert: escalation
  halt:
    - alert: stop
  stop:
    - alert: stop
  error:
    - alert: stop
```

`task`: one task, from a clean tree to its commit, and its phase's closure when it was the phase's last.

```yaml
# task: one task, from a clean tree to its commit
steps:
  - command: start-task                 # a task's first start needs a clean tree, or halts; records its base
  - scenario: planning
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
steps:
  - role: planner
    template: planner.md
  - cycle:
      until: PLAN_REVIEW_PASS
      bound: plan-review
      stage: plan-review
      steps:
        - role: plan-reviewer
          template: plan-review.md
        - role: planner                 # revises in its own session
          template: planner.md
```

`build`: the code, and its review until it passes.

```yaml
# build: the implementer builds and the code reviewer reads, until the review passes
steps:
  - cycle:
      until: REVIEW_PASS
      bound: build
      steps:
        - role: implementer
          template: implementer.md
        - command: share-state          # the tree's state as the task's iteration ref, for a reviewer on any machine
        - role: code-reviewer
          template: reviewer.md
```

`rescue` and `close-phase`: a call to a head and its team, and a commit of what they leave.

```yaml
# rescue: a task stopped; its rounds were spent, or a role escalated
steps:
  - role: builder                       # comes with the rescue's team from the settings
    template: rescue.md
  - command: commit                     # commits the repair in the project's memory before the next pass
```

```yaml
# close-phase: a phase's last task has landed; its deferred observations are closed
steps:
  - role: builder                       # comes with the closure's team from the settings
    template: closure.md
  - command: commit                     # commits the dispositions in the project's memory before the next pass
```

## How it runs

**The task.** `next-task` takes the first open task of the roadmap, before its `---STOP---` marker. Each run of `task` is an instance, keyed by the task it was called for. A run that stops mid-task leaves that instance open, and the next run, finding its start deposit, enters it with the task recorded there, whatever `next-task` printed again, and finishes it, so `next-task` then gives the next open task ([How data passes](scenario-engine.md#how-data-passes)). A task's first start needs a clean tree, because its implementer or reviewer may work on another machine and sees only what was committed and pushed. A tree that is not clean halts the run. Where [the project's memory](../shared-services/reference/target-project.md#git-repository) is a link into a repository of its own, the tree is both repositories, for the check and for every commit.

**The plan.** The planner writes the plan from the task's spec, and the plan reviewer reads it. A review that does not pass goes back to the planner, who revises in the same session, for as many rounds as the bound `plan-review` allows. With the stage `plan-review` off, the review cycle is passed over and the plan goes straight to the build. The scenario always plans: a team that wants no planning writes its own scenario without that step, with a template that builds from the spec.

**The build.** The implementer builds. The task's tree is then handed to the code reviewer as a commit on the task's own ref, never in the branch's history. The reviewer reads it, and a review that does not pass goes back to the implementer, for as many rounds as the bound `build` allows.

**The landing.** A task whose review passes is marked done in the roadmap and committed with its mark in the same commit, then pushed. Its refs are cleared and the alert `task` is sent, and where the task was the last of its phase, the landing says so and the closure follows.

**A stop.** A task stops when either cycle spends its bound (`exhausted`) or any role returns `ESCALATION`. The alert of that stop, `task-fail` or `escalation`, is sent at that moment. Then `rescue` calls the builder with the rescue's team. The template names the stopped task, the run's roadmap and where its records and reviews lie. How to rescue a task is the `task-rescue` skill's lens. The head repairs to the depth of the root cause, then takes one of three ends:
- it rolls the task back to a position ([Rollback positions](reference.md#rollback-positions)), and the next pass of the cycle resumes the task from there;
- it removes the task or its phase;
- it answers `ESCALATION` when the decision is not its to take, and the run ends with the alert `escalation`.

What the rescue repaired in the project's memory, the spec, the contract line, its report and the heads' writes, is committed before the next pass, so a participant on another machine sees the repair. The product's working diff is not committed: a rescue that keeps the attempt's code leaves it for the task's own landing, and the resumed task carries it to the reviewer by the iteration ref, as any round does. This is why the clean tree is the condition of a task's first start and not of its resume.

**The closure.** When a landed task was the last of its phase, `land` says so with the phase's number, and `close-phase` calls the builder with the closure's team to close that phase's deferred observations. How to dispose of them, whether they are pinned to a new phase or an existing one, is the lens of the builder's skill. The dispositions are committed before the next task, and the run reads nothing back: an observation a head leaves undisposed is for the prune's gate to catch. A head that cannot dispose because the decision is not its own answers `ESCALATION`. The `task` instance stays open until the closure's call has ended, so a stop after `land` and before the call loses nothing: the restart takes `land`'s outcome from its deposit and goes on to the closure ([Interruption](phase-closure.md#interruption)).

**The end.** When no task is open, the cycle ends and the alert `done` is sent. A halt, the person's stop and an unrecognised error send the alert `stop`, and an escalation no step answered sends `escalation`. Which alerts reach Telegram is the common setting `telegram_alerts` ([Alerts](../shared-services/settings.md#alerts)).

## Its settings

Everything here varies by team, and the files above do not change. This is an example of the scenario engine's settings; the keys and their shipped values are in [The scenario engine's settings](settings.md):

```json
{
  "roles": {
    "planner":       { "runtime": "claude", "model": "opus", "effort": "medium", "session": "task" },
    "plan-reviewer": { "runtime": "claude", "model": "opus", "effort": "high", "session": "attempt" },
    "implementer":   { "runtime": "claude", "model": "sonnet", "effort": "high", "session": "task" },
    "code-reviewer": { "runtime": "claude", "model": "opus", "effort": "high", "session": "task" },
    "builder":       { "runtime": "head", "head": { "repository": "/path/to/repo", "owner": "alice", "folder": "01" } },
    "razor":         { "runtime": "head", "head": { "repository": "/path/to/repo", "owner": "alice", "folder": "02" } },
    "navigator":     { "runtime": "head", "head": { "repository": "/path/to/skills", "owner": "alice", "folder": "09" } }
  },
  "teams": {
    "rescue":      ["navigator", "razor"],
    "close-phase": ["razor"]
  },
  "bounds": { "plan-review": 2, "build": 2 },
  "stages": { "plan-review": true }
}
```

- **A role can move.** It can go from a fresh session to Hermes, a head or the person without the scenario changing.
- **A call's team is chosen per call.** Asking a closure not to call the razor, or a rescue to call the navigator alone, is one line.
- **A project that wants another flow writes its own file.** For example, a builder who checks the remaining tasks after every task writes its own `task` or `implement` under its `.ai-factory/scenarios/`, and the engine is the same.

## The test scenario

The `test` scenario is the same shape over the roadmap's test sibling, in files of its own where the shape differs: `test`, `test-task`, `test-planning` and `test-build`, beside the `close-phase` it shares with `implement`:
- `test-planning` uses the test planner's template;
- `test-build` runs the plan's test command as a command, until the command prints `TEST_PASS`, in place of the code reviewer;
- a test roadmap has phases like any roadmap, and `test-task` lands as `task` does, so `test` closes a phase as `implement` does, with `close-phase`.

The script engine's `orchestrator test` is described in [Test mode](../script-engine/test-mode.md).
