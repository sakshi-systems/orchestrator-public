# The decompose scenario

The decompose scenario takes one target, a phase of a roadmap or a ticket, and leaves one phase ready for a run: it is one capability, its docs are written, its tasks and their specs are cut, its skeleton is judged, and all of it is committed. Each step is thought through by the team before it is written, by [the atom](atom-scenario.md). It is the first of the two scenarios a phase goes through; [the implement scenario](implement-scenario.md) is the second, and neither starts the other; [the ticket scenario](ticket-scenario.md) calls both.

It is written only in the [scenario engine](scenario-engine.md)'s constructs, so what a phase, a doc or a task is stands in the lenses the atom's calls name, and nowhere in the file or the engine.

## The file

```yaml
# decompose: one phase, outlined, its docs, its tasks, the finer phases they fall into, and their skeleton
arguments: [roadmap, target]
steps:
  - scenario: atom
    arguments: {step: roadmap-outline}
  - scenario: atom
    arguments: {step: aif-docs}
  - scenario: atom
    arguments: {step: roadmap-decompose}
  - scenario: atom
    arguments: {step: roadmap-outline-fine}
  - scenario: atom
    arguments: {step: roadmap-decompose-skeleton}
  - command: commit                     # the roadmap and the specs, in the project's memory
```

It is run as

```bash
orchestrator-launch run decompose /path/to/project --arg roadmap=ROADMAP --arg target=phase-12
```

**`target`** says what it is: `phase-<N>`, a phase of the roadmap by its number, or `issue-<N>`, a ticket by its number. The engine and the file read nothing in it; it goes to each call of the atom, and the builder reads it there.

## The steps

Each step is asked once.

**The outline** asks of the target whether it is one capability. Where it is not, the part that stays keeps the phase's number and the rest goes into new phases. What one capability is stands in the lens. No count decides it: a phase may hold one task or twelve.

**The docs** of the phase come next, in a step of their own, so that the tasks are cut against docs the team has thought through.

**The tasks** are cut from the phase and its docs. This step judges no phase.

**The finer outline** reads the phase again through the tasks just written, since only written tasks show what the phase holds. Its later tasks are written against code the earlier ones have not left yet, and how far that holds is the lens's to say. Where it does not hold, the phase falls into finer ones: the first keeps its tasks, and each other becomes a phase of its own, what it rests on written into its note, its tasks deleted with their specs. Where it holds, the phase stays one and nothing is written.

**A phase split off waits with no tasks,** by either outline, right behind the phase it left, on the same side of a `---STOP---` and in the same group, above that group's `---PR---`. It is decomposed when its own turn comes, by a run of its own, against the code the phase before it has left. So the recursion goes on over time and never inside one run.

**The skeleton** is asked last, over the tasks that stay. Where the phase has no place for one, the team says so and nothing is written, which no head can pass over by itself.

**A step may find nothing to write.** Its decision then says why, and the write is passed over ([The write](atom-scenario.md#the-write)).

**The commits.** Each write commits what it wrote, a doc in the project's repository included, so an `implement` after the last step meets a clean tree. Each call of the atom begins with the builder committing what stands besides, what the heads left in their folders for one. The scenario's last step commits what was left in the project's memory after the last brief, and pushes it.

## A ticket

A ticket goes in by the same door. The first outline writes its phase or phases above all other open work of the roadmap and above every `---STOP---` in it, with a `---STOP---` of their own directly beneath the last, and the note of each says that it comes from the ticket, with a link to it, one split off later included ([Where the ticket's phases stand](ticket-scenario.md#where-the-tickets-phases-stand)). Each step after the first outline takes the first of these phases that has not landed. Where they have all landed, the first outline asks whether the ticket wants more than they built: a new phase where it does, and nothing to write where their work only waits for its pull request. A ticket that asks for what is there already, with no such work waiting, makes no phase: the reconcile writes into the ticket why and ends in `ESCALATION`. What the ticket is told, and how its work goes on to a pull request, is [the ticket scenario](ticket-scenario.md).

## Its settings

It names no role of its own: the atom's `builder`, `razor` and `architect` have to stand in the person's settings ([The atom scenario](atom-scenario.md#its-settings)).

## Who starts it

The head that holds the work starts it in the background, by [the launcher](../launcher/launcher.md), and never as a command it waits for: the run calls that same head for its brief. When it has ended, the head starts `implement`, which ends at the end of the phase, since the next phase has no tasks yet, and then the next `decompose`.

A phase that lies below the roadmap's `---STOP---` is decomposed there and not run: `implement` takes only what stands above the marker, and with nothing there it ends as done. The person moves the marker when the phase is to go.

**No `implement` runs in the same tree beside it.** An `implement` commits all that stands in the tree with each task, so it would take a half-written decomposition into a task's commit.

## Its limits

- **Nothing checks that a step was done.** The run reads the tokens of the answers and nothing on disk, in the roadmap or in the docs.
- **The deepening is no step.** What diverges between the docs and the code is gathered in the brief of each step.
- **The finer outline is asked once.** A first phase that is still too large for its run goes on to it.

A team that wants another order writes its own `decompose`, which runs in place of the shipped one ([The scenario engine](scenario-engine.md)).
