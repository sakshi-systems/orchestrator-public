# The closure of a phase

When a phase's last task has landed, the builder and its team are called to dispose of the deferred observations its reviews left. In the implement and test scenarios this is the scenario `close-phase`: that call, then a commit of what they leave ([The implement scenario](implement-scenario.md)). The script engine closes no phase ([its flow](../script-engine/flow.md#beside-the-implement-scenario)), so there whoever holds the project's work disposes of the observations by hand.

## When a phase is closed

A phase is closed when its last task lands: `land` prints that the phase is done, with the phase's number as the named value `phase`, and the scenario calls `close-phase` on that outcome ([The commands](reference.md#the-commands)). The tasks after a `---STOP---` marker count, so a phase half run to the marker is not done, its last task not having landed. So:
- the roadmap's last phase is closed even though no task follows it;
- a phase whose last task stands right above the marker is closed.

The call rests on `land`'s `phase-done` alone, so a phase whose last open task a rescue removes rather than lands is not closed by the run: the deferred observations of the tasks that landed are left to the readers of the next retrospective, and the removed task's own go with it, a rollback to `start` removing its reviews, the known behaviour of the shipped scenario. The engine tracks no phase, and a project that wants that case closed adds a step to its own scenario, a command that reports the phase done and then `close-phase`, never a change to the engine.

The run reads nothing of the dispositions, before the call or after it, and keeps no state of its own. A phase that left no deferred observation has nothing for the builder to dispose of, and its answer says so. A test roadmap has phases like any roadmap, and the test scenario closes a phase as `implement` does, with the same `close-phase`.

## The call

The template `closure.md` is the message. It is a trigger, not instructions. It names:
- the phase;
- the builder's skill for it, `architect-role-builder`;
- how its entries are read through `orchestrator show --phase`, naming the project and the roadmap by `--project-dir` and `--roadmap`;
- the project and the roadmap the run walks;
- the team that comes with the builder, `{team}`, which the template reads well without, the call having none where the settings name none;
- that a repair the head makes outside the project's memory is committed and pushed by the head before it answers, since the run's next step commits the memory alone, and after a last phase no landing would push it;
- what a phase that comes from a ticket asks of the head besides ([What the ticket is told](ticket-scenario.md#what-the-ticket-is-told));
- the answer awaited: every entry disposed through `orchestrator dispose`, with the same project named, or `ESCALATION`.

How the heads read the entries, dispose of them and reconcile their readings is their skills' lens. A project's own `closure.md` changes how its team closes a phase, never the engine ([Templates and placeholders](reference.md#templates-and-placeholders)).

The builder's answer ends the call:
- **`ESCALATION`.** A decision is not the builder's to take. It ends the scenario as an escalation, with the alert `escalation`.
- **Any other answer.** It ends the call, and `commit` commits the dispositions in [the project's memory](../shared-services/reference/target-project.md#git-repository) before the next task starts. The run reads nothing back: the head said it was done, and an entry it left undisposed is for the readers of the next retrospective to find ([Disposing of deferred observations](../shared-services/run-data.md#disposing-of-deferred-observations)).

## Interruption

A stop between `land` and the closure's `commit` loses nothing, since the run's recorded position stands inside the task after `land` and the restart goes on from it ([Where a run stands](scenario-engine.md#where-a-run-stands)): the closure's call is sent again where the run cannot tell it went out, and its answer read where it lies, and `commit` then commits the dispositions in the project's memory. A start with `--from-start` removes the run's record and so gives the pending closure up: the next run takes the next open task and asks for no closure of this phase, and what the closure would have disposed is for the readers of the next retrospective to find. What the head itself leaves undisposed is for those readers too, as [The call](#the-call) says.
