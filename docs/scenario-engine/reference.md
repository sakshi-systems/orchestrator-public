# Scenario engine reference

[The scenario engine](scenario-engine.md) governs behaviour. This page holds its values: the command, where a name resolves, the file's keys, the outcomes, the templates and the refusals. The engine's settings, which the scenario's roles, bounds and stages are read against, are on [their own page](settings.md).

## The command

```text
orchestrator run SCENARIO project_dir --roadmap VALUE [--arg NAME=VALUE ...] [--from-start]
```

| Argument | Meaning |
|---|---|
| `SCENARIO` | The scenario's name, one path component without `.yaml` |
| `project_dir` | The project, required |
| `--roadmap VALUE` | The roadmap to run, required: its path relative to `.ai-factory`, `ROADMAP.md`, `ROADMAP_TESTS.md` or `roadmaps/<name>.md`. Its form and what it halts on are in [A run names its roadmap](../shared-services/named-roadmaps.md#a-run-names-its-roadmap) |
| `--arg NAME=VALUE` | The value of an argument the scenario declares, once for each; `VALUE` is one non-empty path component |
| `--from-start` | Removes the kept record of the run's key and starts at the top ([Where a run stands](scenario-engine.md#where-a-run-stands)) |

`--completion-file` and `--invocation-id`, supplied together, have the meaning the launcher's reference gives them ([Ordinary CLI proof options](../launcher/reference.md#ordinary-cli-proof-options)); what a `run`'s proof says is in [How the end is proved](../launcher/launcher.md#how-the-end-is-proved).

## Where a name resolves

A name, a scenario's or a template's, resolves to the first file that exists:
1. `<project>/.ai-factory/scenarios/<name>.yaml`, and for a template `<project>/.ai-factory/scenarios/templates/<name>`;
2. the scenario or template of that name the orchestrator ships.

When the project's file runs in place of a shipped one, the run says so at its start. The shipped scenarios are `implement` and `test`. `implement` calls `task`, `planning`, `build`, `rescue` and `close-phase`, and `test` calls `test-task`, `test-planning` and `test-build` and the same `close-phase` ([The implement scenario](implement-scenario.md)).

## The file

A scenario is one YAML 1.2 document, named by its file's stem. Its top level:

| Key | Value |
|---|---|
| `steps` | A non-empty list of steps, run in order |
| `arguments` | Optional: the names of the arguments the scenario declares, each required at the start, lowercase letters only, none an engine placeholder's name, none twice |
| `on` | Optional: what answers how the whole run ends, a mapping from `ESCALATION`, `halt`, `stop` or `error` to a list of steps |

A step is a mapping with exactly one executor key, or `cycle`, and the keys every step may carry:

| Executor key | Value | Its own keys |
|---|---|---|
| `role` | A role's name, as the settings' `roles` name it | `template`, required: the template's name |
| `command` | A command's name | none |
| `alert` | An alert kind ([Alerts](../shared-services/settings.md#alerts)) | none |
| `scenario` | A scenario's name | none |
| `cycle` | A mapping of `until`, an outcome; `steps`, a non-empty list; and optionally `bound`, a bound's name in the settings, and `stage` | none |

| Key every step may carry | Value |
|---|---|
| `on` | A mapping from an outcome to a list of steps that answer it |
| `stage` | A stage's name; the step runs only when the settings turn the stage on |

YAML anchors and aliases may name a repeated `on`. Comments are the place for a step's reason.

## The commands

| Command | What it does | Outcomes |
|---|---|---|
| `next-task` | Takes the first open task before the `---STOP---` marker | `task` with the value `task`, the task's address; `no-task` |
| `start-task` | Starts or resumes the task and records its base; a first start on a tree that is not clean halts ([The implement scenario — How it runs](implement-scenario.md#how-it-runs)) | `started` |
| `share-state` | Stages the tree and pushes it as the task's iteration ref, never in the branch's history | `shared` |
| `land` | Marks the task done, commits it with its mark, pushes, clears the task's refs; where the task was the last of its phase, says so | `landed`; `phase-done` with the value `phase`, the phase's number |
| `commit` | Commits and pushes what a head left in [the project's memory](../shared-services/reference/target-project.md#git-repository) | `committed` |
| `run-test-command` | Runs the plan's `## Test Command` | `TEST_PASS` on exit status 0, `TEST_FAIL` otherwise |

A restart runs every command where the position stands, and what a repeat finds and prints is stated in [Where a run stands](scenario-engine.md#where-a-run-stands).

## Outcomes

| Outcome | Returned by |
|---|---|
| A token on a role's answer's last lines: `PLAN_REVIEW_PASS`, `REVIEW_PASS`, `ESCALATION` | A role ([Completion signals](../shared-services/signals.md#completion-signals)) |
| `done` | A role whose answer carries no token, and an alert |
| A command's token | A command, above |
| The outcome its last step returned | A scenario called as a step |
| `exhausted` | A cycle that reached its bound without its `until` |

`exhausted` and `ESCALATION` that no `on` names end every enclosing cycle and scenario. A cycle's `until` names an outcome one of its steps can return.

## The run's record

The record the engine keeps of a run ([Where a run stands](scenario-engine.md#where-a-run-stands)) is one JSON file, written by replacing it whole through a temporary sibling, so a reader never meets half of it. It lies under the state root beside `exchanges`:

```text
~/.local/state/orchestrator/runs/<digest>/<scenario>/<each declared --arg value, in declared order>/<roadmap>.json
```

`<digest>` is the project's digest of [The exchange directory](../shared-services/reference/head-exchange.md#the-exchange-directory), `<scenario>` the top scenario's name and `<roadmap>` the `--roadmap` value as the run resolved it, `ROADMAP.md`, `ROADMAP_TESTS.md` or `roadmaps/<name>.md`; a scenario that declares no argument has no directory between its name and the roadmap.

The file's `position` is the path of steps from the top scenario down, as [The files](../shared-services/reference/head-exchange.md#the-files) names a call's path, each segment of the path one string of a list.

A record that cannot be read, a file that does not open, is not valid JSON or holds a `position` that is not a list of strings, halts the run naming the file, and is never read as absent.

## Rollback positions

A position of a task the scenario engine holds is a step inside the current task, named by the step and, for a step in a cycle, its pass, so two passes of one cycle are two positions and never one: `start` is the first, and each step the task has passed. Tasks run one at a time, so the current task is the only one a rollback can reach. `show` lists the positions by that name ([What show gives](../shared-services/run-data.md#what-show-gives)). A rollback to a position records it as the run's rollback target and removes the artifacts from that step on, and the engine moves its position to the target at the next boundary and goes on from there ([Where a run stands](scenario-engine.md#where-a-run-stands)). `rollback`, a command, knows the task: it finds the record of the project and the roadmap it is given whose position holds a call made with the value `task` equal to the task's address, and records as the target a step inside that call, `start` being that call's first step, a rollback to `start` removing the task's record whole ([Who holds the task](../shared-services/resume.md#who-holds-the-task)) as well. Where no record of that roadmap holds the task, no run being in flight or the run finished, the task has no scenario-engine position to set, and `rollback` acts on its records alone; where more than one holds it, it refuses ([Rolling a task back](../shared-services/run-data.md#rolling-a-task-back)). What a rollback leaves alone is stated in [Rolling a task back](../shared-services/run-data.md#rolling-a-task-back).

## Templates and placeholders

A template is a role's message: a trigger that names the occasion, where the material lies and what answer is awaited, and never how the work is done. The run adds the `## How to answer` section to a head's message ([Head exchange reference — The message](../shared-services/reference/head-exchange.md#the-message)).

A placeholder is a lowercase word in braces. The set is closed: the engine's own fields and the scenario's declared arguments.

| Placeholder | Replaced by |
|---|---|
| `{project}` | The project's absolute path |
| `{roadmap}` | The value `--roadmap` passed, the roadmap the run walks, relative to `.ai-factory`, as `orchestrator show --roadmap` takes it |
| A command's named value, such as `{task}` or `{phase}` | The value of that name the last command to print one printed, in the scenario, in its caller at the call, or in a scenario this one called once that call has ended, the last printed winning: `next-task` prints the task's address as `task` and `land` the number of the phase it finished as `phase` |
| `{team}` | The addresses of the heads the settings' team names for the call |

Every value but `{team}`'s is filled quoted for a POSIX shell, so a path with a space reaches a command of the message as one argument.

## Refusals

A scenario is refused at load, before any step, naming the file and the key, for:
- a file that is not one YAML document;
- an unknown key;
- a step with no executor key or with two;
- a key the step's executor does not read;
- a duplicate key;
- a value of the wrong type, nothing being converted;
- an `until` no step of its cycle can return, or that only staged steps can return, the stage then belonging on the cycle itself;
- an `arguments` entry outside its form.

A run is refused at its start, before any step, for:
- a scenario name that is not one path component, or that resolves to no file;
- a `project_dir` that is absent, the refusal naming the argument ([The command line](../command-line.md#how-a-malformed-call-is-refused));
- a `--roadmap` that is absent, the refusal naming the option, or a `--roadmap` value outside that set, the refusal naming the value, or an `--arg` value outside its form;
- an undeclared argument, an argument given twice, or a declared one not given;
- a task that the script engine holds, naming that engine ([Who holds the task](../shared-services/resume.md#who-holds-the-task));
- a tree the run commits into whose lock another `run` holds, the refusal naming the tree ([Project lock](../launcher/reference.md#project-lock));
- a role the scenario names that the scenario engine's settings do not hold, the refusal naming the role and the file ([Roles](settings.md#roles));
- a role in `teams` that no head plays, the refusal naming the call, the role and the file ([Teams](settings.md#teams));
- a bound or a stage the scenario engine's settings do not hold;
- a template no place holds, or a placeholder outside the set.

A head the start check refuses, a kept record whose recorded path names a step the scenario's file no longer holds, the halt naming the record and the step it could not find, or a record that cannot be read, the halt naming its file ([The run's record](#the-runs-record)), halts the run before any step ([A head](../shared-services/agent-runtime.md#a-head), [Where a run stands](scenario-engine.md#where-a-run-stands)).

A refusal prints its first line on standard error and ends the command with exit status 1.
