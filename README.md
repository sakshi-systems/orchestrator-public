# Orchestrator

> Autonomous AI-agent orchestrator — it executes a project's finished roadmap, task by task.

The orchestrator is a command-line tool that reads the pending tasks of a target project's roadmap and carries each one to a commit, on Claude or Codex. It holds two engines side by side, over shared services both use: the players of its roles, the alerts, the commit and a task's record. The script engine, `orchestrator implement` and `orchestrator test`, runs each task through five stages written in code — plan → plan review → implement → review → commit. A planner writes the plan, a plan reviewer checks it until it passes, an implementer writes the code, a reviewer checks the result until it passes, and the engine commits the work and marks the task done. The scenario engine, `orchestrator run`, runs a declared file of steps, and the shipped ones do three kinds of work: `implement` and `test` execute a roadmap that is already decomposed, `decompose` has the builder take a phase of the roadmap from its docs to its tasks, while the heads the project's settings name read each step before it is committed, and `retrospective` has the whole team read what is closed, write down what the project has become, and ends with `prune`, which takes what is closed out of the memory and is run alone as well. What a phase or a task has to be is never the orchestrator's own judgment: it stands in the skills the roles are given. The script engine's stages are described in [The script engine](docs/script-engine/flow.md), and the files the agents exchange and the signals that end each stage in [What a role answers](docs/shared-services/signals.md).

This repository holds a second product, [Sakshi](packages/sakshi/README.md), the process that holds a person's long-lived Claude, Codex and Hermes sessions and shows them in Zed, installed apart from the orchestrator.

## What a target project provides

A target project needs an initialized git repository and a handful of files under `.ai-factory/`: a `ROADMAP.md` of tasks written as markdown checkboxes, and optionally `ARCHITECTURE.md` and `RULES.md` that the agents treat as requirements. The roadmap format, the task line, phases and the stop marker are in [Target project requirements](docs/shared-services/reference/target-project.md).

## Install

The orchestrator needs Python 3.12 or newer, [uv](https://docs.astral.sh/uv/) and git. It is installed as a tool from a release tag of this repository, in an environment of its own outside every repository:

```bash
uv tool install git+https://github.com/sakshi-systems/orchestrator-public@vX.Y.Z
```

`vX.Y.Z` is the tag of the release to install. Updating is the same command with `--force` and the next tag; `uv tool upgrade` does not move an install pinned to a tag. A project records the version of the surface it is written for, and every command that takes a project, `orchestrator adopt`, `measure-code` and `measure-prose` aside, refuses until it matches the install's. A new project records it with `orchestrator adopt /path/to/project`. After a move of the install, read `CHANGELOG.md` of the public repository from the project's recorded value, in `.ai-factory/orchestrator-surface`, to the install's: each entry's "What to do on upgrade" marks each step the machine's or the project's. Make the project's steps, then run `adopt` again ([A project at the install's surface](docs/command-line.md#a-project-at-the-installs-surface)). The `orchestrator`, `orchestrator-launch` and `orchestrator-answer` commands start from the install. To work on the orchestrator itself, clone the repository, run `uv sync` and run its tests with `uv run pytest`.

A retrospective measures the code and the docs by tools of its own. Two come with the extra `measures` in the install command, at an update as well, and the third by a line of its own: [Installing the tools](docs/shared-services/reference/measures.md#installing-the-tools).

It also needs the command-line tool of the runtime it runs on, installed and authorized; the runtime is chosen in each engine's settings, see [the script engine's roles](docs/script-engine/settings.md#roles) and [the scenario engine's roles](docs/scenario-engine/settings.md#roles).

## Configure

There are three kinds of settings, each in its own place. The common settings are the machine's base, `~/.local/state/orchestrator/orchestrator.json`, which is optional and holds what both engines share on the machine: the Hermes instances, the Telegram credentials, the event types a run notifies on, the skills folder, the usage thresholds and the usage watcher's interval; it stays outside every repository ([the common settings](docs/shared-services/settings.md)). The script engine's settings are one file of your own in the project, `.ai-factory/run-settings/<your-slug>.json`, committed with the project: the `runtime` key selects Claude or Codex, `roadmap_path` selects which roadmap to run (`ROADMAP.md` unless you name another), and `max_iterations` bounds the review rounds of a task ([the script engine's settings](docs/script-engine/settings.md)). The scenario engine's settings are a file of its own, `.ai-factory/scenario-settings/<your-slug>.json`, whose `bounds` bound its cycles ([the scenario engine's settings](docs/scenario-engine/settings.md)). A key the files leave out takes its shipped value.

## Commands

| Command | Engine | What it does |
|---------|--------|-------------|
| `orchestrator implement /path/to/project` | Script engine | Plans and implements every pending task |
| `orchestrator test /path/to/project` | Script engine | Writes tests for the tasks in `ROADMAP_TESTS.md` |
| `orchestrator run SCENARIO /path/to/project --arg NAME=VALUE` | Scenario engine | Runs a declared scenario of steps |
| `orchestrator adopt /path/to/project` | The command line | Records the version of the surface a project is written for |

The command and the project path are required: a bare `orchestrator` runs nothing and refuses, naming the commands, and a command without its path refuses, naming the missing argument ([The command line](docs/command-line.md)). [Test mode](docs/script-engine/test-mode.md) describes the second command, and [The scenario engine](docs/scenario-engine/scenario-engine.md) the declared files that `run` takes.

## Documentation

Start with [Workflow](docs/workflow.md), the working pattern from filling a roadmap to test coverage, and [The script engine](docs/script-engine/flow.md).

| Page | What it covers |
|------|----------------|
| [A role and who plays it](docs/shared-services/agent-runtime.md) | What a role's call carries and how each player is reached |
| [Named roadmaps](docs/shared-services/named-roadmaps.md) | Per-developer roadmaps and where their artifacts go |
| [The scenario engine](docs/scenario-engine/scenario-engine.md) | What a scenario is, what its steps call, how it ends |
| [The implement scenario](docs/scenario-engine/implement-scenario.md) | Implement written as a full scenario, with its settings |
| [The decompose scenario](docs/scenario-engine/decompose-scenario.md) | A phase that stands made ready for a run by the team |
| [The ticket scenario](docs/scenario-engine/ticket-scenario.md) | A ticket's work from its branch to its pull request |
| [The retrospective scenario](docs/scenario-engine/retrospective-scenario.md) | The memory read, distilled and cleaned by the whole team |
| [The prune scenario](docs/scenario-engine/prune-scenario.md) | What is closed leaves the memory, its features named |
| [The atom scenario](docs/scenario-engine/atom-scenario.md) | One step of planning drafted, read by the team and committed |
| [Test mode](docs/script-engine/test-mode.md) | Writing tests through the orchestrator |
| [Usage limits](docs/shared-services/usage-limits.md) | Session and weekly usage thresholds |
| [A task's record and its resume](docs/shared-services/resume.md) | What a task's record holds and how a run resumes from it |
| [Escalation](docs/shared-services/escalation.md) | When an agent stops the run for a decision outside its authority |
| [What a role answers](docs/shared-services/signals.md) | Completion signals, deferred observations and the file protocol |
| [Outcomes](docs/concepts/outcomes.md) | Success, failure, halt and escalation |
| [Fault handling](docs/concepts/fault-handling.md) | Telling a verdict from a fault, and the known faults |
| [Non-convergence](docs/concepts/non-convergence.md) | Reading a stalled review loop |
| [Context model](docs/concepts/context-model.md) | What an agent is handed literally and what it reaches by links |
| [Target project requirements](docs/shared-services/reference/target-project.md) | What a target project must provide |
| [The common settings](docs/shared-services/settings.md) | The machine's base: Hermes instances, alerts, usage thresholds and the watcher's interval |
| [The script engine's settings](docs/script-engine/settings.md) | A person's run settings: roles, models, budget, planning |
| [The scenario engine's settings](docs/scenario-engine/settings.md) | Roles, teams, bounds and sessions of its own file |
| [Codex runtime](docs/shared-services/reference/codex-runtime.md) | Native invocation, faults and retry limits |

## License

MIT — see [LICENSE](LICENSE).
