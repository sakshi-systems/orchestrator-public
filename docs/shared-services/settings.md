# The common settings

The orchestrator has three kinds of settings: these, common to both engines, and each engine's own ([the script engine's](../script-engine/settings.md), [the scenario engine's](../scenario-engine/settings.md)). They are three data models, so they live in three places, even where a field has the same name in two of them.

The common settings are the machine's: what both engines reach on this machine and what this machine's subscription allows. The installed copy of the orchestrator carries a common config, and its values are the defaults: no Hermes instance, no alert, the skills folder, and the usage thresholds and the watcher's interval below. The machine's own values live in the machine's base, `~/.local/state/orchestrator/orchestrator.json`, in a directory only its owner reads, outside every repository and outside the installed copy, so installing the next release leaves it as it is. The base lies over the shipped config, and a key in it replaces the shipped key whole. The base is optional: a machine that reaches no Hermes instance, sends no alert and keeps the shipped skills folder, thresholds and interval has none and runs on the shipped config alone. The environment variable `ORCHESTRATOR_CONFIG` names another file. A named file that does not exist halts the run at its start, since the operator asked for it; only the default path's absence means no base.

## The keys

| Key | Shipped value | Value |
|---|---|---|
| `hermes_instances` | none | The Hermes instances a role may be played by: an object from an instance's name to `{"server", "port", "key_file"}`, the `server` an address of this machine ([Hermes instances](#hermes-instances)) |
| `telegram_bot_token`, `telegram_chat_id` | absent | The bot's credentials. With either empty or absent, no alert is sent, and that is no error |
| `telegram_alerts` | absent | The alert kinds that are sent ([Alerts](#alerts)). Absent or empty, nothing is sent |
| `skills_folder` | `~/.claude/skills` | The folder a scenario's texts are looked up in after the project's and the shipped ones: a text named `x` is `<skills_folder>/x/SKILL.md` ([Where a name resolves](../scenario-engine/reference.md#where-a-name-resolves)). A string, an absolute path once a leading `~` is expanded to the home directory, and a path the filesystem can name; whether the folder exists is not asked |
| `usage_threshold_5h` | `90` | The threshold of a five-hour usage window, a finite number, read by [the usage watcher](usage-limits.md#thresholds) |
| `usage_threshold_weekly` | `95` | The threshold of a weekly usage window, a finite number, read by [the usage watcher](usage-limits.md#thresholds) |
| `usage_interval_seconds` | `300` | The seconds between the usage watcher's readings, a finite number above 0 and never a boolean, read by [the usage watcher](usage-limits.md#the-watcher) |

```json
{
  "hermes_instances": {
    "hermes4": { "server": "127.0.0.1", "port": 8642, "key_file": "/path/to/hermes4.key" }
  },
  "telegram_bot_token": "1234567890:AAF...",
  "telegram_chat_id": "-1001234567890",
  "telegram_alerts": ["task-fail", "escalation", "stop", "done"],
  "usage_threshold_5h": 85
}
```

Every value is validated when an engine starts and never converted: a wrong type or a value outside its set is a startup error naming the key, the value, what was required and the file; an unknown key's is one naming the key and the file, and not its value. A key of either engine's settings found in the base is a startup error naming the file it belongs in.

## Hermes instances

An instance answers at an address of this machine: its `server` is `localhost` or an IPv4 loopback address. Any other `server`, an IPv6 address among them, is refused when an engine starts, naming the instance, as any value outside its set is (Where he answers says why).

Each instance's key stays in its file and is never printed or copied. The file holds one key: surrounding whitespace and a trailing line break are ignored. A file with no key, with whitespace, a line break or another control character inside the key, or with a character outside latin-1 is a configuration fault. It names the file and never the key, and is raised before any request. The values are the stand's and are written in no repository (Hermes takes any role inside the run).

## Alerts

`telegram_alerts` lists the alert kinds that are sent. Both engines send through one composer and one sender: the script engine at the fixed moments of its flow, the scenario engine where its scenario puts an alert step and, for how a run ends, of its own ([Outcomes and ends](../scenario-engine/scenario-engine.md#outcomes-and-ends)). The colour says what happened ([Operator notifications](../concepts/fault-handling.md#operator-notifications)):

| Kind | Colour | What happened |
|---|---|---|
| `task` | 🟢 | A task landed |
| `done` | 🟢 | The work is done: the script engine has no task open, or a scenario has reached its alert |
| `task-fail` | 🔴 | A task's review cycle spent its budget |
| `escalation` | 🔵 | A role escalated |
| `blocker` | 🔵 | A head stopped on a blocker (A head notifies the person) |
| `stop` | 🟡 | A halt, a person's stop or an unrecognised error |

A send that fails is logged and does not stop the run.
