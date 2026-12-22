# The scenario engine's settings

The scenario engine, `orchestrator run`, reads its own settings: one JSON file per person who runs scenarios in the project, `<project>/.ai-factory/scenario-settings/<slug>.json`, committed with the project, so the project's history shows who played each role, who came to each call and with what bounds. The slug is derived as [Named roadmaps](../shared-services/named-roadmaps.md#what-it-is) states. The installed copy of the orchestrator carries a config for this engine, whose values are the defaults in the tables below, and the person's file lies over it ([Layering and validation](#layering-and-validation)). What is common to both engines, the alerts, Hermes instances and the usage watcher's thresholds and interval, is in [the common settings](../shared-services/settings.md).

The file speaks the language of the scenarios: the roles they name, the calls they make, the cycles and stages they declare. Its keys mean something only against a scenario file ([The scenario engine](scenario-engine.md)). The roadmap is not a setting: a run takes it from the argument its scenario declares ([The command](reference.md#the-command)).

## The keys

| Key | Shipped value | Value |
|---|---|---|
| `roles` | the four roles of a task, each on `claude` | Who plays each role a scenario names ([Roles](#roles)) |
| `teams` | none | Who comes with the role a call names ([Teams](#teams)) |
| `bounds` | `plan-review` and `build`: `3` | How many passes each cycle may make ([Bounds](#bounds)) |
| `stages` | `plan-review`: `true` | Which stages run ([Stages](#stages)) |

An example, with the implementer on Hermes, the builder and the razor as heads, and the plan review off:

```json
{
  "roles": {
    "implementer":   { "runtime": "hermes", "instance": "hermes4" },
    "code-reviewer": { "runtime": "claude", "model": "opus", "effort": "high", "session": "task" },
    "builder":       { "runtime": "head", "head": { "repository": "/path/to/repo", "owner": "alice", "folder": "01" } },
    "razor":         { "runtime": "head", "head": { "repository": "/path/to/repo", "owner": "alice", "folder": "02" } }
  },
  "teams": { "rescue": ["razor"], "close-phase": ["razor"] },
  "stages": { "plan-review": false }
}
```

## Roles

`roles` is an object from a role's name to who plays it. A role's name is the one a scenario writes, lowercase words joined by hyphens. The shipped scenarios name the four roles of a task, `planner`, `plan-reviewer`, `implementer` and `code-reviewer`, and `builder` for a rescue and a closure. Any other name a scenario uses is a role in the same way. An entry is complete as written, whatever the shipped entry of its name holds: for a `claude` or `codex` player it names `runtime`, `model`, `effort` and `session`, and for a head or a Hermes instance, which keep their own sessions, `runtime` and the address alone. A field missing is a startup error ([Layering and validation](#layering-and-validation)).

| Field | Value |
|---|---|
| `runtime` | The player's runtime in the shape [A player's shape](../shared-services/agent-runtime.md#a-players-shape) gives, with its `instance` or `head` address |
| `model`, `effort` | For `claude` and `codex`: the model and the effort, non-empty strings passed to the runtime as written; their valid values are the runtime's own, Claude's or Codex's, and no set the orchestrator keeps |
| `session` | For `claude` and `codex`: how long the role's session lasts: `attempt`, `task` or `phase` ([Sessions](#sessions)) |

The shipped config plays every role on Claude, so these are its `model` and `effort`; the Codex column is what a person writes when moving a role to Codex, and the shipped config holds no Codex entry:

| Role | Shipped, on Claude | To write for Codex |
|---|---|---|
| `planner` | `opus`, `high` | `gpt-6.1-sol`, `high` |
| `plan-reviewer` | `opus`, `high` | `gpt-6.1-sol`, `high` |
| `implementer` | `sonnet`, `high` | `gpt-6.1-sol`, `high` |
| `code-reviewer` | `opus`, `high` | `gpt-6.1-sol`, `high` |

How each player is reached is in [A role and who plays it](../shared-services/agent-runtime.md). A role a scenario names that `roles` does not hold refuses the scenario at its start, naming the role and the file. The shipped config holds the four roles of a task and cannot hold `builder`, since a head needs an address only the person has. So the shipped `implement`, whose `rescue` and `close-phase` call `builder`, runs only with a person's file that adds it, `builder` alone being enough.

## Sessions

| Value | The session |
|---|---|
| `attempt` | Fresh on every call |
| `task` | Fresh per task, continued across that task's calls |
| `phase` | Continued across the tasks of one roadmap phase, and fresh at the phase's boundary |

The shipped sessions: `plan-reviewer` `attempt`, so a plan is read with none of its author's reasoning; `planner`, `implementer` and `code-reviewer` `task`, because carrying the planner across a phase costs more with no gain in quality ([Context model](../concepts/context-model.md#a-tree-instead-of-a-graph)). A head and a Hermes instance keep the sessions they keep.

## Teams

`teams` is an object from a call's name to the list of heads that come with the role it calls. A call's name is the name of the scenario that makes it; the calls inside the shipped `implement` are `rescue` and `close-phase`. The responsible role is the one the scenario names, and the team is named to it in the message. A team holds heads only: a role in `teams` that no head plays refuses the run at its start, naming the call, the role and the file. A call with no entry comes alone.

## Bounds

`bounds` is an object from a cycle's name to the number of passes it may make, an integer of at least 1. A cycle that reaches its bound without its outcome ends `exhausted` ([What the engine understands](scenario-engine.md#what-the-engine-understands)). The shipped scenarios name `plan-review` and `build`.

## Stages

`stages` is an object from a stage's name to `true` or `false`. A step of a stage that is off is passed over. The shipped `implement` offers one, **`plan-review`**: off, the review cycle is passed over and the plan goes straight to the build.

## Layering and validation

The shipped config lies beneath the person's file. In each of its keys, `roles`, `teams`, `bounds` and `stages`, the file lies over it entry by entry: a person's entry for a name replaces the shipped entry of that name whole, and the shipped entries the file does not name stay. A person with no file runs on the shipped config. Every value is validated at the start and never converted: a wrong type, a value outside its set or an unknown role field is a startup error naming the key, the value, what was required and the file; an unknown key's is one naming the key and the file, and not its value. At its start a run prints every role it will call with its player, the stages that are on and each cycle's bound.
