# Completion waiter reference

[Completion waiter](launcher.md) governs behavior. The ordinary CLI completion proof remains its correlated machine boundary.

## Launch command

```text
orchestrator-launch implement TARGET --thread THREAD [--evidence-root PATH]
orchestrator-launch test TARGET --thread THREAD [--evidence-root PATH]
orchestrator-launch run SCENARIO TARGET [--arg NAME=VALUE ...] [--from-start] [--invocation-id UUID] [--evidence-root PATH]
orchestrator-launch status UUID [--evidence-root PATH]
```

`--thread` is required of the script engine's commands: the Codex thread of the head to tell, a canonical lowercase hyphenated UUID, to which the waiter sends the [token](#queued-message) through the courier's Codex send. The script engine's commands take no tree's lock. `TARGET` and mode retain their original argument values. Commands use separate argv elements without a shell.

A launched `run` takes the scenario and the target as `orchestrator run` does ([The command](../scenario-engine/reference.md#the-command)), each `--arg NAME=VALUE` the scenario declares, the roadmap among them, and `--from-start`, which the launcher passes to `run` as given, and the evidence root. It takes no `--thread` and names no head: it is a detached start, and what a scenario wants a head or the person to hear it says by its own steps.

The default evidence root is `~/.local/state/orchestrator/invocations`. An explicit relative root resolves against caller cwd. A canonical UUID names a fresh invocation directory: the one `--invocation-id` gives a launched `run`, in the form [the proof options](#ordinary-cli-proof-options) ask, or a new one. A directory of that id that exists already refuses the launch with status `2`, and nothing is started; it is looked for before the trees' locks are asked, so a start made again while its own run lives is told so and not that a tree is held. Existing directories are not adopted. The resolved evidence root and invocation directory lie outside what the run commits, the project's git worktree and the folder `.ai-factory` resolves to, [the project's memory](../shared-services/reference/target-project.md#git-repository), symlink aliases too.

The waiter uses the installed launcher's Python executable and its own process session. Its stdin is the null device; stdout/stderr go to `waiter.log`. The ordinary child inherits that detached session, caller cwd and normal environment. Its stdin is null and combined stdout/stderr go to `run.log`. The child of a script engine command has this argv:

```text
PYTHON -P -m orchestrator.main MODE TARGET --completion-file ABSOLUTE_PROOF_PATH --invocation-id INVOCATION_UUID --lock-fd FD
```

and the child of a launched `run` the same with `run SCENARIO` in place of `MODE`, each `--arg` and `--from-start` the launch was given, and a `--lock-fd FD` for each tree before that of the directory ([The locks' descriptors](#the-locks-descriptors)). `PYTHON` is `sys.executable`, `MODE` is `implement` or `test`, and the proof path is `completion.json` in the fresh directory. `-P`, with which the waiter is started too, keeps the caller's directory off Python's import path, so a launched run is the code of the install whose launcher started it, wherever it is launched from, a checkout of the orchestrator included. The ordinary child has no run timeout.

## The status command

`status UUID` prints one word and a newline on standard output and exits with status `0`, whatever the word. It takes no target and checks no project's surface. It writes nothing and changes nothing.

| Word | When |
|---|---|
| `UNKNOWN` | The evidence root holds no directory of this id, or does not exist itself |
| `RUNNING` | A process of the invocation holds its directory |
| `SUCCESS` | Nothing holds it, and its proof is valid and says `SUCCESS` |
| `ESCALATION` | Nothing holds it, and its proof is valid and says `ESCALATION` |
| `FAIL` | Nothing holds it, and its proof says `FAIL`, is missing or is unusable |

Whether the directory is held is read before the proof, by asking for a shared lock on it without blocking, so that two who ask at once do not take each other for a run. An id not in its form is an argument error; a root or a directory that is there and cannot be read prints one line on standard error and exits with status `1`. The words are a contract: one that is added or renamed is told in the release's entry as a change for whoever asks.

**What holds the directory** is an operating-system file lock (`flock`) on the directory itself, taken for each of the launcher's commands. The launcher makes the directory under another name beside its place, locks it, creates `waiter.log` in it, and only then gives it its own name, so a directory found under its id and not held is one whose run has ended. A directory that holds a file is never replaced by a rename, so of two starts by one id at the same moment one is refused at the naming, with status `2`. The other name is a new one at each start: what a launcher that died before the naming left lies unread and is in nobody's way.

### The locks' descriptors

The locks of a launched command pass from the launcher to its waiter and from the waiter to the child as inherited descriptors of the same open file descriptions. `--lock-fd FD` gives the waiter and the child each descriptor's number: for a `run` one for each tree, and for every command, last, the invocation's directory. Each process lets them go in that order, the trees first: the launcher once the waiter is started, the waiter once the child is over and before it sends its token, the child after its proof. The operating system lets them go where a process dies. No process a run starts inherits one.

## Launch pointer

After spawning the waiter, caller stdout contains only the absolute resolved invocation directory followed by a newline. It is a plain log pointer: no JSON object, PID field or additional launch-status protocol.

## Ordinary CLI proof options

`--completion-file PATH` and `--invocation-id UUID` are optional paired arguments on the ordinary implement, test and run commands. Supplying only one is an argument error. The invocation identity is canonical lowercase hyphenated UUID text, exactly equal to `str(uuid.UUID(value))`. The completion destination lies outside what the run commits, as the evidence root does. The detached waiter supplies its fresh invocation's proof path; ordinary invocations without these options publish no completion file.

These options do not change direct CLI exit taxonomy: handled unconverged, halted and escalated runs retain their existing zero exit; ordinary argument errors and unhandled failures retain their normal nonzero behavior. Neither option is an environment variable or a role-port parameter.

## Project lock

The lock is `run`'s alone: an operating-system file lock (`flock`) on each tree the run commits into, one for the project's repository and one for the repository the folder `.ai-factory` resolves to, where that is another. A tree's lock lies on the file `orchestrator-run` in the git directory `git rev-parse --git-dir` names for that tree, so a worktree or a submodule has its own. The file is created where it is absent, with ordinary permissions, and opened for reading alone, so any user who can commit to the tree can take the lock, whatever that user's home. It stays empty and is never removed: a file left behind holds nothing, the lock being the process's, while one removed under a living run would let a second run in. `orchestrator implement` and `orchestrator test` take none, launched or direct, and `show`, `rollback`, `sweep`, `dispose` and `closed` take none.

A `run` takes its locks without blocking at its startup, after the surface check and before it loads the scenario. A lock held by another run and a tree that cannot be locked, one in no repository or whose git does not answer among them, are two startup errors, each one line on standard error naming the tree and status `1`. The launcher takes the locks for a launched `run` after it has checked the evidence paths and before it creates the invocation directory. When one is held it names the tree on standard error and exits with status `3`, which means nothing else; a tree that cannot be locked ends the launch with status `2`, as its other errors do. Neither prints a pointer nor leaves a directory. The locks pass to the child as [The locks' descriptors](#the-locks-descriptors) says. A `run` given `--lock-fd` does not take the locks again, and refuses a number that is not open; a `run` without it takes its own. Neither `--completion-file` nor `--invocation-id` implies the lock, and the lock implies neither.

## Completion proof

The file is `completion.json` in the invocation directory. Only the ordinary CLI child writes it, using a sibling temporary file and atomic replacement at its terminal boundary. Its JSON object has exactly these fields:

| Field | Value |
|-------|-------|
| `invocation_id` | The supplied canonical invocation UUID string |
| `outcome` | Exactly `SUCCESS`, `FAIL` or, for a `run` an unanswered `ESCALATION` ended, `ESCALATION`, under [How the end is proved](launcher.md#how-the-end-is-proved) |

A valid success example is:

```json
{"invocation_id":"11111111-1111-4111-8111-111111111111","outcome":"SUCCESS"}
```

The waiter requires a valid object with exactly these keys and types, the invocation identity it created, and a known outcome token. A missing file, unreadable/malformed JSON, unknown fields/value, non-object data or mismatched identity is unusable proof. The waiter never writes or repairs this child-owned file. Abrupt termination or an early startup failure may leave no proof.

`SUCCESS` and `FAIL` are the same for both engines, `ESCALATION` is the scenario engine's alone, and what makes each is stated under [How the end is proved](launcher.md#how-the-end-is-proved).

## Invocation evidence

| Artifact | Content |
|----------|---------|
| `run.log` | Full combined ordinary CLI output |
| `waiter.log` | Actual child exit/outcome or child-creation error, and the courier's send diagnostics |
| `completion.json` | The unchanged child-owned terminal proof, when publication is possible |

The ordinary command writes each of its lines out when it prints it. So `run.log` can be read while the run works, holds its lines and git's in the order they were written, and keeps every line printed before a run was killed.

The waiter neither rewrites the proof nor publishes auxiliary result/delivery records. Its ordinary subprocess observations are logged rather than serialized into another status schema. A child-creation failure selects negative completion and has no actual child exit to report.

## Queued message

The entire message the waiter of a script engine command hands the courier is exactly one token:

```text
SUCCESS
```

or

```text
FAIL
```

It contains no prefix, suffix, decoration, reason, project name, invocation ID or evidence path. The directory printed at launch is the caller's log pointer. The waiter of a launched `run` writes the outcome into its log and sends nothing.

## Delivery attempt

The waiter of a script engine command makes one send through the [courier](../shared-services/courier.md): it hands the token to the Codex thread the launch named. The send's mechanics, bound and failure handling belong to the courier. Sender diagnostics go to `waiter.log`; no separate sender-output files or delivery record is written.
