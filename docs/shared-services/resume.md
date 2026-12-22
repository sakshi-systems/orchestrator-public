# A task's record and its resume

Every task either engine starts has a record: which task it is, who plays its roles, its sessions and its base. A run that stops, for any reason, leaves the record on disk, and the next run of the project continues the task from it rather than from the start, for the scenario engine the next run of the same key without `--from-start`, a run of another key or one started with it starting at the top ([Where a run stands](../scenario-engine/scenario-engine.md#where-a-run-stands)). A rescue's rollback sets the task back to a position, in the task's record for the script engine and as a target in the run's record for the scenario engine, which moves its position there at the next boundary ([Where a run stands](../scenario-engine/scenario-engine.md#where-a-run-stands)); the next pass resumes from there ([Rolling a task back](run-data.md#rolling-a-task-back)).

The record is a shared service: the script engine writes its own tasks' records, on the scenario engine's side the commands write them, and the commands over a run's data reach them for clients ([A run's data is reached through commands](run-data.md)). How far a task has got is each engine's own. The script engine keeps it in the record's `step` ([The script engine's resume](../script-engine/resume.md)). The scenario engine keeps it in the record of its run, which holds the run's position and the values it was reached with ([Where a run stands](../scenario-engine/scenario-engine.md#where-a-run-stands)); a task's record, which its `start-task` opens with the task's identity, its base and the roles' sessions and which `land`'s `[x]` closes the task by, holds no position of the scenario engine.

## What the record holds

The record is a JSON file beside the task's plan, named by the plan's stem, under the roadmap's artifact segment ([Named roadmaps](named-roadmaps.md)). It holds:

- **The engine** that holds the task ([Who holds the task](#who-holds-the-task)).
- **`runtime`:** who plays each role the engine calls for the task, as that engine's settings named it when the task started: the runtime, and the instance or the head's address where a role has one.
- **`step`:** the boundary a task of the script engine has reached ([Steps](../script-engine/resume.md#steps)).
- **The sessions:** `planner`, `implementer` and `code-reviewer`, each the identity of that role's own session. A role played by a head records the head's `<owner>/<folder>`, and nothing is continued from it, since the head's chat is its own. The plan reviewer's identity of each attempt is recorded for audit and never continued.
- **`bases`:** the commit each repository of the run's tree was at when the task started, written once and read by every call of the task.
- **`elapsed`:** the time the task has taken, in whole seconds. The script engine writes it after its plan, after each plan review and after each verification, and a task that is resumed goes on counting from it. Its value is the stamp on the task's roadmap line when it lands.
- **`escalation`:** the account of an escalation, when the task stopped on one.

A record is written atomically: the update is merged into the existing record, written to a temporary file and moved into place. An unreadable file, malformed JSON or an invalid known field halts the run. Bad evidence is never replaced by an empty record. Unknown fields are kept.

## Who holds the task

A task is held by the engine that started it, and the record names that engine. The other engine, meeting the task, refuses to resume it and names the engine that holds it, since each engine knows its own progress alone: the script engine's `step` means nothing to the scenario engine, and the scenario engine's run record nothing to the script engine. A person who wants the other engine to take the task rolls it back to `start`, which removes the record and with it the hold ([Rolling a task back](run-data.md#rolling-a-task-back)). The positions between `start` and the end are the holding engine's own, and `show` lists them from it.

## Who may continue it

A task is continued only by the players it started with. A role whose player in the holding engine's settings differs from the record's, by runtime, instance or head address, halts the run before anything is touched, naming the role. Sessions are never converted, rebuilt or silently replaced by fresh ones. Switching a task in flight to another player is a deliberate act prepared outside the run.

Continuing needs what the first run had: each local runtime's executable, authentication and session storage, the reach of each Hermes instance, and each head's address.

## Closing a record

A task that lands is marked done in the roadmap and committed, the mark in the same commit; in the script engine its record's `step` is set to `done` first ([Steps](../script-engine/resume.md#steps)). A verification always follows the implementer's turn, so a turn that changed nothing reaches the reviewer with an empty diff, and a task whose work already holds is passed by it.
