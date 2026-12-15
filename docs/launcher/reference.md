# Completion waiter reference

[Completion waiter](launcher.md) governs behavior. The ordinary CLI completion proof remains its correlated machine boundary.

## Launch command

```text
orchestrator-launch implement TARGET --thread THREAD [--evidence-root PATH]
orchestrator-launch test TARGET --thread THREAD [--evidence-root PATH]
orchestrator-launch run SCENARIO TARGET --roadmap VALUE [--arg NAME=VALUE ...] [--from-start] [--evidence-root PATH]
```

`--thread` is required of the script engine's commands: the Codex thread of the head to tell, a canonical lowercase hyphenated UUID, to which the waiter sends the [token](#queued-message) through the courier's Codex send. The script engine's commands take no roadmap option and no lock. `TARGET` and mode retain their original argument values. Commands use separate argv elements without a shell.

A launched `run` takes the scenario and the target as `orchestrator run` does ([The command](../scenario-engine/reference.md#the-command)), the [roadmap option](#roadmap-option), each `--arg NAME=VALUE` the scenario declares and `--from-start`, which the launcher passes to `run` as given, and the evidence root. It takes no `--thread` and names no head: it is a detached start, and what a scenario wants a head or the person to hear it says by its own steps.

The default evidence root is `~/.local/state/orchestrator/invocations`. An explicit relative root resolves against caller cwd. A new canonical UUID names a fresh invocation directory; existing directories are not adopted. The resolved evidence root and invocation directory lie outside what the run commits, the project's git worktree and the folder `.ai-factory` resolves to, [the project's memory](../shared-services/reference/target-project.md#git-repository), symlink aliases too.

The waiter uses the installed launcher's Python executable and its own process session. Its stdin is the null device; stdout/stderr go to `waiter.log`. The ordinary child inherits that detached session, caller cwd and normal environment. Its stdin is null and combined stdout/stderr go to `run.log`. The child of a script engine command has this argv:

```text
PYTHON -m orchestrator.main MODE TARGET --completion-file ABSOLUTE_PROOF_PATH --invocation-id INVOCATION_UUID
```

and the child of a launched `run` the same with `run SCENARIO` in place of `MODE`, the `--roadmap`, each `--arg` and `--from-start` the launch was given, and `--lock-fd FD` ([Project lock](#project-lock)). `PYTHON` is `sys.executable`, `MODE` is `implement` or `test`, and the proof path is `completion.json` in the fresh directory. The ordinary child has no run timeout.

## Launch pointer

After spawning the waiter, caller stdout contains only the absolute resolved invocation directory followed by a newline. It is a plain log pointer: no JSON object, PID field or additional launch-status protocol.

## Ordinary CLI proof options

`--completion-file PATH` and `--invocation-id UUID` are optional paired arguments on the ordinary implement, test and run commands. Supplying only one is an argument error. The invocation identity is canonical lowercase hyphenated UUID text, exactly equal to `str(uuid.UUID(value))`. The completion destination lies outside what the run commits, as the evidence root does. The detached waiter supplies its fresh invocation's proof path; ordinary invocations without these options publish no completion file.

These options do not change direct CLI exit taxonomy: handled unconverged, halted and escalated runs retain their existing zero exit; ordinary argument errors and unhandled failures retain their normal nonzero behavior. Neither option is an environment variable or a role-port parameter.

## Roadmap option

`--roadmap VALUE` is a required argument on `orchestrator-launch` for a launched `run` alone, which the launcher forwards to `orchestrator run`: the ordinary `implement` and `test` commands take no roadmap option ([The command](../scenario-engine/reference.md#the-command)). Its meaning is stated in [named roadmaps](../shared-services/named-roadmaps.md#a-run-names-its-roadmap).

## Project lock

The lock is `run`'s alone: an operating-system file lock (`flock`) on each tree the run commits into, one for the project's repository and one for the repository the folder `.ai-factory` resolves to, where that is another. A tree's lock lies on a file in the git directory `git rev-parse --git-dir` names for that tree, so a worktree or a submodule has its own, and any user who can commit to the tree can take it, whatever that user's home. A file left after a crash holds nothing, the lock being the process's. `orchestrator implement` and `orchestrator test` take none, launched or direct, and `show`, `rollback`, `sweep` and `dispose` take none.

A `run` takes its locks without blocking at its startup, before any step, and a lock held is a startup error naming the tree. The launcher takes them for a launched `run` before it prints the invocation directory; when one is held it exits with status `3` and prints no pointer. The locks pass from the launcher to its waiter and from the waiter to the child as inherited descriptors of the same open file descriptions; `--lock-fd FD` gives the child each descriptor's number, once for each tree. A `run` given `--lock-fd` does not take the locks again; a `run` without it takes its own. The waiter closes its copies once the child exits. Neither `--completion-file` nor `--invocation-id` implies the lock, and the lock implies neither.

## Completion proof

The file is `completion.json` in the invocation directory. Only the ordinary CLI child writes it, using a sibling temporary file and atomic replacement at its terminal boundary. Its JSON object has exactly these fields:

| Field | Value |
|-------|-------|
| `invocation_id` | The supplied canonical invocation UUID string |
| `outcome` | Exactly `SUCCESS` or `FAIL`, under [How the end is proved](launcher.md#how-the-end-is-proved) |

A valid success example is:

```json
{"invocation_id":"11111111-1111-4111-8111-111111111111","outcome":"SUCCESS"}
```

The waiter requires a valid object with exactly these keys and types, the invocation identity it created, and a known outcome token. A missing file, unreadable/malformed JSON, unknown fields/value, non-object data or mismatched identity is unusable proof. The waiter never writes or repairs this child-owned file. Abrupt termination or an early startup failure may leave no proof.

The two outcomes are the same for both engines, and what makes each is stated under [How the end is proved](launcher.md#how-the-end-is-proved): the script engine's `SUCCESS` needs its queue exhausted, and the scenario engine's needs only that the scenario ran to its end with no exception and no stop by the person.

## Invocation evidence

| Artifact | Content |
|----------|---------|
| `run.log` | Full combined ordinary CLI output |
| `waiter.log` | Actual child exit/outcome or child-creation error, and the courier's send diagnostics |
| `completion.json` | The unchanged child-owned terminal proof, when publication is possible |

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

It contains no prefix, suffix, decoration, reason, project name, invocation ID or evidence path. The directory printed at launch is the caller's log pointer. The waiter of a launched `run` derives the same token for its log and sends nothing.

## Delivery attempt

The waiter of a script engine command makes one send through the [courier](../shared-services/courier.md): it hands the token to the Codex thread the launch named. The send's mechanics, bound and failure handling belong to the courier. Sender diagnostics go to `waiter.log`; no separate sender-output files or delivery record is written.
