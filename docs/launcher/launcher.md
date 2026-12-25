# The launcher and its waiter

`orchestrator-launch` starts a run in the background, so that whoever starts it does not sit on its output. It prints where the run's account will lie and returns at once. A waiter it leaves behind runs the ordinary command, waits for it to end, and keeps the evidence of how it ended.

## What it starts

The launcher starts three commands. Their command lines are in the [reference](reference.md#launch-command).

- **`implement` and `test`, the script engine's commands,** name a Codex thread with `--thread`. When the run ends, the waiter sends that thread one token, `SUCCESS` or `FAIL`, through the [courier](../shared-services/courier.md).
- **`run`, the scenario engine's command,** takes the scenario, its declared arguments and `--from-start`, and passes them to `orchestrator run` as given. It tells no one when it ends. The run's alerts reach the person only where the common settings name their kinds and credentials ([Alerts](../shared-services/settings.md#alerts)), and a send that fails is logged and changes nothing, so the alerts are no proof of the end: whoever wants the end asks for it ([How a run stands](#how-a-run-stands)).

The launcher builds the child's command line once and hands it to the waiter whole. The waiter runs what it is handed. Before it creates an invocation directory or a waiter, it checks the project's surface as every command that takes a project is checked, with the same comparison ([A project at the install's surface](../command-line.md#a-project-at-the-installs-surface)), and refuses the launch where the check refuses, since a detached child that refuses at once tells a head nothing until it reads the evidence. The child checks again, as the command line does, and a refusal there ends it with a non-zero exit and no proof, a negative end.

## Launch and output

The launcher creates a fresh directory named by the invocation's id, a UUID the caller gave or a new one, outside what the run commits, the project's git worktree and the folder `.ai-factory` resolves to, [the project's memory](../shared-services/reference/target-project.md#git-repository) (symlinks resolved), and prints its absolute path as a plain log pointer. The waiter runs detached:
- with no standard input;
- with its own output in `waiter.log`;
- running the ordinary command with the same Python, the caller's working directory and the normal environment, configuration and authentication.

The child's combined output goes to `run.log`, and the child writes its completion proof beside them. The pointer is plain text, not a status protocol.

## One run per tree

A tree is held while a `run` that commits into it holds its lock, so a decomposition and the implement scenario in one tree never run at once, while separate trees run any number. A run commits into two trees, the project's repository and, where `.ai-factory` leads into another repository, that one ([Git repository](../shared-services/reference/target-project.md#git-repository)), and it takes a lock on each:
- **Who takes it.** `orchestrator run` takes the locks at its startup, before it reads the scenario, without blocking. A `run` that finds any of its trees held refuses there, naming the tree, and so does one whose tree cannot be locked, since a run never works in a tree it does not hold. The launcher takes the same locks for a launched `run` before it creates the invocation directory, so a printed pointer means the trees are held. Where one is held already it leaves nothing behind, prints no pointer and exits with its lock status.
- **How it passes.** The locks pass from the launcher to the waiter and to the child as inherited descriptors, so a launched `run` does not take them again ([The locks' descriptors](reference.md#the-locks-descriptors)).
- **When it frees.** The run lets its locks go when it ends, after its completion proof is written, and the operating system frees a lock when its last holder exits, a crash included. A run killed outright can leave its role's agent alive, and that agent may go on writing in a tree that is already free. Since the proof comes before the letting go, whoever starts the next run in the same tree goes by the word on the run ([How a run stands](#how-a-run-stands)), not by the proof.
- **Who takes none.** Only a `run` takes the locks. The commands over a run's data take none, so a head can dispose during a closure while the run holds them; the reference lists every command that takes none.

Each lock lies in its tree's git directory, so every run of the tree meets the same one, whoever starts it. Two projects whose memories are folders of one repository, or two checkouts that lead to one memory, therefore do not run at once: both would commit through one index. The lock does not reach across clones: two runs in two clones of one project write the same roadmap.

## How a run stands

A caller that has to act on a run's end asks the launcher by the invocation's id, and gets one word ([The status command](reference.md#the-status-command)):

| The word | What it says |
|---|---|
| `UNKNOWN` | Nothing was ever started by this id |
| `RUNNING` | It lives |
| `SUCCESS` | It ran to its end |
| `ESCALATION` | It ended at a decision that is not the run's to make |
| `FAIL` | It ended in any other way: a failure, a halt, the person's stop, an error at its start, a death that left no proof |

The word and the start are all a caller knows of the orchestrator. Where the evidence lies, what the proof looks like and what holds a tree are the launcher's own and change without the caller.

**The caller gives the id.** One that keeps a record writes the id down first and starts by it after. If it dies between the two, it asks by the id it finds: `UNKNOWN` means that the start never came about and is made again by the same id, and every other word is the word on that start. A start by an id that was started already is refused and starts nothing, so the same start made twice is one run. A run that goes on from where another stopped is another start and has an id of its own, so the end of the one is never taken for the end of the other.

**It says `RUNNING` until the trees are free.** The run's processes hold its invocation as they hold its trees, and the word changes only when the last of them has let both go. So after any other word the next start in the tree is not refused for this run's sake.

An invocation's directory is never removed by the orchestrator, so an end stays known. A person who clears the evidence leaves the directory of a run whose starter has yet to ask: without it the word is `UNKNOWN`, and the run is started again.

## How the end is proved

The ordinary command alone writes its completion proof, correlated to the invocation's identity, at its terminal boundary:
- **For the script engine,** success means the queue was exhausted and the run ended normally, with no stop and no escaping exception.
- **For the scenario engine,** success means the scenario ran to its end with no exception and no stop that cut it short, whether or not it walked any task.

A run that ends on a handled failure, a halt, an escalation, a startup error or an interruption never proves success. A scenario run that an unanswered `ESCALATION` ends says so in its proof, by a token of its own, since whoever started it waits for a person then and not for a repair; to the script engine's commands an escalation is a negative end like the others. When startup or an abrupt end prevents the proof, it is missing.

The waiter reads the child's exit and the proof together. Success needs both a zero exit and a valid matching proof that says so. Anything else is a negative end: a non-zero exit, a signal, a missing or malformed proof, or a foreign identity. The waiter never reads console text to decide.

## Evidence

The invocation directory keeps the child's full output, the waiter's diagnostics and the child's proof, outside what the run commits, so that a task's commit, which stages the whole tree, never takes them. The waiter logs the child's exit and, for the script engine, the token it sent. A send that fails is logged and changes nothing. A waiter that is killed may deliver nothing, and the log pointer still gives access to the account.

## What it does not own

The ordinary command keeps its own sleep prevention, its operator stop, its role children and its task's artifacts and commits. The launcher and the waiter stay outside every role's turn.
