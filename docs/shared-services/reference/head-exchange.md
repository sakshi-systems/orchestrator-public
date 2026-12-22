# Head exchange reference

[A role and who plays it — A head](../agent-runtime.md#a-head) governs behaviour. This page holds its values: where a call's files lie, their names, the message, the wait and the answer command.

## The exchange directory

The files of a scenario-engine run's calls to heads lie inside the run's record ([Where a run stands](../../scenario-engine/scenario-engine.md#where-a-run-stands)), outside every target tree, under the state root beside the invocation evidence, so a new run, or one started with `--from-start`, has a new record and so a new place for its calls, and when the record is removed its calls go with it. The files of the script engine's calls to heads, which keeps no run record, lie under `~/.local/state/orchestrator/exchanges/<digest>/`, with the same exclusions; `<digest>` is the SHA-256 hexadecimal digest of the project's resolved path, symlinks included.

## The files

Every call has three files:

| File | Content |
|---|---|
| `<name>.message.md` | The message, written before the send |
| `<name>.sent` | An empty file, written after the courier reports a send |
| `<name>.answer` | The deposit: the head's answer, UTF-8 |

How a call is named depends on the engine that makes it.

**A call of the scenario engine,** a role of a task played by a head, a rescue, a closure, any other. The call is named by its position inside the run's record, the path of steps down to it, each step by its place in its scenario's file with its executor's value beside it for reading: `calls/<path>`. A step is `<index>-<value>`, its index among the file's steps. A step in a cycle follows the cycle's step as `<index>-cycle/<pass>/<step>`, and a step in an `on` branch follows the step it answers as `<index>-<value>/<outcome>/<step>`; a called scenario's steps follow its own step in the same way. The place is stable while the file is unedited, and an edited file halts the resume.
- The closure of the third task's phase, in the shipped `implement`, is `calls/0-cycle/3/1-task/3-land/phase-done/1-close-phase/0-builder`: the cycle's third pass, `task`, its `land`, the `close-phase` its `phase-done` answers, and that scenario's `builder`.
- The rescue of that task after its plan review is spent is `calls/0-cycle/3/1-task/1-planning/exhausted/1-rescue/0-builder`, and after its build is spent `calls/0-cycle/3/1-task/2-build/exhausted/1-rescue/0-builder`, which differ in the step the `on` branch answers, though both call `rescue`.

Two runs never share a call: each has a record of its own, keyed by the project, the top scenario and the values the run was started with, the declared `roadmap` value among them, so the two default roadmaps, `ROADMAP.md` and `ROADMAP_TESTS.md`, never meet, and two passes of one cycle never share a call either.

**A role of a task played by a head in the script engine.** The call is named by the artifact its answer becomes: the artifact's path relative to `.ai-factory`, without its suffix, the file's name prefixed with the role, whose last number is the round. A planner's revision is named by the plan review it answers. For the code reviewer's first review of the task `01-slug` on the default roadmap, the name is `reviews/code_reviewer-01-slug-review-1`. For the implementer's first round it is `reviews/implementer-01-slug-implementer-1`.

## The life of a call

- **A deposit that stands** is read as the answer, and nothing is sent.
- **A sent marker that stands** says the send went out, and the run only waits.
- **A call is sent at least once.** The run looks for the answer before it sends; where the run cannot tell whether a send went out, a crash having fallen between the send and its marker, it sends again. The message names its call, and a head that receives a call it has already taken up does not do its work again, its own judgment, and answers explicitly that the work is done, never staying silent, since the run waits for an answer and silence is none; a head takes one message per turn, in order, so the repeat waits in its queue until the turn doing the work has ended and its answer, the result, is deposited and wins, and an answer that says there is nothing more to do comes second and is valid. The answer has one place per call, so a head that answers a duplicate writes into the same place, the first deposit wins and the second answer changes nothing.
- **Nothing compares a stored message with the message the call would send now.** A call whose files stand is taken as it stands.
- **The three files are removed once the run's position has moved past the call,** never on reading the answer, so a restart before the move finds the answer and sends nothing. A call's files lie inside the run's record and are named by its position, so a new run, or `--from-start`, has a new place for its calls, and when the record is removed its calls go with it. An answer for a call that no longer exists is refused, there being no place to write it, so a late duplicate never reaches another run's or a later call's place.
- **The leftovers of a script-engine task's calls that never got an answer** are removed when the task starts afresh and when it ends.

## The message

A role's message holds, in order:
1. a sentence naming the role and the project's absolute path;
2. `## Instructions`, the role's complete instructions verbatim;
3. `## Assignment`, the assignment as every player receives it;
4. `## How to answer`.

A scenario's call holds:
1. a sentence naming the call's occasion and the project's absolute path;
2. its template with the placeholders filled ([Templates and placeholders](../../scenario-engine/reference.md#templates-and-placeholders));
3. the same `## How to answer`.

`## How to answer` names the answer command by its absolute path and the deposit's absolute path, each quoted for the shell. It says that the command's input is the answer and that the head's reply in its chat is not read.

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
- the path's directory does not exist, the call it names being gone with its run's record;
- a deposit already exists at the path;
- the deposit cannot be written.
