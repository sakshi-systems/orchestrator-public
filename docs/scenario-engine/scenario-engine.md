# The scenario engine

The scenario engine runs a scenario: a declared file of steps. It knows how to run steps, cycles and conditions and how to reach whoever a step calls. It knows nothing of what a step is for (the four layers and their seams). A new scenario is a new file, and at most a new template, skill, command or program beside it. The engine does not change for it. A change that needs the engine to learn what a scenario is about is a defect in the engine.

`orchestrator run SCENARIO` starts a scenario. The engine is one of the orchestrator's two, the other being [the script engine](../script-engine/flow.md), which `orchestrator implement` and `orchestrator test` start and whose flow is written in code; the two grow beside each other over shared services. The first scenario on this engine is [the implement scenario](implement-scenario.md).

## What a scenario is

A scenario is behaviour written down as data: who is called, in what order, how many times and on what outcome. The run is the process that executes it. A scenario does not judge. Where a step needs a judgment, it calls someone who judges, and that one brings their own skill.

The orchestrator ships its scenarios, `implement`, `test`, `decompose`, `atom`, `ticket`, `retrospective` and `prune`. A project can run its own: a file of the same name in the project's `.ai-factory/scenarios/` runs in place of the shipped one, and a file of a new name is a new scenario. Either way the engine is the same.

A scenario names roles, never people or runtimes. Who plays each role is the scenario engine's setting (see [Settings](#settings)), so one scenario serves every team.

## What the engine understands

These are all the constructs the engine understands. A construct is added only when a scenario someone needs cannot be written without it.

- **Step.** One call to an executor. It ends with one outcome.
- **Sequence.** Steps run in the order the file gives. A step starts only after the one before it ends.
- **Cycle.** A cycle repeats its steps until a step returns the outcome the cycle names in `until`, neither `exhausted` nor `ESCALATION`, since only an `on` answers them. Only the cycle's own steps end it: an outcome that a step answering another step returns is never read for `until`. A cycle carries no `on`: what ends it is answered by the `on` of the step that calls the scenario it stands in ([A scenario](#a-scenario)).
  - A cycle may have a bound: how many passes it may make. The value lives in the settings, and the engine counts the passes in the run's position ([Where a run stands](#where-a-run-stands)). A cycle with no bound is unbounded. A pass that an answer ends counts as a pass.
  - A cycle that reaches its bound without its outcome ends with the outcome `exhausted`. A spent review budget is this case, so a task that does not converge is an outcome the scenario answers, not a crash of the run. A last pass that returns the `until` has converged, and the cycle does not end `exhausted`.
  - A cycle that ended `exhausted` leaves the position at the last step that ran: the last step of its last pass, or the last step that answered where an answer ended that pass. A restart makes that step again and ends `exhausted` once more, or goes on where the person has raised the bound or, for one of the cycle's own steps, where the step returns the `until`.
- **Call.** A step `scenario: <name>` runs another scenario as one step, and the outcome the called scenario ends with is the step's own, answered by the step's `on` and read by a cycle's `until` as any step's is ([A scenario](#a-scenario)).
- **Branch.** A step's `on` maps some of its outcomes to steps that answer them.
  - When the step returns one of those outcomes, its answering steps run, one after another. The answer comes before the cycle's `until`: where the answered outcome is also the `until`, the answering steps run and then the cycle has ended.
  - What remains of the sequence that holds the answered step is passed over: the rest of a cycle's pass, which then begins its next pass, or the rest of the scenario.
  - An answering step is a step of any kind but a cycle, with an `on` of its own. The `on` that holds it never answers what it returns: an `ESCALATION` its own `on` does not name climbs on past the step that holds it and ends the scenario it stands in. Where its own `on` answers an outcome, its answering steps run, then the rest of its branch is passed over, and then what its answered step passes over in turn.
  - An outcome that no `on` names goes on to the next step, except `exhausted` and `ESCALATION`, which end every enclosing cycle and scenario until an `on` names them.
- **End.** The scenario ends after its last step, after the answering steps of an outcome that passes over the rest of it, or by an outcome that ends it, as above.

## What a step calls

A step calls one of five kinds of executor: a role, a command, a program, an alert or another scenario. The engine runs another scenario itself, and knows how to reach the other four and how to read their result.

A kind declares, for each step, the argument the step reads, and a scenario holding such a step declares the argument too: the steps that read the roadmap declare `roadmap`, and the kinds map its name to the roadmap's file ([A run names its roadmap](../shared-services/named-roadmaps.md#a-run-names-its-roadmap)); a scenario that holds such a step without the argument is refused when it loads, naming the step ([Refusals](reference.md#refusals)).

### A role

A role is a name in the scenario, such as `planner`, `implementer`, `code-reviewer` or `builder`. The settings say who plays it:
- a session of Claude or Codex, with its model and effort, lasting as [Sessions](settings.md#sessions) says;
- Hermes;
- a head reached by its address;
- the person.

The scenario does not change when the settings move a role from one of these to another. The engine picks the transport for each, as [A role and who plays it](../shared-services/agent-runtime.md) describes, [A head](../shared-services/agent-runtime.md#a-head) included.

A call to a role is a short trigger: the step's template, one or two sentences naming the occasion, where the material lies and what answer is awaited. How the role does its work is its own skill or prompt, never the template's text. Where the work has a skill, the template names it to the head it calls, and the head loads it by its own rule. A rescue is written this way: the rescue step's template names the stopped task and the skill `task-rescue`, and how to rescue a task is that skill's lens; the whole team rescues by it, so the template asks the head to name it to each one that comes with it. A closure is written this way too: it names `architect-role-builder`, whose lens the disposing of a phase's observations is, to the builder alone, since that is the builder's own role, and those that come with it answer by the skills of theirs.

A call to a role opens with a sentence naming the role as the scenario writes it and the project, for every player alike, so two roles may share a template and each read it from its own height; what the role is for stays the template's and its lens's. The texts the step names follow the sentence, each under its name, and the filled template follows them.

A role step may declare `outcomes`, the words the role may end with, by the key a program's step has ([Role answers](reference.md#role-answers)). The words are the scenario's: the engine compares the answer with them and knows no meaning of theirs, and `until` and `on` are checked against them when the scenario loads. The template tells the role its words. Every role may end with `ESCALATION`, whatever its step declares. A step that declares no words ends `done`. A step that declares words ends with the one the answer says; where the answer says none, it ends `done` if `done` is among them, and otherwise the run halts and keeps nothing of the answer, so that the next start asks the role anew.

A step may name `texts`: texts the engine lays whole into the call, a skill, a role's prompt or any text with a home of its own ([Where a name resolves](reference.md#where-a-name-resolves)). The template stays the trigger and a text says how the work is done, so a player follows a skill it has not installed and would not have loaded, and a scenario may choose either way. Every player gets the texts on every call, a head included, since the engine cannot know what a head holds already. A scenario whose template names the skill instead lays no text, as the shipped atom does. The scenario names every text it needs, those a skill leans on included, and no text pulls in another; a skill's own `disable-model-invocation` does not bind, the scenario's author having chosen it. A name may be a declared argument, so one file serves steps that need different texts ([Refusals](reference.md#refusals) says what a name the run cannot find does). A skill that runs a script of its own or opens a file beside itself works only for a player that has it installed.

A role step may carry `keeps`, one of `plan`, `plan-review`, `implement` and `review`, the words [`show`](../shared-services/run-data.md#what-show-gives) gives a task's steps by. An answer the step accepts, an `ESCALATION` included, is also kept as that round of the task the run holds, in the task's artifacts, where `show`, the closure and the commands read it. The task is the value `task`, and the step reads the argument `roadmap`, so a scenario that holds such a step without declaring it is refused when it loads ([Refusals](reference.md#refusals)). Where the task has no record, the run halts before the player is called, so that no answer is paid for and lost, naming what helps, `--from-start`. A round takes the next free number of its word, and the task's record holds beside it the place that left it: an answer from the place of the word's last round replaces that round, and any other is a new round. A plan is one file, which a revision replaces. The command `run-test-command` keeps its output as a round of `test-run`, with no key ([The commands](reference.md#the-commands)).

A call can bring a team. The settings name a call's responsible role and the heads it works with. The engine sends the message to the responsible one, names the others in it, and waits for the responsible one's answer. Who works with whom is the settings' choice, and it belongs to no particular step: a closure and a rescue are composed the same way.

### A command

A command is an act the orchestrator ships, which a step calls by its name from the closed set in [The commands](reference.md#the-commands). A project's own mechanic is [a program](#a-program). The acts of the commands are:
- taking the next task from the roadmap;
- marking a task done;
- committing and pushing;
- handing the tree's state to the participants by a git ref;
- running a test command;
- saying what is closed in the project's memory, measuring its code and docs, and pruning it.

A command's outcome is a token it prints, and it may print named values beside it ([How data passes](#how-data-passes)). It leaves an account of what it did as its deposit.

### A program

A program is a project's own mechanic: a file of the project or a command installed on the machine. A step holds the program's call as a list of words ([Program steps](reference.md#program-steps)). A word may hold the placeholders of a role's template, `{team}` apart, so a program is handed the scenario's arguments, the values commands printed and the paths of earlier steps' deposits. No shell reads the words.

The program is started in the project's folder and found by the system's own rule: a first word with a `/` is a path from that folder, one without is looked for on `PATH`. It is given no input. The run waits for it to end. It is started and stopped as an agent of the run is: a person's first stop lets it finish its step, and a stop by force ends it.

The step declares the outcomes the program may return, so `until` and `on` are checked when the scenario loads. The program says which one by the last line of its standard output. That output is the step's deposit, kept as the program wrote it, so a later step, another program's among them, may read it. A program prints no named values: what a later step needs, the deposit carries. What it writes on standard error goes to the run's output.

A program that cannot be started, that exits with a status other than 0, or whose output ends in no outcome the step allows halts the run, and the next start goes on from that step. The halt's first line, which the alert carries, is the run's own and names the program by the last component of its first word; what the program wrote stands below it in the run's output. That running it again does no harm is the program's business.

The engine does nothing else around it: no roadmap, no task, no commit.

### An alert

An alert is a notification to the person through the operator channel, Telegram today. The scenario puts an alert step where it wants one, with the alert's kind. The kinds a step may name are every kind in [Alerts](../shared-services/settings.md#alerts) but `blocker` and `stop`: `blocker` is a head's own and is sent by a command of its own (A head notifies the person), and `stop` is the run's own ([Outcomes and ends](#outcomes-and-ends)). An alert of a task landed or failed names the task the run holds, the address a command printed as `task` ([How data passes](#how-data-passes)), and carries no detail where the run holds none; an alert step of another kind carries none. The machine's `telegram_alerts`, a common setting, decides which kinds are actually sent. The sending is a shared service, the one send both engines use, and a send that fails changes nothing: the step still ends `done` ([Operator notifications](../concepts/fault-handling.md#operator-notifications)). On a restart a step the position stands at sends again, so one alert may arrive twice ([Where a run stands](#where-a-run-stands)).

**What an alert says of the run.** Every alert of a run says the project, how the run went, by its first word, and how long this start of it has run. It also says which run it is: the scenario the person started and the values of its arguments, also where a called scenario holds the step. An alert that names a task leaves these two out, since the task and its roadmap say which run it is. What came of the run is the scenario's to say, in one line declared at the top of its file as `summary`, with placeholders over the values the run holds. The engine fills the line and knows nothing of what it means. Only the line of the scenario the person started is said, and it is said in every alert of the run, a halt's, a stop's and a spent cycle's included. Where the run holds no value the line names, the line is left out. After a restart the time is this start's and a value is the whole run's. The shapes are in [Alert text](reference.md#alert-text).

### A scenario

A step `scenario: <name>` calls another scenario by name. The engine runs it itself, as one step: the name resolves as `run`'s does, once for the run, the called file is loaded where the step stands, and a refusal inside it names that file. A scenario never calls back into one it is inside.

A called scenario declares the arguments it needs, and a call gives each its value: the calling scenario's, by the same name, with the ones the step wrote laid over them. The step's `arguments` names a value for a declared argument, one path component as an `--arg` value is, so one scenario can call another several times with a different value each time; where the step names none for an argument and the caller declares none of that name, the scenario is refused when it loads, naming the step and the argument. A called scenario's templates and program words name the arguments it declares itself and no others: a file says what it needs, so it runs alone as well as called.

What a call sees and leaves is one rule for a step's names and the values a command printed alike. A called scenario sees every name and value its caller holds at the call, and the caller holds afterwards what the call left, the last left winning, a callee's name possibly equal to its caller's. A call begins by emptying the names and values that the called scenario, or one it calls in turn, fills, so a second call of one scenario reads nothing the first left, and what a scenario called earlier left, which this one does not fill, still reaches it: a plan the planning left reaches the build. A value its command declares as running on through the run is no part of the emptying: a call finds it as it stands and the caller holds what the call made of it. A name the call emptied and did not fill reads empty afterwards for the caller too, its own earlier value of that name included. The run holds one set of names and one of values, with no frame of its own for a call. Where an argument and a name or value of one word meet, the argument of the scenario that holds the step is filled.

The step's outcome is the outcome of the last step that ran in the called scenario, an answering step included; for a cycle that ended by its `until`, that `until`; or the outcome that ended it, an `exhausted` or an `ESCALATION` that nothing in the called scenario answered. The caller's `on` answers it like any step's, and a cycle's `until` reads any but those two; unanswered at the top, either of the two ends the run ([Outcomes and ends](#outcomes-and-ends)). The person's stop inside a call ends the run whole ([Outcomes and ends](#outcomes-and-ends)).

## How data passes

Steps hand each other files and named values, and the engine passes nothing else:
- A step that leaves a deposit, a role's call, a command or a program, hands its result to the steps after it: a plan, a review, an answer, a command's or a program's output. A deposit has one job, and nothing is inferred from which deposits lie.
- The engine has one rule for where each deposit lies: under the place of the step that left it in the run's record, which holds the pass it was made in, so the review of the second round lies beside the review of the first and never replaces it ([The files](../shared-services/reference/head-exchange.md#the-files)). The place is for where the run stands; the name is for reading.
- A step that leaves a deposit may carry a `name`. When the step returns, the engine keeps the place of its deposit under that name in the run's record, replacing what an earlier pass of the step left, and fills the placeholder of that name in a later step's template or program words with the deposit's path ([Templates and placeholders](reference.md#templates-and-placeholders)), so neither a scenario nor a skill spells out a path. A step that leaves no deposit refuses a name ([Refusals](reference.md#refusals)).
- The engine reads a deposit only for its outcome: a word the step declares, or `ESCALATION`, on the answer's last lines, the token a command prints, or the last line of a program's output. It reads nothing else of a deposit.
- A command may print, beside its token, named values, such as the task it took. The engine keeps each value under its name and fills the placeholder of that name in a later step's template or program words, a called scenario's included, without knowing what the value means.
- The names and the values are the run's own, one set for every scenario it runs: a called scenario sees what its caller holds, and the caller holds what the call left ([A scenario](#a-scenario)).

## Where a run stands

The engine keeps a record of the run outside every tree the run commits, since it changes at every step and inside a tree it would ride into every commit, under the state root beside the head exchange ([The exchange directory](../shared-services/reference/head-exchange.md#the-exchange-directory), [The run's record](reference.md#the-runs-record)). It is keyed by the project, as the head exchange keys by the digest of the project's resolved path, the top scenario, and the values of the scenario's declared arguments, the roadmap among them where the scenario declares it. So two runs of one scenario on two roadmaps never share a record, and a scenario that declares no argument is keyed by its name alone. It holds the run's position, the path of steps from the top scenario down, each step by its place in its scenario's file and a cycle's pass beside it, the steps of a called scenario following the step that calls it, never resting on the calling step itself, and a rollback target, the place of each named deposit and of each name a command printed, the text of each value a command printed, the names and the values the step at each place it has moved to was handed and the session each role goes on in, each field with one writer, and the files of its calls to heads, named by the position ([The files](../shared-services/reference/head-exchange.md#the-files)). The position is written before a step starts and moved on when the step ends, as the script engine records its step before each call, the name and the printed values of a step that returned going into the same replacement as the move, and the emptying a call begins with going into the same replacement as the move into it ([A scenario](#a-scenario)), and a cycle's bound counts the passes it records, each call counting its cycles' passes from 1. The run is done when the top scenario has reached its end by its steps, which the engine sees without a word of the domain, and the record is removed only then: moving on from the last step is its removal. An end by an unanswered `ESCALATION`, by `exhausted` unanswered, by a halt, by the person's or the usage watcher's stop, or by an unrecognised error keeps it, those ends being resumable ([Outcomes](../concepts/outcomes.md)), so the next run of the same key goes on from it, a run started with `--from-start` removes the kept record of its key first ([The command](reference.md#the-command)), and a later run after a finished one starts at the top. A task's record is the commands' ([A task's record and its resume](../shared-services/resume.md)) and holds no position of the engine.

On a restart the engine reads the run's record and goes on from its position; a recorded path whose steps the scenario's files no longer hold halts the run, naming the record and the step it could not find. A restart inside a called scenario goes on inside it and, when it ends, with the caller's `on`, `until` and next step; it neither empties again nor finds what stood before the call. A role with a session goes on in the one the record holds ([Sessions](settings.md#sessions)). The steps the position has passed are not looked at, whatever they left. A call to a head is sent at least once: the run looks for its answer first and reads it where it lies, waits where the head exchange holds the send, and sends again where it cannot tell whether a send went out: a head that receives a call it has already taken up does not do its work again, as the head exchange states ([Head exchange](../shared-services/reference/head-exchange.md#the-life-of-a-call)); a call to a Claude, Codex or Hermes player that died with the run is made again, since nothing of it can be waited for, in the session that stood before it. A step the position stands at runs again, as any step does: a program is started again, and a command that changes the world finds its effect already made and does not make it twice, a repeated commit or landing pushing what an earlier push did not carry to the remote ([Git repository](../shared-services/reference/target-project.md#git-repository)), and a repeat prints the same outcome and named values the first run would have, found in the world and not in a record: for `land`, the task's mark in the roadmap, its commit and whether it was its phase's last, so a repeated `land` prints `phase-done` with its `phase`. A value that runs on through the run comes from the run's record: a repeat counts from what the step was first handed, so nothing is counted twice. The values a step needs on a resume come from the run's record, the places of the named deposits and the printed values, from the run's key and the files, the declared arguments of every call, and from the task's record, the task's address. The position is written only by the engine, before and after each step, and with each position it writes, the engine sets in the same replacement the names and the values it holds at that move under that place in the record's `held`, so that a step the run goes back to is handed what it was first handed, a name that was empty then empty again ([The run's record](reference.md#the-runs-record)). A session is written only by the role step, after an answer it accepts and at an escalation, and dropped when a rollback target is taken; the rollback target is written only by `rollback`, and it is absent otherwise. `rollback` records the target, the step and pass the task goes on from, first, then removes the task's rounds from that step on and then the files of the run's calls from it on, sparing the call the position names, so a stop between the acts leaves a target and the step runs again over what is left, never artifacts gone and no target; it does not move the position. It is given between runs or by the head whose call the run waits on ([Rolling a task back](../shared-services/run-data.md#rolling-a-task-back)).

The target is taken as one move. A target whose place has no entry in `held` halts the run, naming the target and the record, before anything is removed. Otherwise the record removes the files of the calls of every place from the target on, the target's own deposit among them, sparing nothing, so the target step never reads a leftover deposit or answer as its own; then, in one replacement, it writes the target as the position and the names and the values of the target's entry as the run's, drops the entries of the places after the target, the target's own staying, drops each session whose last turn stands at or after the target and clears the target. The files go before the keys, so a stop between the two leaves a record that still names every place to be removed. A run takes it at its start, whatever the position it left. Inside a run it takes it at the first move after which the run stands outside every `on` branch that holds the step it leaves and does not hold the target, so the steps still left in such a branch run first; where no such branch holds that step, at the next move; and where the top scenario ends with no move left, before the record is removed. A climbing end takes none and leaves it to the next start, which takes it at once, as it does after a stop at a move that stands before the steps left in such a branch; those steps then do not run. Taking it is a move: a stop is asked after it, and the run goes on from the record as re-read, as a restart does. With no target the engine goes on to the scenario's next step ([Rollback positions](reference.md#rollback-positions)).

The engine keeps no other state of its own.

## Outcomes and ends

- **An outcome** is what a step returns. The scenario routes on it with `until` and `on`. The engine knows only the outcomes it returns itself, `exhausted` for a spent cycle and `done` for a step that ends with no token, `ESCALATION`, which any role may return, the tokens a command prints, and the words a role's or a program's step declares.
- **An escalation** is the outcome `ESCALATION`. Any role may return it, and so may a member of a call ([Escalation](../shared-services/escalation.md)). A step's `on` may answer it. Unanswered, it ends the scenario it stands in as an escalation at once, at the step that returned it: nothing after it runs, the record stays where the step stands and a stop requested during the step does not hide it. At the top it ends the run, and the run sends the alert `escalation`. In the implement scenario that is the escalation of a head in a rescue or a closure, having none above it but the person ([Escalation](../shared-services/escalation.md#what-happens-next)); in the test scenario, besides a closure's head, a task role's escalation reaches the top, no step there answering it ([The test scenario](implement-scenario.md#the-test-scenario)).
- **An exhausted cycle** that no step answers ends the scenario it stands in, and at the top the run, as a failure, as a spent budget ends the script engine's run ([A stop](../script-engine/flow.md#a-stop)): the person is told by the alert `task-fail`, the run's record stays, and a stop requested during the cycle's last step does not hide it ([Outcomes](../concepts/outcomes.md)).
- **A halt** is a fault outside the work: a network failure, a head that cannot be reached ([Fault handling](../concepts/fault-handling.md)). No step answers it. The run ends at once and sends the alert `stop`.
- **The person's stop** ends the run after the step in progress and sends the alert `stop`. The usage watcher's stop at a threshold is the same stop ([Usage limits](../shared-services/usage-limits.md#the-watcher)).
- **An unrecognised error** ends the run with the error and sends the alert `stop`; no step answers it.

These alerts are the run's own, the script engine's ([The alerts](../script-engine/flow.md#the-alerts)). An end the steps reach sends nothing of its own, so a scenario that wants the alert `done` writes the step.

## Settings

Everything that varies between teams and projects lives in the scenario engine's own [settings](settings.md), and the scenario stays the same. What both engines share on a machine is in the [common settings](../shared-services/settings.md).
- who plays each role, with runtime, model and effort;
- how long a role's session lasts;
- the composition of each call: the responsible role and the heads it works with;
- the bound of each cycle.

## Shared services beneath

The engine reaches its executors through the shared services, code that exists apart from it and serves the script engine as well:
- the agent runtimes;
- the courier and the head exchange;
- the iteration ref, which hands the tree's state to a reviewer as a commit of the run's repository, without leaving a commit in history;
- the Telegram send;
- git;
- a task's record and the commands over a run's data.

A scenario does not rewrite these. The engine calls them where a scenario says.

## Beside the script engine

`orchestrator implement` and `orchestrator test` are the script engine's, with a flow of its own in code ([The script engine](../script-engine/flow.md)). The scenario engine takes only `orchestrator run`, with the arguments its scenario declares, and the agent that starts a run chooses the engine. A task one engine began is resumed only by that engine ([A task's record and its resume](../shared-services/resume.md#who-holds-the-task)).

The file's keys, the literals and the refusals are in the [scenario engine reference](reference.md).
