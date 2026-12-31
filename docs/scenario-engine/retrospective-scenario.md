# The retrospective scenario

A retrospective is the distillation of a project's memory. The team reads everything that is closed, each head alone and by its own question, and the builder joins the readings into one text of what the project and its team have become, in which every head's view stands; each head confirms that nothing important of its reading is lost, and then what was read is removed. What stays is [the retrospective's files](#the-files-it-leaves), the features and the latest snapshot of each head.

## The file

```yaml
# retrospective: the team reads what is closed and writes what it became, and what was read is removed
steps:
  - command: commit                     # the memory as it stands before it is read
  - command: start-retrospective        # what is closed; prints retro
    name: closed
  - role: builder                       # reads, alone, and then has his team read, each alone
    template: retro-reading.md
    name: readings
  - command: measure                    # after the readings, so that no number sways them
  - role: builder                       # joins the readings, with his hand, into one text
    template: retro-text.md
    name: text
  - role: builder                       # has each head look whether its view stands in the text
    template: retro-look.md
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

**The builder reads first,** and his own reading is written before he calls anybody, so that he sees no other's before it. Then he writes to all of his team at once and hands each the part of his call that is for every reader, as it stands, and nothing of what he read himself. That part says that each head reads by its own role, or by each it holds.

**Every head reads apart,** and its reading is a letter to the builder, always a file and outside every repository, as any long letter between heads is. It is no part of the project's memory: the text carries what it says.

**The refactorer** is called at a retrospective and at no other step of any shipped scenario. He reads what the others read.

## The steps

**What is closed.** `start-retrospective` lists the closed phases of every roadmap, whoever owns it, the rescue reports, the chronicle and the folder of every head in this memory. It prints `retro`, the path [the files it leaves](#the-files-it-leaves) begin with, up to their number.

**The reading.** The builder, and each head of his team by his letter, reads by the skill `retrospective` and by its own question: what is closed, with what the runs left of it, an observation nobody disposed of included, by [`show`](../shared-services/run-data.md#what-show-gives); its own buffer and snapshots, and its hands'; and the person's words of those days where the project records them. Then it mends its buffer: what it takes along goes in, and what has found a home goes out. Last it writes its reading to the builder, and says there too what it takes along. The call ends when every head he wrote to has answered, and its answer names the files of the readings, his own among them. Where the run was stopped in the middle and the builder is called again, a head whose reading he has is not asked again, and he does not read again where his own stands.

**The measures.** `measure` runs the code's and the docs' ([Measuring between two refs](../shared-services/measures.md)) from the last prune to today.

**The text** is the builder's, with his hand where he has one, and it is the readings joined: no summary of them, and nothing said twice. It says how the project has changed over the stretch, and how the team that thinks it up and builds it has; what repeated, and where it turned.

- **What more than one head says stands once, first, and whole,** with whose it is, with every reason, number and example any of them gave, and with where they differ. It is no digest of what follows.
- **Then each head's own part holds what that head alone says,** in its own words and not shortened. What the first part says is gone from there, also where the head said it in other words.
- The numbers, and what the builder reads in the snapshots of the heads that did not read, stand in it too.

The builder cuts repetition boldly, since the look comes after him. No lesson is asked for, and no length is set.

**The look.** The builder sends each head of his team the text with that head's own reading beside it. The head reads the text whole, since the shared part speaks in its name too, and answers by a letter whether anything important of its reading is missing, or told otherwise than it was meant. It looks once, and the builder alone writes in the text:

- What is missing goes where its matter stands, into the shared passage with that head's name or into the head's own part, in its own words.
- Where a shared passage does not say what the head meant, its name comes off that passage and its view stands in its own part.
- An error of fact is put right where it stands.

He lays his own reading beside the text himself, and a head that reads alone does only that. Where the run was stopped in the middle, a head that has answered is not asked again. The call ends when every head has answered and what they named stands in the text, and only then comes the prune.

**The prune** is [a scenario of its own](prune-scenario.md): the builder names the features, and what was read is removed.

## The files it leaves

They lie in the project's memory, in `.ai-factory/retrospectives/<user-slug>/`, under one number:

| File | What it is |
|---|---|
| `NNNN-<name>.md` | The text |
| `NNNN-code.json`, `NNNN-prose.json` | What the measures gave, the second where there was prose to measure |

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

It names one role, `builder`, and the shipped config holds none, since a head needs an address only the person has ([Roles](settings.md#roles)). `teams` takes heads only. The tools of the measures are installed beforehand ([Installing the tools](../shared-services/reference/measures.md#installing-the-tools)). Where one is missing the run halts at `measure`, and the next start goes on from there.
