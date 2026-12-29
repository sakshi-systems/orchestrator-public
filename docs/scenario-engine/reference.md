# Scenario engine reference

[The scenario engine](scenario-engine.md) governs behaviour. This page holds its values: the command, where a name resolves, the file's keys, the outcomes, the templates and the refusals. The engine's settings, which the scenario's roles and bounds are read against, are on [their own page](settings.md).

## The command

```text
orchestrator run SCENARIO project_dir [--arg NAME=VALUE ...] [--from-start]
```

| Argument | Meaning |
|---|---|
| `SCENARIO` | The scenario's name, one path component without `.yaml` |
| `project_dir` | The project, required |
| `--arg NAME=VALUE` | The value of an argument the scenario declares, once for each; `VALUE` is one non-empty path component. A scenario holding a step that reads the roadmap declares `roadmap`, given its name ([A run names its roadmap](../shared-services/named-roadmaps.md#a-run-names-its-roadmap)) |
| `--from-start` | Removes the kept record of the run's key and starts at the top. The record goes as soon as the run holds its trees and knows its key, before the settings, the roadmap or a player can refuse the run, so a start from the top that fails there leaves nothing an older run could be gone on from. A scenario that cannot be loaded, a template of its or an `--arg` value included, is refused before the key is known, and the record stays ([Where a run stands](scenario-engine.md#where-a-run-stands)) |

`--completion-file` and `--invocation-id`, supplied together, have the meaning the launcher's reference gives them ([Ordinary CLI proof options](../launcher/reference.md#ordinary-cli-proof-options)); what a `run`'s proof says is in [How the end is proved](../launcher/launcher.md#how-the-end-is-proved).

## Where a name resolves

A name, a scenario's or a template's, resolves to the first file that exists:
1. `<project>/.ai-factory/scenarios/<name>.yaml`, and for a template `<project>/.ai-factory/scenarios/templates/<name>`;
2. the scenario or template of that name the orchestrator ships.

A name a `scenario` step gives resolves as the run's own scenario name does, and every name of a run is resolved once, at its start. When the project's file runs in place of a shipped one, the run says so at its start for each scenario it resolves: it prints each template's name and the file it came from, as it does for each text, so a project's template that runs in place of a shipped one is seen. The shipped scenarios are `implement`, `test`, `decompose`, which calls `atom`, `atom`, `ticket`, which calls `decompose` and `implement`, `retrospective`, which calls `retro-heads` and `prune` ([The retrospective scenario](retrospective-scenario.md)), and `prune` ([The prune scenario](prune-scenario.md)). `implement` calls `task`, `planning`, `build`, `rescue` and `close-phase`, and `test` calls `test-task` and `test-build`, `planning` and the same `close-phase` ([The implement scenario](implement-scenario.md)); `atom` is one file that calls none ([The atom scenario](atom-scenario.md)).

A text's name, the entry of a step's `texts`, resolves to the first file that exists:
1. `<project>/.ai-factory/scenarios/texts/<name>.md`;
2. `<name>.md` among the prompts the orchestrator ships;
3. `<skills folder>/<name>/SKILL.md`, the skills folder being [a common setting](../shared-services/settings.md#the-keys).

A text's name is one path component, and every name of a run is resolved at its start. The run prints one line for each text, its name and the file it came from, so a project's text that runs in place of a shipped one, and a shipped prompt that runs in place of a skill of its name, are seen.

## The file

A scenario is one YAML 1.2 document, named by its file's stem. Its top level:

| Key | Value |
|---|---|
| `steps` | A non-empty list of steps, run in order |
| `arguments` | Optional: the names of the arguments the scenario declares, each given at the start by `--arg` or, for a scenario another calls, by its call, lowercase letters only, none an engine placeholder's name, none twice |
| `summary` | Optional: one line, a non-empty string, what came of the run ([An alert](scenario-engine.md#an-alert)). Its placeholders are the scenario's declared arguments and the values printed by the commands of this scenario or of one it calls, in turn, filled as they are, with no quoting |

A step is a mapping with exactly one executor key, or `cycle`, and a step that is no cycle may carry:

| Executor key | Value | Its own keys |
|---|---|---|
| `role` | A role's name, as the settings' `roles` name it | `template`, required: the template's name; `texts`, optional: a list of text names, each one word, an entry that is whole `{name}` of a declared argument standing for that argument's value; `keeps`, optional: `plan`, `plan-review`, `implement` or `review`, the round of the task the answer is kept as ([A role](scenario-engine.md#a-role)); `outcomes`, optional: a non-empty list of the words the role may end with, each in the form of a program's, neither `ESCALATION` nor `exhausted` among them ([Role answers](#role-answers)) |
| `command` | A command's name, one of [The commands](#the-commands) | none |
| `program` | The program's call, a non-empty list of words ([Program steps](#program-steps)) | `outcomes`, optional: a non-empty list of the outcomes the program may return, each a letter with letters, digits, `-` and `_` after it, neither `ESCALATION` nor `exhausted` among them |
| `alert` | An alert kind: `task`, `done`, `task-fail` or `escalation` ([Alerts](../shared-services/settings.md#alerts)) | none |
| `scenario` | A scenario's name | `arguments`, optional: a mapping from an argument the called scenario declares to its value, one path component |
| `cycle` | A mapping of `until`, an outcome; `steps`, a non-empty list; and optionally `bound`, a bound's name in the settings | none |

| Key a step that is no cycle may carry | Value |
|---|---|
| `on` | A mapping from an outcome the step returns to a non-empty list of steps that answer it |

A step that leaves a deposit, a role's call, a command or a program, may also carry `name`, the name a later step's template or program words reach its deposit by: lowercase letters only, since a template names it in braces, and none an engine placeholder's name, a declared argument's, a value a command prints or another step's in the file. A step that leaves no deposit, and a cycle, refuse it as a key their executor does not read.

An `on` names an outcome its step returns ([Outcomes](#outcomes)), and each answering step is a step of any kind but a cycle, with an `on` of its own.

A step that calls a scenario carries no `name`, since it leaves no deposit. A called scenario declares the arguments it reads and names in its templates, and the call gives each its value: the calling scenario's declared argument of the same name, so `roadmap` passes from a caller to its callee with no key written, with the value the step's `arguments` wrote laid over it; where neither gives one the scenario is refused, naming the step and the argument. A key the called scenario does not declare is refused.

YAML anchors and aliases may name a repeated `on`. Comments are the place for a step's reason.

A `command` step of a command that reads the roadmap declares `roadmap`: `next-phase`, `next-task`, `start-task`, `share-state`, `land` and `run-test-command`; the others read none. So does a `role` step that carries `keeps`. The names a step's `name` and a declared argument may not take are the engine placeholders' names and the names the commands print: `phase`, `project`, `retro`, `task`, `tasks` and `team`.

## Role answers

```yaml
- role: architect
  template: study.md
  outcomes: [CONSENSUS, DISAGREEMENT, INSUFFICIENT_DATA]
```

A word is said where it stands alone on one of the answer's last lines, as a [completion signal](../shared-services/signals.md#completion-signals) is read.

| The step declares | The answer's last lines | The step ends |
|---|---|---|
| anything | hold `ESCALATION` | `ESCALATION` |
| no `outcomes` | whatever they hold | `done` |
| `outcomes` | hold declared words | the last of them |
| `outcomes` with `done` among them | hold none of the others | `done` |
| `outcomes` without `done` | hold none of them | the run halts |

A halt for a missing word keeps no answer: no deposit, no round of the task, no session changed, and the call's files are removed. Its first line names the role, and the answer stands below it in the run's output.

## Program steps

```yaml
- program: [slicer, next-slice, "{source}"]
  outcomes: [found, no-more]
  name: slice
```

Each word is a non-empty string. The first is the program, the rest its arguments, one argument to a word, a word with a space in it included. A [placeholder](#templates-and-placeholders) in a word is filled as it is, with no quoting; an empty value leaves its word empty.

| The step declares | The program exits with 0 | The step ends |
|---|---|---|
| no `outcomes` | whatever it printed | `done` |
| `outcomes` | the last non-empty line of its standard output is one of them, alone on it | that outcome |
| `outcomes` with `done` among them | that line is none of the others | `done` |
| `outcomes` without `done` | that line is none of them | the run halts |

Any other exit status halts the run, whatever was printed, and so does a program that cannot be started. A step that halts leaves no deposit.

## The commands

| Command | What it does | Outcomes | Its deposit |
|---|---|---|---|
| `next-task` | Takes the first open task before the `---STOP---` marker | `task` with the value `task`, the task's address, a flat task's title where it has no number; `no-task`. Either prints `tasks`, the count of tasks landed in the run, 0 where the run holds none | The task it took, or that none is open |
| `next-phase` | Looks at the roadmap's phases whose headings stand above the first `---STOP---`, whatever follows the marker | `phase` where one of them holds an open task above the marker, or no task at all, those past the marker counted; `no-phase` otherwise | The first such phase, or that there is none |
| `start-task` | Starts or resumes the task. A task whose unfinished record names no engine is the script engine's and halts the run, naming that engine and the rollback to `start` that frees it ([Who holds the task](../shared-services/resume.md#who-holds-the-task)). A task whose record is unfinished is resumed with its record as it stands. Otherwise it is a first start: it commits [the project's memory](../shared-services/reference/target-project.md#git-repository) as `commit` does, then the tree must be clean in each repository of the run's tree, or the run halts, naming each repository that is not and its first paths; then the task's base in each repository is recorded, the memory's new commit among them, and the record opened beside the task's plan, naming the scenario engine ([What the record holds](../shared-services/resume.md#what-the-record-holds)) | `started` | Whether it started or resumed the task, and its bases |
| `share-state` | Stages the tree and commits it on the task's iteration ref in each repository, never in the branch's history | `shared` | Each repository of the run's tree with its base, the iteration's commit and its ref, as a reviewer reads them |
| `land` | Marks the task done in the roadmap unless it is marked, stamped with the record's `elapsed`, sets its record done, commits with the task's title and pushes, a repeat pushing what an earlier push did not carry to the remote, and clears the task's refs; where every task of the task's phase is done, those past `---STOP---` counted, it says so | `landed`, also for a task under no phase; `phase-done` with the value `phase`, the phase's number. Either prints `tasks`, one more than the run held | The task landed, and the phase where it is done |
| `commit` | Commits and pushes what a head left in [the project's memory](../shared-services/reference/target-project.md#git-repository) alone, a product change staged in the same repository staying staged and out of the commit; its message is `The project's memory`; where there is nothing to commit it still pushes what the remote lacks; a memory in no repository, one that the git of the repository it lies in ignores included, commits nothing | `committed`, nothing to commit included | That the memory was committed over, or that it lies in no repository |
| `run-test-command` | Runs the `## Test Command` of the plan that lies beside the task's record, a plan not there halting the run, naming its path, and keeps the output as a round of the task's `test-run`, with no key | `TEST_PASS` on exit status 0, `TEST_FAIL` otherwise, a plan with no `## Test Command` included | The command's output |
| `start-retrospective` | Lists what a retrospective reads: the closed phases of every roadmap as [`closed`](../shared-services/run-data.md#what-is-closed) gives them, the rescue reports, the chronicle's files and each head's folder | `started` with the value `retro`: the absolute path of `.ai-factory/retrospectives/<user-slug>/NNNN`, the number one above the highest that stands there | That list |
| `measure` | Runs [both measures](../shared-services/measures.md) on the project's repository, from its commit that stood at [the last prune](prune-scenario.md#what-the-command-does), or from its first where there was none, to `HEAD`: the code over the whole tree but `.ai-factory` and Markdown, the prose over `docs`, where either end of the range holds it. It lays what they give at `<retro>-code.json` and `<retro>-prose.json` | `measured` | The two refs and the files it laid |
| `prune` | Commits the project's memory, fills the features table and removes from the project's memory what is closed ([What the command does](prune-scenario.md#what-the-command-does)). A row of the table that names a phase which is not closed halts the run before anything is removed, the row being named | `pruned` | The phases it removed |

`tasks` is the one value that runs on through the run ([A scenario](scenario-engine.md#a-scenario)).

A command that works on a task, every one but `next-phase`, `next-task`, `commit`, `start-retrospective`, `measure` and `prune`, takes the task's address from the value `task` and halts, naming the command, where there is none, where the address names no line of the roadmap or where it names more than one, a number on two lines as a flat title on two; where an address was given, the halt's last line is the refusal's own text, naming the lines it names. One that finds the script engine holding the task halts as `start-task` does. A deposit is the command's account and ends with the outcome's token on a line of its own. What a restart finds and prints is stated in [Where a run stands](scenario-engine.md#where-a-run-stands).

## Outcomes

| Outcome | Returned by |
|---|---|
| `ESCALATION` | A role ([Completion signals](../shared-services/signals.md#completion-signals)) |
| `done` | A role ([Role answers](#role-answers)), an alert, and a program ([Program steps](#program-steps)) |
| A word the step declares | A role or a program |
| A command's token | A command, above |
| What the called scenario ends with ([A scenario](scenario-engine.md#a-scenario)) | A scenario called as a step |
| `exhausted` | A cycle that reached its bound without its `until` |

`exhausted` and `ESCALATION` that no `on` names end every enclosing cycle and scenario: an `ESCALATION` ends the scenario it stands in at once, at the step that returned it, and at the top they end the run. A cycle's `until` names an outcome one of its steps can return, and never `exhausted` or `ESCALATION`.

## The run's record

The record the engine keeps of a run ([Where a run stands](scenario-engine.md#where-a-run-stands)) is a container: the run's position in a JSON file, and beside it `calls/`, the files of the run's calls to heads, the answer of every role step, whoever plays the role, and the deposit of every command and program ([The files](../shared-services/reference/head-exchange.md#the-files)). It lies under the state root beside `exchanges`:

```text
~/.local/state/orchestrator/runs/<digest>/<scenario>[/<declared value>...]/record.json
~/.local/state/orchestrator/runs/<digest>/<scenario>[/<declared value>...]/calls/
```

`<digest>` is the project's digest of [The exchange directory](../shared-services/reference/head-exchange.md#the-exchange-directory) and `<scenario>` the top scenario's name; the declared values stand in declared order below it, each a directory, and the position file's name is fixed, `record.json`.

The position file is written by replacing it whole through a temporary sibling, so a reader never meets half of it. Its `position` is the path of steps from the top scenario down, as [The files](../shared-services/reference/head-exchange.md#the-files) names a call's path, each segment of the path one string of a list, a cycle's pass a segment of its own: the third pass of the first step's cycle, at its second step, stands at `0-cycle`, `3`, `1-<value>`. A step in an `on` branch follows the step it answers with the outcome and its own place in the branch, `<index>-<value>`, each a segment, and the steps of a called scenario follow the call step's segment the same way, `1-task`, `0-<value>`; a position never rests on the calling step itself, a move to it being written at the called scenario's first step, and each call counts its cycles' passes from 1.

Beside `position` the file holds `deposits`, an object from a step's name, and from a name a command prints, to the place of the step that last left that deposit or printed that name, a list of strings in the form of the position, and `values`, an object from a name a command prints to the text it printed last. They are one object each for the whole run, whichever scenario's step left the name or printed the value; a printed name and a step's name are never one word, so one object holds both. The engine alone writes them, in the same replacement as the move that follows a step that returned, so the position never moves past a step whose name or values were not kept; the emptying a call begins with goes into the same replacement as the move into it ([A scenario](scenario-engine.md#a-scenario)). A deposit lies at `calls/<place>.answer`, the place's segments joined by `/` ([The files](../shared-services/reference/head-exchange.md#the-files)), and that path is a name's value in a template.

Beside them the file holds `held`, an object from a place, its segments joined by `/` as a call's path is, to an object of `deposits` and `values`, the two the engine holds at the move to that place. An entry holds what the step at that place was handed, a name a call's entry emptied empty. The engine's write sets the entry of the position it writes in the same replacement as the position, so a position never stands without its entry, and the taking of a rollback target drops the entries of the places after the target, the target's own staying. A rollback target takes the names and the values from the entry of its place.

The file also holds `sessions`, an object from the place of a scenario call, its segments joined by `/` as a call's path is and the empty string for the top scenario, to an object from a role's name to that role's session there ([Sessions](settings.md#sessions)). A session holds its `identity`, the string the player returned; its `player`, who played the turn, a local runtime by its name and a Hermes instance as `hermes:<instance>`; and its `turn`, the place of the role's last turn, a list of strings in the form of the position. The role step writes `sessions`, after an answer it accepts, and the taking of a rollback target drops each session whose `turn` stands at or after the target.

The file may hold `target`, the place a rollback takes the task back to, a list of strings in the form of the position, absent where none is recorded. `rollback` alone writes it, and the taking of it alone clears it. Every other write replaces the file whole and keeps what the file holds under each key it does not write, so the engine's write keeps `sessions` and `target`, and the role step's keeps `position`, `deposits`, `values`, `held` and `target`; a write finds an absent file an empty record.

The record is removed whole, at a normal end and by `--from-start`: its calls first and its position file last, so a stop between the two leaves a position that goes on and never calls that outlive it.

A record that cannot be read, a file that does not open, is not valid JSON, holds a `position` that is not a list of strings, `deposits` that is not an object from names to lists of strings, `values` that is not an object from names to strings, `sessions` that is not an object of objects from role names to sessions of the form above, `held` that is not an object from places to objects of `deposits` and `values` of the forms above or `target` that is not a list of strings, halts the run naming the file, and is never read as absent; so does a `target` whose place has no entry in `held` when it is taken, the halt naming both. A file with no `deposits` holds no names, one with no `values` holds no values, and one with no `sessions`, `held` or `target` holds none.

## Rollback positions

A position of a task the scenario engine holds is `start` or a step the run has moved to inside the task. `start` stands for the place that printed `task`, so a task gone back to it is asked for again: `next-task` takes the first open task, the same one where its line stands, the next open one where it is gone, and one put before it first. A step is named by its place below the parent of the place that printed `task`, the place's segments joined by `/`, so a step in a cycle is named by its pass and two passes of one cycle are two positions and never one: `1-task/1-planning/0-cycle/2/1-plan-reviewer` is the plan reviewer's second pass inside the task that stands under the pass of the outer cycle that took it. A position is a step the run has moved to, not one that has ended, so an alert and the step the run stands at are among them; going back to the latter drops its pending call or its leftover deposit and asks anew. While a rescue runs, the alert and the call that answer the stop are among them too, under `exhausted` or `ESCALATION`: they are the rescue's own, and a rollback to one of them calls the head again for the same stop, before the rescue's `commit`. Tasks run one at a time, so the current task is the only one a rollback can reach. [`show`](../shared-services/run-data.md#what-show-gives) lists the positions by that name.

The run's record that holds the task is found among the run records of the project, each read as [The run's record](#the-runs-record) says. A record holds the task when one of its declared values is the roadmap's name, its `values` hold `task` as the task's address, and its position stands after the place its `deposits` hold for `task`, under the same parent, which is that place less its last segment. So a task that has landed, and a run that has gone on to the next task, are not taken for the current one. Where no record holds the task, no run being in flight or the run finished, `show` lists `start` alone and `rollback` acts on the task's records alone; where more than one holds it, `show` lists none and `rollback` refuses, naming the records ([Rolling a task back](../shared-services/run-data.md#rolling-a-task-back)).

`show` lists `start` and then the places in the record's `held` that stand under that parent after the task's first step, `start-task`, which is not listed, in the order the steps run, up to the target where one stands and otherwise up to the position, that one included. `start` is always listed for a record that holds the task, whatever its target, so a rollback a stop cut short is given again and ends where the first would have, and none past a standing target is listed. A step stands before everything under it, the steps of a call and the passes of a cycle stand in the order of their numbers, and a step's `on` branch stands after the steps of the call it answers and before the next step. A rollback to a position records it as the run's rollback target. It then removes the task's rounds from the target on, each word's from its last while their place stands at or after the target, the plan's file taking the text of the deposit of the last place left where that place is a step of this task, and going with the word where it is not; and last the files of the run's calls from the target on, the deposits among them, sparing the call the position names. A rollback to `start` removes the task's record whole ([Who holds the task](../shared-services/resume.md#who-holds-the-task)) last. The engine takes the target as one move ([Where a run stands](scenario-engine.md#where-a-run-stands)).

Going back into a cycle gives the step what it first saw, and the bound counts from that pass. The first review of a plan comes back with the first plan and the whole bound of reviews, the last with the latest plan and one review before the bound is spent. A planner and an implementer come back with the review before their own work, never with the review of it, so each does that work anew, and a plan written there goes. A role's session whose last turn stands before the target stays, and one whose last turn stands at or after it goes. What a rollback leaves alone is stated in [Rolling a task back](../shared-services/run-data.md#rolling-a-task-back). A rollback leaves the tree as it is, and a reviewer gone back to is handed the state it was first handed, so to have the present tree reviewed one goes back to the `share-state` before the review.

## Alert text

The first line is the outcome's word and the project. A detail stands below it where the outcome has one. The last two lines hold the run: the first the scenario and its arguments, each as `name=value` in declared order, the second how long it ran and the scenario's `summary`.

```text
Finished: shop
retrospective
Ran for 41m 10s

Finished: shop
implement, roadmap=alice
Ran for 2h 3m 5s · 7 tasks done

Unconverged: research
A cycle spent its bound
reverse, source=billing
Ran for 12m 3s

Completed: shop
alice 241.1
Ran for 16m 33s · 1 tasks done
```

The last of them names a task, so it has no line of the scenario and its arguments. The shipped `implement`, `test` and `ticket` declare `summary: "{tasks} tasks done"`.

## Templates and placeholders

A template is a role's message: a trigger that names the occasion, where the material lies and what answer is awaited, and never how the work is done. The run adds the `## How to answer` section to a head's message ([Head exchange reference — The message](../shared-services/reference/head-exchange.md#the-message)).

A text a step names is laid as written, without a leading frontmatter block, and is no template: no placeholder in it is filled or refused. The frontmatter is the text's first line `---` to the next line `---`; a text that opens so and never closes is laid whole, and nothing of the block is read.

A placeholder is a lowercase word in braces. The set is closed: the engine's own fields, the scenario's declared arguments and, for a role step's template and a program step's words, the names of the steps that stand before it in the file's order and of every step of its own cycle, itself included, and the values the commands among those steps print, a `scenario` step standing there giving every name and printed value its call leaves, and what the calling step could name at the place the step's scenario is called from, less the names and values the called scenario, or one it calls in turn, fills, a value that runs on through the run staying. The arguments are the declared arguments of the scenario that holds the step, and no caller's. The steps that answer a step stand after it, in the order the file gives them, so an answering step's template or words may name the step it answers, an `ESCALATION` answered included, and every step before it; the answering steps of a cycle's steps are steps of the cycle.

| Placeholder | Replaced by |
|---|---|
| `{project}` | The project's absolute path |
| A command's named value, such as `{task}` or `{phase}` | The value of that name the last command to print one printed, in the scenario, in its caller at the call, or in a scenario this one called once that call has ended, the last printed winning: `next-task` prints the task's address as `task` and `land` the number of the phase it finished as `phase`; where none has printed it, an empty value, as a step's name has |
| A step's name, such as `{brief}` | The path of the deposit the step of that name left in its last pass, in its scenario's last call where another scenario holds it, quoted as any value; where the step has left none, or a call emptied the name, an empty value, which reads `''` |
| `{team}` | The heads the settings' team names for the call, each as `repository: <path>, owner: <owner>, folder: <folder>`, joined by `; ` in the order the team lists them; empty where the call has no team |

Where an argument and a held name or value are one word, the argument of the scenario that holds the step is filled.

In a template every value but `{team}`'s is filled quoted for a POSIX shell, so a path with a space reaches a command of the message as one argument. In a program's words every value is filled as it is, and `{team}`, a role call's, is outside the set.

## Refusals

A scenario is refused at load, before any step, naming the file and the key, for:
- a file that is not one YAML document;
- an unknown key;
- a step with no executor key or with two;
- a key the step's executor does not read;
- a duplicate key;
- a value of the wrong type, nothing being converted;
- an `until` no step of its cycle can return, an answering step's outcomes not counted;
- an `until` that is `exhausted` or `ESCALATION`, the refusal naming the outcome and that an `on` answers it;
- an `on` that is no mapping or that holds itself through an alias, an outcome in it that its step does not return, the refusal naming the outcome, an outcome whose value is no list or is an empty one, and an answering step that is a cycle;
- an `arguments` entry outside its form;
- a step's `name` outside its form ([The file](#the-file));
- a step's `texts` that is no list, or an entry that is not one word;
- a role step's `keeps` outside `plan`, `plan-review`, `implement` and `review`;
- a `program` that is no list or an empty one, or an entry that is no string or an empty one;
- a step's `outcomes` that is no list or an empty one, an entry outside the form above, or an entry `ESCALATION` or `exhausted`;
- a placeholder in a program's word outside the set, checked as a template's is at each place the step is reached from;
- a cycle's `bound` that is not one word, a non-empty string with no whitespace;
- a `summary` that is no string, an empty one or more than one line, or a placeholder in it outside the set;
- a `scenario` step that holds a key but `arguments` and `on`, whose name resolves to no file, or comes back to a scenario it is inside, the refusal naming the chain; an `arguments` key the called scenario does not declare, a value that is no one path component, or an argument the step does not give and the caller does not declare, the refusal naming the step and the argument; a refusal inside a called file names that file;
- a `command` step naming a command outside [The commands](#the-commands);
- an `alert` step naming a kind outside the kinds [The file](#the-file) lists for it;
- a step whose kind declares an argument the scenario does not, the refusal naming the step.

A run is refused at its start, before any step, for:
- a scenario name that is not one path component, or that resolves to no file;
- a `project_dir` that is absent, the refusal naming the argument ([The command line](../command-line.md#how-a-malformed-call-is-refused));
- an `--arg` value outside its form;
- an undeclared argument, an argument given twice, or a declared one not given;
- a tree the run commits into whose lock another `run` holds, or that cannot be locked, one in no git repository among them, the refusal naming the tree ([Project lock](../launcher/reference.md#project-lock));
- a role a scenario of the run names that the scenario engine's settings do not hold, the refusal naming the role and the file ([Roles](settings.md#roles));
- a role in `teams` that no head plays, the refusal naming the call, the role and the file ([Teams](settings.md#teams));
- a bound the scenario engine's settings do not hold, the refusal naming the bound and the file ([Bounds](settings.md#bounds));
- a text whose name is not one path component or that no place holds, the refusal naming the step, the name and the places looked in, an entry other than a declared argument written `{name}` being a name as written;
- a template no place holds, or a placeholder outside the set, a name of a step that does not stand before the step or in its cycle, or that its caller could not name at the place its scenario is called from, among them, checked at each such place.

A head the start check refuses, a kept record whose recorded path names a step the scenario's file no longer holds, the halt naming the record and the step it could not find, or a record that cannot be read, the halt naming its file ([The run's record](#the-runs-record)), halts the run before any step ([A head](../shared-services/agent-runtime.md#a-head), [Where a run stands](scenario-engine.md#where-a-run-stands)).

A refusal prints its first line on standard error and ends the command with exit status 1.
