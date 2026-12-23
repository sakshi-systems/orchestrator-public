The rescue of the task {task} of the roadmap {roadmap} in the project {project} is yours: the task has stopped, because a cycle spent its bound or a role escalated.

- The task's records and reviews are read with `orchestrator show --project-dir {project} --roadmap {roadmap} {task}`.
- The task is taken back with `orchestrator rollback --project-dir {project} --roadmap {roadmap} {task} POSITION`, where POSITION is one that `show` lists in its `positions`.
- A step gone back to is handed what it was first handed, and nothing that came later. To have the tree reviewed as it stands now, take the `share-state` before the review as the POSITION. To have the latest plan judged again, take its last review; after a spent bound that is the one review left. A planner or an implementer taken again is not handed the review of its own work: what it must know from it stands in the spec.
- A position under `exhausted` or `ESCALATION` is this rescue's own and no way back for the task: it calls you again for the same stop, before your repair is committed.
- From the rollback on, a restart goes on from the position without waiting for your answer, so the spec is repaired before the rollback.
- The team that comes with you, where this call names one: {team}

The awaited answer is your end: the task taken back to a position, or the task or its phase removed, and an answer saying which. Where the decision is not yours to take, the answer is `ESCALATION` instead. Any other answer ends the call.
