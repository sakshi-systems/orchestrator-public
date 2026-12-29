# Head exchange reference

[A role and who plays it — A head](../agent-runtime.md#a-head) governs behaviour. This page holds its values: where a call's files lie, their names, the message, the wait and the answer command.

## The exchange directory

The files of a scenario-engine run's calls to heads lie inside the run's record ([Where a run stands](../../scenario-engine/scenario-engine.md#where-a-run-stands)), outside every target tree, under the state root beside the invocation evidence, and when the record is removed its calls go with it. A new run, or one started with `--from-start`, has the same place for a call as before and a new message, whose answer path is its own ([The files](#the-files)). The files of the script engine's calls to heads, which keeps no run record, lie under `~/.local/state/orchestrator/exchanges/<digest>/`, with the same exclusions; `<digest>` is the SHA-256 hexadecimal digest of the project's resolved path, symlinks included.

## The files

Every call has three files:

| File | Content |
|---|---|
| `<name>.<id>.message.md` | The message, written whole before the send |
| `<name>.<id>.sent` | An empty file, written after the courier reports a send |
| `<name>.<id>.answer` | The deposit: the head's answer, UTF-8 |

`<id>` is the message's own, 32 hexadecimal characters, and stands after the call's name. A run mints one with a message and only where no message stands for the call; a restart finds the standing message by the call's name and takes its id. So an answer to an old message lies at a path no later message has, and the first deposit still wins for the message that stands.

How a call is named depends on the engine that makes it.

**A call of the scenario engine,** a role of a task played by a head, a rescue, a closure, any other. The call is named by its position inside the run's record, the path of steps down to it, each step by its place in its scenario's file with its executor's value beside it for reading: `calls/<path>`. A step is `<index>-<value>`, its index among the file's steps. A program's step is `<index>-program`, whatever its call. A step in a cycle follows the cycle's step as `<index>-cycle/<pass>/<step>`, and a step in an `on` branch follows the step it answers as `<index>-<value>/<outcome>/<step>`; a called scenario's steps follow its own step in the same way. The place is stable while the file is unedited, and an edited file halts the resume.
- The closure of the third task's phase, in the shipped `implement`, is `calls/0-cycle/3/1-task/3-land/phase-done/1-close-phase/0-builder`: the cycle's third pass, `task`, its `land`, the `close-phase` its `phase-done` answers, and that scenario's `builder`.
- The rescue of that task after its plan review is spent is `calls/0-cycle/3/1-task/1-planning/exhausted/1-rescue/0-builder`, and after its build is spent `calls/0-cycle/3/1-task/2-build/exhausted/1-rescue/0-builder`, which differ in the step the `on` branch answers, though both call `rescue`.

**The answer of a role step** is copied for every player, a head's included, to `<name>.answer`, with no id: the run writes the text the player returned there, whole through a temporary sibling and replacing what stands. It is the step's deposit, and a head's own deposit, at its id's path, is read from there. A command's deposit lies in the same way at `<name>.answer`, and what it holds is in [The commands](../../scenario-engine/reference.md#the-commands). So does a program's, which is what the program wrote on its standard output ([Program steps](../../scenario-engine/reference.md#program-steps)).

Two runs never share a call: each has a record of its own, keyed by the project, the top scenario and the values the run was started with, the declared `roadmap` value among them, so the two default roadmaps, `ROADMAP.md` and `ROADMAP_TESTS.md`, never meet, and two passes of one cycle never share a call either.

**A role of a task played by a head in the script engine.** The call is named by the artifact its answer becomes: the artifact's path relative to `.ai-factory`, without its suffix, the file's name prefixed with the role, whose last number is the round, the files carrying the id after it. A planner's revision is named by the plan review it answers. For the code reviewer's first review of the task `01-slug` on the default roadmap, the name is `reviews/code_reviewer-01-slug-review-1`. For the implementer's first round it is `reviews/implementer-01-slug-implementer-1`.

## The life of a call

- **A deposit that stands** is read as the answer, and nothing is sent.
- **A sent marker that stands** says the send went out, and the run only waits.
- **A call is sent at least once.** The run looks for the answer before it sends; where the run cannot tell whether a send went out, a crash having fallen between the send and its marker, it sends again, the message that stands as it stands. The message names its call, and a head that receives a call it has already taken up does not do its work again, its own judgment, and answers explicitly that the work is done, never staying silent, since the run waits for an answer and silence is none; a head takes one message per turn, in order, so the repeat waits in its queue until the turn doing the work has ended and its answer, the result, is deposited and wins, and an answer that says there is nothing more to do comes second and is valid. The answer has one place per call, so a head that answers a duplicate writes into the same place, the first deposit wins and the second answer changes nothing.
- **An `ESCALATION` that nothing answers and an `exhausted` cycle that nothing answers take their call's files with them** when they end the run, the exhausted cycle's being those of the call its last step stood at, a step that made no call leaving none; the run's end prints an escalation's excerpt, and the next run asks anew and never reads the standing answer to end again. So does an answer that says none of the words its step requires ([Role answers](../../scenario-engine/reference.md#role-answers)).
- **A message is written whole,** through a temporary sibling and a rename, so a message that stands is never a cut one.
- **Nothing compares a stored message with the message the call would send now.** A call whose files stand is taken as it stands.
- **The files of the exchange are never removed on reading the answer,** so a restart before the position moves finds the answer and sends nothing. A passed call's files stand and nothing reads them: they go with the run's record, or, for a task of the scenario engine, from the step a rollback takes it back to on, or, in the script engine, when the task starts afresh, is rolled back, ends or is swept, or when a plan review fails on its last attempt, a role step's copy going with the record too. A rollback spares the call the position names, whose head may still answer it, until the engine takes the target. A removal takes the message first, so a stop in the middle leaves no message and the call is gone.
- **An answer whose message is gone is refused,** and the head is told so: the command writes only where the message beside the deposit path stands. Safety rests on the id alone, and a message that goes between the check and the write leaves an answer lying unread.

## The message

A role's message holds, in order:
1. a sentence naming the role and the project's absolute path, and a second saying that the project's settings, in the file it names by its absolute path, name this head for that role, a fact that grants nothing;
2. `## Instructions`, the role's instructions verbatim, the shared execution instructions left out ([A head](../agent-runtime.md#a-head));
3. `## Assignment`, the assignment as every player receives it;
4. `## How to answer`.

A role step that a head plays gets the role's message, its assignment being the template filled, opened by the sentence that names the role and the project, as it is for every player ([A role](../../scenario-engine/scenario-engine.md#a-role)), the template's placeholders filled ([Templates and placeholders](../../scenario-engine/reference.md#templates-and-placeholders)).

`## How to answer` names the answer command by its absolute path and the deposit's absolute path, the message's own, each quoted for the shell. It says that the command's input is the answer; that an answer is owed in every case, the run waiting for it with no bound and reading nothing of the head's chat; and that a head that will not or cannot do the work gives as its answer its reason under a `## Escalation` heading, `ESCALATION` following on its own last line.

The line the run hands the courier is one sentence carrying the message file's absolute path, and nothing else of the message.

## The wait

The run looks for the deposit every **2 seconds**, with no bound. A deposit is read once its file exists, and the file appears whole.

## The answer command

```text
orchestrator-answer DEPOSIT_PATH
```

`orchestrator-answer` is a console script beside `orchestrator` and `orchestrator-launch`, which a head runs from its own chat. The message names it by its absolute path, in the directory of the Python that runs the orchestrator. An engine whose run calls a head checks at its start that this file exists and is executable, and halts before any task or step when it does not ([A head](../agent-runtime.md#a-head)).

`DEPOSIT_PATH` is the `.answer` file the message names, and the answer is read from standard input as UTF-8. The command writes the answer to a temporary sibling and links it into place, so the deposit appears whole and a second command at the same moment leaves the first answer.

It exits with status `0` when it deposits. It exits with status `1`, prints one line on standard error and writes nothing when:
- the input is empty or only whitespace, or not valid UTF-8;
- the path does not end in `.answer`;
- the message beside the deposit path, of the same name and id, does not stand, the call it names being gone;
- a deposit already exists at the path;
- the deposit cannot be written.
