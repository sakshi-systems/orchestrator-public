# Courier

## What it is

The courier is the orchestrator's one send into a session that is not the run's own. It takes whom the line is for and the line, hands the line over once, and returns a send or a non-send with its reason. Its callers are the run, when a head plays a role of it ([A head](agent-runtime.md#a-head)) or a step of a scenario calls a head to a closure or a rescue ([The implement scenario](../scenario-engine/implement-scenario.md#how-it-runs)), and the [completion waiter](../launcher/launcher.md#what-it-starts) of a launched `implement`. The waiter of a launched `run` makes no send.

## A head, through Sakshi

The courier runs Sakshi's own command with the head's folder and the line (Letters between heads). Sakshi has the head stand, whatever its runtime, and hands the line over in the head's queue. There is no other way to a head, and none is tried in this one's place. The orchestrator imports nothing of Sakshi and reads no head's address.

The command ends when the line has left that queue and been handed to the head's agent, and not before, so this send has no bound of time: a line that only waited would be lost with a restart of Sakshi, and the run would wait for an answer nobody was asked for. A Sakshi who ends first, and any refusal of his, is a non-send. While it waits it is the run's active child, as a role's process is: a person's first Ctrl+C does not reach it, and his second ends it.

The line is a run's and not a head's, and the command is told so: a run inherits the address of the head that started it, and the line would else come signed by that head.

A line waits for the turn the head is in. So a head that starts a run which will call it starts it detached and ends its turn ([The launcher](../launcher/launcher.md)).

## A Codex thread, for the waiter

The waiter of a launched `implement` tells the thread the launch named, by Codex's own command, which lays the line into that thread's queue. The command's success is the send.

## What a send means

A send is the line handed over and never the answer, and the wait for an answer is the caller's ([A head](agent-runtime.md#a-head)). For the run a stage depends on it: a non-send halts the run at once. For the waiter a non-send is logged and changes nothing, as [fault handling](../concepts/fault-handling.md) states for notifications. The bounds and the forms are in [the courier reference](reference/courier.md).
