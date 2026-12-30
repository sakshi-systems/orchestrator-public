# The retrospective scenario

A retrospective is the distillation of a project's memory. The team reads everything that is closed, each head alone and by its own question, and writes down what the project has become and what the heads take with them; then what was read is removed. What stays is the retrospective's own files, the features, the latest snapshot of each head, and git.

## The file

```yaml
# retrospective: the team reads what is closed and writes what it became, and what was read is removed
steps:
  - command: commit                     # the memory as it stands before it is read
  - command: start-retrospective        # what is closed; prints retro
    name: closed
  - role: builder                       # reads, alone, and then has his team read, each alone
    template: retro-reading.md
  - command: measure                    # after the readings, so that no number sways them
  - role: builder
    template: retro-text.md
  - scenario: prune                     # what was read is removed
  - alert: done
```

It is run as

```bash
orchestrator-launch run retrospective /path/to/project
```

A head starts it, or the person does. Where the person has switched it on, a script of Sakshi's tells the builder that it is time, and he starts it once the heads have agreed on [the moment](#the-moment) (The shipped scripts). Sakshi himself starts none.

## Who is called

**The run calls the builder, and who reads with him is the project's setting,** `teams` under `retrospective` ([Teams](settings.md#teams)). The file names no reader, so one scenario serves every project, whatever its team.

- **A team** stands there by its roles, the refactorer among them: `["razor", "architect", "refactorer"]`. A role the project does not have is not written, and nothing waits for it.
- **A head that lives in a project alone** has no entry there. He reads alone, and the retrospective is his own: his memory is distilled by the same scenario as a team's.
- **A project led by the heads of another** names those heads in its own settings, and they read its memory where they are.

**The builder reads first,** and his own reading is written before he calls anybody, so that he sees no other's before it. Then he writes to all of his team at once and hands each the part of his call that is for every reader, as it stands, with the file that head writes, and nothing of what he read himself. That part says that each head reads by its own role, or by each it holds. A head's file takes the name by which `teams` under `retrospective` names it, a head named there twice the first, and the builder's takes `builder`; he finds the names in the settings file, which the message that calls him names. So a name is one head's, and the same after a restart.

**Every head reads apart** and writes its reading into a file of its own, so that the builder brings the readings together and retells none of them.

**The refactorer** is called at a retrospective and at no other step of any shipped scenario. He reads what the others read, and his reading is open to everybody.

## The steps

**What is closed.** `start-retrospective` lists the closed phases of every roadmap, whoever owns it, the rescue reports, the chronicle and the folder of every head in this memory. It prints `retro`, the path every file of this retrospective begins with, up to its number.

**The reading.** The builder, and each head of his team by his letter, reads by the skill `retrospective` and by its own question: what is closed, with what the runs left of it, an observation nobody disposed of included, by [`show`](../shared-services/run-data.md#what-show-gives); its own buffer and snapshots, and its hands'; and the person's words of those days where the project records them. Then it mends its buffer: what it takes along goes in, and what has found a home goes out. It writes its reading into a file of its own last, before it opens anybody else's, so a file that stands says that its head is done. The call ends when every head he wrote to has answered. Where the run was stopped in the middle and the builder is called again, a reading whose file stands is not asked for again, and the builder does not read again where his own stands.

**The measures.** `measure` runs the code's and the docs' ([Measuring between two refs](../shared-services/measures.md)) from the last prune to today.

**The text** is the builder's, made from the readings, the numbers beside them, and the snapshots of the heads that did not read: what the project has become, what repeated, where it turned. The heads' memory is a file of its own beside it. No form, no length and no lesson is asked for.

**The prune** is [a scenario of its own](prune-scenario.md): the builder names the features, and what was read is removed.

## The files it leaves

They lie in the project's memory, in `.ai-factory/retrospectives/<user-slug>/`, all under one number:

| File | What it is |
|---|---|
| `NNNN-<name>.md` | The text |
| `NNNN-heads-memory.md` | The heads' memory |
| `NNNN-reading-<name>.md` | The reading of each head, by the name `teams` calls it by, the builder's by `builder` |
| `NNNN-code.json`, `NNNN-prose.json` | What the measures gave |

## The moment

**The heads that work the phases agree on it before the run is started:** now, or after a phase or a moment they name. They write to each other, and nothing in the code counts their answers. The refactorer is not asked, since he does not know how the work stands.

A team that works on the same memory from a clone of its own has pushed by then and has no run under way, since the lock guards one clone ([One run per tree](../launcher/launcher.md#one-run-per-tree)).

**The person is asked nothing.** He gets the alert `done` and reads.

## Its settings

```json
{
  "roles": {
    "builder":    { "runtime": "head", "head": { "repository": "/path/to/repo", "owner": "alice", "folder": "01" } },
    "razor":      { "runtime": "head", "head": { "repository": "/path/to/repo", "owner": "alice", "folder": "02" } },
    "refactorer": { "runtime": "head", "head": { "repository": "/path/to/repo", "owner": "alice", "folder": "04" } }
  },
  "teams": { "retrospective": ["razor", "refactorer"] }
}
```

It names one role, `builder`, and the shipped config holds none, since a head needs an address only the person has ([Roles](settings.md#roles)). `teams` takes heads only. The tools of the measures are installed beforehand ([Installing the tools](../shared-services/reference/measures.md#installing-the-tools)). Where one is missing the run halts at `measure`; the readings stay, and the next start goes on from there.
