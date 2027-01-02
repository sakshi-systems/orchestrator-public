# The decompose scenario

The decompose scenario takes a phase that stands, its docs written, and leaves it ready for a run: its tasks and their specs are cut, its skeleton is judged, and all of it is committed. Each step is drafted, read by the team and written by [the atom](atom-scenario.md). It stands between [the outline scenario](outline-scenario.md), which a phase comes from, and [the implement scenario](implement-scenario.md), which builds it. None of the three starts another; [the ticket scenario](ticket-scenario.md) calls them all.

It is written only in the [scenario engine](scenario-engine.md)'s constructs, so what a phase, a doc or a task is stands in the lenses the atom's calls name, and nowhere in the file or the engine.

## The file

```yaml
# decompose: one phase that stands, with its docs: its tasks, the finer phases they fall into, and their skeleton
arguments: [roadmap, target]
steps:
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
orchestrator-launch run decompose /path/to/project --arg roadmap=alice --arg target=phase-12
```

**`target`** is `phase-<N>` or `issue-<N>`, a phase of the roadmap or a ticket whose phases stand in it, read as [the atom reads it](atom-scenario.md#the-step-and-its-lens). The engine and the file read nothing in it; it goes to each call of the atom, and the builder reads it there.

## The steps

Each step is asked once. The docs are none of them: [the outline scenario](outline-scenario.md) writes them for the whole group, so the tasks are cut against docs the team has thought through already.

**The tasks** are cut from the phase and its docs. This step judges no phase.

**The finer outline** reads the phase again through the tasks just written, since only written tasks show what the phase holds. Its later tasks are written against code the earlier ones have not left yet, and how far that holds is the lens's to say. Where it does not hold, the phase falls into finer ones: the first keeps its tasks, and each other becomes a phase of its own, what it rests on written into its note, its tasks deleted with their specs. Where it holds, the phase stays one and nothing is written.

**A phase split off waits with no tasks** right behind the phase it left, on the same side of a `---STOP---` and in the same group, above that group's `---PR---`. It is decomposed when its own turn comes, by a run of its own, against the code the phase before it has left. So the recursion goes on over time and never inside one run.

**The skeleton** is asked last, over the tasks that stay. Where the phase has no place for one, the team says so and nothing is written, which no head can pass over by itself.

**A step may find nothing to write.** The atom's first call then says why, and the team reads that in the second ([Why two calls](atom-scenario.md#why-two-calls)).

**The commits.** Each call of the atom ends with the builder committing all that stands in the project and in its memory, a doc in the project's repository included, so an `implement` after the last step meets a clean tree. The scenario's last step commits what was left in the project's memory after that, and pushes it.

## A ticket

A ticket's phases are made before `decompose` is called for it, by [the outline scenario](outline-scenario.md), which [the ticket scenario](ticket-scenario.md) calls. `decompose` with `issue-<N>` then takes the first of them that has not landed.

## Its settings

It names no role of its own: the atom's `builder` has to stand in the person's settings ([The atom scenario](atom-scenario.md#its-settings)). Who reads is `teams` under `atom`, and `decompose` has no entry of its own, since a team is looked up by the scenario that holds the role step ([Teams](settings.md#teams)).

## Who starts it

The head that holds the work starts it in the background, by [the launcher](../launcher/launcher.md), and never as a command it waits for: the run calls that same head. When it has ended, the head starts `implement`, which ends at the end of the phase, since the next phase has no tasks yet, and then the next `decompose`.

A phase that lies below the roadmap's `---STOP---` is decomposed there and not run: `implement` takes only what stands above the marker, and with nothing there it ends as done. The person moves the marker when the phase is to go.

**No `implement` runs in the same tree beside it.** An `implement` commits all that stands in the tree with each task, so it would take a half-written decomposition into a task's commit.

## Its limits

- **Nothing checks that a step was done.** The run reads the tokens of the answers and nothing on disk, in the roadmap or in the docs.
- **A phase outlined long ago is asked by nobody whether it is one capability,** nor whether its docs still hold. Who takes one up runs [the outline](outline-scenario.md) over it first. The finer outline still asks after the tasks.
- **It writes no docs.** A phase that came by no outline may have none, or one that stands may have outrun its page. Where only the docs are missing, [the atom](atom-scenario.md) with `step=aif-docs` writes them before the phase is cut.
- **The finer outline is asked once.** A first phase that is still too large for its run goes on to it.

A team that wants another order writes its own `decompose`, which runs in place of the shipped one ([The scenario engine](scenario-engine.md)).
