# The scenario engine's settings

The scenario engine, `orchestrator run`, reads its own settings: one JSON file per person who runs scenarios in the project, `<project>/.ai-factory/scenario-settings/<slug>.json`, committed with the project, so the project's history shows who played each role, who came to each call and with what bounds. The slug is derived as [Named roadmaps](../shared-services/named-roadmaps.md#what-it-is) states. A missing file runs on the defaults. What is common to both engines, the alerts, Hermes instances and usage thresholds, is in [the common settings](../shared-services/settings.md).

The file speaks the language of the scenarios: the roles they name, the calls they make, the cycles and stages they declare. Its keys mean something only against a scenario file ([The scenario engine](scenario-engine.md)). The roadmap is not a setting: a run takes it from `--roadmap`, and without it the default `ROADMAP.md` ([The command](reference.md#the-command)).

## The keys

| Key | Default | Value |
|---|---|---|
| `runtime` | `claude` | The runtime of every role that names none: `claude` or `codex` |
| `roles` | the four roles of a task on `runtime` | Who plays each role a scenario names ([Roles](#roles)) |
| `teams` | none | Who comes with the role a call names ([Teams](#teams)) |
| `bounds` | `plan-review` and `build`: `3` | How many passes each cycle may make ([Bounds](#bounds)) |
| `stages` | `planning` and `plan-review`: `true` | Which stages run ([Stages](#stages)) |

An example, with the implementer on Hermes, the builder and the razor as heads, and planning off:

```json
{
  "roles": {
    "implementer":   { "runtime": "hermes", "instance": "hermes4" },
    "code-reviewer": { "runtime": "claude", "model": "opus", "effort": "high" },
    "builder":       { "runtime": "head", "head": { "repository": "/path/to/repo", "owner": "alice", "folder": "01" } },
    "razor":         { "runtime": "head", "head": { "repository": "/path/to/repo", "owner": "alice", "folder": "02" } }
  },
  "teams": { "rescue": ["razor"], "close-phase": ["razor"] },
  "stages": { "planning": false }
}
```

## Roles

`roles` is an object from a role's name to who plays it. A role's name is the one a scenario writes, lowercase words joined by hyphens. The shipped scenarios name the four roles of a task, `planner`, `plan-reviewer`, `implementer` and `code-reviewer`, and `builder` for a rescue and a closure. Any other name a scenario uses is a role in the same way.

| Field | Value |
|---|---|
| `runtime` | The player's runtime in the shape [A player's shape](../shared-services/agent-runtime.md#a-players-shape) gives, with its `instance` or `head` address; absent, the top-level `runtime` |
| `model`, `effort` | For `claude` and `codex`: the model and the effort, non-empty strings; absent, the defaults below |
| `session` | How long the role's session lasts: `attempt`, `task` or `phase` ([Sessions](#sessions)) |

The defaults of `model` and `effort`:

| Role | Claude | Codex |
|---|---|---|
| `planner` | `opus`, `high` | `gpt-6.1-sol`, `high` |
| `plan-reviewer` | `opus`, `high` | `gpt-6.1-sol`, `high` |
| `implementer` | `sonnet`, `high` | `gpt-6.1-sol`, `high` |
| `code-reviewer` | `opus`, `high` | `gpt-6.1-sol`, `high` |

How each player is reached is in [A role and who plays it](../shared-services/agent-runtime.md). A role a scenario names that `roles` does not hold, and that is none of the four, refuses the scenario at its start.

## Sessions

| Value | The session |
|---|---|
| `attempt` | Fresh on every call |
| `task` | Fresh per task, continued across that task's calls |
| `phase` | Continued across the tasks of one roadmap phase, and fresh at the phase's boundary |

The defaults: `plan-reviewer` `attempt`, so a plan is read with none of its author's reasoning; `planner`, `implementer` and `code-reviewer` `task`, because carrying the planner across a phase costs more with no gain in quality ([Context model](../concepts/context-model.md#a-tree-instead-of-a-graph)). A head and a Hermes instance keep the sessions they keep.

## Teams

`teams` is an object from a call's name to the list of roles that come with the role it calls. A call's name is the name of the scenario that makes it; the calls inside the shipped `implement` are `rescue` and `close-phase`. The responsible role is the one the scenario names, and the team is named to it in the message. A call with no entry comes alone.

## Bounds

`bounds` is an object from a cycle's name to the number of passes it may make, an integer of at least 1. A cycle that reaches its bound without its outcome ends `exhausted` ([What the engine understands](scenario-engine.md#what-the-engine-understands)). The shipped scenarios name `plan-review` and `build`.

## Stages

`stages` is an object from a stage's name to `true` or `false`. A step of a stage that is off is passed over. The shipped `implement` has two:
- **`planning`.** Off, the task's spec is the plan, and no planner or plan reviewer is called.
- **`plan-review`.** Off, the plan goes straight to the build.

## Validation

Every value is validated at the start and never converted: a wrong type, a value outside its set, an unknown key or an unknown role field is a startup error naming the key, the value, what was required and the file. At its start a run prints every role it will call with its player, the stages that are on and each cycle's bound.
