# The script engine's settings

The script engine, `orchestrator implement` and `orchestrator test`, reads its own settings: a person's run settings, one JSON file per person who runs the project, `<project>/.ai-factory/run-settings/<slug>.json`. The file is committed with the project, in the repository `.ai-factory` leads to, so the project's history shows who played each role and with what budget when each phase ran. The slug is derived as [Named roadmaps](../shared-services/named-roadmaps.md#what-it-is) states. A missing file runs on the defaults. Where `.ai-factory/run-settings/` exists and no slug can be derived, the run halts. What is common to both engines, the alerts, Hermes instances and usage thresholds, is in [the common settings](../shared-services/settings.md).

## The keys

| Key | Default | Value |
|---|---|---|
| `roadmap_path` | absent: `ROADMAP.md` | The roadmap the run reads: absent, `"my"` or a relative path under `.ai-factory` ([Named roadmaps](../shared-services/named-roadmaps.md#what-it-is)) |
| `runtime` | `claude` | The runtime of every role that `roles` does not name: `claude` or `codex` |
| `roles` | absent | The player of each role that does not take `runtime` ([Roles](#roles)) |
| `claude_agents`, `codex_agents` | the defaults below | The model and effort of each role on that runtime ([Models and effort](#models-and-effort)) |
| `max_iterations` | `3` | The rounds of the code review, or of the test run in `test`, and of the plan review unless `plan_review_iterations` is set: an integer of at least 1 |
| `plan_review_iterations` | absent | The plan reviews a plan gets: a non-negative integer; `0` turns plan review off; no effect with `planning` false |
| `planning` | `true` | Whether `implement` plans. `false` lays the task's spec as the plan and turns plan review off with it. `test` plans whatever it holds |
| `enable_phase_sessions` | `false` | Whether the planner's session carries over between the tasks of a phase ([Context model](../concepts/context-model.md#a-tree-instead-of-a-graph)) |

```json
{
  "roadmap_path": "my",
  "planning": false,
  "roles": { "implementer": { "runtime": "hermes", "instance": "hermes4" } },
  "claude_agents": { "code_reviewer": { "model": "opus", "effort": "high" } }
}
```

## Roles

The script engine has four roles: `planner`, `plan_reviewer`, `implementer` and `code_reviewer` ([The script engine](flow.md)). `roles` is an object from a role's name to its player, for a role that does not take `runtime`, in the shape [A player's shape](../shared-services/agent-runtime.md#a-players-shape) gives; how each player is reached is in [A role and who plays it](../shared-services/agent-runtime.md).

## Models and effort

A role on Claude or Codex reads its model and effort from its entry in the block of its own runtime, `claude_agents` or `codex_agents`, each an object from a role to `{"model", "effort"}`. A role left out takes its default, and a role may hold only one of the two fields.

| Role | Claude | Codex |
|---|---|---|
| `planner` | `opus`, `high` | `gpt-6.1-sol`, `high` |
| `plan_reviewer` | `opus`, `high` | `gpt-6.1-sol`, `high` |
| `implementer` | `sonnet`, `high` | `gpt-6.1-sol`, `high` |
| `code_reviewer` | `opus`, `high` | `gpt-6.1-sol`, `high` |

## Layering and validation

The defaults lie beneath the person's file, and a key in the file replaces the default whole, a list or an object included. Every value is validated at the start and never converted: a wrong type, a value outside its set, an unknown key or an unknown role is a startup error naming the key, the value, what was required and the file. A project's `.ai-factory/orchestrator.json` is a startup error naming the person's file its values belong in. So is a key that belongs to another kind of settings: `usage_threshold_5h` and `usage_threshold_weekly` belong in [the common settings](../shared-services/settings.md#the-keys), and `heads` in [the scenario engine's settings](../scenario-engine/settings.md#roles), whose `roles` name a head's address. The error names the file the key belongs in.

At its start the run prints every role with its player: the runtime with its model and effort, the instance or the address; then `Planning: on|off` and, with planning on, the plan reviews a plan gets.
