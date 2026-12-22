# The scenario engine

The scenario engine runs a scenario: a declared file of steps. It knows how to run steps, cycles and conditions and how to reach whoever a step calls. It knows nothing of what a step is for (the four layers and their seams). A new scenario is a new file, and at most a new template, skill or command beside it. The engine does not change for it. A change that needs the engine to learn what a scenario is about is a defect in the engine.

`orchestrator run SCENARIO` starts a scenario. The engine is one of the orchestrator's two, the other being [the script engine](../script-engine/flow.md), which `orchestrator implement` and `orchestrator test` start and whose flow is written in code; the two grow beside each other over shared services. The first scenario on this engine is [the implement scenario](implement-scenario.md).

## What a scenario is

A scenario is behaviour written down as data: who is called, in what order, how many times and on what outcome. The run is the process that executes it. A scenario does not judge. Where a step needs a judgment, it calls someone who judges, and that one brings their own skill.

The orchestrator ships its scenarios, `implement` and `test`. A project can run its own: a file of the same name in the project's `.ai-factory/scenarios/` runs in place of the shipped one, and a file of a new name is a new scenario. Either way the engine is the same.

A scenario names roles, never people or runtimes. Who plays each role is the scenario engine's setting (see [Settings](#settings)), so one scenario serves every team.

## What the engine understands

These are all the constructs the engine understands. A construct is added only when a scenario someone needs cannot be written without it.

- **Step.** One call to an executor. It ends with one outcome.
- **Sequence.** Steps run in the order the file gives. A step starts only after the one before it ends.
- **Cycle.** A cycle repeats its steps until a step returns the outcome the cycle names in `until`.
  - A cycle may have a bound: how many passes it may make. The value lives in the settings, and the engine counts the passes.
  - A cycle that reaches its bound without its outcome ends with the outcome `exhausted`. A spent review budget is this case, so a task that does not converge is an outcome the scenario answers, not a crash of the run.
- **Branch.** A step's `on` maps some of its outcomes to steps that answer them.
  - When the step returns one of those outcomes, its answering steps run.
  - What remains of the enclosing sequence is passed over: the rest of a cycle's pass, which then begins its next pass, or the rest of the scenario.
  - An outcome that no `on` names goes on to the next step, except `exhausted` and `ESCALATION`, which end every enclosing cycle and scenario until an `on` names them.
  - The scenario's own top-level `on` answers how the whole run ends: `ESCALATION`, `halt`, `stop` and `error`. This is where a scenario puts the alerts of those endings.
- **Stage.** A step may name a stage, such as `plan-review`. A cycle may name one too, and a cycle whose stage is off is passed over whole ([Refusals](reference.md#refusals) says which stages on a cycle's steps are refused). The settings turn each stage on or off, and a step of a stage that is off is passed over. This is how a setting changes what runs without changing the file.
- **End.** The scenario ends after its last step, or by an outcome that ends it, as above.

## What a step calls

A step calls one of four kinds of executor. The engine knows how to reach each kind and how to read its result.

A kind declares the argument it reads, and a scenario holding a step of that kind declares the argument too: the kinds that read the roadmap declare `roadmap` and map its name to the roadmap's file ([A run names its roadmap](../shared-services/named-roadmaps.md#a-run-names-its-roadmap)); a scenario that holds such a step without the argument is refused when it loads, naming the step ([Refusals](reference.md#refusals)).

### A role

A role is a name in the scenario, such as `planner`, `implementer`, `code-reviewer` or `builder`. The settings say who plays it:
- a fresh session of Claude or Codex, with its model and effort;
- Hermes;
- a head reached by its address;
- the person.

The scenario does not change when the settings move a role from one of these to another. The engine picks the transport for each, as [A role and who plays it](../shared-services/agent-runtime.md) describes, [A head](../shared-services/agent-runtime.md#a-head) included.

A call to a role is a short trigger: the step's template, one or two sentences naming the occasion, where the material lies and what answer is awaited. How the role does its work is its own skill or prompt, never the template's text. A rescue is written this way: the rescue step's template names the stopped task, and how to rescue a task is the `task-rescue` skill's lens. A closure is written this way too.

A call can bring a team. The settings name a call's responsible role and the heads it works with. The engine sends the message to the responsible one, names the others in it, and waits for the responsible one's answer. Who works with whom is the settings' choice, and it belongs to no particular step: a closure and a rescue are composed the same way.

### A command

A command is a program the step runs, such as:
- taking the next task from the roadmap;
- marking a task done;
- committing and pushing;
- handing the tree's state to the participants by a git ref;
- running a test command.

A command's outcome is a token it prints.

### An alert

An alert is a notification to the person through the operator channel, Telegram today. The scenario puts an alert step where it wants one, with the alert's kind. The machine's `telegram_alerts`, a common setting, decides which kinds are actually sent ([Alerts](../shared-services/settings.md#alerts)). The sending is a shared service, the one send both engines use ([Operator notifications](../concepts/fault-handling.md#operator-notifications)).

### A scenario

A step can call another scenario by name. It runs as one step, and its end is the step's outcome. A called scenario sees the named values its caller holds at the call, those a command printed earlier, the run's declared arguments and the engine's own, and fills its templates from them; what it prints in turn its caller sees after it ends. The step may also pass values of its own to the called scenario's declared arguments, checked as `--arg` is checked, so one scenario can call another several times with a different value each time. The values the call is made with, its caller's and its own, are the ones the engine records in the position.

## How data passes

Steps hand each other files and named values, and the engine passes nothing else:
- Every step that answers, a role's call and every command, leaves a deposit: a plan, a review, an answer, a command's output. A deposit has one job, to hand a step's result to the steps after it, and nothing is inferred from which deposits lie.
- The engine has one rule for where each deposit lies: under the name of the step that left it, in the pass it was made in, so the review of the second round lies beside the review of the first and never replaces it. A step reads earlier deposits by those names, so neither a scenario nor a skill spells out a path.
- The engine reads a deposit only for its outcome: a token on the answer's last line, such as `PLAN_REVIEW_PASS`, `REVIEW_PASS` or `ESCALATION`, or the token a command prints. It never reads a deposit's content.
- A command may print, beside its token, named values, such as the task it took. The engine keeps each value under its name and fills the placeholder of that name in a later step's template, a called scenario's included ([A scenario](#a-scenario)), without knowing what the value means.

## Where a run stands

The engine keeps a record of the run outside every tree the run commits, since it changes at every step and inside a tree it would ride into every commit, under the state root beside the head exchange ([The exchange directory](../shared-services/reference/head-exchange.md#the-exchange-directory), [The run's record](reference.md#the-runs-record)). It is keyed by the project, as the head exchange keys by the digest of the project's resolved path, the top scenario, and the values of the scenario's declared arguments, the roadmap among them where the scenario declares it. So two runs of one scenario on two roadmaps never share a record, and a scenario that declares no argument is keyed by its name alone. It holds the run's position, the path of steps from the top scenario down, the scenario, the step by its place in the scenario's file, the cycle's pass, and for each called scenario its own step and pass with the values it was called with, and a rollback target, each field with one writer, and the files of its calls to heads, named by the position ([The exchange directory](../shared-services/reference/head-exchange.md#the-exchange-directory)). The position is written before a step starts and moved on when the step ends, as the script engine records its step before each call, and a cycle's bound counts the passes it records. The run is done when the top scenario has reached its end by its steps, which the engine sees without a word of the domain, and the record is removed only then: moving on from the last step is its removal. An end by an unanswered `ESCALATION`, by `exhausted` unanswered, by a halt, by the person's or the usage watcher's stop, or by an unrecognised error keeps it, those ends being resumable ([Outcomes](../concepts/outcomes.md)), so the next run of the same key goes on from it, a run started with `--from-start` removes the kept record of its key first ([The command](reference.md#the-command)), and a later run after a finished one starts at the top. A task's record is the commands' ([A task's record and its resume](../shared-services/resume.md)) and holds no position of the engine.

On a restart the engine reads the run's record and goes on from its position; a recorded path whose steps the scenario's file no longer holds halts the run, naming the record and the step it could not find. The steps the position has passed are not looked at, whatever they left. A call to a head is sent at least once: the run looks for its answer first and reads it where it lies, waits where the head exchange holds the send, and sends again where it cannot tell whether a send went out: a head that receives a call it has already taken up does not do its work again, as the head exchange states ([Head exchange](../shared-services/reference/head-exchange.md#the-life-of-a-call)); a call to a Claude, Codex or Hermes player that died with the run is made again, since nothing of it can be waited for. A step the position stands at runs again, as any step does: a command that changes the world finds its effect already made and does not make it twice, and a repeat prints the same outcome and named values the first run would have, found in the world and not in a record: for `land`, the task's mark in the roadmap, its commit and whether it was its phase's last, so a repeated `land` prints `phase-done` with its `phase`. The values a step needs on a resume come from the run's record, the values its position was reached with, and from the task's record, the task's address. The position is written only by the engine, before and after each step; the rollback target only by `rollback`, and it is empty otherwise. `rollback` records the target, the step and pass the task goes on from, first, and then removes the artifacts from that step on, so a stop between the two leaves a target and the step runs again over what is left, never artifacts gone and no target; it does not move the position. At the next boundary the engine first finishes removing the artifacts from the target step on, the removal a stop may have cut short, so the target step never reads a leftover deposit or answer as its own, and only then moves the position to the target and clears it: inside a run, when the call the rollback was made from has ended, the head's answer and then the rescue's `commit`; between runs, at the next run's start. With no target the engine goes on to the scenario's next step ([Rollback positions](reference.md#rollback-positions)).

The engine keeps no other state of its own.

## Outcomes and ends

- **An outcome** is what a step returns. The scenario routes on it with `until` and `on`. The engine knows only the outcomes it returns itself, `exhausted` for a spent cycle and `done` for a step that ends with no token, and the tokens executors print.
- **An escalation** is the outcome `ESCALATION`. Any role may return it, and so may a member of a call ([Escalation](../shared-services/escalation.md)). A step's `on` may answer it. Unanswered, it ends the scenario as an escalation, which in the shipped scenarios is the escalation of a head, a rescue or a closure having none above it but the person ([Escalation](../shared-services/escalation.md#what-happens-next)).
- **A halt** is a fault outside the work: a network failure, a base commit missing from the remote ([Fault handling](../concepts/fault-handling.md)). No step's `on` answers it. The run ends at once, after the scenario's top-level `on: halt`.
- **The person's stop** ends the scenario after the step in progress, after its top-level `on: stop`. The usage watcher's stop at a threshold is the same stop ([Usage limits](../shared-services/usage-limits.md#the-watcher)).
- **An unrecognised error** ends the scenario after its top-level `on: error`.

## Settings

Everything that varies between teams and projects lives in the scenario engine's own [settings](settings.md), and the scenario stays the same. What both engines share on a machine is in the [common settings](../shared-services/settings.md).
- who plays each role, with runtime, model and effort;
- whether a role's session continues across tasks;
- the composition of each call: the responsible role and the heads it works with;
- the bound of each cycle;
- whether the stages a scenario offers run, such as the plan review.

## Shared services beneath

The engine reaches its executors through the shared services, code that exists apart from it and serves the script engine as well:
- the agent runtimes;
- the courier and the head exchange;
- the iteration ref, which hands the tree's state to a participant on another machine without leaving a commit in history;
- the Telegram send;
- git;
- a task's record and the commands over a run's data.

A scenario does not rewrite these. The engine calls them where a scenario says.

## Beside the script engine

`orchestrator implement` and `orchestrator test` are the script engine's, with a flow of its own in code ([The script engine](../script-engine/flow.md)). The scenario engine takes only `orchestrator run`, with the arguments its scenario declares, and the agent that starts a run chooses the engine. A task one engine began is resumed only by that engine ([A task's record and its resume](../shared-services/resume.md#who-holds-the-task)).

The file's keys, the literals and the refusals are in the [scenario engine reference](reference.md).
