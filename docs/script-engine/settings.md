# The script engine's settings

The script engine, `orchestrator implement` and `orchestrator test`, reads its own settings: a person's run settings, one JSON file per person who runs the project, `<project>/.ai-factory/run-settings/<slug>.json`. The file is committed with the project, in the repository `.ai-factory` leads to, so the project's history shows who played each role and with what budget when each phase ran. The slug is derived as [Named roadmaps](../shared-services/named-roadmaps.md#what-it-is) states. The installed copy of the orchestrator carries a config for this engine, whose values are the defaults in the tables below; the person's file lies over it ([Layering and validation](#layering-and-validation)), and a person with no file runs on the shipped config. Where `.ai-factory/run-settings/` exists and no slug can be derived, the run halts. What is common to both engines, the alerts, Hermes instances and the usage watcher's thresholds and interval, is in [the common settings](../shared-services/settings.md).

## The keys

| Key | Shipped value | Value |
|---|---|---|
| `roadmap_path` | `"ROADMAP.md"` | The roadmap the run reads, a relative path under `.ai-factory` from the set Named roadmaps states, but a main roadmap only, `"ROADMAP.md"` or `"roadmaps/alice.md"`, never a test roadmap, since `orchestrator test` derives its sibling from it ([Named roadmaps](../shared-services/named-roadmaps.md#what-it-is)) |
| `runtime` | `claude` | The runtime of every role that `roles` does not name: `claude` or `codex` |
| `roles` | an empty object | The player of each role that does not take `runtime` ([Roles](#roles)) |
| `claude_agents`, `codex_agents` | an entry for every role, below | The model and effort of each role on that runtime ([Models and effort](#models-and-effort)) |
| `max_iterations` | `3` | The rounds of the code review, or of the test run in `test`: an integer of at least 1 |
| `plan_review_iterations` | `3` | The plan reviews a plan gets: a non-negative integer; `0` turns plan review off; no effect with `planning` false |
| `planning` | `true` | Whether `implement` plans. `false` lays the task's spec as the plan and turns plan review off with it. `test` plans whatever it holds |
| `enable_phase_sessions` | `false` | Whether the planner's session carries over between the tasks of a phase ([Context model](../concepts/context-model.md#a-tree-instead-of-a-graph)) |

```json
{
  "roadmap_path": "roadmaps/alice.md",
  "planning": false,
  "roles": { "implementer": { "runtime": "hermes", "instance": "hermes4" } },
  "claude_agents": { "code_reviewer": { "model": "opus", "effort": "high" } }
}
```

## Roles

The script engine has four roles: `planner`, `plan_reviewer`, `implementer` and `code_reviewer` ([The script engine](flow.md)). `roles` is an object from a role's name to its player, for a role that does not take `runtime`, in the shape [A player's shape](../shared-services/agent-runtime.md#a-players-shape) gives; how each player is reached is in [A role and who plays it](../shared-services/agent-runtime.md).

## Models and effort

A role on Claude or Codex reads its model and effort from its entry in the block of its own runtime, `claude_agents` or `codex_agents`, each an object from a role to `{"model", "effort"}`. The shipped config holds an entry for every role, below, and the person's block lies over it role by role: a role the block leaves out keeps its shipped entry, and a role may hold only one of the two fields, the other staying the shipped one.

| Role | Claude | Codex |
|---|---|---|
| `planner` | `opus`, `high` | `gpt-6.1-sol`, `high` |
| `plan_reviewer` | `opus`, `high` | `gpt-6.1-sol`, `high` |
| `implementer` | `sonnet`, `high` | `gpt-6.1-sol`, `high` |
| `code_reviewer` | `opus`, `high` | `gpt-6.1-sol`, `high` |

## Layering and validation

The shipped config lies beneath the person's file, and a key in the file replaces the shipped key whole, a list or an object included; only `claude_agents` and `codex_agents` lie over it role by role, as [Models and effort](#models-and-effort) states. Every value is validated at the start and never converted: a wrong type, a value outside its set or an unknown role is a startup error naming the key, the value, what was required and the file; an unknown key's is one naming the key and the file, and not its value. A project's `.ai-factory/orchestrator.json` is a startup error naming the person's file its values belong in. So is a key that belongs to another kind of settings: `usage_threshold_5h`, `usage_threshold_weekly` and `usage_interval_seconds` belong in [the common settings](../shared-services/settings.md#the-keys), and `heads` in [the scenario engine's settings](../scenario-engine/settings.md#roles), whose `roles` name a head's address. The error names the file the key belongs in.

At its start the run prints every role with its player: the runtime with its model and effort, the instance or the address; then `Planning: on|off` and, with planning on, the plan reviews a plan gets.
