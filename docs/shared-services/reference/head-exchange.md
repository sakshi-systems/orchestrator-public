# Head exchange reference

[A role and who plays it — A head](../agent-runtime.md#a-head) governs behaviour. This page holds its values: where a call's files lie, their names, the message, the wait and the answer command.

## The exchange directory

The files of a run's calls to heads lie under `~/.local/state/orchestrator/exchanges/<digest>/`, outside every target tree, under the same state root as the invocation evidence. `<digest>` is the SHA-256 hexadecimal digest of the project's resolved path, symlinks included.

## The files

Every call has three files:

| File | Content |
|---|---|
| `<name>.message.md` | The message, written before the send |
| `<name>.sent` | An empty file, written after the courier reports a send |
| `<name>.answer` | The deposit: the head's answer, UTF-8 |

How a call is named depends on who makes it, and every name ends with the pass the call was made in.

**A role of a task played by a head.** The call is named by the artifact its answer becomes: the artifact's path relative to `.ai-factory`, without its suffix, the file's name prefixed with the role, whose last number is the round. A planner's revision is named by the plan review it answers. For the code reviewer's first review of the task `01-slug` on the default roadmap, the name is `reviews/code-reviewer-01-slug-review-1`. For the implementer's first round it is `reviews/implementer-01-slug-implementer-1`.

**A call a scenario makes outside a task's roles, such as a rescue or a closure.** The call is named by the scenario that makes it, the roadmap's artifact segment, the named values its template was filled with, in the order the template names them, and the pass it was made in: `calls/<scenario>/<segment>/<value>…/<pass>`.
- The segment is the roadmap file's stem for a named roadmap. The default pair has none, and the path is `calls/<scenario>/<value>…/<pass>`.
- A closure's template is filled with the phase, so the closure of phase `12` of `roadmaps/john-doe.md`, made in its first pass, is `calls/close-phase/john-doe/12/1`.
- A rescue's template is filled with the task, so the second rescue of task `3.2` is `calls/rescue/john-doe/3.2/2`.

Two roadmaps of one project that each hold a phase `12` never share a call, and neither do two passes of one.

**A scenario that declares arguments** has an instance per set of values, and the calls its steps make lie under it: `instances/<scenario>/<value1>/<value2>…/`, the values in declared order, then as above.

## The life of a call

- **A deposit that stands** is read as the answer, and nothing is sent.
- **A sent marker that stands** says the send went out, and the run only waits.
- **A call is sent at least once.** The run looks for the answer before it sends; where the run cannot tell whether a send went out, a crash having fallen between the send and its marker, it sends again. The message names its call, and a head that receives a call it has already taken up does not do its work again, its own judgment, and answers explicitly that the work is done, never staying silent, since the run waits for an answer and silence is none; an answer that says there is nothing more to do is a valid answer. The answer has one place per call, so a head that answers a duplicate writes into the same place, the first deposit wins and the second answer changes nothing.
- **Nothing compares a stored message with the message the call would send now.** A call whose files stand is taken as it stands.
- **The three files are removed once the run's position has moved past the call,** never on reading the answer, so a restart before the move finds the answer and sends nothing. A call is named by its position, its step and pass, so a second rescue of the same task is a call of its own, and a late duplicate answer lands in its own call's place and never in a later call's.
- **The leftovers of a task's calls that never got an answer** are removed when the task starts afresh and when it ends.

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
- the path's directory does not exist;
- a deposit already exists at the path;
- the deposit cannot be written.
