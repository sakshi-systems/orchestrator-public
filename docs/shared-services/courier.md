# Courier

## What it is

The courier is the orchestrator's one peer send. It takes a head's identity — repository, owner and folder — and a text, and attempts to deliver the text to that head's live session. Who the head is, is the caller's to resolve; the courier finds it. Its callers are the run, when a head plays a role of the run ([A head](agent-runtime.md#a-head)) or a step of a scenario calls a head to a closure or a rescue ([The implement scenario](../scenario-engine/implement-scenario.md#how-it-runs)), and the [completion waiter](../launcher/launcher.md#what-it-starts) of a launched `implement` or `test`, which reaches a Codex thread by the Codex send alone, a send the courier holds of its own. The waiter of a launched `run` makes no send.

## Finding the head

The courier reads the head's locator fresh at send time, from `<repository>/.ai-factory/architects/<owner>/<folder>/` in the local checkout that commits write, resolving symlinks to the checkout they point at. What a locator is, which of its forms is read and what its fields mean are stated in [Identity, locator and recovery](https://github.com/sakshi-systems/skills-public/blob/main/docs/architect-runtimes.md#identity-locator-and-recovery). Owner and folder are each a single path component, and a value that would leave the head's folder is a malformed address and a non-send.

A missing, unreadable, malformed or incomplete address, one without a `runtime` and one naming a runtime the courier does not know are each a non-send that names the repository, owner and folder and the faulty file or field, as the [engine's diagnostics](https://github.com/sakshi-systems/skills-public/blob/main/src/skills/architect-editor-engine/SKILL.md#the-architects-buffer) do. The courier neither infers a runtime from another field nor repairs a peer's locator.

## Dispatch

The courier chooses its native send once from the fresh address's `runtime`. The recipient-owned [reachability sections](https://github.com/sakshi-systems/skills-public/blob/main/docs/architect-runtimes.md#reaching-a-known-local-head) hold the calling recipes:

- [Codex — How a head of this runtime is reached](https://github.com/sakshi-systems/skills-public/blob/main/src/skills/architect-runtime-codex/SKILL.md#how-a-head-of-this-runtime-is-reached), using the address's `session-id`.
- [Claude — How a head of this runtime is reached](https://github.com/sakshi-systems/skills-public/blob/main/src/skills/architect-runtime-claude/SKILL.md#how-a-head-of-this-runtime-is-reached), using the address's `session-name`, its published permission mode and the constrained one-shot send. The orchestrator has no native messaging tool, so a Claude head is reached through the one-shot send alone.

Both branches request the supplied text verbatim as the message body. The courier sends to a Claude head only when its published permission mode is one of [the modes the courier relies on](reference/courier.md#the-modes-the-courier-relies-on); a head that published another mode, or none, is a non-send, made before any one-shot starts, naming the head's repository, owner and folder and the mode it published or its absence. The courier never sends in a mode of its own, and the mode it relies on is passed as the recipe states. Delivery evidence has the meaning defined by [Architect runtimes](https://github.com/sakshi-systems/skills-public/blob/main/docs/architect-runtimes.md#reaching-a-known-local-head), rather than proving the recipient read or answered.

## Delivery

One attempt is made under the [courier delivery bound](reference/courier.md#courier-delivery). A failure is a non-send, with no retry, and a send lost to a rate limit is lost. A send is attempted, never guaranteed. The courier returns its outcome to its caller as a typed result, a send or a non-send with its reason, and decides nothing about what a non-send means.

What counts as a send depends on the runtime. A Codex send is the queue call's own success. A Claude send is never read from the one-shot's exit status, which is success whether the send reached the head or failed: the courier captures the one-shot's output as a stream of events and counts a send only when the stream holds a messaging call to the head's session name carrying the supplied text byte for byte, and that call's result reports success; a send so counted is an enqueue, one the receiver has queued and not read. Anything else is a non-send that names what was missing ([Claude send evidence](reference/courier.md#claude-send-evidence)).

The one-shot is a Claude turn of the run's own, so what its stream says of the login's limits is told to the run's usage watcher when the one-shot ends by itself, for a send and a non-send alike ([How usage is read](usage-limits.md#how-usage-is-read)). It changes nothing of the send's outcome.

For the waiter a non-send is logged and changes nothing, as [fault handling](../concepts/fault-handling.md) states for notifications. For the run a stage depends on the send: a non-send halts the run at once. The courier's send is the message and never the answer, and the wait for an answer is the caller's ([A head](agent-runtime.md#a-head)).
