# Usage limits

A run spends the subscriptions its roles' players are logged into. The usage watcher compares that spend with the thresholds of the common settings and requests a stop when a window reaches one: a threshold is a trigger, and usage can pass it while the engine finishes its task. It is a shared service of its own, beside the engine it watches: neither engine checks usage in its flow.

## The watcher

The watcher starts with the engine, whichever one runs, and ends with it. It watches the usage of each local runtime, Claude and Codex, that any role of the run is played by:
- a Hermes instance carries no usage of its own;
- a head counts as the runtime its address names, because the head's turn spends that login, and for Claude the courier's one-shot spends it too.

The run comes to know its runtimes as it is assembled. The watcher reads each runtime when the run first names it, before the engine's first task or step, and then at an interval of its own, apart from the engine's tasks: the common setting `usage_interval_seconds` ([The keys](settings.md#the-keys)). So a run started at or over a threshold starts nothing, since its first reading requests the stop before anything is taken.

When a window reaches or passes its threshold, the watcher prints one line naming the window, its figure and its threshold, and requests the stop once: the same stop a person's first Ctrl+C requests ([Fault handling](../concepts/fault-handling.md#the-known-faults)). The engine finishes the task in progress, then ends the run with the alert `stop`, and the next run continues from where the task's record stands. The watcher decides nothing else: whether to start again, and when, is whoever starts the run.

There is one stop, and a stop the watcher requested is no press of the person's. A person's first Ctrl+C after it is still a first press, and a second press force-quits the run as it does without a watcher.

A reading is bounded by its own deadline, and the watcher takes nothing of the run's. A reading made for the watcher owns and ends its own process and never takes the place of the run's active child, so a force quit ends a role's child and never a reading. A reading in flight when the run exits neither holds the process back nor outlives the exit: it ends its own process on its deadline, and the run's exit ends it where it stands, a force quit's exit included, so no orphan is left. The exit is the interpreter's own; a run killed by a signal the interpreter cannot catch ends none of its children, a role's among them.

## Thresholds

Each runtime's available five-hour and weekly windows are compared independently with the observed percentage, without rounding. The thresholds are common settings, read by the watcher alone ([The common settings](settings.md#the-keys)):

| Threshold | Key | Scope |
|---|---|---|
| Five-hour | `usage_threshold_5h` | A watched runtime's reported five-hour window |
| Weekly | `usage_threshold_weekly` | A watched runtime's reported weekly window |

The interval between readings, `usage_interval_seconds`, is a common setting too, read by the watcher alone.

Window availability depends on the runtime and the account: Codex does not guarantee a five-hour window.

## How usage is read

- **Claude** reports its windows through its `claude /usage` probe. A probe that fails, or whose output holds no recognisable figure, prints its could-not-parse line and the watcher goes on. Each available figure keeps its own comparison, and only the unavailable one is skipped.
- **Codex** reads an account rate-limit snapshot through the native adapter's [account quota query](reference/codex-runtime.md#account-quota-query), with no model turn. Which bucket and windows the snapshot yields is the [native response contract](reference/codex-runtime.md#quota-response-fields). Every valid window with a configured threshold is compared; a window of unknown duration gets no invented threshold, and a missing window is absent data, never zero usage. A query that fails, or a snapshot with no applicable window, logs the unavailable warning and the watcher goes on without protection for that data.

These are all the lines the watcher prints:

```text
  [usage: session 26% · week 52%]
  [Codex usage: five-hour 26% · weekly 52%]
  [usage check: could not parse output, continuing]
  [usage check: Codex quota precheck unavailable; continuing without quota protection]
  [usage check: claude reading failed: TimeoutExpired; continuing]
  [usage: the five-hour window is at 91%, threshold 90%; requesting the stop]
```

- **The usage lines** come with each reading that finds a window: Claude's names its session and its week, Codex's names each window it observed, `five-hour` or `weekly`, and a window the reading did not see is left out.
- **The two unavailable lines** come when a reading yields no figure: Claude's probe failed or its output holds none, or the Codex query failed or its snapshot holds no applicable window. The watcher goes on.
- **The failed-reading line** names the runtime and the kind of error when a reading fails in a way neither reader handles. The watcher goes on, and the next tick reads again.
- **The stop line** names the window that reached its threshold, its figure and its threshold, and comes once, with the request of the stop.

## Limits the runtime reports

The watcher does not replace a runtime's own fault handling. Exhausted quota that a native runtime reports in the middle of a call halts the run at once, as a fault outside the work. Recognised transient faults keep their bounded retry, and unknown faults surface ([Fault handling](../concepts/fault-handling.md#the-known-faults)).

Watching the subscription moves to Sakshi when Sakshi hosts the runs (A head starts a run).
