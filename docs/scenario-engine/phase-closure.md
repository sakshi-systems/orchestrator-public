# The closure of a phase

When a phase's last task has landed, the deferred observations its reviews left are disposed of before the run goes on. In the implement scenario this is the scenario `close-phase`: a call to the builder with the closure's team, then a commit of what they leave ([The implement scenario](implement-scenario.md)). The script engine closes no phase ([its flow](../script-engine/flow.md#beside-the-implement-scenario)), so there whoever holds the project's work disposes of the observations by hand.

## When a phase owes its closure

A phase owes its closure when every one of its tasks is done and it holds a deferred observation with no disposition ([Disposing of deferred observations](../shared-services/run-data.md#disposing-of-deferred-observations)). The tasks after a `---STOP---` marker count, so a phase half run to the marker is not done.

The run reads this from the roadmap's marks and the recorded dispositions each time it asks, and keeps no state of its own. `next-task` asks before every task, the one at the run's start included, so:
- the roadmap's last phase is closed even though no task follows it;
- a phase whose last task stands right above the marker is closed;
- a run that stopped after a phase's last commit finds the closure owed when it starts again.

A test task's reviews are nobody's to close, so the test scenario has no closure.

## The call

The template `closure.md` is the message. It is a trigger, not instructions. It names:
- the phase;
- how its entries are read through `orchestrator show --phase`, with the run's roadmap named;
- the project and the run's roadmap;
- the team that comes with the builder;
- the answer awaited: every entry disposed through `orchestrator dispose`, with the same roadmap named, or `ESCALATION`.

How the heads read the entries, dispose of them and reconcile their readings is their skills' lens. A project's own `closure.md` changes how its team closes a phase, never the engine ([Templates and placeholders](reference.md#templates-and-placeholders)).

The builder's answer ends the call:
- **`ESCALATION`.** A decision is not the builder's to take. It ends the scenario as an escalation, with the alert `escalation`.
- **Any other answer.** It ends the call, and `commit` commits the dispositions in the project's memory before the next task starts.
- **An entry left undisposed.** It keeps the phase owing its closure, and the next pass meets it again.

## Interruption

A run that stops while the call waits finds, when it starts again, the phase still owing its closure. If the message was sent, the call waits for the answer again, or reads it if it was deposited. If every entry was disposed in the meantime, the phase owes nothing and the answer is not read.
