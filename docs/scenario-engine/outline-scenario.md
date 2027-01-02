# The outline scenario

The outline scenario takes what was talked over, or a ticket, and leaves a group of phases that can be handed to whoever builds: the phases stand in the roadmap, it has been asked whether today's code can take them, and their docs are written. Each step is drafted by the builder, read by his team and mended, as [the atom](atom-scenario.md) is. A talk and a ticket go through the same scenario and differ in the entrance alone; [the ticket scenario](ticket-scenario.md) calls it for a ticket. What comes after it is [the decompose scenario](decompose-scenario.md), a phase at a time.

## The file

```yaml
# outline: the phases of a talk or of a ticket, whether the code is ready for them, and their docs
arguments: [roadmap, target]
steps:
  - scenario: atom                      # the phases
    arguments: {step: roadmap-outline}
  - scenario: deepen                    # whether the code is ready for them, with readers of its own
    arguments: {step: roadmap-outline-deep}
  - scenario: pages                     # the docs they are built by
    arguments: {step: aif-docs}
```

It is run as

```bash
orchestrator-launch run outline /path/to/project --arg roadmap=alice --arg target=voice-for-bots
```

**`target`** is a short name for what the builder and the owner have talked over, `issue-<N>` for a ticket, or `phase-<N>` for a group that stands ([The step and its lens](atom-scenario.md#the-step-and-its-lens)).

## The steps

**The phases** are the atom with the lens `roadmap-outline`, out of the owner's own words or the ticket.

**The deepening,** `deepen`, asks of every phase of the group that has not landed whether the code as it stands today can take it, by the lens `roadmap-outline-deep`, and works the answer into the phase's note. Where the code has to be prepared first, and how it will stand afterwards cannot be told in advance, the preparation is a phase of its own in front, drafted in the same call by the lens of the outline. Where it can be told, it stays in the phase's note and becomes the phase's first task. A phase that has waited long is asked again by this step alone:

```bash
orchestrator-launch run deepen /path/to/project --arg step=roadmap-outline-deep --arg roadmap=alice --arg target=phase-12
```

**The docs,** `pages`, are written for the whole group by the lens `aif-docs`, so that whoever builds it finds the intended behaviour stated, and each phase's header names the page it is built by. The step takes the phases from the list the deepening answered with, and so a preparation laid in front of the group's first phase is among them. Its first answer names the phases that were added, also where there is nothing to write, since those who read the deepening are not all who read here. It is not run alone, since it has that list from nobody: the docs of one phase that stands are written by [the atom](atom-scenario.md) with `step=aif-docs`.

**Each of the last two steps is a file of its own,** of two calls of the builder as the atom is. A team goes by the name of the scenario that holds the role step ([Teams](settings.md#teams)), so a file of its own is what gives a step readers of its own. Their first letters, `deepen-draft.md` and `pages-draft.md`, speak of the whole group, where the atom's `draft.md` speaks of the first phase that has not landed. The second letter is the atom's `write.md`, with all it says of a ticket and of [a choice of the owner's](atom-scenario.md#a-choice-of-the-owners).

## The readers

Who reads stands in `teams` of the project's settings: `atom` for the phases, `deepen` for the deepening, `pages` for the docs. Whether the code is ready is the architects' question, so a project may give `deepen` them alone:

```json
"teams": {
  "atom":   ["razor", "architect"],
  "deepen": ["architect"],
  "pages":  ["razor", "architect"]
}
```

A step with no entry is read by the builder alone. The one role the scenario names is `builder` ([The atom scenario](atom-scenario.md#its-settings)).

## Who starts it

The head that holds the work starts it in the background, by [the launcher](../launcher/launcher.md), and never as a command it waits for: the run calls that same head.

A team that wants another order writes its own `outline`, which runs in place of the shipped one ([The scenario engine](scenario-engine.md)).
