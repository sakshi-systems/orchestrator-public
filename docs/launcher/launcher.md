# The launcher and its waiter

`orchestrator-launch` starts a run in the background, so that whoever starts it does not sit on its output. It prints where the run's account will lie and returns at once. A waiter it leaves behind runs the ordinary command, waits for it to end, and keeps the evidence of how it ended.

## What it starts

The launcher starts three commands. Their command lines are in the [reference](reference.md#launch-command).

- **`implement` and `test`, the script engine's commands,** name a Codex thread with `--thread`. When the run ends, the waiter sends that thread one token, `SUCCESS` or `FAIL`, through the courier.
- **`run`, the scenario engine's command,** takes the scenario, its `--roadmap` and its declared arguments, and passes them to `orchestrator run` as given. It tells no one when it ends: the person hears of the run through its alerts, and whoever wants the end waits for the process or reads its evidence.

The launcher builds the child's command line once and hands it to the waiter whole. The waiter runs what it is handed.

## Launch and output

The launcher creates a fresh directory named by a new UUID, outside the project's git worktree (symlinks resolved), and prints its absolute path as a plain log pointer. The waiter runs detached:
- with no standard input;
- with its own output in `waiter.log`;
- running the ordinary command with the same Python, the caller's working directory and the normal environment, configuration and authentication.

The child's combined output goes to `run.log`, and the child writes its completion proof beside them. The pointer is plain text, not a status protocol.

## One run per project

A tree is held while a `run` in it holds the project's lock, so a decomposition and the implement scenario in one tree never run at once, while separate trees run any number:
- **Who takes it.** `orchestrator run` takes the lock at its startup, before any step, without blocking. A second `run` in that tree refuses there. The launcher takes the same lock for a launched `run` before it prints the pointer, and when the lock is held it prints nothing and exits with its lock status.
- **How it passes.** The lock passes from the launcher to the waiter and to the child as an inherited descriptor, so a launched `run` does not take it again. The waiter closes its copy when the child exits.
- **When it frees.** The operating system frees the lock when its last holder exits, a crash included.
- **Who takes none.** Only a `run` takes the lock. The commands over a run's data take none, so a head can dispose during a closure while the run holds it; the reference lists every command that takes none.

The lock is keyed by the project's resolved path. It does not reach across clones: two runs in two clones of one project write the same roadmap.

## How the end is proved

The ordinary command alone writes its completion proof, correlated to the invocation's identity, at its terminal boundary:
- **For the script engine,** success means the queue was exhausted and the run ended normally, with no stop and no escaping exception.
- **For the scenario engine,** success means the scenario ran to its end with no exception and no stop by the person, whether or not it walked any task.

A handled failure, a halt, an escalation, a startup error and an interruption never prove success. When startup or an abrupt end prevents the proof, it is missing.

The waiter reads the child's exit and the proof together. Success needs both a zero exit and a valid matching proof that says so. Anything else is a negative end: a non-zero exit, a signal, a missing or malformed proof, or a foreign identity. The waiter never reads console text to decide.

## Evidence

The invocation directory keeps the child's full output, the waiter's diagnostics and the child's proof, outside the project's tree, so that a task's commit, which stages the whole tree, never takes them. The waiter logs the child's exit and, for the script engine, the token it sent. A send that fails is logged and changes nothing. A waiter that is killed may deliver nothing, and the log pointer still gives access to the account.

## What it does not own

The ordinary command keeps its own sleep prevention, its operator stop, its role children and its task's artifacts and commits. The launcher and the waiter stay outside every role's turn.
