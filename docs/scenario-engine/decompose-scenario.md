# The decompose scenario

The decompose scenario takes one target, a phase of a roadmap or a ticket, and leaves one phase ready for a run: it is one capability, its docs are written, its tasks and their specs are cut, its skeleton is judged, and all of it is committed. Each step is thought through by the team before it is written, by [the atom](atom-scenario.md). It is the first of the two scenarios a phase goes through; [the implement scenario](implement-scenario.md) is the second, and neither starts the other.

It is written only in the [scenario engine](scenario-engine.md)'s constructs, so what a phase, a doc or a task is stands in the lenses the atom lays into its calls, and nowhere in the file or the engine.

## The file

```yaml
# decompose: one phase, asked whether it is one capability, then its docs, its tasks and their skeleton
arguments: [roadmap, target]
steps:
  - cycle:
      until: PLAN_REVIEW_PASS           # the team found nothing to outline
      bound: outline
      steps:
        - scenario: atom
          arguments: {step: roadmap-outline}
  - scenario: atom
    arguments: {step: aif-docs}
  - scenario: atom
    arguments: {step: roadmap-decompose}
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

**The outline is a recursion.** The team asks of the target whether it is one capability. Where it is not, the part that stays keeps the phase's number, the rest goes into new phases, and the question is asked again of what is left, until the team finds nothing to outline, a better wording of the phase being by itself no reason to go on. What one capability is stands in the lens. No count stops it: a phase may hold one task or twelve.

The bound `outline` ends it. A phase the team still finds something to write about after its last pass is something a person has to look at, whether it is not one capability or its note lacks something it rests on; the last decision says which and is read first. So the run ends `exhausted` with the alert `task-fail`, before any doc or task is written, and nothing in the scenario answers it. Once the phase is put right, the run is started with `--from-start`.

**A phase split off waits with no tasks,** right behind the phase it left, on the same side of a `---STOP---` and in the same group, above that group's `---PR---`. It is asked the same question when its own turn comes, against the code the phase before it has left, so the recursion goes on over time and never down into the phases it made.

**The docs** of the phase come next, in a step of their own, so that the tasks are cut against docs the team has thought through.

**The tasks** are cut from the phase and its docs. This step judges no phase: only the outline splits one.

**The skeleton** is asked last, over the tasks that exist. Where the phase has no place for one, the team says so and nothing is written, which no head can pass over by itself.

**A step may find nothing to write.** Its decision then says why, and the write is passed over ([The write](atom-scenario.md#the-write)).

**The commits.** Each call of the atom begins with the builder committing what stands, so what one step wrote, a doc in the project's repository included, is committed before the next is thought about. The scenario's last step commits what the last call left in the project's memory.

## A ticket

A ticket goes in by the same door. The first outline writes its phase or phases, each with a link to the ticket in its note, below the roadmap's `---STOP---`; the next pass asks of them what it asks of any phase; the steps after it take the first of them that has no tasks. A ticket that asks for what is there already makes no phase: the reconcile says so, holds the text of an answer to the ticket that says why, and ends in `ESCALATION`. The answer is posted after the owner has seen it.

## Its settings

It names no role of its own: the atom's `builder`, `razor` and `architect` have to stand in the person's settings ([The atom scenario](atom-scenario.md#its-settings)). Its one bound is `outline`, shipped as 2 ([Bounds](settings.md#bounds)).

## Who starts it

The head that holds the work starts it in the background, by [the launcher](../launcher/launcher.md), and never as a command it waits for: the run calls that same head for its brief. When it has ended, the head starts `implement`, which ends at the end of the phase, since the next phase has no tasks yet, and then the next `decompose`.

A phase that lies below the roadmap's `---STOP---`, as a ticket's does, is decomposed there and not run: `implement` takes only what stands above the marker, and with nothing there it ends as done. The person moves the marker when the phase is to go.

**No `implement` runs in the same tree beside it.** An `implement` commits all that stands in the tree with each task, so it would take a half-written decomposition into a task's commit.

## Its limits

- **Nothing checks that a step was done.** The run reads the tokens of the answers and nothing on disk, in the roadmap or in the docs.
- **The deepening is no step.** What diverges between the docs and the code is gathered in the brief of each step.
- **The skeleton's lens leans on two more,** `polymorphism-philosophy` and `test-philosophy`. A head loads them; a fresh session that plays the builder has them only where they are installed for it.

A team that wants another order writes its own `decompose`, which runs in place of the shipped one ([The scenario engine](scenario-engine.md)).
