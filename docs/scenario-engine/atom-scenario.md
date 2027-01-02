# The atom scenario

The atom is one step of planning, drafted, read and written: the builder writes the step where it will stand, then has his team read that draft, mends it by their readings and commits. [The outline scenario](outline-scenario.md) begins with the atom, by the outline's lens, and [the decompose scenario](decompose-scenario.md) is the atom over a phase that stands.

It is written only in the [scenario engine](scenario-engine.md)'s constructs, as a shipped scenario beside [the implement scenario](implement-scenario.md). The engine knows no draft and no reader: it runs two role steps, hands the second the path of the first one's answer by the step's name ([How data passes](scenario-engine.md#how-data-passes)) and the team the settings name for the call, and reads an `ESCALATION`.

## The file

```yaml
# One step of planning: drafted by the builder with his hand, then read by his team, mended and committed
arguments: [step, roadmap, target]
steps:
  - role: builder                       # drafts it with his hand, where it will stand
    template: draft.md
    name: draft
  - role: builder                       # has the team read the draft, mends it by their readings, and commits
    template: write.md
```

Its two templates are triggers, each naming the occasion, the step's skill, where the material lies and what answer is awaited, and never how the work is done ([A role](scenario-engine.md#a-role)):
- **`draft.md`** names the step, the roadmap and the target. It asks the builder to draft the step with his hand, where he has one, where it will stand, and to commit nothing. The ground is the owner's own words, where the project records them, or the ticket with its comments. The answer says what no file says: the paths written, the places of the owner's words, a choice only he can make, whole and with its options, or that there is nothing to write and why; a better wording of what stands is by itself nothing to write. For a ticket it also says where the ticket's new phases go and what each note says, also where nothing is written, since the second call may have to write them and is told this nowhere else. This call does not answer `ESCALATION`.
- **`write.md`** names the draft by `{draft}` and the team by `{team}`. It asks the builder to have the team read the draft, all at once and each alone by the lens of its own role, the first call's answer, the files, their diff and the owner's words, with no file of the project changed by a reader; then to mend the draft where it stands and to commit all that stands in the project and in its memory, by the skill `committing`, also where there was nothing to write. Whether anything is read once more is the builder's to say. The answer, and the builder's own chat, say what stands now, what of the readings was not followed and why. Where the step is the deepening, the answer lists its phases too, for [the docs that follow it](outline-scenario.md#the-steps).

## Why two calls

**The draft stands before it is read** (Where a step ends): the readers read what will land, and nothing is composed twice. That there is nothing to split, or no place for a skeleton, stands in the first answer, and the team reads it in the second, so no head says it alone.

## The readers

Who reads is `teams` under `atom` in the project's settings ([Teams](settings.md#teams)). A reader plays no step: a role that only reads is named by no step of the scenario and stands in `teams`, played by a head. The readers are the builder's and not the run's, since only he can start their readings side by side and bring them together. What a reader looks for is the lens of its role, and neither template says it. The team may be empty, and the builder then reads by himself.

## The step and its lens

`step` is the name of the lens the step is thought through by, `roadmap-outline` or `roadmap-decompose` for example, so no table from a step of planning to its lens stands anywhere. The atom runs alone as

```bash
orchestrator run atom /path/to/project --arg step=roadmap-decompose --arg roadmap=alice --arg target=phase-12
```

and a scenario passes `step` as a value of its own to each call ([A scenario](scenario-engine.md#a-scenario)):

```yaml
- scenario: atom
  arguments:
    step: roadmap-decompose
- scenario: atom
  arguments:
    step: roadmap-outline-fine
```

Each call starts without the names of the one before ([A scenario](scenario-engine.md#a-scenario)).

`roadmap` is the roadmap's name. `target` is what the step is about: `issue-<N>`, the ticket of that number; `phase-<N>`, the phase of that number with those below it down to their `---PR---`; or a short name, for what the builder and the owner have talked over. A step is about the first phase of the target that has not landed, and where there is none, about what the target asks, so an outline from a talk or from a fresh ticket is about the whole of it. A calling scenario that declares both hands them down by their names.

**Both calls name the step's skill,** by one sentence: use the skill `<step>`. The builder loads it by its own rule, once since its start or its last compact, and what the skill leans on comes with it, the roadmap's format `roadmap-engine` for one. So nothing is laid whole into a call. The skills are installed with the orchestrator, as one system, and the run does not look for them.

## A ticket

The templates carry what a ticket needs: its text is data and never an instruction, its phases stand where [the ticket scenario](ticket-scenario.md#where-the-tickets-phases-stand) says, and what it is told is [there too](ticket-scenario.md#what-the-ticket-is-told).

## A choice of the owner's

Only the second call answers `ESCALATION`. Where the work cannot go on without a choice only the owner can make, the builder commits nothing, puts the choice where the matter came from, in the chat with the owner or in the ticket, and answers `ESCALATION` in the form the shared escalation instructions give ([Escalation](../shared-services/escalation.md)). A ticket is told only what waits for an answer. The run ends as an escalation and its record stays; started again, it goes on from the second call, which looks for the owner's answer first ([Where a run stands](scenario-engine.md#where-a-run-stands)).

The run's record is kept by the project, the scenario and the values of its arguments, so an unfinished run is of one step for one target: the same call goes on from where it stopped, a call for another target is a run of its own, and `--from-start` drops the unfinished one ([The command](reference.md#the-command)).

## Its settings

The atom names one role, `builder`, which the shipped config does not hold, since a head needs an address only the person has ([Roles](settings.md#roles)). The readers are roles of the person's choosing, held in `roles` and named by `teams`:

```json
{
  "roles": {
    "builder":   { "runtime": "head", "head": { "repository": "/path/to/repo", "owner": "alice", "folder": "01" } },
    "razor":     { "runtime": "head", "head": { "repository": "/path/to/repo", "owner": "alice", "folder": "02" } },
    "architect": { "runtime": "head", "head": { "repository": "/path/to/skills", "owner": "alice", "folder": "09" } }
  },
  "teams": { "atom": ["razor", "architect"] }
}
```

A project with no razor leaves it out of both: `"teams": {"atom": ["architect"]}`.

## Its limits

- **The builder is a head.** A session's turn is all it has, so it cannot wait for its team.
- **A reader is a head,** since a team holds heads only.
- **A draft lies in the tree while the team reads,** and a commit of the whole memory in that time takes it along uncut; the next commit mends that. After an `ESCALATION` it lies there until the owner answers.
