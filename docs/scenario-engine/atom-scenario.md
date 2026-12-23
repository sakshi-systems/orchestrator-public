# The atom scenario

The atom thinks one step of a larger cycle through before it is written: the builder deposits the step's question and its ground, each peer of the team reads that brief alone and answers with its own reading, the builder reconciles the brief and the readings into one decision, and only then is the step written. A step is written only after the team has read it, so a peer is never shown a finished form and asked to approve it. A scenario that assembles a longer cycle calls the atom once for each of its steps.

It is written only in the [scenario engine](scenario-engine.md)'s constructs, as a shipped scenario beside [the implement scenario](implement-scenario.md). The engine knows no brief, no reader and no cycle step: it runs role steps, hands each later template the path of an earlier deposit by the step's name ([How data passes](scenario-engine.md#how-data-passes)) and reads an `ESCALATION`.

## The file

```yaml
# One step of the cycle, thought through by the team before it is written
arguments: [step]
steps:
  - role: builder
    template: brief.md
    texts: ["{step}", roadmap-engine]
    name: brief
  - role: razor
    template: reading.md
    name: razor
  - role: architect
    template: reading.md
    name: architect
  - role: builder
    template: reconcile.md
    texts: ["{step}", roadmap-engine]
    name: decision
  - role: builder
    template: write.md
    texts: ["{step}", roadmap-engine]
```

The scenario ends on the deposit of its last step. Its four templates are triggers, each naming the occasion, where the material lies and what answer is awaited, and never how the role works ([A role](scenario-engine.md#a-role)):
- **`brief.md`** names the step and what it is for, the phase or, where there is no phase yet, the request, and asks for the question this step decides and its ground: paths and facts from the files, the rulings already made, and the owner's words whole, each with a link to where it stands. The brief carries no leaning, and no file of the project is changed, a head's own folder being its own to write.
- **`reading.md`** names the brief. The reader reads it, the files it names and whatever else its reading needs, and answers as the role the call opens with, with reasons; a reader that has nothing to add answers "Nothing to add to the ground, because …" with the reason. What the brief lacks is said in the answer and is no `ESCALATION`, which is for a choice only the owner can make. No file of the project is changed. It names neither the step, nor a lens, nor the other reader.
- **`reconcile.md`** names the brief and both readings. The answer says what will be written, whole, what was taken from each reading, what was refused and why, and what is removed. No file of the project is changed.
- **`write.md`** names the decision. The builder writes it and nothing it does not hold: no code and no commit. The answer names the files it changed.

## The step and its lens

`step` is the name of the lens the cycle step is thought through by, `roadmap-outline` or `roadmap-decompose`, so no table from a cycle step to its lens stands anywhere. The atom runs alone as

```bash
orchestrator run atom /path/to/project --arg step=roadmap-decompose
```

and a scenario that calls it for each step of its cycle passes `step` as a value of its own to each call ([A scenario](scenario-engine.md#a-scenario)):

```yaml
- scenario: atom
  arguments:
    step: roadmap-outline
- scenario: atom
  arguments:
    step: roadmap-decompose
```

Each call starts without the names of the one before ([A scenario](scenario-engine.md#a-scenario)). What the step decides, and for which phase, lie in the brief and in nothing else.

The builder's three steps lay the lens that `step` names into the call, with the skill `roadmap-engine` that carries the roadmap's format, so the lens a step needs is loaded because the step names it, and not because a brief or a head's memory points at it ([A role](scenario-engine.md#a-role)). The package ships neither `roadmap-engine` nor the lenses: they come from the skills folder or the project's `texts/`, and without them the run is refused at its start ([Where a name resolves](reference.md#where-a-name-resolves)).

The readers' steps name no text. The step's lens answers the builder's question, where to cut the step, and a reader that loaded it would read from the builder's height and not from its own; the brief gives the reader what it needs of the step. A reader keeps the lens of its own role, which a head holds already and a team that plays its readers by fresh sessions adds to the reader's step as a text. Either is the scenario's choice, and a project that chooses otherwise replaces the file.

## The readings stand alone

Each reader's template names the brief and nothing else, so the readings are independent of each other, which sequential steps give as a parallel step would, and no parallel construct is needed. One template serves both readers, since every call opens with the sentence naming its role ([A role](scenario-engine.md#a-role)). Every reader the team names is called at every step the atom serves.

## A fork

Where only the owner can choose, the builder's reconcile states the choice and ends in `ESCALATION`, in the form the shared escalation instructions give ([Escalation](../shared-services/escalation.md)). That comes before anything is written. The run ends as an escalation, its record stays, and the run started again goes on from the reconcile, calling the builder anew after the owner's word ([Where a run stands](scenario-engine.md#where-a-run-stands)); the brief and the readings stand as they were. A reader never escalates a thin brief: its `ESCALATION` would end the whole run and call the person over what the brief lacked, so it says what is lacking in its answer.

The run's record is kept by the project, the scenario and the value of `step`, and the phase is not in it, so one lens holds one unfinished run: a run meant for another phase under the same lens goes on from the first one's reconcile, and other work under it starts with `--from-start`, which drops the unfinished run ([The command](reference.md#the-command)).

## The write ends it

The reconcile and the write stay two steps, so that an `ESCALATION` stands before anything is written.

## Its settings

The atom names three roles, `builder`, `razor` and `architect`, and the shipped config holds none of them, since a head needs an address only the person has. A role a scenario names that the settings do not hold refuses the scenario at its start ([Roles](settings.md#roles)).

## Its limits

- **A builder played by a fresh session is not told the request.** A head knows its owner's request from its own chat; a fresh session does not, so a team that plays the builder by a session gives it the request in a template of its own.
