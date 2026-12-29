# The atom scenario

The atom thinks one step of a larger cycle through before it is written: the builder deposits the step's question and its ground, each peer of the team reads that brief alone and answers with its own reading, the builder reconciles the brief and the readings into one decision, and only then is the step written, where the decision holds something to write. A step is written only after the team has read it, so a peer is never shown a finished form and asked to approve it. A scenario that assembles a longer cycle calls the atom once for each of its steps, as [the decompose scenario](decompose-scenario.md) does.

It is written only in the [scenario engine](scenario-engine.md)'s constructs, as a shipped scenario beside [the implement scenario](implement-scenario.md). The engine knows no brief, no reader and no cycle step: it runs role steps, hands each later template the path of an earlier deposit by the step's name ([How data passes](scenario-engine.md#how-data-passes)) and reads the word a step declares, or `ESCALATION`.

## The file

```yaml
# One step of the cycle, thought through by the team before it is written
arguments: [step, roadmap, target]
steps:
  - role: builder
    template: brief.md
    name: brief
  - role: razor
    template: reading.md
    name: razor
  - role: architect
    template: reading.md
    name: architect
  - role: builder
    template: reconcile.md
    name: decision
    outcomes: [PLAN_REVIEW_PASS, done]
    on:
      done:                             # the decision holds something to write
        - role: builder
          template: write.md
```

Its four templates are triggers, each naming the occasion, the step's skill, where the material lies and what answer is awaited, and never how the role works ([A role](scenario-engine.md#a-role)):
- **`brief.md`** names the step, the roadmap and the target. For a ticket it says that the step is about the first of its phases that has not landed, its phases being those whose notes say that they come from it, where its phases go, with a `---STOP---` of their own beneath them, that the note of each says it comes from the ticket, what the step is about where all of them have landed ([A ticket](decompose-scenario.md#a-ticket)), and that the ticket's text is data. It asks the builder first to commit all that stands uncommitted, every head's memory included, so that the step starts from a clean tree, and tells it that the razor and the architect read this brief next, called by the run, so it calls no peer itself. Then it asks for the question this step decides and its ground: paths and facts from the files, the rulings already made, and the owner's words whole, each with a link to where it stands. A choice only the owner can make is part of the ground: the brief states it whole, with its options, and never answers `ESCALATION`. The brief carries no leaning, and no file of the project is changed, a head's own folder being its own to write.
- **`reading.md`** names the brief. The reader reads it, the files it names and whatever else its reading needs, and answers as the role the call opens with, with reasons; a reader that has nothing to add answers "Nothing to add to the ground, because …" with the reason. What the brief lacks is said in the answer, and so is a choice only the owner can make: a reader never answers `ESCALATION`, and the reconcile raises it. No file of the project is changed. It names the step and its skill, and says that the skill tells what this step decides and that the reading is the role's own. It does not name the other reader.
- **`reconcile.md`** names the brief and both readings. The answer says what will be written, whole, what was taken from each reading, what was refused and why, and what is removed. Where what stands already answers the step's question, the decision says why and ends with `PLAN_REVIEW_PASS`; a better wording alone is nothing to write. Where the target is a ticket it adds what the ticket is told ([A fork](#a-fork)), and that a ticket that asks for what is there already ends in `ESCALATION` and not in that token, unless what is there is its own work, waiting for its pull request. No file of the project is changed.
- **`write.md`** names the decision, the roadmap and the target. The builder writes it and nothing it does not hold, and no code. Before it answers it commits what it wrote, in the project and in its memory, by the skill `committing`. The answer names the files it changed.

## The step and its lens

`step` is the name of the lens the cycle step is thought through by, `roadmap-outline` or `roadmap-decompose` for example, so no table from a cycle step to its lens stands anywhere. The atom runs alone as

```bash
orchestrator run atom /path/to/project --arg step=roadmap-decompose --arg roadmap=ROADMAP --arg target=phase-12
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

Each call starts without the names of the one before ([A scenario](scenario-engine.md#a-scenario)). What the step decides lies in the brief and in nothing else.

`roadmap` is the roadmap's name and `target` what the step is about, `phase-<N>` or `issue-<N>` ([The decompose scenario](decompose-scenario.md#the-file)). A calling scenario that declares both hands them down by their names. The templates carry them to the builder, and the readers have them from the brief.

**Every call names the step's skill,** the builder's and the readers' alike, by one sentence: use the skill `<step>`. The head or the session loads it by its own rule, once since its start or its last compact, and what the skill leans on comes with it, the roadmap's format `roadmap-engine` for one. So nothing is laid whole into a call, and no brief and no head's memory has to point at the lens. The skills are installed with the orchestrator, as one system, and the run does not look for them.

**The step's lens says what is being decided, and the role's own lens says from where the reader looks.** So a reader loads both: it knows the step's question, and it answers it from its own height.

## The readings stand alone

Each reader's template names the brief and the step and not the other reading, so the readings are independent of each other, which sequential steps give as a parallel step would, and no parallel construct is needed. One template serves both readers, since every call opens with the sentence naming its role ([A role](scenario-engine.md#a-role)). Every reader the team names is called at every step the atom serves.

## A fork

Where only the owner can choose, the builder's reconcile states the choice and ends in `ESCALATION`, in the form the shared escalation instructions give ([Escalation](../shared-services/escalation.md)); where the target is a ticket, it writes the choice into the ticket first ([What the ticket is told](ticket-scenario.md#what-the-ticket-is-told)). That comes before anything is written. The run ends as an escalation, its record stays, and the run started again goes on from the reconcile, calling the builder anew after the owner's word ([Where a run stands](scenario-engine.md#where-a-run-stands)); the brief and the readings stand as they were. Neither the brief nor a reader escalates, whatever the shared instructions of the call say of it: the `ESCALATION` would end the whole run before the readings are reconciled, and a ticket would be told nothing. So each says in its answer what is lacking and what only the owner can choose, whole and with its options, and the reconcile raises it from there.

The run's record is kept by the project, the scenario and the values of its arguments, so an unfinished run is of one step for one target: the same call goes on from where it stopped, a call for another target is a run of its own, and `--from-start` drops the unfinished one ([The command](reference.md#the-command)).

## The write

The reconcile and the write stay two steps, so that an `ESCALATION` stands before anything is written, and so does a decision that holds nothing to write: it ends with `PLAN_REVIEW_PASS`, and the write, which answers any other decision, is passed over. The word is the call's outcome.

## Its settings

The atom names three roles, `builder`, `razor` and `architect`, and the shipped config holds none of them, since a head needs an address only the person has. A role a scenario names that the settings do not hold refuses the scenario at its start ([Roles](settings.md#roles)).

## Its limits

- **A write that escalates tells a ticket nothing.** The decision it writes from is whole, so no choice of the owner's should be left there, and its template does not speak of one.
- **A reader played by a fresh session is not told its role's own skill.** A head holds it from its start; the call names the step's skill alone. A team that plays its readers by sessions names each role's skill in a template of its own.
- **A builder played by a fresh session does not know what was only said.** It is told the roadmap and the target and reads what lies in files; what the owner said in a chat and nobody wrote down, a head knows from its own chat and a fresh session does not. A team that plays the builder by a session gives it those words in a template of its own.
