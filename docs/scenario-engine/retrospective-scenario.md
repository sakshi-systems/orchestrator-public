# The retrospective scenario

A retrospective is the distillation of a project's memory. The team reads everything that is closed, each head alone and by its own question, and writes down what the project has become and what the heads take with them; then what was read is removed. What stays is the retrospective's own files, the features, the latest snapshot of each head, and git.

## The files

```yaml
# retrospective: the team reads what is closed and writes what it became, and what was read is removed
steps:
  - command: commit                     # the memory as it stands before it is read
  - command: start-retrospective        # what is closed; prints retro
    name: closed
  - scenario: retro-heads               # each head reads, alone
  - command: measure                    # after the readings, so that no number sways them
  - role: builder
    template: retro-text.md
  - scenario: prune                     # what was read is removed
  - alert: done
```

```yaml
# retro-heads: every head of the team, one step each
steps:
  - role: builder
    template: retro-reading.md
  - role: razor
    template: retro-reading.md
  - role: architect
    template: retro-reading.md
  - role: refactorer
    template: retro-reading.md
```

It is run as

```bash
orchestrator-launch run retrospective /path/to/project
```

A head starts it, or the person does. Where the person has switched it on, a script of Sakshi's tells the builder that it is time, and he starts it once the heads have agreed on [the moment](#the-moment) (The shipped scripts). Sakshi himself starts none.

## Who is called

**Every head is called by the run itself,** never through the builder, so that each reads apart and the refactorer's opinion is nobody's retelling.

**Who they are stands in `retro-heads` and nowhere else.** A project with another team, one with a navigator of its own for example, puts a `retro-heads` of its own into `.ai-factory/scenarios/` ([Where a name resolves](reference.md#where-a-name-resolves)), and the order of the retrospective stays the shipped one. A head that holds two roles has one step and reads by the question of each.

**The builder comes first in it,** so that his own reading is written before he sees another's.

**The refactorer** is called at a retrospective and at no other step of any shipped scenario. He reads what the others read, and his reading is open to everybody.

## The steps

**What is closed.** `start-retrospective` lists the closed phases of every roadmap, whoever owns it, the rescue reports, the chronicle and the folder of every head in this memory. It prints `retro`, the path every file of this retrospective begins with, up to its number.

**The reading.** Each head reads by the skill `retrospective` and by its own question: what is closed, with what the runs left of it, an observation nobody disposed of included, by [`show`](../shared-services/run-data.md#what-show-gives); its own buffer and snapshots, and its hands'; and the person's words of those days where the project records them. It writes its reading into a file of its own before it opens anybody else's. In the same call it mends its buffer: what it takes along goes in, and what has found a home goes out.

**The measures.** `measure` runs the code's and the docs' ([Measuring between two refs](../shared-services/measures.md)) from the last prune to today.

**The text** is the builder's, made from the readings, the numbers beside them, and the snapshots of the heads the run did not call: what the project has become, what repeated, where it turned. The heads' memory is a file of its own beside it. No form, no length and no lesson is asked for.

**The prune** is [a scenario of its own](prune-scenario.md): the builder names the features, and what was read is removed.

## The files it leaves

They lie in the project's memory, in `.ai-factory/retrospectives/<user-slug>/`, all under one number:

| File | What it is |
|---|---|
| `NNNN-<name>.md` | The text |
| `NNNN-heads-memory.md` | The heads' memory |
| `NNNN-reading-<role>.md` | The reading of each head the run called |
| `NNNN-code.json`, `NNNN-prose.json` | What the measures gave |

## The moment

**The heads that work the phases agree on it before the run is started:** now, or after a phase or a moment they name. They write to each other, and nothing in the code counts their answers. The refactorer is not asked, since he does not know how the work stands.

A team that works on the same memory from a clone of its own has pushed by then and has no run under way, since the lock guards one clone ([One run per tree](../launcher/launcher.md#one-run-per-tree)).

**The person is asked nothing.** He gets the alert `done` and reads.

## Its settings

It names the roles `builder`, `razor`, `architect` and `refactorer`, and the shipped config holds none of them, since a head needs an address only the person has ([Roles](settings.md#roles)). The tools of the measures are installed beforehand ([Installing the tools](../shared-services/reference/measures.md#installing-the-tools)). Where one is missing the run halts at `measure`; the readings stay, and the next start goes on from there.
