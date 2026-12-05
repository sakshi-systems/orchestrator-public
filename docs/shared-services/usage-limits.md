# Usage limits

A run spends the subscriptions its roles' players are logged into. The usage watcher compares that spend with the thresholds of the common settings and requests a stop when a window reaches one: a threshold is a trigger, and usage can pass it while the engine finishes its task. It is a shared service of its own, beside the engine it watches: neither engine checks usage in its flow.

## The watcher

The watcher starts with the engine, whichever one runs, and ends with it. It watches the usage of each local runtime, Claude and Codex, that any role of the run is played by:
- a Hermes instance carries no usage of its own;
- a head counts as the runtime its address names, because the head's turn spends that login, and for Claude the courier's one-shot spends it too.

It reads the usage at an interval of its own, apart from the engine's tasks.

When a window reaches or passes its threshold, the watcher sends the running engine the same stop a person's first Ctrl+C sends ([Fault handling](../concepts/fault-handling.md#the-known-faults)). The engine finishes the task in progress, then ends the run with the alert `stop`, and the next run continues from where the task's record stands. The watcher decides nothing else: whether to start again, and when, is whoever starts the run.

## Thresholds

Each runtime's available five-hour and weekly windows are compared independently with the observed percentage, without rounding. The thresholds are common settings, read by the watcher alone ([The common settings](settings.md#the-keys)):

| Threshold | Key | Scope |
|---|---|---|
| Five-hour | `usage_threshold_5h` | A watched runtime's reported five-hour window |
| Weekly | `usage_threshold_weekly` | A watched runtime's reported weekly window |

Window availability depends on the runtime and the account: Codex does not guarantee a five-hour window.

## How usage is read

- **Claude** reports its windows through its `claude /usage` probe. A probe that fails, or whose output holds no recognisable figure, logs a warning and the watcher goes on. Each available figure keeps its own comparison, and only the unavailable one is skipped.
- **Codex** reads an account rate-limit snapshot through the native adapter's [account quota query](reference/codex-runtime.md#account-quota-query), with no model turn. Which bucket and windows the snapshot yields is the [native response contract](reference/codex-runtime.md#quota-response-fields). Every valid window with a configured threshold is compared; a window of unknown duration gets no invented threshold, and a missing window is absent data, never zero usage. A query that fails, or a snapshot with no applicable window, logs the unavailable warning and the watcher goes on without protection for that data.

The watcher's log lines:

```text
  [usage: session 26% · week 52%]
  [usage check: Codex quota precheck unavailable; continuing without quota protection]
```

## Limits the runtime reports

The watcher does not replace a runtime's own fault handling. Exhausted quota that a native runtime reports in the middle of a call halts the run at once, as a fault outside the work. Recognised transient faults keep their bounded retry, and unknown faults surface ([Fault handling](../concepts/fault-handling.md#the-known-faults)).

Watching the subscription moves to Sakshi when Sakshi hosts the runs (Sakshi, the future).
