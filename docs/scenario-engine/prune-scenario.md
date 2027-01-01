# The prune scenario

A prune takes out of a project's memory what has done its work. The builder says what stays: which of the closed phases are features and what they are called, and which handoffs and notes are still needed. A command removes the rest. [The retrospective](retrospective-scenario.md) ends with it, and it is run alone as well.

## The file

```yaml
# prune: the builder names the features, and what is closed leaves the memory
steps:
  - role: builder
    template: prune.md
  - command: prune                      # commits the memory as it stands, then removes
```

It is run as

```bash
orchestrator-launch run prune /path/to/project
```

It names no roadmap, since the memory is pruned whole, every owner's roadmap in it. What a prune run alone removes, no retrospective reads any more.

## What the builder says

**The features.** By the skill `roadmap-prune`, which the template names, he says which of the closed phases are a feature and what it is called, and writes it into the features table as a new row or into a row that stands there. In the place of the commit he writes the phases it came from, each as `<roadmap>/<N>`, the roadmap by its name. A closed phase he names in no row is internal work and gets none.

**The handoffs and the notes.** One by one he decides which have done their work, and removes those. He commits nothing, so that the memory's last commit still holds them.

## The features table

It lies in `.ai-factory/FEATURES.md`, under the heading `## Features`:

```
| Feature | Hashes |
|---------|--------|
| **<Domain>** | |
| <What the system can do> | abc1234 def5678 |
| <What it can do since these phases> | alice/12 alice/14 |
| **Internal** | |
| Roadmap drop history | 5d1284c, 9a3bc12 |
```

A domain is a bold row with an empty second cell. The second cell holds commits and phases separated by spaces, the earliest first, so what extends a feature is written at its end.

**`Roadmap drop history` is the index of the prunes,** the table's last row, under **Internal**. For each prune it holds the commit the command made just before it removed anything, the newest at the end, separated by commas. `git -C .ai-factory show <commit>:./<roadmap>` opens any roadmap as it was before that prune, and every note, snapshot and report that went with it the same way. The command writes it, and no head does; where the row or the table is missing, it makes it.

A head writes into the table where it stands, or into a new `FEATURES.md` where there is none. While a project has no such file, `prune` first moves there whole the table that stands in `ARCHITECTURE.md` under `## Features`, and leaves a link in its place.

## What the command does

It commits the memory as it stands: the retrospective, the features, and the builder's removal of the handoffs and the notes. In the place of each `<roadmap>/<N>` in the table it puts the commit that marked that phase's last task done, found also from before the roadmap's file was moved within the memory's repository, and to `Roadmap drop history` it adds that first commit; a prune in which nothing goes adds none. Then it removes:

1. **Every closed phase of every roadmap** ([What is closed](../shared-services/run-data.md#what-is-closed)): what [`sweep`](../shared-services/run-data.md#sweeping-a-phase) removes of it, its note and its specs, and its lines, all from its heading to the next one. Of these a `---STOP---` and a `---WON'T FIX---`, with the lines directly beneath them, and a `---RELEASE---` with nothing beneath it, a release still open, stay where they stand. The roadmap's highest pruned phase is raised, and a direction goes with its last phase.
2. **The rescue reports** of a phase that stands in no roadmap any more.
3. **The chronicle's entries.** The sentence a chronicle opens with stays.
4. **The snapshots** of every head but the latest, and of every head's hands the same.

A spec or a note that what remains of the roadmaps, or a file they name, still names is kept.

It then commits with the message `Roadmap prune` and pushes. By that message, in the history of this memory's folder, the last prune is found.

## Its settings

It names the role `builder` alone, which the shipped config does not hold: a head needs an address only the person has, and where there is none a model may play it ([Roles](settings.md#roles)).
