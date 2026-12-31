# Fault handling

When a run cannot proceed, the first question is whose failure it is: the work's, the machine's, or the boundary of an agent's authority. Everything else follows from that answer. See [outcomes.md](outcomes.md) for the outcome axis this classification feeds.

## What counts as a verdict

An agent's output is a verdict only when it is a judgment about the work. A report of the transport dying is not a judgment about the work, whatever channel carries it and however much output preceded it — an agent that never answered has not answered, and text describing why it could not answer is not an answer. How much output arrived before the failure is evidence about the failure, never a substitute for reading what the failure says.

Nor is a verdict read from silence. A review lives in the answer the reviewer returns, so a reviewer whose answer is empty has not answered — its absence says nothing about the work, and least of all that the work failed.

## An unrecognized fault surfaces

The default has a direction, and the direction is outward. A fault the orchestrator cannot recognize is treated as a defect to be seen, not as weather to be waited out. Absorbing an unknown fault hides a defect behind a retry; surfacing a known-transient one costs a run. The asymmetry is deliberate: a visible defect is cheap to correct, an invisible one is not. Recognition is therefore something the orchestrator claims explicitly, never something it assumes. An unrecognized fault ends the run. The script engine sends the alert `stop` and ends with the error ([A stop](../script-engine/flow.md#a-stop)); the scenario engine's run does the same, no step answering it ([The scenario engine](../scenario-engine/scenario-engine.md#outcomes-and-ends)).

## What each kind is owed

| Kind of fault | What the run does |
|---|---|
| A judgment about the work | The review cycle's own budget decides; the script engine ends the run, and a scenario may answer it with a rescue — see [outcomes.md](outcomes.md) |
| A transient infrastructure fault | Retried a bounded number of times |
| A fault outside an agent's authority | Escalation, which ends the script engine's run and which a scenario may answer with a rescue — see [escalation.md](../shared-services/escalation.md) |
| An unrecognized fault | Surfaces |

A halt is answered by no step: it ends the run at once ([The scenario engine](../scenario-engine/scenario-engine.md#outcomes-and-ends)).

## The known faults

Every fault the orchestrator can meet, and the handling it requires.

**From the agent runtime**

| Fault | What the run does |
|---|---|
| An overloaded API | Retried a bounded number of times |
| A transport failure that arrives with no answer at all | Retried a bounded number of times, then a halt |
| A transport failure that arrives carrying its own error text | Handled identically to a transport failure that arrives with no answer at all |
| An exhausted rate limit reported by the agent | A halt |
| A genuine invocation error — a bad argument, a missing file, an unusable session | Surfaces as a defect, not absorbed |
| An answer that is empty when one was required, from any role | A halt; the resumed run repeats that call |
| An answer of a scenario's role that says neither `ESCALATION` nor any word its step declares, `done` not among them | A halt; nothing of the answer is kept, and the resumed run asks the role anew — see [Role answers](../scenario-engine/reference.md#role-answers) |
| A call to a Hermes instance that meets a refused connection | Retried a bounded number of times, then a halt |
| A call to a Hermes instance that meets a server error, a lost connection or a fault while the answer is read | A halt at once, since his turn may still be writing the tree; see A call and its answer |
| A call to a Hermes instance that his server refuses on the key, that is answered by a redirect, or whose key file holds no usable key | Surfaces as a defect, a configuration fault, not absorbed |
| A head playing a role of the run that cannot be reached, a non-send | A halt at once, with the person told; see [A head](../shared-services/agent-runtime.md#a-head) |

**From the budget**

| Fault | What the run does |
|---|---|
| A usage threshold, five-hour or weekly, is reached | The usage watcher sends the engine the stop a person's first Ctrl+C sends: the task in progress finishes, then the run ends with the alert `stop` — see [usage-limits.md](../shared-services/usage-limits.md) |

**From the environment**

| Fault | What the run does |
|---|---|
| A notification that cannot be sent | Logged; the run continues |
| A push that fails | Logged; the run continues — see [target-project.md](../shared-services/reference/target-project.md) |
| Usage output that cannot be read | The watcher goes on without that figure; which of it is logged is in [usage-limits.md](../shared-services/usage-limits.md#how-usage-is-read) |
| The run's own output cannot be written, its reader gone | Surfaces, and ends the run at the next line it prints. A Ctrl+C that ends the reader too, as under `\| tee`, therefore cuts the task in progress |
| A user-slug that cannot be derived, since neither `user.email` nor `user.name` yields one | A halt |

**From a step of a scenario**

| Fault | What the run does |
|---|---|
| A program that cannot be started, exits with a status other than 0, or ends in no outcome its step declares | A halt; the resumed run starts the program again — see [Program steps](../scenario-engine/reference.md#program-steps) |
| A command that cannot do its act, such as a task's first start over a tree that is not clean; or a role's step that keeps its answer and has no task to keep it for, such as one the roadmap does not hold | A halt — see [The commands](../scenario-engine/reference.md#the-commands) |

**From configuration or the operator**

| Fault | What the run does |
|---|---|
| No usable identity for a person's own roadmap | A halt |
| A roadmap that does not exist | A halt |
| Recognized invalid, corrupt, unreadable or ambiguous persisted resume metadata, or a resumable runtime-owner mismatch | A halt — see [Resume](../shared-services/resume.md) |
| A resume that would start past the attempt budget | A halt |
| A task that the other engine holds | Refused at the start, naming the holding engine; a rollback to `start` frees the task — see [Who holds the task](../shared-services/resume.md#who-holds-the-task) |
| An operator stopping the run | A halt — a soft stop lets the current task finish, with the machine kept awake until it has, a forced one ends it immediately |

**Not faults at all**

| Not a fault | What it is |
|---|---|
| A review cycle that spends its budget without a pass | A judgment about the work — see [outcomes.md](outcomes.md) |
| An agent that reaches the boundary of its authority | Escalation — see [escalation.md](../shared-services/escalation.md) |

## Reporting a fault

### Operator notifications

An outcome reaches a human through the notification, and it may not be ambiguous.

**When it is sent.** A notification is sent at the moment of its outcome, and the machine's `telegram_alerts` decides which kinds are sent. The script engine sends at fixed moments ([The alerts](../script-engine/flow.md#the-alerts)). In the scenario engine a notification is a step: the scenario puts an alert where it wants one ([The scenario engine](../scenario-engine/scenario-engine.md#an-alert)). The implement scenario alerts a failure and an escalation when they occur, before any rescue is called, and the run alerts how it ended itself, a halt, the person's stop and an unrecognized error among them ([The scenario engine](../scenario-engine/scenario-engine.md#outcomes-and-ends)).

**Delivery is attempted, not guaranteed.** A send is tried once, and one that fails is logged and nothing more — the fault that stops a run is routinely the fault that stops the report of it. Nothing is lost by that, because the notification was never the account. The account is in the run's own output and in the artifacts the run wrote, which is where a person goes when the alert never came. Invariant 5 of [outcomes.md](outcomes.md) holds throughout — a failed send never changes the outcome.

**A notification is a signal, not the account.** It says that something happened and to which project, and in a scenario run which run it is and the line its scenario declares ([An alert](../scenario-engine/scenario-engine.md#an-alert)) — never the account itself, and never where to find it. The full account lives in the artifact the run wrote and in the run's own output, which is where a person goes once the signal has reached them. A notification that carries the account instead stops being readable at a glance, which is the only thing a notification is for. The detail of an outcome the run composes itself is therefore short — a fixed clause, a task's, a program's or a role's name or a number, or nothing at all — and never a filesystem path or a line an agent wrote; an unforeseen error's alert carries the exception's type and the first line of its message.

**Its colour says what happened to the work.** A notification about the work says whether it advanced, failed to converge, or reached a decision that needs a person; a notification about the machine says none of that, because nothing happened to the work at all. The colour answers this before the text is read, separating what asks for a change in a roadmap or a spec from what asks for nothing of the kind.

| Colour | What it says |
|---|---|
| 🔴 | The work: it did not converge within its attempt budget. |
| 🔵 | The work: it reached a decision that is a person's to make. |
| 🟢 | The work: it advanced — a task closed and was committed, or the run's work is done. |
| 🟡 | The machine: nothing happened to the work at all; the machine got in the way, and no roadmap or spec needs touching. |

Three of the four speak about the work — red, blue, and green — and one, yellow, about the machine. Within the three, red and blue stay distinct: red is a verdict about the work, blue makes no verdict but still needs a roadmap or a spec changed. Which kind in the machine's base enables which alert lives in [the common settings](../shared-services/settings.md#alerts).

**One shape, composed in one place.** What a notification looks like is a property of the outcome it reports, never of the step that raises it. Every operator notification the orchestrator sends is composed in one place — the ones that report success no less than the ones that report a fault — so a new outcome cannot introduce a new shape by accident. A review that Sakshi raised and that fails is no run and has no outcome: Sakshi composes its notification itself, from a fixed reason and never from free text, as Sakshi's reference states.

## Invariants

1. **A transport failure is never a verdict.** However much output preceded it, a fault in the transport is evidence about the fault, not a judgment about the work.
2. **An unrecognized fault surfaces rather than being absorbed.** The orchestrator does not wait out a condition it cannot name.
3. **Recognition is explicit, never inferred from how far a call got.** How much output arrived before a failure describes the failure; it does not classify it.
4. **Delivery is attempted, never guaranteed, and never consequential.** A send that fails is logged and changes nothing, and the report itself is not lost — it is where the run wrote it.
5. **An operator notification is a signal, not the account.** Its detail is short and never a path or an agent's line, except an unforeseen error's, which carries the exception's type and first line.
6. **An operator notification's colour says whether it is about the work or the machine, and if the work, what happened to it.** Nothing else decides it.
