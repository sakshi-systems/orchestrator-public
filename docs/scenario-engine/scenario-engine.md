# The scenario engine

The scenario engine runs a scenario: a declared file of steps. It knows how to run steps, cycles and conditions and how to reach whoever a step calls. It knows nothing of what a step is for. A new scenario is a new file, and at most a new template, skill or command beside it. The engine does not change for it. A change that needs the engine to learn what a scenario is about is a defect in the engine.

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

A step can call another scenario by name. It runs as one step, and its end is the step's outcome.

## How data passes

Steps hand each other files and named values, and the engine passes nothing else:
- A role's call and a command that changes the world leave a deposit: a plan, a review, an answer, a command's output. A called scenario leaves two, one when it starts and one when it ends. A command that only reads leaves none: its values are taken from its output as it runs, and it runs again on a restart. An alert leaves none either.
- The engine has one rule for where each deposit lies: under the name of the step that left it, within the instance and the round it belongs to. A step reads earlier deposits by those names, so neither a scenario nor a skill spells out a path.
- The engine reads a deposit only for its outcome: a token on the answer's last line, such as `PLAN_REVIEW_PASS`, `REVIEW_PASS` or `ESCALATION`, or the token a command prints, with the named values it printed. It never reads a deposit's content.
- A command may print, beside its token, named values, such as the task it took. The engine keeps each value under its name and fills the placeholder of that name in a later step's template, without knowing what the value means.

A called scenario is a step that deposits twice: when it starts, the values it is called with, which name its instance, and when it ends, its outcome, as a role's call leaves its answer. Each run of a called scenario is an instance, keyed by the scenario and those values, `instances/<scenario>/<values>`; its steps' deposits lie in it, by step and pass. An instance whose start deposit lies and whose end deposit does not is open, and its having reached its end is that end deposit lying, so a step that leaves none, an alert, decides nothing.

A cycle repeats the names of its steps, so a pass is told apart by what the deposits carry: the instance and its round, which each deposit holds on disk, so the review of the second round lies beside the review of the first and never replaces it. The engine stores no pass and resets nothing when a pass begins, and a cycle's bound counts the passes whose deposits already lie.

A deposit is also how a started-again scenario knows what is done. Steps run one at a time, so at most one chain of instances is open. On a restart the engine walks from the top scenario, taking each deposited step's outcome, its token and the named values it printed, in place of running it, so `on`, `until` and stages route as they did, and it runs the first step it reaches that has no deposit. A called scenario's step that finds its start deposit enters that instance with the values recorded there, not with what a command that only reads has just printed again, and finishes it before its caller goes on; that is how the one open instance is found, with no search:
- **A role's call and a command that changes the world** are not run again while their deposit lies, a rollback removing it ([Rollback positions](reference.md#rollback-positions)); **a command that only reads** runs again ([The commands](reference.md#the-commands) says which each command is).
- **A call whose message was sent and has no answer** is waited for and never sent twice, the head exchange holding the sent call (Head exchange); an unsent one is sent.

The engine keeps no other state of its own. A task's identity, its base and its sessions are in the task's record, which both engines share ([A task's record and its resume](../shared-services/resume.md)).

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

`orchestrator implement` and `orchestrator test` are the script engine's, with a flow of its own in code ([The script engine](../script-engine/flow.md)). The scenario engine takes only `orchestrator run`, with its `--roadmap` and its declared arguments, and the agent that starts a run chooses the engine. A task one engine began is resumed only by that engine ([A task's record and its resume](../shared-services/resume.md#who-holds-the-task)).

The file's keys, the literals and the refusals are in the [scenario engine reference](reference.md).
