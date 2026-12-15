# Courier reference

The [courier](../courier.md) governs behaviour. This page holds its values.

## Courier delivery

Both native sends make one standard blocking subprocess attempt, bounded by a timeout of **30 seconds**, with null stdin. The Codex send's stdout and stderr are retained in the caller's file-backed output. The Claude send's standard output is captured, to be read as its [evidence of a send](#claude-send-evidence), and its standard error is retained in the caller's file-backed output.

The 30 seconds bound the send attempt only; a caller's wait for a head's answer has no bound of the courier's.

Native argument/tool/model policy belongs to the recipient's section **How a head of this runtime is reached**: [Codex](https://github.com/sakshi-systems/skills-public/blob/main/src/skills/architect-runtime-codex/SKILL.md#how-a-head-of-this-runtime-is-reached) and [Claude](https://github.com/sakshi-systems/skills-public/blob/main/src/skills/architect-runtime-claude/SKILL.md#how-a-head-of-this-runtime-is-reached).

## Claude send evidence

The Claude send's captured output is one JSON event per line. It is a send when it holds a `SendMessage` call whose input carries `to` equal to the head's `session-name` and `message` equal to the supplied text byte for byte, and the result of that call, matched by the call's `id`, carries text blocks that hold a JSON object whose `success` is `true`. The one-shot's exit status is not read. A send that does not meet this is a non-send whose reason names which of the call, the result or its success is missing, and ends with `: ` and the one-shot's own final result text, the `result` of the last event of the stream that has a `result` key, cut at 500 characters, whatever that event's `is_error`; a stream with no such event adds nothing.

## The modes the courier relies on

The Claude permission modes in which a head receives a message without approval are one, `bypassPermissions`, the only mode seen to deliver. The set is a fact of the harness, neither a setting nor a default, and a head that needs another mode is what widens it.
