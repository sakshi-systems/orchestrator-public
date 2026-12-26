# The command line

`orchestrator` is a set of subcommands, each started by name and each naming its project. This page holds what the whole line requires, a project's recorded version of the surface among it, and how it refuses a malformed call. A command's own arguments, its values and its refusals are on the page of the entity it belongs to, and `--help` is each command's own description.

## The commands

| Command | Belongs to | Its arguments and behaviour |
|---|---|---|
| `implement`, `test` | The script engine | [The script engine](script-engine/flow.md), [Test mode](script-engine/test-mode.md); beside the proof options the project is their only argument |
| `run` | The scenario engine | [The command](scenario-engine/reference.md#the-command) |
| `show`, `rollback`, `sweep`, `dispose`, `closed` | A run's data | [The commands](shared-services/reference/run-data.md#the-commands) |
| `measure-code`, `measure-prose` | The measures | [Measures reference](shared-services/reference/measures.md#the-commands) |
| `adopt` | The command line | [Adopting the install's surface](#adopting-the-installs-surface); the project is its only argument |

`orchestrator --help` lists the commands, and `orchestrator COMMAND --help` describes one; both exit with status 0.

## What the line requires

The line holds no default. A command is required: a call with none runs nothing and is refused, naming the commands. Each command names its project and takes no other tree in its place, the current directory included; how it names it is on the command's own page, [The command](scenario-engine/reference.md#the-command) for `run` and [The commands](shared-services/reference/run-data.md#the-commands) for the commands over a run's data. The path is resolved before anything is read, so a relative path names the project from where the command is run.

## A project at the install's surface

A project records the version of the surface its files are written for ([The surface version](shared-services/reference/target-project.md#the-surface-version)), and the install carries one value of the same form, the last release that asked something of a project. A release that asks nothing leaves the install's value, so the install moves on without touching a project, and a project's file changes only when a head has migrated the project.

Every command that takes a project, `adopt` and the two measures aside, compares the two before it does anything else. The measures read nothing of a project but its git, so a repository that holds no `.ai-factory` is measured too. The check is the root's first act: it follows the resolution of the project's path and comes before any settings are read, any engine is assembled or any record is opened. The commands over a run's data are checked too, since they read records whose form a release may have changed. It comes first so that a project a release has moved past meets the refusal that says why, and not a narrower one that names a file the release broke. A call that names no project, `--help` among them, has nothing to check. The values are compared as three integers in order, never as text, and the line holds no rule about any version.

- **Equal.** The command goes on.
- **The project's value is older.** The command is refused, naming both values and the changelog: `CHANGELOG.md` of the public repository, whose entries from the project's value to the install's say what to do on upgrade, each step marked the machine's or the project's.
- **The project's value is newer.** The command is refused, naming both values and the install, which is the older of the two and is the one to move.
- **The project holds no file.** The command is refused, since no version is assumed. The refusal says that a new project records its version by `orchestrator adopt`, and that a project that has run reads the changelog from its first entry, migrates, and then runs `adopt`.

A file that is not in the form the target project's page gives is refused as well, naming the file.

`orchestrator-answer` is never refused for a project's version: it takes a deposit and no project, and a head answering a call must not be stopped by it. The launcher, a root of its own, makes the same check with the same comparison before it creates an invocation directory or a waiter, and refuses the launch in the same one line and status 1; the ordinary command it starts is checked again as any is ([What it starts](launcher/launcher.md#what-it-starts)).

### Adopting the install's surface

`orchestrator adopt PROJECT` is the one command that writes the file. A head runs it after it has migrated the project, and on a new project; no run writes the file, since a write inside a run would leave a change to the project's memory that nobody committed. The command takes the project and no version, so no head can record a value the install does not hold, and it is outside the check it serves.

- Where the project holds no file, or a value older than the install's, it writes the install's value and prints the project's old value, or that it held none, and the new.
- Where the values are equal it writes nothing and says so.
- Where the project's value is newer it is refused, naming the install, and a project's value is never lowered.
- A file not in the form is refused, naming it, and replaced by no one.
- A project path with no `.ai-factory` is refused, naming the path, and the folder is never created.

A malformed call of `adopt`, a missing project or an unknown option, is refused as the commands over a run's data refuse theirs: one line on standard error, status 1.

The head commits the change as it commits any other of the project's memory.

## How a malformed call is refused

A call that lacks what the line requires, or that a command's own parser refuses, is refused in one line on standard error with exit status 1. Nothing goes to standard output, and the refusal comes before any configuration loads, any step runs or any completion proof is written, so nothing is started and nothing is changed. A call with no command begins its line `A command is required: ` and names each command; any other refusal names what its parser refused.

The parser's own usage message and exit status 2 answer a command the line does not know, the leftover arguments of `implement`, `test` and `run`, and `--completion-file` and `--invocation-id` given one without the other or with a value outside their form ([Ordinary CLI proof options](launcher/reference.md#ordinary-cli-proof-options)).

A call whose arguments are well formed is refused by the line itself where its project is not at the install's surface ([A project at the install's surface](#a-project-at-the-installs-surface)); it ends in the same one line and status 1, and nothing is started.

What a command refuses once its arguments are well formed, a scenario that is not found, a declared `roadmap` value outside its form or a task the roadmap lacks, is that command's own refusal, on its own page: [Refusals](scenario-engine/reference.md#refusals) for `run`, [The commands](shared-services/reference/run-data.md#the-commands) for the commands over a run's data.
