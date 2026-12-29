# Run data reference

[A run's data is reached through commands](../run-data.md) governs behaviour. This page holds its values: the commands' arguments, the JSON they print with its version, the positions, the dispositions and the refusals.

## The commands

The commands are subcommands of `orchestrator`, which a head, a skill or a person runs. `--project-dir DIR` names the project, which every command requires, and `--roadmap NAME` the roadmap, which the commands that name one require; its value is the roadmap's name, in the form [Addressing a task and a phase](../run-data.md#addressing-a-task-and-a-phase) states. No command reads either engine's settings.

```text
orchestrator show     --project-dir DIR --roadmap NAME TASK
orchestrator show     --project-dir DIR --roadmap NAME --phase N
orchestrator rollback --project-dir DIR --roadmap NAME TASK POSITION
orchestrator sweep    --project-dir DIR --roadmap NAME --phase N
orchestrator dispose  --project-dir DIR
orchestrator closed   --project-dir DIR
```

`TASK` is the task's number as its contract line writes it, `N.M` or a split child's `N.M.k`, or, for a flat task, its title exactly as its roadmap line gives it. `dispose` reads its deposit from standard input as UTF-8.

Each command exits with status `0` when it acts and prints one JSON object on standard output. It exits with status `1`, prints one line on standard error, prints nothing on standard output and changes nothing when it refuses. A refusal is any of these:

- `--project-dir` is absent, or, in a command that names a roadmap, `--roadmap` is absent or is a value outside the name's form, the refusal naming the option or the value;
- in a command that names a roadmap, the roadmap does not exist, or the phase or the task is not in it;
- a task's address, its number or a flat task's title, stands on more than one line of the roadmap, the line numbers being named;
- a selector is missing or doubled;
- `rollback` is given a position that `show` did not list for the task, a task that is done or has no attempt, or a task that more than one run's record holds, the refusal naming the records;
- `sweep` is given a phase that holds a task whose roadmap line is not done, the tasks being named;
- `dispose` is given input that is not valid UTF-8 or JSON, a `version` it does not support, an entry that no task holds or that the deposit names twice, a disposition that is not an object of `kind` and, for `routed`, `target`, a `kind` outside the three, a `routed` with no `target` or another `kind` with one, a `target` that is not an object of `spec`, a string, or of `roadmap`, a string, and `phase`, an integer, or a disposition for an entry that already holds a different recorded one, the refusal naming the one it holds.

## The JSON

Every object holds `version`, an integer, `4` at present. The interface changes by version: a field, a refusal or a position a task can take added keeps it, since the form of no answer changes, and any change to or removal of a command, a field, a token or a refusal takes the next, except that a version no release has carried yet changes in place.

`show` holds `scope`, `task` or `phase`, and then:

| Scope | Further fields |
|---|---|
| `task` | `roadmap`, `task`, `steps`, `escalation`, `observations`, `positions` |
| `phase` | `roadmap`, `phase`, `tasks` |

In both scopes `roadmap` is the roadmap's name, the form `--roadmap` takes ([Addressing a task and a phase](../run-data.md#addressing-a-task-and-a-phase)), so a head passes back what `show` gave it.

`task`, in a task's object, holds `address`, `title` and `state`, which is one of `unstarted`, `underway`, `escalated` and `done`. `steps` is a list in run order of `step`, the step's name, and `rounds`, a list of `round`, an integer, and `text`, the round's content in full. Step names are the holding engine's and are reported as given: a client reads them and never branches on them, and the tokens it may branch on are the positions, the dispositions, `state` and the tokens an agent writes. The run's steps today, `plan`, `plan-review`, `implement` and `review`, and in test mode `test-run`, are an example: the script engine's steps and the words a scenario's role steps keep, `run-test-command` keeping `test-run`. `escalation` is `null`, or holds `role`, `step`, `round` and `text`. `positions` is the list of position tokens that `rollback` takes, empty when it takes none; for a task of the scenario engine each is `start` or the place of a step inside the current task, its pass included for a step in a cycle, joined by `/` ([Rollback positions](../../scenario-engine/reference.md#rollback-positions)), and the list is empty where more than one run's record holds the task. `rollback` records it as the run's rollback target and does not move the run's position; the script engine's rollback is unchanged.

`tasks`, in a phase's object, is a list of each task's `address`, `title`, `state`, `escalation` and `observations`.

`observations` is a list of entries, each of `entry`, a string the orchestrator gives and `dispose` takes back, `affects`, `text`, `sources`, a list of `step` and `round` for each review that repeats it, and `disposition`, `null` or an object of `kind` and, for `routed`, `target`. `target` is an object of `spec`, the spec's repository-root-relative path, or of `roadmap`, the roadmap's repository-root-relative [path](#dispositions), as the marker's grammar writes it, and `phase`, an integer; the orchestrator records the target as given and never opens it.

`closed` holds `version` and `roadmaps`, a list with an entry for each roadmap file of the project, in the order of their names, of `roadmap`, its name, `lines`, the lines its closed phases take together, and `phases`, a list in file order of `phase`, its number, and `title`, the text of its heading whole, the number in it. A roadmap with no closed phase stands there with `0` and an empty list, and a project with no roadmap gives an empty `roadmaps`.

`rollback` prints `version` and `position`; `sweep` prints `version` and `phase`; `dispose` prints `version` and `disposed`, the list of entries the deposit named, those already disposed the same way included.

The deposit `dispose` reads is an object of `version` and `dispositions`, a list of `entry` and `disposition`, the disposition being the object `show` reports: `kind` and, for `routed`, `target`.

## Positions

A position is a token of the interface's version. `show` lists the ones a task can take, from the engine that holds the task ([Who holds the task](../resume.md#who-holds-the-task)), and `rollback` accepts only those. `start` is every engine's, and the rest are the holding engine's own: the rows below are the script engine's, and the scenario engine's are in [its rollback positions](../../scenario-engine/reference.md#rollback-positions). The escalation is cleared under every one, and so are the exchange files of the script engine's task's calls; what a scenario task's rollback removes is from the target step on ([Rollback positions](../../scenario-engine/reference.md#rollback-positions)). Each row says the rest.

| Token | Listed when | What stays | What goes | The next run |
|---|---|---|---|---|
| `start` | the task has an attempt and is not done | nothing of the attempt's state | the plan, every plan review, every review and test run, the implementer's answers and the task's record, and the task's refs in each repository of the run's tree | plans, or lays the spec, afresh |
| `plan-review` | planning is on and the plan exists | the plan and the planner's session | every plan review, review and test run and the implementer's answers; the implementer's session and the code reviewer's session | reviews the plan from its first attempt |
| `verify` | the plan exists and the attempt has implemented: its record's step shows an implementation, or an implementer's answer stands | the plan, the plan reviews that passed and the implementer's session | every review and test run, the implementer's answers and the code reviewer's session | verifies the change from its first iteration |
| `implement` | planning is off | the rest of the task's record | every review and test run, the implementer's answers, the implementer's session and the code reviewer's session | implements again from the spec |

## Dispositions

A disposition's `kind` is one of three literals, `fixed`, `routed` and `dismissed`. A marker an older review carries reads as follows, and the markers' grammar is no part of the interface.

| Marker on an entry line | Reads as |
|---|---|
| `[fixed]` | `fixed` |
| `[routed → <spec path>]` | `routed`, the target's `spec` the path |
| `[routed → <roadmap path> § Phase N]` | `routed`, the target's `roadmap` the path and `phase` `N` |
| `[dismissed]` | `dismissed` |
| `[promoted → …]`, `[audit-corroborated]`, `[audit-dismissed]`, `[unrouted-reported]` | `legacy`, disposed |

## What an agent writes

What an agent writes in its answer is a token a program scans, and it stays as it is: the script engine's PASS signals, the words a scenario's step declares and `ESCALATION` ([Completion signals](../signals.md#completion-signals)), and the deferred observations section a review may carry, whose entries are lines of this form, the reviewer writing nothing after the text:

```text
## Deferred observations
- Affects: <phase / task-spec path / "unknown"> — <observation>
```
