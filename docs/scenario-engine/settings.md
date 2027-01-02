# The scenario engine's settings

The scenario engine, `orchestrator run`, reads its own settings: one JSON file per person who runs scenarios in the project, `<project>/.ai-factory/scenario-settings/<slug>.json`, committed with the project, so the project's history shows who played each role, who came to each call and with what bounds. The slug is derived as [Named roadmaps](../shared-services/named-roadmaps.md#what-it-is) states. The installed copy of the orchestrator carries a config for this engine, whose values are the defaults in the tables below, and the person's file lies over it ([Layering and validation](#layering-and-validation)). What is common to both engines, the alerts, Hermes instances and the usage watcher's thresholds and interval, is in [the common settings](../shared-services/settings.md).

The file speaks the language of the scenarios: the roles they name, the calls they make, the cycles they declare. Its keys mean something only against a scenario file ([The scenario engine](scenario-engine.md)). The roadmap is not a setting: a run takes it from the argument its scenario declares ([The command](reference.md#the-command)).

## The keys

| Key | Shipped value | Value |
|---|---|---|
| `roles` | the four roles of a task, each on `claude` | Who plays each role a scenario names ([Roles](#roles)) |
| `teams` | none | Who comes with the role a call names ([Teams](#teams)) |
| `bounds` | `plan-review` and `build`: `3`; `phases`: `10` | How many passes each cycle may make ([Bounds](#bounds)) |

An example, with the implementer on Hermes and the builder, the razor and the architect as heads:

```json
{
  "roles": {
    "implementer":   { "runtime": "hermes", "instance": "hermes4", "session": "scenario" },
    "code-reviewer": { "runtime": "claude", "model": "opus", "effort": "high", "session": "scenario" },
    "builder":       { "runtime": "head", "head": { "repository": "/path/to/repo", "owner": "alice", "folder": "01" } },
    "razor":         { "runtime": "head", "head": { "repository": "/path/to/repo", "owner": "alice", "folder": "02" } },
    "architect":     { "runtime": "head", "head": { "repository": "/path/to/repo", "owner": "alice", "folder": "03" } }
  },
  "teams": { "rescue": ["razor"], "close-phase": ["razor"], "atom": ["razor"], "deepen": ["architect"], "pages": ["razor"], "retrospective": ["razor"] }
}
```

## Roles

`roles` is an object from a role's name to who plays it. A role's name is the one a scenario writes, lowercase words joined by hyphens. The shipped scenarios name the four roles of a task, `planner`, `plan-reviewer`, `implementer` and `code-reviewer`, and `builder` for a rescue, a closure, a prune, [the atom](atom-scenario.md#its-settings), [the outline](outline-scenario.md#the-readers) and [the retrospective](retrospective-scenario.md#its-settings). They name no reader: the razor, the architect and the refactorer stand in `roles` because `teams` names them, under `atom`, under `deepen` and `pages` of [the outline](outline-scenario.md#the-readers), and under `retrospective`. Any other name a scenario uses is a role in the same way. An entry is complete as written, whatever the shipped entry of its name holds: for a `claude` or `codex` player it names `runtime`, `model`, `effort` and `session`, for a Hermes instance `runtime`, `instance` and `session`, and for a head, which keeps its own memory, `runtime` and the address alone. A field missing is a startup error ([Layering and validation](#layering-and-validation)).

| Field | Value |
|---|---|
| `runtime` | The player's runtime in the shape [A player's shape](../shared-services/agent-runtime.md#a-players-shape) gives, with its `instance` or `head` address |
| `model`, `effort` | For `claude` and `codex`: the model and the effort, non-empty strings passed to the runtime as written; their valid values are the runtime's own, Claude's or Codex's, and no set the orchestrator keeps |
| `session` | For `claude`, `codex` and `hermes`: how long the role's session lasts, `attempt` or `scenario` ([Sessions](#sessions)) |

The shipped config plays every role on Claude, so these are its `model` and `effort`; the Codex column is what a person writes when moving a role to Codex, and the shipped config holds no Codex entry:

| Role | Shipped, on Claude | To write for Codex |
|---|---|---|
| `planner` | `opus`, `high` | `gpt-6.1-sol`, `high` |
| `plan-reviewer` | `opus`, `high` | `gpt-6.1-sol`, `high` |
| `implementer` | `sonnet`, `high` | `gpt-6.1-sol`, `high` |
| `code-reviewer` | `opus`, `high` | `gpt-6.1-sol`, `high` |

How each player is reached is in [A role and who plays it](../shared-services/agent-runtime.md). A role a scenario names that `roles` does not hold refuses the scenario at its start, naming the role and the file. The shipped config holds the four roles of a task and cannot hold `builder`, `razor`, `architect` or `refactorer`, since a head needs an address only the person has. So the shipped `implement`, whose `rescue` and `close-phase` call `builder`, runs only with a person's file that adds it, `builder` alone being enough, and so do the shipped `prune`, `atom`, `outline`, `decompose` and `retrospective`. A reader is added with the team that names it. The entry `builder` has one reader outside the orchestrator: Sakshi's script `retrospective` tells the head it names (The shipped scripts).

## Sessions

| Value | The session |
|---|---|
| `attempt` | Fresh on every call |
| `scenario` | One session across the role's calls inside one call of the scenario that holds the step |

A session is kept by the role and the call of the scenario that holds its step. A call is the place the scenario is run at, the pass of every cycle around it included, and the steps of the top scenario stand in the one call the run itself makes. So two steps of one role inside one call share a session, and the call a cycle makes on its next pass begins a new one, with no signal and no reset. After an answer the role step accepts, it keeps the session the player returned in the run's record ([The run's record](reference.md#the-runs-record)), and the role's next call inside that call goes on in it, so an implementer called again after a review remembers what it built and why. Every call carries its whole message, the texts and the template, continued or not. A session stays until an escalation ends it, the record goes, or a rollback target is taken whose place stands at or before the session's last turn; leaving the call does not end it.

An `ESCALATION` ends the role's session, whether or not an `on` answers it, so the role's next call starts a new one and never goes on in a session that ended by escalating. A call that fails or answers nothing keeps nothing, and a restart goes on in the session that stood before the call ([Where a run stands](scenario-engine.md#where-a-run-stands)).

A session belongs to who played it. A role called again under another runtime, or another Hermes instance, than its session was kept under halts the run before the call, naming the role and both players and saying what helps: move the role back to the player its session was kept under, or start with `--from-start` ([The command](reference.md#the-command)); the session is never converted or dropped. A changed model or effort goes on in the session, being no part of who plays the role. A role set to `attempt`, and a head, which keeps its own memory, keep and continue nothing.

The shipped sessions: `plan-reviewer` `attempt`, so a plan is read with none of its author's reasoning; `planner`, `implementer` and `code-reviewer` `scenario`. The planner stands only in `planning`, the implementer and the code reviewer only in `build`, and each task calls those anew, so each task has a session of its own that its rounds share; a session carried across tasks costs more with no gain in quality ([Context model](../concepts/context-model.md#a-tree-instead-of-a-graph)).

How a project's file is cut into scenarios sets this: a file that takes its tasks in one top-level cycle keeps one session across all of them.

## Teams

`teams` is an object from a call's name to the list of heads that come with the role it calls. A call's name is the name of the scenario that makes it, the scenario that holds the role step, run alone or called by another: a role in a called `close-phase` gets `close-phase`'s entry and never its caller's. The calls inside the shipped `implement` are `rescue` and `close-phase`. The responsible role is the one the scenario names, and the team is named to it in the message. A team holds heads only: a role in `teams` that no head plays refuses the run at its start, naming the call, the role and the file. A call with no entry comes alone. A start prints, for each scenario of the run that holds a step a head plays, its team by the roles' names, or `alone`.

## Bounds

`bounds` is an object from a cycle's name to the number of passes it may make, an integer of at least 1 and never a boolean. A cycle names its bound with `bound`; a bound a scenario names that `bounds` does not hold refuses the scenario at its start, naming the bound and the file, and a cycle with no `bound` is unbounded. A cycle that reaches its bound without its outcome ends `exhausted` ([What the engine understands](scenario-engine.md#what-the-engine-understands)). The shipped scenarios name `plan-review` and `build`, and `ticket` names `phases`.

## Layering and validation

The shipped config lies beneath the person's file. In each of its keys, `roles`, `teams` and `bounds`, the file lies over it entry by entry: a person's entry for a name replaces the shipped entry of that name whole, and the shipped entries the file does not name stay. A person with no file runs on the shipped config. Every value is validated at the start and never converted: a wrong type, a value outside its set or an unknown role field is a startup error naming the key, the value, what was required and the file; an unknown key's is one naming the key and the file, and not its value. At its start a run prints every role it will call with its player and each cycle's bound.
