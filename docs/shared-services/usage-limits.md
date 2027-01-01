# Usage limits

A run spends the subscriptions its roles' players are logged into. The usage watcher compares that spend with the thresholds of the common settings and requests a stop when a window reaches one: a threshold is a trigger, and usage can pass it while the engine finishes its task. It is a shared service of its own, beside the engine it watches: neither engine checks usage in its flow.

## The watcher

The watcher starts with the engine, whichever one runs, and ends with it. It watches the usage of each local runtime, Claude and Codex, that any role of the run is played by:
- a Hermes instance carries no usage of its own;
- a head counts as the runtime Sakshi names for it, because the head's turn spends that login.

The run comes to know its runtimes as it is assembled. The watcher reads each runtime when the run first names it, before the engine's first task or step, and then at an interval of its own, apart from the engine's tasks: the common setting `usage_interval_seconds` ([The keys](settings.md#the-keys)). Between the readings it is told what the run's own Claude turns say of the limits ([How usage is read](#how-usage-is-read)).

**A run started at or over a threshold.** Where the first reading finds the window, it requests the stop before anything is taken: the script engine takes no task, and the scenario engine ends after its first step. A Claude login that gives the first reading no figure, as one by a long-lived token does, is first known from the run's first Claude turn. A run started over a threshold under such a login makes that turn, and the stop it brings lets the engine finish the task or the step the turn belongs to.

When a window reaches or passes its threshold, the watcher prints one line naming the window, its figure and its threshold, and requests the stop once: the same stop a person's first Ctrl+C requests ([Fault handling](../concepts/fault-handling.md#the-known-faults)). The engine finishes the task in progress, then ends the run with the alert `stop`, and the next run continues from where the task's record stands. The watcher decides nothing else: whether to start again, and when, is whoever starts the run.

There is one stop, and a stop the watcher requested is no press of the person's. A person's first Ctrl+C after it is still a first press, and a second press force-quits the run as it does without a watcher.

A reading is bounded by its own deadline and takes nothing of the run's. A reading made for the watcher owns and ends its own process and never takes the place of the run's active child, so a force quit ends a role's child and never a reading. A reading in flight when the run exits neither holds the process back nor outlives the exit: it ends its own process on its deadline, and the run's exit ends it where it stands, a force quit's exit included, so no orphan is left. The exit is the interpreter's own; a run killed by a signal the interpreter cannot catch ends none of its children, a role's among them.

## Thresholds

Each runtime's available five-hour and weekly windows are compared independently with the observed percentage, without rounding. The thresholds are common settings, read by the watcher alone ([The common settings](settings.md#the-keys)):

| Threshold | Key | Scope |
|---|---|---|
| Five-hour | `usage_threshold_5h` | A watched runtime's reported five-hour window |
| Weekly | `usage_threshold_weekly` | A watched runtime's reported weekly window |

The interval between readings, `usage_interval_seconds`, is a common setting too, read by the watcher alone.

Window availability depends on the runtime and the account: Codex does not guarantee a five-hour window.

## How usage is read

- **Claude** is known from two sources. Each figure of either is compared by itself, and a window that a source does not name is absent data there, never zero usage.
  - **The run's own turns,** under every login. The stream of a Claude turn carries events that name windows of the login's limit with the share spent of each. When the turn's process ends by itself, whether the turn succeeded or failed, the watcher is told the last share the stream gave for the five-hour window and for the week. The turns of the run's own are a role's on Claude. A head's own turn is none of the run's: what it spends is seen in the next turn of the run's own and in the next reading. A run that calls heads alone makes no turn of its own, so where its login answers the reading with no share, below, nothing tells the watcher what its heads spend on Claude, and no threshold stops it.
  - **The readings,** through the `claude /usage` probe, which answers before the run has made a turn and while a long one works. A login by a long-lived token answers it with no share. A probe that fails, or whose output holds no recognisable figure, prints its could-not-parse line, once in a run, and the watcher goes on and asks again at the next interval.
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

- **The usage lines** come with each reading that finds a window, and Claude's also with each turn that named one: Claude's names its session, which is the five-hour window, and its week, Codex's names each window it observed, `five-hour` or `weekly`, and a window that was not seen is left out. A turn that named no window prints nothing, so a run that has printed no usage line of Claude's by the end of its first Claude turn is not guarded on that login until one comes.
- **The two unavailable lines** come when a reading yields no figure: Claude's probe failed or its output holds none, or the Codex query failed or its snapshot holds no applicable window. Claude's comes once in a run. The watcher goes on.
- **The failed-reading line** names the runtime and the kind of error when a reading fails in a way neither reader handles. The watcher goes on, and the next tick reads again.
- **The stop line** names the window that reached its threshold, its figure and its threshold, and comes once, with the request of the stop.

## Limits the runtime reports

The watcher does not replace a runtime's own fault handling. Exhausted quota that a native runtime reports in the middle of a call halts the run at once, as a fault outside the work. Recognised transient faults keep their bounded retry, and unknown faults surface ([Fault handling](../concepts/fault-handling.md#the-known-faults)).
