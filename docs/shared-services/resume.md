# A task's record and its resume

Every task either engine starts has a record: which task it is, the engine that holds it, its base and, for the script engine, who plays its roles and its sessions. A run that stops, for any reason, leaves the record on disk, and the next run of the project continues the task from it rather than from the start, for the scenario engine the next run of the same key without `--from-start`, a run of another key or one started with it starting at the top ([Where a run stands](../scenario-engine/scenario-engine.md#where-a-run-stands)). A rescue's rollback sets the task back to a position, in the task's record for the script engine and as a target in the run's record for the scenario engine, which moves its position there at the next boundary ([Where a run stands](../scenario-engine/scenario-engine.md#where-a-run-stands)); the next pass resumes from there ([Rolling a task back](run-data.md#rolling-a-task-back)).

The record is a shared service: the script engine writes its own tasks' records, on the scenario engine's side the commands and the role steps that keep a round write them, and the commands over a run's data reach them for clients ([A run's data is reached through commands](run-data.md)). How far a task has got is each engine's own. The script engine keeps it in the record's `step` ([The script engine's resume](../script-engine/resume.md)). The scenario engine keeps it in the record of its run, which holds the run's position, the values it was reached with and the sessions its roles go on in ([Where a run stands](../scenario-engine/scenario-engine.md#where-a-run-stands)); a task's record, which its `start-task` opens with the task's identity, the engine's name and its base and which `land`'s `[x]` closes the task by, holds neither the position nor the sessions of the scenario engine.

## What the record holds

The record is a JSON file beside the task's plan, named by the plan's stem, under the roadmap's artifact segment ([Named roadmaps](named-roadmaps.md)). It holds:

- **The engine** that holds the task ([Who holds the task](#who-holds-the-task)).
- **`runtime`,** the script engine's alone: who plays each role the engine calls for the task, as that engine's settings named it when the task started: the runtime, and the instance or the head's address where a role has one. The scenario engine writes none and compares the player its session was kept under ([Sessions](../scenario-engine/settings.md#sessions)).
- **`step`:** the boundary a task of the script engine has reached ([Steps](../script-engine/resume.md#steps)).
- **The sessions,** the script engine's: `planner`, `implementer` and `code-reviewer`, each the identity of that role's own session. A role played by a head records the head's `<owner>/<folder>`, and nothing is continued from it, since the head's chat is its own. The plan reviewer's identity of each attempt is recorded for audit and never continued. The sessions of the scenario engine's roles lie in the run's record ([The run's record](../scenario-engine/reference.md#the-runs-record)).
- **`bases`:** the commit each repository of the run's tree was at when the task started, written once ([Git repository](reference/target-project.md#git-repository)).
- **The rounds' places,** the scenario engine's: beside each round a role step keeps, the place of the step that left it, a list of strings in the form of the run's position ([A role](../scenario-engine/scenario-engine.md#a-role)). It tells an answer from the place of a word's last round, which replaces that round, from one of any other place, which is a new round.
- **`elapsed`:** the time the task has taken, in whole seconds. The script engine writes it after its plan, after each plan review and after each verification, and a task that is resumed goes on counting from it. The scenario engine adds the seconds of each kept role call and of each test run; a halt or a wait between steps adds none. Its value is the stamp on the task's roadmap line when it lands, `land` stamping it in the scenario engine.
- **`escalation`:** the account of an escalation, when the task stopped on one. The scenario engine writes it with the kept answer that escalated, with the role as the scenario names it, and the task's next kept answer clears it. A task whose record holds it reads as escalated, for both engines.

A record is written atomically: the update is merged into the existing record, written to a temporary file and moved into place. An unreadable file, malformed JSON or an invalid known field halts the run. Bad evidence is never replaced by an empty record. Unknown fields are kept.

## Who holds the task

A task is held by the engine that started it, and the record names that engine: `start-task` writes the scenario engine's name into the record it opens, and a record that names no engine is the script engine's. Each engine halts at the other's task, naming the holder and the rollback to `start` that frees it: the script engine when it takes the task, the scenario engine at `start-task` and at every step after it that works on the task's record, since a restarted run goes on past `start-task`. Each engine knows its own progress alone: the script engine's `step` means nothing to the scenario engine, and the scenario engine's run record nothing to the script engine. The rollback to `start` removes the record and with it the hold ([Rolling a task back](run-data.md#rolling-a-task-back)). The positions between `start` and the end are the holding engine's own, and `show` lists them from it.

## Who may continue it

A task is continued only by the players it started with. A role whose player in the holding engine's settings differs from the record's, by runtime, instance or head address, halts the run before anything is touched, naming the role. Sessions are never converted, rebuilt or silently replaced by fresh ones. Switching a task in flight to another player is a deliberate act prepared outside the run.

For the scenario engine the rule narrows to a role with a session to continue: the player its session was kept under in the run's record is compared with the role's player at the call, and a role with no session, a role set to `attempt` and a head compare nothing ([Sessions](../scenario-engine/settings.md#sessions)).

Continuing needs what the first run had: each local runtime's executable, authentication and session storage, the reach of each Hermes instance, and each head's address.

## Closing a record

A task that lands is marked done in the roadmap and committed, the mark in the same commit; in the script engine its record's `step` is set to `done` first ([Steps](../script-engine/resume.md#steps)). A verification always follows the implementer's turn, so a turn that changed nothing reaches the reviewer with an empty diff, and a task whose work already holds is passed by it.
