# The command line

`orchestrator` is a set of subcommands, each started by name and each naming its project. This page holds what the whole line requires and how it refuses a malformed call. A command's own arguments, its values and its refusals are on the page of the entity it belongs to, and `--help` is each command's own description.

## The commands

| Command | Belongs to | Its arguments and behaviour |
|---|---|---|
| `implement`, `test` | The script engine | [The script engine](script-engine/flow.md), [Test mode](script-engine/test-mode.md); beside the proof options the project is their only argument |
| `run` | The scenario engine | [The command](scenario-engine/reference.md#the-command) |
| `show`, `rollback`, `sweep`, `dispose` | A run's data | [The commands](shared-services/reference/run-data.md#the-commands) |

`orchestrator --help` lists the commands, and `orchestrator COMMAND --help` describes one; both exit with status 0.

## What the line requires

The line holds no default. A command is required: a call with none runs nothing and is refused, naming the commands. Each command names its project and takes no other tree in its place, the current directory included; how it names it is on the command's own page, [The command](scenario-engine/reference.md#the-command) for `run` and [The commands](shared-services/reference/run-data.md#the-commands) for the commands over a run's data. The path is resolved before anything is read, so a relative path names the project from where the command is run.

## How a malformed call is refused

A call that lacks what the line requires, or that a command's own parser refuses, is refused in one line on standard error with exit status 1. Nothing goes to standard output, and the refusal comes before any configuration loads, any step runs or any completion proof is written, so nothing is started and nothing is changed. A call with no command begins its line `A command is required: ` and names each command; any other refusal names what its parser refused.

The parser's own usage message and exit status 2 answer a command the line does not know, the leftover arguments of `implement`, `test` and `run`, and `--completion-file` and `--invocation-id` given one without the other or with a value outside their form ([Ordinary CLI proof options](launcher/reference.md#ordinary-cli-proof-options)).

What a command refuses once its arguments are well formed, a scenario that is not found, a `--roadmap` value outside the set or a task the roadmap lacks, is that command's own refusal, on its own page: [Refusals](scenario-engine/reference.md#refusals) for `run`, [The commands](shared-services/reference/run-data.md#the-commands) for the commands over a run's data.
