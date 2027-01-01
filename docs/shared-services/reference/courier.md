# Courier reference

The [courier](../courier.md) governs behaviour. This page holds its values.

## The send to a head

The line is the last argument of `sakshi tell --run <folder> <line>`, started with no shell, and the question at the start is `sakshi held <folder>` (Sakshi reference). `<folder>` is `<repository>/.ai-factory/architects/<owner>/<NN>` from the settings. Status `0` is a send, or a head that is held. Any other status is a non-send whose reason is what the command wrote on standard error, and so is a `sakshi` that is not on the `PATH`. The send has no timeout.

## The send to a Codex thread

`codex queue --thread <id> --message <line>` is one blocking subprocess, bounded by a timeout of **30 seconds**, with null stdin. Its standard output and error are retained in the caller's file-backed output.
