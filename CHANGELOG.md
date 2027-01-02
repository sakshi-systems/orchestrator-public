# Changelog

Every release of the orchestrator, newest first. Each entry has the same two parts. **What to do on upgrade** says what a release asks of whoever runs the orchestrator; it is always there, and says "Nothing" where a release asks nothing. **What changed** says what the release is.

Every step under "What to do on upgrade" is a list line that begins with one of three markers, exactly, saying where the step is made:
- `**machine**`: once on each machine, in the machine's base `~/.local/state/orchestrator/orchestrator.json` or in the install;
- `**project**`: in each project, in its `.ai-factory` or in whatever calls the orchestrator for it (a script, a skill, a habit);
- `**project, then machine**`: something that leaves a project's file and enters the machine's base.

The markers are fixed strings: the release's own check reads them, so an entry and that check change only together.

From v0.21.0 on a project records the version of the surface its files are written for, in `.ai-factory/orchestrator-surface`, one line. The install carries one such value of its own, the last release that asked something of a project, and every command that takes a project, `orchestrator adopt` aside, compares the two before anything else. Where the project's is older, the command refuses and points here: read from the entry after the project's value up to the install's, make the steps, then run `orchestrator adopt PROJECT`, which records the install's value. Where the project holds no file, a project that has run reads from the oldest entry up, and a new project that has never run only runs `orchestrator adopt PROJECT`. Where the project's is newer, the install is the one to move.

Each step says what to look for and what to make of it, so a step already made is found made and skipped. To cross several releases, read the entries from the one after yours up to the one you install, oldest first, and make their steps in that order.

## v6.0.0 — 2027-01-02

What you talked over with your builder now becomes a group of phases that is ready to be built, by one line. The new scenario `outline` has your team write the phases, ask whether today's code can take them, and write their docs, before any of them is cut into tasks. A ticket goes through the same scenario. So `decompose` no longer writes docs: it begins with the tasks.

**How far this was tried.** `outline` ran once from a talk to the docs, on a toy project of one Python file, with a Claude Sonnet session as the builder and nobody to read beside it. In under three minutes it made one phase and left out what the owner had put off. It found that the code was not ready, since a sum the phase needs was worked out inside the loop that prints, and wrote that move into the phase's note as its first task. It wrote the docs, and the phase's header names them. `decompose` then cut that phase into three tasks in a little over two minutes, the move first, and found no finer phase in it and no place for a skeleton. With the files of v5.0.0 beside the new ones, it was seen where a run stopped before the update would go on after it; the first step below rests on that. Not tried: a team that reads, a group of several phases, a preparation that becomes a phase of its own, and a ticket. No test suite was run.

**What to do on upgrade**

- **project** — Before you install, let every unfinished run of `decompose` or `ticket` end. One you do not want to finish is started once with `--from-start` when all these steps are done. A `decompose` that stopped while the tasks were being cut would otherwise go on with the step after that one, and nothing says that the cut was passed over.
- **project** — In each person's file in `.ai-factory/scenario-settings/`, name who reads the two new steps, beside the teams that stand there: `"deepen": ["architect"], "pages": ["razor", "architect"]`. Until now the docs were read by your team of `atom`, so copy that list into `pages`. `deepen` asks whether the code is ready; give it whoever knows the code's architecture. Each name has to stand in `roles` and be played by a head, or every run that reads the file is refused. Without these entries the builder reads both steps alone, and only the lines `Team of 'deepen': alone` and `Team of 'pages': alone` at the start of a run say so. If your builder works alone, there is nothing to add.
- **machine** — Install the new tag, when no run is going. If you skipped releases, do the steps of each one you skipped first, the oldest first and with this tag in place of theirs.
- **project** — Look in `.ai-factory/scenarios/` for files of your own. They run in place of ours. A `ticket.yaml` that makes the phases by one call of `atom` gets no docs at all now: have it call `outline` there. A `decompose.yaml` that still has the step `aif-docs` writes them a second time. A file of your own named `outline.yaml`, `deepen.yaml` or `pages.yaml` takes the place of the new one of that name.
- **project** — Look in `.ai-factory/scenarios/templates/` for a `write.md` of your own. It is the second call of the two new steps too. At `roadmap-outline-deep` ours asks for a list of the phases, and the docs are written by that list: take the last sentence of ours into yours.
- **project** — When the steps above are done, and in every project: run `orchestrator adopt PROJECT` and commit the file it writes. The surface is `6.0.0`, and until then every command that runs or reads the project's work is refused.
- **project** — Last, look at the phases that wait to be cut. One that was outlined before this update may have no docs, and `decompose` does not say so. Have them written first: `orchestrator-launch run atom PROJECT --arg step=aif-docs --arg roadmap=ROADMAP --arg target=phase-12`. For a phase that has waited long, run `outline` with the same `target` instead.

**What changed**

- **`outline` has three steps,** each drafted by your builder, read by your team, mended and committed: the phases; whether the code is ready for them; their docs. Start it in the background, since it calls the very head that starts it: `orchestrator-launch run outline PROJECT --arg roadmap=ROADMAP --arg target=voice-for-bots`. `target` is any short name for what you talked over, `issue-<N>` for a ticket, or `phase-<N>` for phases that stand already.
- **Somebody asks about the code before the phases are handed over.** Until now none of our scenarios did, so a phase could reach its cut while the code had no place for it. What has to be prepared is written into the phase's note and becomes its first task. Where nobody can tell in advance how the code will stand afterwards, it becomes a phase of its own in front.
- **That step has readers of its own,** under `deepen` in `teams`. It also runs alone, for a phase that has waited while the code went on: `orchestrator-launch run deepen PROJECT --arg step=roadmap-outline-deep --arg roadmap=ROADMAP --arg target=phase-12`.
- **The docs are written for the whole group at once,** and each phase's header names the page it is built by. They were written phase by phase, each just before its cut.
- **`ticket` calls `outline`** where it made the phases by one call of `atom`. Your builder is called six times there instead of twice, and six times instead of eight at each `decompose`.
- **The pages that tell of it:** [The outline scenario](docs/scenario-engine/outline-scenario.md) is new, and [The decompose scenario](docs/scenario-engine/decompose-scenario.md) and [The ticket scenario](docs/scenario-engine/ticket-scenario.md) follow.

## v5.0.0 — 2027-01-02

A run reaches a head through Sakshi alone. Where your settings say `"runtime": "head"`, that is now always the head that [Sakshi](packages/sakshi/README.md) holds by that folder: the run asks him about it before its first step and gives him every letter to it. Until now a run read the head's `address.json` and wrote to its session itself. A run whose settings name no head needs no Sakshi, and nothing changes for it but the surface.

**How far this was tried.** On one Mac, on a toy project, beside a second Sakshi with one head on Claude and one on Codex: a run called both while neither was loaded and had their answers, and it refused to start with a head he did not hold. On a scratch project each refusal below was seen as it is written here. Not tried: a head on Hermes, Linux, and the update of an install in use. No test suite was run.

**What to do on upgrade**

- **machine** — Let every run end first. If any settings file of yours names a head, update Sakshi to `sakshi-v0.11.0` and restart him, as [his entry](CHANGELOG-sakshi.md) has it, and only then install this tag. An older Sakshi cannot answer what a run asks him now: the run stops before its first step with `invalid choice: 'held'`, or with `invalid-request` where he was updated and not restarted. If you skipped releases, do the steps of each one you skipped first, the oldest first and with this tag in place of theirs.
- **project** — Search `.ai-factory/scenario-settings/` and `.ai-factory/run-settings/` for `"runtime": "head"`. For each one call `sakshi held <repository>/.ai-factory/architects/<owner>/<folder>`, with the three values from the settings. It prints the head's runtime where Sakshi holds it. Where it prints `head-not-listed`, either have him hold it, by `sakshi hold`, or give the role to another player. A head that `teams` names and that is not held is taken out of the team, or held. One that is left stops every run that may call it.
- **project** — Last, and in every project, one with no head included: run `orchestrator adopt PROJECT` and commit the file it writes. The surface is `5.0.0`, and until then every command that runs or reads the project's work is refused.

**What changed**

- **Both engines ask before anything runs.** `orchestrator run` asks about the heads of every role and every team it may call, `orchestrator implement` about those of its roles. A head he does not hold, a Sakshi that is not running and a `sakshi` that is not on the `PATH` each stop the run there. A head that is on his list and cannot be loaded passes this and stops the run when it is first called. The message ends with a `sakshi hold` line in each of these cases, also where the reason above it is another one, so read the reason first.
- **A head need not be awake.** Sakshi loads it for the letter.
- **A letter waits until the turn Sakshi gave the head has ended.** It does not reach a head in the middle of its work, as it could before on Claude. So a head that starts a run which will call it starts it with `orchestrator-launch` and ends its turn. If it waits in that turn for the run, each waits for the other.
- **The run waits for that with no limit of time,** where a send had 30 seconds. The first Ctrl+C leaves the letter on its way, as it leaves a role at work. The second ends the run and takes nothing back: the head still gets the letter, and a run started again sends it once more.
- **The small Claude call that carried a letter is gone,** and with it the letters it lost or reworded. It also told the run how much of your Claude limits was spent. So if you log in to Claude by a long-lived token, a run that calls heads alone no longer learns what they spend there, and no threshold stops it for that.
- **What `address.json` says no longer matters to a run,** its `permission-mode` included. A new head that nobody has typed to yet is no longer refused for having none.
- **A head on Hermes can play a role.** It was refused before. It counts toward no usage threshold.

## v4.0.0 — 2027-01-01

There is one kind of roadmap now: `.ai-factory/roadmaps/<slug>.md`, one file for each person or team. `.ai-factory/ROADMAP.md` is no longer read by any command, and the test mode is gone with its roadmap. Every project has to be moved once, and until then every command that works on it is refused.

`<slug>` is the part of your git `user.email` before the `@`, in lower case, with every run of other signs than letters and digits made one hyphen: `john.doe@example.com` gives `john-doe`. A project whose roadmap already lies in `roadmaps/` needs only the steps that speak of tests, of files of your own and of `adopt`.

**How far this was tried.** On one Mac, with Claude, on a toy project: `orchestrator implement` with no roadmap named ran the person's own and landed a task, `orchestrator run implement` planned, built, reviewed and closed a phase, and every plan, review and disposition lay under the roadmap's name. A roadmap was moved after its phases had closed, and `prune` named the commits that closed them and not the move. The old name, the old `roadmap_path`, a project not yet moved, a scenario file of the old form and a run with no git identity were each refused in words that say what is wrong. Dispositions were seen to be lost by a move, as the steps below say. Not tried: a roadmap joined into another, Codex, and the launcher. No test suite was run.

**What to do on upgrade**

- **project** — Before you install, let every run end, and finish every task that was stopped in the middle, a run of the scenario `test` included. A stopped task is not found under the new name: it would be planned and paid for again, with no word about it. If the closure of a phase was stopped, finish that too, since an answer to `dispose` written for the old version is refused.
- **project** — Still on the version you have, take the finished phases out of the old `ROADMAP.md`, where it has any and your `scenario-settings` name a `builder`. If you hold retrospectives, run `orchestrator run retrospective PROJECT`, which ends with the prune. Otherwise run `orchestrator run prune PROJECT` (since `v1.3.0`). Know what a prune takes: the finished phases of every roadmap in the project, the chronicle's entries and all but the latest snapshot of each head, and no later retrospective reads them. Without this step the reviews' remarks you have already dealt with count as open again after the move, and nothing says so. For a phase half done that is so in any case: deal with them once more when it closes.
- **machine** — Then install the new tag, when no run is going. If you skipped releases, do the steps of each one you skipped first, the oldest first and with this tag in place of theirs.
- **project** — Move the roadmap: `mkdir -p .ai-factory/roadmaps`, then `git -C .ai-factory mv ROADMAP.md roadmaps/<slug>.md`, and commit this by itself. Then make `> Owner: <your email or your team>` its first line, in a commit of its own. A later prune finds the commit that closed a phase through such a move, but not where a short roadmap was moved and changed in one commit: git then sees a new file.
- **project** — Where `roadmaps/<slug>.md` is there already, join the old file into it instead. Give the joined phases the next free numbers, and their tasks with them: above the highest phase in the file and above the larger `> Highest pruned phase` of the two. Keep one such line, with the larger number. Leave the paths after `Spec:` and `Phase note:` as they are. A task's plan and reviews carry its number in their names, so where a task that has run gets a new one, rename its files with it: `01-2-1-add-export.md` of task 2.1 becomes `01-5-1-add-export.md` for 5.1. Otherwise they are not found. Join no finished phase: a prune would take the commit of the join for the one that closed it, so prune the old file first.
- **project** — Move the files that lie directly in `.ai-factory/plans/`, `plan-reviews/` and `reviews/` into a folder `<slug>/` in each, and look first that none lies over another. Delete the files that lie directly in `dispositions/`; they are of no use under the new name.
- **project** — Delete `ROADMAP_TESTS.md`, the roadmaps that end in `-tests` and the folder `test-runs/`, once nothing in them is still wanted. A test you want is an ordinary task of your roadmap. If you keep a roadmap whose name ends in `-tests`, its plans and reviews now lie under its whole name, `alice-tests/` and no longer `alice/`: move them.
- **project** — Search the project for `ROADMAP` and put right what names the old file: `roadmap_path` in `.ai-factory/run-settings/`, your `CLAUDE.md` and docs, scripts that pass `--arg roadmap=ROADMAP` or `--roadmap ROADMAP`, and your own files in `.ai-factory/scenarios/`. A `draft.md`, `planner.md` or `ticket-pull-request.md` of your own in `templates/` runs in place of ours and would still send an agent to the old file.
- **project** — If several people run one roadmap by `orchestrator implement`, each names it in their own `.ai-factory/run-settings/<slug>.json`: `"roadmap_path": "roadmaps/team.md"`. Whoever names none now runs their own.
- **project** — Look in `.ai-factory/scenarios/` for a `task.yaml` or a `planning.yaml` of your own: take the argument `planner` out of it, and write `texts: [planner]` where it says `texts: ["{planner}"]`. Mend a scenario of your own that calls `test-task`, `test-build` or `run-test-command`, or that names a text by an argument. Each of these is refused when a run starts.
- **project** — Last, and in every project: run `orchestrator adopt PROJECT` and commit the file it writes. The surface is `4.0.0`. `adopt` does not look whether the roadmap was moved.
- **machine** — If you use Sakshi for tickets, look at `tickets` in his `sakshi.json`: an entry with `"roadmap": "ROADMAP"` takes the slug instead. Then restart him by `sakshi setup --restart` in a terminal.

**What changed**

- **A roadmap's name is its slug, and no name is special.** `ROADMAP` given as a name looks for `roadmaps/ROADMAP.md` and is refused as any file that is not there.
- **`orchestrator implement` runs your own roadmap** where your settings name none; it was `ROADMAP.md`. So it always needs a git `user.email` or `user.name`, also in a project with no settings.
- **A roadmap's plans, reviews and dispositions always lie in a folder of its name.** Files that lie directly in `plans/`, `plan-reviews/`, `reviews/` or `dispositions/` are read by nothing.
- **Gone with the test mode:** the command `orchestrator test`, also from `orchestrator-launch`; the scenarios `test`, `test-task` and `test-build`; the step command `run-test-command`; and the signal `TEST_PASS`. A run checks its work by a review, and your tests are run by your CI.
- **A step's `texts` holds names alone.** An entry can no longer be a declared argument in braces.
- **The answers of `show`, `rollback`, `sweep`, `dispose` and `closed` are at version 5.** What reads them, and what writes for `dispose`, has to say 5.
- **`prune` follows a roadmap that was moved** within its repository to the commit that closed a phase.

## v3.2.0 — 2026-12-31

The text of a retrospective now holds every head's view, and each head says whether its own is whole before anything is removed. In v3.1.0 the builder was asked only to bring the readings together, and what came of it could be a short summary, with the readings themselves kept nowhere.

**How far this was tried.** On one Mac, with four live Claude heads on a toy project, from four real readings of a larger one, 6355 words together. The text came to 6088, with every head's part in it and what several had said told once. The look found one count and one proposal told otherwise than their head had meant, and one verdict and one lesson cut too far; all were mended before the prune. Not tried: a team with a hand, a head on Codex, and a run stopped at the look. No test suite was run.

**What to do on upgrade**

- **machine** — Before you install, let every unfinished `retrospective` end. If one was stopped after its text was written and you have updated already, it halts and names its record. Then run `orchestrator run prune PROJECT`, which does what was left, and start the next retrospective of that project once with `--from-start`. Do not use `--from-start` in place of that `prune`: it would make a second retrospective beside the text that stands.
- **machine** — Install the new tag, when no run is going. If you skipped releases, do the steps of each one you skipped first, the oldest first and with this tag in place of theirs.

**What changed**

- **The builder joins the readings and says each thing once.** What more than one head says stands first and whole, with whose it is, every reason, number and example any of them gave, and where they differ. Then each head's own part holds what that head alone says, in its own words and not shortened. It is still no summary: the text is shorter than the readings together only by what they repeat, and much longer than one of v3.1.0. The builder is asked to cut repetition boldly, because each head looks at the text after him.
- **Each head looks at the text once, before the prune.** It gets the whole text with its own reading beside it, and is asked whether anything important is missing or told otherwise than it meant. The builder puts in what it names. This is one more call of the builder, by the new template `retro-look.md`. A head that works alone lays its own reading beside the text.
- **A head's reading says again what it takes along,** and that stands in the text as part of its view. There is still no file for the heads' memory.
- **A run that was stopped while the text was being written** may go on with the old request, and its text may still be a summary. The look comes after it and can catch what is missing.
- **If you have a `retrospective.yaml` of your own** in `.ai-factory/scenarios/`, it goes on without the look. A `retro-text.md` or a `retro-reading.md` of your own in `.ai-factory/scenarios/templates/` goes on asking what it asked. Compare them with ours.
- **A text made by v3.1.0 may be such a summary.** Its readings lay outside the repository, often in a temporary folder, which a restart of the machine may empty. If they are still there, have your builder join them into the text by hand, and have each head look at the result. The readings of retrospectives before v3.1.0 are in the git history of the project's memory.

## v3.1.0 — 2026-12-30

A retrospective now leaves one text and its numbers. Until now it also left a file for each head that read and one more for what the heads had learned, and nothing took them away again.

**How far this was tried.** On one Mac, with four live Claude heads on a toy project, a retrospective was stopped after the readings and started again. No head was asked twice, the text was made from the readings, and after the prune the three files stood there and nothing else. Not tried: a team with a hand, a head on Codex, and a project with letters of its own. No test suite was run.

**What to do on upgrade**

- **machine** — Before you install, let every unfinished `retrospective` end. One that stands between the readings and the text is otherwise not stopped by the update: it goes on, and its text is written without the readings. If you do not want to finish it first, start it once with `--from-start` after the update.
- **machine** — Install the new tag, when no run is going. If you skipped releases, do the steps of each one you skipped first, the oldest first and with this tag in place of theirs.

**What changed**

- **The outcome is these files:** the text, `NNNN-code.json` and, where there was prose to measure, `NNNN-prose.json`, in `.ai-factory/retrospectives/<user-slug>/`.
- **A head's reading is a letter to the builder,** a file outside every repository. It serves to make the text and never enters the project's memory or its git history. The builder brings the readings together with his hand, if he has one.
- **The text tells of the team too:** how the project has changed over the stretch, and how the team that thinks it up and builds it has.
- **There is no `NNNN-heads-memory.md` any more.** What a head takes along goes into its own buffer, and its snapshots are its memory.
- **If you have a `retro-reading.md` or a `retro-text.md` of your own** in `.ai-factory/scenarios/templates/`, it still runs in place of ours. Compare both with ours: your `retro-reading.md` goes on leaving the readings in the memory, and your `retro-text.md` looks for them there, where ours no longer puts them.
- **If you have a `retrospective.yaml` of your own** that calls our `retro-text.md`, give its first call of the builder `name: readings`, as ours has. Without it the run refuses to start and names what is missing.
- **What earlier retrospectives left stays where it is.** You can remove the files `NNNN-reading-<name>.md` and `NNNN-heads-memory.md` by hand; nothing of ours reads them.

## v3.0.0 — 2026-12-30

Who reads with your builder is now your project's setting, in planning and in a retrospective. `atom`, `decompose`, `ticket` and `retrospective` name the builder alone, so a project with no razor or no architect can run them, and so can a head that works a project by itself. Until now four heads were written into our files, and a project that lacked one was refused.

**How far this was tried.** Live on macOS, with four heads on Claude that Sakshi held: `atom` for a step with nothing to write, where the readers read all the same; `atom` by one head alone; and a retrospective by a builder with a razor, an architect and a refactorer, stopped once the builder had read, started again and taken through to the prune, with nobody asked twice. With answers written by a stand-in for the heads: `decompose` and `retrospective` for a project with no razor, for one head alone, and for a project led by heads of another repository. Not tried: a real ticket, and heads on Codex.

**What to do on upgrade**

- **project** — Before you install, let every unfinished run of `decompose`, `ticket` or `retrospective` end. One you do not want to finish is started once with `--from-start` after the update. A `decompose` stopped in the middle can otherwise go on at the wrong step with no sign.
- **machine** — Then install the new tag, when no run is going.
- **project** — In each person's file in `.ai-factory/scenario-settings/`, name who reads: `"teams": {"atom": ["razor", "architect"], "retrospective": ["razor", "architect", "refactorer"]}`, beside the teams that stand there. Write only roles you have; each has to stand in `roles` and be played by a head. Without an entry your builder reads alone, and only the line `Team of 'atom': alone` at the start of a run says so. A head that works alone needs no entry.
- **project** — Look in `.ai-factory/scenarios/` for files of your own that lean on what is gone. The scenario `retro-heads` is no longer shipped: take a file of that name out, and mend a `retrospective.yaml` that calls it. The templates `brief.md`, `reading.md` and `reconcile.md` are no longer shipped either: an `atom.yaml` of your own that names them is refused unless you have them too.
- **project** — Look in `.ai-factory/scenarios/templates/` for a `write.md`, a `draft.md`, a `retro-reading.md` or a `retro-text.md` of your own. It runs in place of ours, and what ours ask for has changed: compare them.
- **project** — If you call `decompose` for a phase nobody has outlined, or for a ticket by itself, run the outline first: `orchestrator run atom PROJECT --arg step=roadmap-outline --arg roadmap=ROADMAP --arg target=phase-12`. `decompose` begins with the docs now. `ticket` does this by itself.
- **project** — Last, and in every project: run `orchestrator adopt PROJECT` and commit the file it writes. The surface is `3.0.0`, and until then every command that works on the project is refused.

**What changed**

- **A step of planning is drafted first and read after.** In the first call the builder writes the step where it will stand, with his hand if he has one. In the second his team reads that draft, all at once and each by its own role, and he mends it and commits. Where there is nothing to write, the team reads why, so no head decides that alone. Before, two heads were asked one question before anything was written.
- **`atom` makes an outline too,** of a phase, of a ticket or of what you and your builder have talked over: `target` may be any short name.
- **`decompose` takes a phase that stands** and brings it from its docs to its tasks and their skeleton. `ticket` makes the ticket's phases first, by one call of `atom`, and then goes on as before.
- **At a retrospective the builder reads first,** writes his reading down, and only then calls the others. Each head's file is named as `teams` names the head. If the run is stopped, whoever has written his reading is not asked again.
- **A ticket that asks for what is there already** is told so only if it has no phase of its own open or waiting for its pull request.
- **The builder has to be a head** wherever he has a team to call. A session of the run's own cannot wait for others.

## v2.0.1 — 2026-12-30

An alert of a scenario run is easier to read on a phone: the scenario with its arguments stands on one line, and the time with what came of the run on the next. Until now both stood on one line, which wrapped.

**How far this was tried.** The text was looked at as the code makes it. No alert has been sent by this release yet.

**What to do on upgrade**

A project has no step to make, and the surface stays `2.0.0`.

- **machine** — Move the install when no run is going. A stopped run goes on under the new one from where it stands.
- **machine** — If a program of yours reads these alerts, the time is no longer on the line of the scenario.

**What changed**

```text
Finished: shop
implement, roadmap=alice
Ran for 17m 16s · 3 tasks done
```

- **Every alert of `orchestrator run` that names no task** has this form. One that names a task had the time on a line of its own already.
- **The alerts of `orchestrator implement` and `orchestrator test`** say what they said.

[Alert text](docs/scenario-engine/reference.md#alert-text) has every form.

## v2.0.0 — 2026-12-29

A project can now run scenarios about its own matter. A step of a scenario can start a program of the project's and go on by what the program answers. And an alert says which run it speaks of, so runs of scenarios that know no tasks can be told apart. A scenario also says itself which words its roles may answer with. Until now the engine knew four, and two of them were about plans and reviews.

**How far this was tried.** Live on macOS, in a small made-up project with scenarios of its own, twice over: a program that fails, one that is not there and one that answers with a word its step does not declare, a stop, a force quit, restarts with the count going on, and the refusals of a wrong file. The words of a role were tried with answers written by hand: each declared word, two in one answer, a word inside a sentence, an escalation, and the next start after each. `implement` was taken through one task that way, with a plan and a review sent back once, and `atom` with something to write and with nothing. One real Claude agent was then asked, forgot its word, and was asked anew at the next start. The alerts were read where they are handed to be sent. Not tried live: `ticket` over several phases, and a rollback. No project has worked by such a scenario yet.

**What to do on upgrade**

Every project has a step to make, since the surface rises to `2.0.0`: until a project has recorded it, every command that takes the project refuses, and a stopped run does not go on. A project with no scenarios of its own has only the last step.

- **machine** — Move the install when no run is going. A stopped run goes on under the new one from where it stands, once its project has made the steps below, and counts its tasks from there.
- **project** — If the project has scenarios of its own in `.ai-factory/scenarios/`, find each `role` step whose answer ends in `PLAN_REVIEW_PASS` or `REVIEW_PASS`: its template or its texts ask for the word. Declare the word on the step, and `done` beside it for the answer that does not say it: `outcomes: [REVIEW_PASS, done]`. Do not wait for a refusal to find these steps. A file that has the word in `until` or `on` is refused until the step declares it. But a step whose `on` names `done` alone is not refused, and takes a pass for `done` in silence. A copy of our `atom.yaml` is such a file: its `reconcile.md` step needs `outcomes: [PLAN_REVIEW_PASS, done]`, or the write is called also where there is nothing to write.
- **project** — Rename an argument or a step of your scenarios that is called `tasks`: commands print that name now, and such a file is refused.
- **project** — If you want the count of tasks in the alerts of a scenario of your own, add `summary: "{tasks} tasks done"` at its top. Only the line of the scenario you start is said, so this goes for your copy of `implement.yaml` and for a scenario of yours that calls ours. Without it the alert ends at the time.
- **project** — Last, and in every project: run `orchestrator adopt PROJECT` and commit the file it writes.

**What changed**

*A program as a step*

```yaml
- program: [slicer, next-slice, "{source}"]
  outcomes: [found, no-more]
  name: slice
```

- **The step names the program and its arguments as a list,** one word for each. A first word with a `/` is a file, looked for from the project's folder; one without is a command installed on the machine. The words can hold what a role's template can: the scenario's arguments, the values commands print and the paths of what earlier steps left. No shell reads them, so nothing needs quoting. A lowercase word in braces is always such a placeholder: where a program needs one of its own, as `awk` does, put the call into a script.
- **The program answers by the last line it prints,** with one of the `outcomes` the step declares, and `until` and `on` go by that. A step that declares none ends `done`. What the program printed is kept, and a later step reaches it by the step's `name`.
- **The run halts where a program fails:** where it cannot be started, exits with a status other than 0, or answers with no outcome the step declares. The alert names the program. What it printed stands in the run's output and not in the alert. The next start goes on from that step and starts the program again, so a repeat must do no harm. There is no limit of time.
- **A first Ctrl+C lets the program finish,** and a second ends it.
- **The program runs with your rights and the run's environment,** as the agents of a run do. What it changes in the project is committed by nobody but your scenario.

[A program](docs/scenario-engine/scenario-engine.md#a-program) and [its reference](docs/scenario-engine/reference.md#program-steps) have the whole of it.

*What an alert says*

```text
Finished: shop
retrospective · Ran for 41m 10s

Halted: shop
The program 'slicer' exited with status 3
reverse, source=billing · Ran for 12m 3s

Completed: shop
alice 241.1
Ran for 16m 33s · 1 tasks done
```

- **Every alert of `orchestrator run` names the scenario you started and its arguments.** An alert that names a task names its roadmap instead.
- **What came of the run is the scenario's to say,** in one line at the top of its file, `summary`. `implement`, `test` and `ticket` declare `summary: "{tasks} tasks done"`. `retrospective` and `prune` declare none, so they no longer report "0 tasks done".
- **The count is the whole run's.** It goes on after a stop and a restart, where it used to begin again. The time is still that of the last start, so after a restart you may read `Ran for 3m 2s · 7 tasks done`.
- **The alerts of `orchestrator implement` and `orchestrator test`** say what they said.

*The words a role answers with*

```yaml
- role: architect
  template: study.md
  outcomes: [CONSENSUS, DISAGREEMENT, INSUFFICIENT_DATA]
```

- **A `role` step declares its words** by the same key as a program's step, and `until` and `on` go by them. The template tells the role which words it has.
- **An answer that says none of them** ends the step `done` where `done` is declared, which is how a review with findings ends. Where it is not, the run halts and keeps nothing of the answer, and the next start asks the role anew. The answer stands in the run's output.
- **`ESCALATION` needs no declaring:** any role may answer it at any step.
- **A step that declares nothing** ends `done`, whatever words the answer holds, `ESCALATION` aside.
- **Our own reviews** pass by the same words as before, and are as strict.

[Role answers](docs/scenario-engine/reference.md#role-answers) has the whole of it.

## v1.3.1 — 2026-12-27

A head that plays a role in a run may now use its hand. It writes to the hand or to another head, ends its turn, and goes on when the answer comes; the run waits for it as before. Until now a head was handed a text written for a session that ends with its turn, which told it that nothing would wake it again.

**How far this was tried.** The text the other players get was compared before and after and is the same, letter for letter. No run with a head has been made on this release yet.

**What to do on upgrade**

A project has no step to make, and the surface stays `1.0.0`.

- **machine** — Move the install when no run is going. A stopped run goes on under the new one. If it had already written its message to a head, that one message still carries the old text.
- **machine** — If you want [Sakshi](packages/sakshi/README.md) to give your heads a hand, take this release first, and then his `sakshi-v0.8.0`.

**What changed**

- **A head is no longer handed the shared execution instructions.** It still gets the role's own instructions, how to escalate, the assignment and how to answer. An answer is owed in every case, as before.
- **Claude, Codex and Hermes as players** get what they got.

## v1.3.0 — 2026-12-26

A project's memory can now be read, distilled and cleaned by the team that made it. The scenario `retrospective` has each head read what is finished, writes down what the project has become, and then clears away what was read. The clearing is a scenario of its own, `prune`, and can be run alone.

**How far this was tried.** The retrospective ran whole on a small made-up project with two people's roadmaps, every role played by Claude Sonnet, in about seven minutes, and the prune alone on another copy of it. In both, only what was finished went, and the last row of the table opened the roadmap as it had been. No real project's memory has been read or pruned by it yet: look at what your first one does.

**What to do on upgrade**

A project has no step to make, and the surface stays `1.0.0`: until you start one of the two new scenarios, nothing in a project changes. Before you start one, read "Before the first retrospective or prune of a project" below. A file of yours in `.ai-factory/scenarios/` named `retrospective.yaml`, `retro-heads.yaml` or `prune.yaml` runs in place of ours.

- **machine** — Move the install when no run is going. A stopped run goes on under the new one from where it stands.
- **machine** — Before you start `retrospective` or `prune`, install [our skills](https://github.com/sakshi-systems/skills-public) v0.17.0 or newer for every runtime that plays a role in them. Nothing checks that the skills are there: without them the run goes on, and the role answers without them.
- **machine** — If you prune by the skill `/roadmap-prune` today, start `orchestrator-launch run prune PROJECT` instead once you have those skills. From v0.17.0 on the skill only says what is a feature and what it is called, and removes nothing.
- **machine** — For `retrospective`, install the tools that measure the code and the docs. Use this line for every later update too, since an update without `measures` takes them away again:

  ```bash
  uv tool install --force 'orchestrator[measures] @ git+https://github.com/sakshi-systems/orchestrator-public@v1.3.0'
  npm install --global jscpd@5.4.3
  ```

  Where one is missing the run halts after the heads have read. Install it and start the retrospective again by the same line: it goes on from there, and the readings are kept.

**What changed**

*The scenarios*

- **`retrospective`:** `orchestrator-launch run retrospective /path/to/project`. Each head reads alone, by its own question, and writes its reading before it sees another's. Only then are the code and the pages under `docs/` measured, from the last prune to today, so that no number sways a reading. A prune is known by its commit in the memory, named `Roadmap prune`; where there is none, the measures begin at the project's first commit. The builder makes one text of it all, with the heads' own memory in a file beside it, and the prune follows. Everything it writes lies in `.ai-factory/retrospectives/<your-slug>/`. It asks you nothing; you get the alert `done`. [Its page](docs/scenario-engine/retrospective-scenario.md) has the whole of it.
- **`prune`:** the builder says which finished phases are features and what each is called, and which handoffs and notes have done their work. A command does the rest: it removes what is closed, writes the commit of each feature into the table and commits. No open remark of a review holds a prune back any more; whoever reads for the retrospective sees them. [Its page](docs/scenario-engine/prune-scenario.md) says what stays.
- **What was removed can be found again.** The table's last row, `Roadmap drop history`, names for each prune the commit made just before anything was removed.
- **Three commands for scenarios of your own,** `start-retrospective`, `measure` and `prune`. The first gives the value `retro`, so a step or an argument of yours can no longer have that name.

*Before the first retrospective or prune of a project*

- **Name the roles** in your scenario settings. `prune` needs `builder`; where you have no head for it, a model can play it. `retrospective` needs `builder`, `razor`, `architect` and `refactorer`, and is refused at its start without one of them. If your team is another one, put a `retro-heads.yaml` of your own into `.ai-factory/scenarios/`.
- **Keep `.ai-factory` in git, and commit it before you start `prune` alone.** The command commits the memory just before it removes anything. The handoffs and notes the builder removes go a step earlier, so those are found in the commit before. In a memory that git ignores the command removes nothing, but the handoffs and notes the builder removes are gone for good.
- **Know what goes.** The memory is pruned whole, every person's roadmap in it: each phase whose tasks are all done with its note, its specs and what its runs left, the rescue reports of phases that are gone, the entries of the chronicle, and every head's snapshots but the latest. The first prune of an old project can remove a great deal. It asks nobody first, commits and pushes.
- **One person prunes, on the development branch and after the merges,** since the features table and everybody's roadmaps are written in one commit.
- **Let everybody push first.** A team that works on the same memory from another clone should have no run going, since the lock guards one clone.
- **The features table moves by itself.** The first prune takes it out of `ARCHITECTURE.md` into `.ai-factory/FEATURES.md` and leaves a link. If a script of yours reads the table, point it there.

*The command line*

- **`orchestrator closed --project-dir DIR`** lists the finished phases of every roadmap and how many lines they take.
- **`orchestrator measure-code` and `orchestrator measure-prose`** measure a repository at two commits and say what changed: the size and complexity of files and functions, copied code, and how the docs read. They give facts and no verdict, touch no working tree, and work in a repository that has no `.ai-factory` too. The rules of style know English alone, so a page in Cyrillic gets its other numbers and none from them.

## v1.2.1 — 2026-12-26

A head's question in a GitHub issue now names whom to mention also where the heads work on GitHub as a GitHub App, and always ends with the same line.

**What to do on upgrade**

No project has a step to make, and the surface stays `1.0.0`. If your project has a file of its own in `.ai-factory/scenarios/templates/` under the name `closure.md`, `reconcile.md`, `rescue.md`, `ticket-branch.md` or `ticket-pull-request.md`, it is used in place of ours and stays as it was: compare it with the shipped one before you run `ticket` under an App.

- **machine** — If [Sakshi](packages/sakshi/README.md) is to go by a GitHub App (`sakshi-v0.4.0`), take this release first. The heads of v1.2.0 are told only to ask `gh` for their login, and GitHub refuses the usual call for it to an App.
- **machine** — Move the install when no run is going. A stopped run goes on under the new one from where it stands.

**What changed**

- **A question ends with one fixed line:** `Answer in this ticket and mention @<name> in the answer: without the mention nothing goes on.` Until now each head worded this itself, and in one of our runs the person was not told clearly enough how to go on.
- **The name is asked in a way an account and an App both answer.** For an account nothing else changes.

## v1.2.0 — 2026-12-26

Two new scenarios carry work from its first idea to code. `decompose` has your team make one phase of the roadmap ready for a run. `ticket` takes a GitHub issue and goes the whole way: a branch, its phases decomposed and built one after another, and a pull request that you read and merge.

**How far this was tried.** With Claude Opus sessions as the builder, the razor and the architect, and never with long-lived heads. `decompose` went once from end to end over a real phase of a project of ours, in about 40 minutes. `ticket` took five issues of a toy project to their pull requests, in 14 to 32 minutes of work each. Two of them stopped at a question and went on after the answer, and one went on after its run was killed.

**What to do on upgrade**

A project that runs `implement` and `test` has no step to make, and the surface stays `1.0.0`. The one exception is a project that calls the scenario `atom` or has files of its own in its place: read "If you have files of your own for `atom`" below. A project that has not recorded `1.0.0` yet makes the steps of the entries below first.

- **machine** — Let every run that is going end, then move the install. A run of an older install holds no lock, so the new one does not see it and could work in the same tree. A stopped run of `atom` cannot go on under the new install, since `atom` now takes two more arguments: finish it before, or start it anew. Any other stopped run goes on from where it stands.
- **machine** — Install [our skills](https://github.com/sakshi-systems/skills-public) v0.16.0 or newer before you start `decompose`, `ticket` or `atom`, for every runtime that plays a role in them. The calls now name each step's skill and no longer carry its text. Nothing checks that the skill is there: without it the run goes on, and the role answers without it.
- **machine** — Look at every script or service that starts two `orchestrator run` in one tree, also with two different roadmaps or scenarios. The second is now refused: `orchestrator run` ends with status `1`, `orchestrator-launch` with `3`. The same holds for two projects whose memories lie in one repository.
- **machine** — If a script reads `outcome` in `completion.json`, teach it a third value, `ESCALATION`: a scenario run ended at a question for the owner. It was `FAIL` until now.
- **machine** — If you start `orchestrator run` in a folder that is no git repository, make it one first. It is refused otherwise.
- **machine** — If you give `--evidence-root` or `--completion-file`, for `implement` and `test` too, look where it points. A path inside the folder that `.ai-factory` leads to is now refused, also where that folder lies in another repository.

**What changed**

*The scenarios*

- **`decompose` makes one phase ready.** Start it in the background, since it calls the very head that starts it: `orchestrator-launch run decompose /path/to/project --arg roadmap=ROADMAP --arg target=phase-12`. It asks five things, each once: whether the phase is one capability, what its docs say, what its tasks are, whether the written tasks show that it is really several finer phases, and whether it needs a skeleton. In each step the builder states the question, the razor and the architect read it apart, and only then is anything written. A phase that is split off waits without tasks until its own turn: tasks already written for it are deleted with their spec files, and what it rests on stays in its note. [Its page](docs/scenario-engine/decompose-scenario.md) has the whole of it.
- **`ticket` takes an issue to a pull request.** `orchestrator-launch run ticket /path/to/project --arg roadmap=ROADMAP --arg target=issue-45`. Nobody merges but you. Where a choice is yours, the head writes the question into the issue and the run ends as an escalation; answer there, and start the same line again. It needs `gh`, signed in where the heads work, and a clone nobody else works in, since it moves the checkout. The heads read every comment in the issue, a stranger's too, and only what they are told keeps them from following one, so weigh it before you use it in a public repository. Give a project one ticket at a time: a ticket that waits for your answer still has its work in the checkout, and nothing refuses a second one then. [Its page](docs/scenario-engine/ticket-scenario.md) has its limits. [Sakshi](packages/sakshi/README.md) can start it for you, at a mention in the issue.
- **Both need `builder`, `razor` and `architect`** among the `roles` of your scenario settings, and are refused at their start without them. `ticket` stops after 10 phases; the number is the new bound `phases`.
- **They commit what you left uncommitted,** and so does `atom` when run alone, which it did not do before. Each step begins with the builder committing all that stands in the project and in its memory. Put away what you do not want committed before you start one.
- **They may change phases you did not name.** The outline reads the whole roadmap and takes out what contradicts the direction. Nobody is asked first. The change is in a commit, so look at the roadmap's diff after a run.
- **`atom` takes `roadmap` and `target` beside `step`,** and a call without them is refused. It may also end with nothing written, where what stands already answers the step's question.
- **A closure and a rescue name their skill,** `architect-role-builder` and `task-rescue`. At a closure the builder now commits and pushes a repair it makes outside the project's memory; until now such a repair could stay uncommitted.
- **A new command for your own scenarios, `next-phase`,** says whether a phase above the first `---STOP---` still waits.

*If you have files of your own for `atom`*

- **Texts are no longer read.** The shipped `atom` used to lay the step's skill and `roadmap-engine` into the builder's calls, and a file of yours in `.ai-factory/scenarios/texts/` went in place of ours. It lays none now, and nothing tells you that yours is passed over. To keep it, put an `atom.yaml` of your own into `.ai-factory/scenarios/`, a copy of the shipped one, and name your texts under `texts` in its steps.
- **An older `atom.yaml` of yours** that uses the shipped templates is refused at its start, since they name `target`. Declare `arguments: [step, roadmap, target]`.
- **Older templates of yours** go on in place of ours, and nothing refuses them. An older `brief.md` does not tell the builder which phase to work on. An older `reconcile.md`, `rescue.md` or `closure.md` does not tell a ticket that a question waits in it. Compare each with the shipped one before you run `decompose` or `ticket`.

*Runs and the launcher*

- **A run holds its tree.** `orchestrator run` locks each repository it commits into, the project's and its memory's, until it ends, and a crash frees the lock too. `orchestrator implement` and `orchestrator test` take no lock and are not stopped by one, so do not start them beside a run: they commit everything in the tree with each task.
- **You can ask how a run stands.** `orchestrator-launch status UUID` prints one word: `UNKNOWN`, `RUNNING`, `SUCCESS`, `ESCALATION` or `FAIL`. Give the id yourself with `orchestrator-launch run … --invocation-id UUID`. The same id never starts a second run, so a program that writes the id down first can ask after a crash whether its start came about. Do not clear the evidence of a run whose starter has yet to ask.
- **`--from-start` drops the old record at once,** before the settings, the roadmap or a head can refuse the run. If the start is then refused, the older run can no longer be gone on with.

## v1.1.0 — 2026-12-24

Sakshi has left the orchestrator: he is a product of his own in this repository, with his own install, version and [changelog](CHANGELOG-sakshi.md). A run now writes its log while it works, and learns how much of Claude's limit is spent from its own turns.

**What to do on upgrade**

No project has a step to make, and the surface stays `1.0.0`. A project that has not recorded `1.0.0` yet makes the steps of the entries below first.

- **machine** — Let every run that is going end, then move the install. A run that stopped earlier goes on under the new install from where it stands.
- **machine** — The install now needs Python 3.12 or newer, where 3.11 was enough. uv fetches one by itself unless you have told it not to.
- **machine** — If you use `sakshi`, or are about to, update the orchestrator first and install Sakshi after. The orchestrator no longer brings the command. Installed the other way round, Sakshi is refused by uv, because the command exists. If you force him in with `--force`, the orchestrator's update then deletes the `sakshi` command and says nothing. If a Sakshi is running from the old install, end him before you update; the steps for him are in [his changelog](CHANGELOG-sakshi.md).
- **machine** — If you work in a clone of this repository, update the install before you pull. An older `orchestrator-launch` called inside a clone that holds this release starts no run: it prints its directory as if all were well, no alert comes, and the import error stands in `waiter.log` alone. Until the install is updated, call it from another directory and name the project by its path. `orchestrator` itself is not affected.
- **machine** — If Claude is logged in by a long-lived token on this machine, look at `usage_threshold_weekly` in the machine's base. Until now no threshold stopped a run there, because `claude /usage` gives such a login no figures. Now the weekly one does, at 95% unless you set another. Do not count on `usage_threshold_5h` under such a login: the turn we looked at named the week alone.
- **machine** — If you set `DISABLE_AUTO_COMPACT` in the environment you start runs from, it no longer reaches the roles Claude plays, so Claude compacts their sessions as it does by default. What Claude's own settings say is not touched.

**What changed**

- **Sakshi is a package of his own.** Installing or updating one product leaves the other's code as it is. What both use lies in a third package, which comes with either and is never installed by itself. A clone is now a uv workspace of the three: `uv sync` installs them all, and the tests are still one run.
- **A run's log can be read while the run works.** Each line is written when it is printed, into a file or a pipe too. In a launched run's `run.log` the run's lines and git's stand in the order they were written, and a run that is killed keeps every line it had printed.
- **The share of Claude's limit is read from the run's own turns,** beside `claude /usage`. When a role's turn on Claude ends, and when a message to a Claude head has been sent, the run prints the usage line for the windows the turn named and stops at a threshold as before. A run therefore notices a threshold between two readings.
- **Under a long-lived token a start over the threshold is noticed late.** The run knows its share only after its first Claude turn. `orchestrator implement` and `orchestrator test` then finish that task before they stop, and `orchestrator run` finishes that step.
- **`could not parse output` is printed once in a run,** where it came with every reading that had no figure.
- **A Claude turn that breaks off ends its agent.** Any error while the turn's output is read now ends the agent's process, so none is left working with no run above it.
- **Ctrl+C under `| tee` ends the run at once.** The same press ends `tee`, and the run then fails at the next line it prints, in the middle of the task, and reports `Errored`. Until now that came later. With `tee -i` the first press lets the task finish, as in a terminal.
- **A launched run is the install's own code.** `orchestrator-launch` called inside a clone of the orchestrator used to run the clone's code. It now runs the code of the install it belongs to, wherever it is called.

## v1.0.0 — 2026-12-23

It is 1.0.0 because `orchestrator run implement` is now whole on the scenario engine: it plans, reviews, builds, lands and closes a phase by files you can read and replace, and a task that stops is rescued inside the run instead of ending it.

**What to do on upgrade**

These are the steps from v0.24.0. From an earlier version, make the steps of the v0.24.0 entry too. `orchestrator implement` and `orchestrator test` work as before: a project that uses only those needs the first step's wait for its runs, the move and the last step.

- **machine** — With the install you have now, let every run end. Then look for a task that a stopped `orchestrator run` left unfinished. Either start that run again and let it land the task, or take the task back with `orchestrator rollback` to `start` and discard the attempt's code. A run's record written before this release does not say where its task began, so the new install can take such a task back to `start` alone, and a rescue inside that run could not send it on.
- **machine** — Look at the skill or the instructions your builder's head follows when a task stops. The run now calls that head itself and waits for the answer. The head has to read the task through `orchestrator show` and take it back through `orchestrator rollback`. Instructions that delete the run's files or write a task's record by hand break a task of `orchestrator run`. They also need this order: repair the spec before the rollback; after a rollback to `start`, discard the attempt's code, or the run halts at a tree that is not clean; to remove a task, roll it back to `start` first and delete its line after. Have them in place before the first run of the new install.
- **machine** — Move the install. The `orchestrator` found on `PATH` where your heads work must be the new one too, since the call's message gives them the bare command, and an older one refuses the project.
- **project** — With the new install in place and before the first run, name who comes with the builder to a rescue, in each person's file in `.ai-factory/scenario-settings/`: `"teams": {"rescue": ["razor"]}`, for example, beside the entry for `close-phase`. Each name has to be a role in `roles` played by a head. Without the entry the builder comes alone and nothing refuses. A run now prints the team at its start, `Team of 'rescue': alone`.
- **project** — Look in `.ai-factory/scenarios/` for a `task.yaml` of the project's own. It is used in place of the shipped one, so a stopped task ends the run as before, with no warning, until you add the rescue: take the `on` under `planning` and `build` from the shipped `task.yaml`. Look also for a `rescue.yaml`, and for a `rescue.md` in `templates/`: a file of the project's own under either name is now what the shipped `task` calls.
- **project** — Look at every habit or script that waits for `orchestrator run implement` to end when a task fails. The alerts `task-fail` and `escalation` no longer mean that the run has ended: it is waiting for the builder's head, and goes on after the answer. Do not repair the task by hand beside it. To do that, stop the run first.
- **project** — Run the new install's `orchestrator adopt /path/to/project` and commit the file it writes. The surface is `1.0.0`, and until the project records it, every command that takes the project refuses.
- **project** — If you took a task of a stopped run back in the first step, start that run's scenario once with `--from-start`, since its old record still stands inside that task.

**What changed**

- **A stopped task goes to a rescue.** In `orchestrator run implement`, when a review cycle spends its bound or a role answers `ESCALATION`, the run sends the alert, calls the builder's head with the rescue's team and waits. The head repairs what the task lacked and then takes the task back to a position, removes the task or its phase, or answers `ESCALATION`. After either of the first two the run commits what was repaired in the project's memory and goes on by itself. After `ESCALATION` it ends and tells the person.
- **Nothing limits how often one task is rescued.** Each rollback into a cycle gives it rounds again, so a task can stop and be rescued until its head answers `ESCALATION`. The person gets an alert at every stop.
- **`orchestrator run test` has no rescue.** A stopped task ends its run, as before.
- **A task can be taken back to any step it has reached.** For a task of `orchestrator run`, `orchestrator show` lists `start` and every step the run has moved to inside the task, each pass of a cycle on its own, such as `1-task/1-planning/0-cycle/2/1-plan-reviewer` for the second review of the plan. `orchestrator rollback` takes any of them. Until now `start` was the only one. The step gone back to is given what it was first given and nothing that came later, and the later rounds, answers and sessions go. The working tree stays as it is: to have the present code reviewed, go back to the `share-state` before the review.
- **A rollback to `start` asks for the next task again.** The run takes the first open task of the roadmap, so a task whose line was deleted no longer leaves a run that needs `--from-start`.
- **A rollback says when it may be given.** Give it between runs. While a run is going, only the head whose call the run waits on may give one. Where two stopped runs hold the same task, `rollback` refuses and names both.
- **A run says more about itself.** At its start it prints, for each scenario that calls a head, who comes with that head. When a cycle spends its bound and the run ends, it names the task and the place it stopped at.
- **The JSON of `show` is still version `4`.** A position can now be a path with `/` in it, and `positions` is empty where more than one run holds the task.

## v0.24.0 — 2026-12-23

**What to do on upgrade**

- **machine** — Make the steps that begin "Before moving the install" with the install you have now. Once it is moved, every command that takes a project, `rollback`, `show` and `dispose` among them, refuses the project until its `orchestrator adopt`, the last step here.
- **machine** — Before moving the install, let every run end, and let every head that is answering a run's call finish its answer while that run still waits for it. The files of a call have new names, so an answer to a call the old install sent is never read: the run sends the call again. Then look at `~/.local/state/orchestrator/runs/` for a record a stopped `orchestrator run` left. No record of an earlier release can be resumed, since every step it can name is gone. The next run of that scenario halts, naming the record, and starts over with `--from-start`.
- **machine** — Look at `hermes_instances` in the machine's base. Hermes now works in the project's own tree, so his server runs on the machine of the orchestrator that calls him, as the user who runs it. A `server` that is neither `localhost` nor an IPv4 loopback address, `::1` included, is refused by `orchestrator implement`, `test` and `run`, whether or not a role uses that instance. The near end of a tunnel is a loopback address too, so an instance behind a tunnel passes this check and has to be moved by you.
- **project** — Before moving the install, look for a task left unfinished with Hermes as its implementer. Take it back with `orchestrator rollback` to `start`: his work lies in a clone of his own, which the run no longer reads.
- **project** — Before moving the install, look for a task that `orchestrator implement`, `orchestrator test` or an earlier `orchestrator run` left unfinished. The new `orchestrator run` halts at it, naming its record. Finish it with `orchestrator implement`, or `orchestrator test` for a test roadmap, or take it back with `orchestrator rollback` to `start`. Where an earlier `orchestrator run` left it, that run's own record halts the next one first, so do both: free or finish the task, then start the scenario with `--from-start`.
- **project** — Look wherever a stopped task is repaired and resumed, in a script, a skill or a habit. A task that `orchestrator run` began can now be taken back to `start` alone, so it is planned and built again: repair its spec, run `orchestrator rollback` to `start`, discard the attempt's code, since a first start needs a clean tree, and start the scenario with `--from-start`. Until now such a task could also go back to `plan-review`, `verify` or `implement`. Where a repair has to keep the plan or the code, run the roadmap with `orchestrator implement`, whose tasks still take those positions. It halts at a task `orchestrator run` began until that task is back at `start`.
- **project** — Look in `.ai-factory/scenario-settings/` at each person's file. Every role played by Claude, Codex or Hermes now needs `session`: `scenario`, to go on in one session through the rounds of a task, or `attempt`, for a fresh session at every call. The shipped values are `attempt` for `plan-reviewer` and `scenario` for `planner`, `implementer` and `code-reviewer`. A role played by a head takes no `session`.
- **project** — If the project runs `orchestrator run implement` or `orchestrator run test`, carry over what its people set for them. Until now those runs took their players and rounds from `.ai-factory/run-settings/`. They now read `.ai-factory/scenario-settings/` alone, and where that file is silent they use the shipped values with no warning. Write each role's player, model and effort under `roles`, with the names `planner`, `plan-reviewer`, `implementer` and `code-reviewer`. `max_iterations` becomes `"bounds": {"build": N}` and `plan_review_iterations` becomes `"bounds": {"plan-review": N}`. A bound is at least 1: `plan_review_iterations: 0`, which turned the plan's review off, has no counterpart, since the shipped scenarios always review the plan, and a project that wants no plan review writes a scenario of its own. `planning: false` and `enable_phase_sessions` have no counterpart there: the shipped scenarios always plan, and a project that wants no planning writes a scenario of its own. `orchestrator implement` and `orchestrator test` still read `run-settings`.
- **project** — If the project runs either of the two, make sure `roles` in that same file holds `builder`, who closes a finished phase. Without it both are refused at their start. `run test` did not need it before, because it closed no phase.
- **project** — If a second head reads a phase's deferred observations at its closure, name it: `"teams": {"close-phase": ["razor"]}`, with `razor` in `roles` and played by a head. Until now the shipped scenario named `razor` itself. Without this entry the closure goes on with the builder alone, and nothing says so.
- **project** — Before moving the install, look for finished phases that still hold deferred observations with no disposition; `orchestrator show --phase N` lists them. `run implement` used to close any such phase it found. It now closes a phase only when it lands that phase's last task, so close the older ones by hand, with `orchestrator dispose`. The same holds for a phase whose closure was cut short and whose scenario was then started with `--from-start`: started again without it, the run goes on with the closure.
- **project** — Look in `.ai-factory/scenarios/` for a scenario of the project's own that holds a `walk` or a `close` step, a copy of the shipped `implement` or `test` included. Both step kinds are gone and the file no longer loads. Delete a copy that only repeated the shipped file. Rewrite any other in the new steps, starting from the shipped files.
- **project** — Look in `.ai-factory/scenarios/templates/` for a `closure.md` of the project's own that uses `{peer}`. It uses `{team}` now, which names every head that comes with the builder and is empty where none does. A template with `{peer}` is refused.
- **project** — Then run `orchestrator adopt /path/to/project` and commit the file it writes. The surface is `0.24.0`, and until the project records it, every command that takes the project refuses.

**What changed**

- **`orchestrator run implement` and `orchestrator run test` are made of the scenario engine's own steps.** Until now each was one step that ran the whole flow of `orchestrator implement` or `orchestrator test`. They are now short files that can be read and replaced one at a time: `implement`, `task`, `planning`, `build` and `close-phase`, with `test`, `test-task` and `test-build` for a test roadmap. A run that stops goes on from the step it stood at, inside the task. `orchestrator implement` and `orchestrator test` stay beside them with a flow of their own.
- **A scenario has four new steps to be written in.** `role` calls a role with a template and reads the outcome from its answer. `command` runs one of the orchestrator's own acts: `next-task`, `start-task`, `share-state`, `run-test-command`, `land` or `commit`. `alert` sends the person a notification: `task`, `done`, `task-fail` or `escalation`. `scenario` runs another scenario as one step and may give it `arguments`.
- **A scenario can say what follows an outcome.** `on` maps an outcome of a step to the steps that answer it. `bound` limits the passes of a cycle by a number in the settings, and a cycle that spends it ends `exhausted`. `name` gives a step's result a name that later templates can use.
- **A role can go on in its own session.** With `session: scenario`, an implementer called again after a review remembers what it built, and the next task starts it fresh. An escalation ends the session. If a role's player changes in the middle of a run, the run halts and names both players.
- **A step can lay a skill or a prompt into the call.** `texts` names what a role is to follow, and each text goes into the message whole, so the player needs nothing installed. A name is looked for in the project's `.ai-factory/scenarios/texts/`, then among the shipped prompts, then in the machine's skills folder. That folder is the new optional key `skills_folder` of the machine's base, `~/.claude/skills` unless you set it. A run prints where each text and template came from.
- **A new scenario, `atom`, thinks one planning step through before it is written.** The builder states the question and its ground, two readers answer apart from each other, and the builder reconciles the answers and then writes. It is started with `orchestrator run atom PROJECT --arg step=SKILL`, where `SKILL` is the planning skill the step follows. It needs `builder`, `razor` and `architect` in `roles`, and that skill and `roadmap-engine` where texts are found.
- **`orchestrator run` starts a task from a clean tree, and commits the project's memory itself.** At a task's first start it commits and pushes what changed in `.ai-factory`, and then halts if anything else in the tree is uncommitted, naming it. It commits and pushes `.ai-factory` again after a phase is closed. `orchestrator implement` and `orchestrator test` do not ask for a clean tree.
- **A finished phase is closed by the task that finishes it.** The builder is called when a phase's last task lands, also where no observation was left and also in `run test`. The run no longer checks afterwards that every observation was disposed of; `orchestrator show` still tells.
- **Hermes works in the project's tree, in both engines.** He no longer needs a clone, a base commit on `origin` or a branch to push. His turn has no time limit; it was an hour. A call to him is made again only when the connection was refused. After any other failure the run halts at once, because his first turn may still be writing the tree.
- **A review's state is no longer pushed.** The ref that holds an iteration's work stays in the run's own repository, so a project with no `origin` can be reviewed. A ref an earlier release pushed for a task still under way, under `refs/orchestrator-iteration/`, stays on `origin` until you delete it.
- **A push that failed is made again.** When a later commit finds nothing new to commit but the branch is ahead of its remote, or has none, it pushes. A project memory that its repository ignores is treated as lying in no repository, where it used to break the run.
- **A call to a head survives a restart.** Each message has an answer path of its own, and the run keeps an answer until it has moved past the call. `orchestrator-answer` refuses an answer whose call is gone, instead of leaving it where nobody reads it. The message says which role the head plays, which file gave it that role, and that an answer is owed even when the head declines, with its reason and `ESCALATION`.
- **`show`, `rollback` and `sweep` work on a scenario's tasks too.** A task number that stands on more than one line of the roadmap is now refused, naming the lines, where the first line used to be taken. The JSON is still version `4`.
- **A run that finished is reported as finished.** A stop asked for during a scenario's last step no longer makes the launcher report a finished run as failed.
- **Two small differences in `orchestrator run`.** The time written on a finished task's line counts the seconds its roles and its test command ran, not the whole task. The notification of a finished task names it by its number, or by its title where it has none.
- **The docs run ahead of this release in two places.** They describe a stopped task going to a rescue inside `implement`, and a task taken back to any step of a scenario. Neither is built yet: a stopped task ends the run, as before, and `start` is the only position for a task of `orchestrator run`.

## v0.23.0 — 2026-12-22

**What to do on upgrade**

- **machine** — Before moving the install, finish every `orchestrator run` that stopped and kept its record, or delete the record. Until now a record lay at `~/.local/state/orchestrator/runs/<project digest>/<scenario>/<each declared value>/<roadmap path>.json`, such as `…/implement/roadmaps/alice.md.json`, so every old record's name ends in `.md.json`. It now lies at `…/<scenario>/<each declared value>/record.json`. A record kept at the old place is not found, and the next run of that scenario starts at the top without a word.
- **project** — Look in `.ai-factory/scenarios/` for a scenario of the project's own that holds a `walk` or a `close` step. Add `roadmap` to its `arguments`, `arguments: [roadmap]` where it declares none. A scenario holding either step that does not declare `roadmap` is refused when it is loaded, naming the step.
- **project** — Look in `.ai-factory/scenarios/templates/` for a closure template of the project's own that uses `{roadmap}`. It is now the roadmap's name, such as `alice`, where it used to be the path, `roadmaps/alice.md`. A line that used it as a path changes.
- **project** — Look wherever runs are started, in a script, a skill or a habit. `orchestrator run` and `orchestrator-launch run` refuse `--roadmap`. Where the scenario declares `roadmap`, as the shipped `implement` and `test` do, give `--arg roadmap=NAME`, NAME being `ROADMAP`, `ROADMAP_TESTS` or a named roadmap's slug, such as `alice` or `alice-tests`. Where it declares none, drop `--roadmap` with nothing in its place: an undeclared `--arg roadmap` is refused.
- **project** — Look wherever a run's data is read. `show`, `rollback` and `sweep` take `--roadmap NAME` in the same form and refuse the old path form. Their JSON is version `4`, and `show`'s `roadmap` field holds the name. `dispose` still takes `--project-dir` alone, but refuses a deposit whose `version` is not `4`: whatever writes a closure's deposit writes version `4`. `orchestrator implement` and `orchestrator test` are unchanged, and the run settings' `roadmap_path` keeps the path form.
- **project** — Then run `orchestrator adopt /path/to/project` and commit the file it writes. The surface is `0.23.0`, and until the project records it, every command that takes the project refuses.

**What changed**

- **`orchestrator run --from-start` starts a run over from the top.** It removes the kept record of the run's key and runs the scenario from its first step. The launcher forwards the option as given. Before this release, the only way to start a stopped run over was to delete the record's file by hand.
- **The roadmap is an argument a scenario declares.** `--roadmap` has left `orchestrator run` and the launcher. A `walk` or `close` step reads the declared `roadmap` argument, and the shipped `implement` and `test` scenarios declare it. A scenario with neither step needs none and starts without a roadmap. The name maps to a file: `ROADMAP` to `ROADMAP.md`, `ROADMAP_TESTS` to `ROADMAP_TESTS.md`, any other name to `roadmaps/<name>.md`. A name whose file does not exist halts the run before any step, naming the file.
- **A run's record is keyed by the scenario and its declared values.** It lies at `~/.local/state/orchestrator/runs/<project digest>/<scenario>/<each declared value>/record.json`. The roadmap no longer stands beside the values; it is one of them where the scenario declares it.
- **The closure template's `{roadmap}` is the declared value.** It is a placeholder of the declared argument, no longer one of the engine's own. The engine's own are `{phase}`, `{project}` and `{peer}`.
- **The commands over a run's data name a roadmap by its name.** `show`, `rollback` and `sweep` take the same name as a run, and `show` reports it back in the same form.
- **One rule for a name that must be one path component.** It covers a scenario's name, a declared value, a roadmap's name and a head's address fields alike. It refuses an empty name, `.` and `..`, a name holding a path separator, and text the filesystem cannot name.

## v0.22.0 — 2026-12-15

**What to do on upgrade**

Nothing to change in a project or on the machine, and the surface stays `0.21.0`, so no project runs `orchestrator adopt` again. One thing to know before the next run that calls a head: a Claude head the run calls must be running in `bypassPermissions` and must have published that mode in its address. A run that calls any other is refused at its start, naming the head and what it published, so it is met at once and not halfway through a run.

**What changed**

- **The courier sends to a Claude head only in a mode it can rely on.** A message the courier sends is counted when the receiving session queues it, and a session in another permission mode may hold it for its user's approval and let it expire, which the run cannot see; the run then waited for an answer that never came, with no signal. The courier now sends only to a Claude head whose address publishes `bypassPermissions`, the one mode seen to receive without approval, and sends in that mode. Any other mode, no `permission-mode` at all, or no `session-name`, is a non-send, and the run halts naming the head's repository, owner and folder. The courier never sends in a mode of its own. A Codex head is reached as before.
- **Both engines check it at the start.** Where any role is played by a head, `orchestrator implement`, `orchestrator test` and `orchestrator run` check each Claude head's published mode and session name before any task or step, beside the checks of the head's address and the answer command, and refuse with `A head could not be reached`.
- **`orchestrator run` keeps a record of where it stands.** The record lies outside every tree the run commits, under `~/.local/state/orchestrator/runs/`, keyed by the project, the top scenario, the values of its declared arguments and the `--roadmap` value. The position is written before each step and moved on when the step ends. A run that reaches the end of its top scenario removes the record; a run that ends by a stop, a halt, an escalation or an error keeps it, and the next run of the same key goes on from that step and not from the top. While the shipped `implement` scenario walks the roadmap, its position stands at the walk, and the task inside it resumes from its own record as before.
- **A record the run cannot trust halts before any step.** A record that cannot be read, and a position naming a step the edited scenario file no longer holds, halt the run naming the record's file, which is left as it is. Until a run can be told to start over, the way to start such a run from the top is to delete the file the halt names.
- **Docs.** The courier's page and its reference are public, with the modes the courier relies on; the scenario engine's reference states the run's record and where it lies.

## v0.21.0 — 2026-12-10

**What to do on upgrade**

- **project** — Every command that takes a project, `orchestrator adopt` aside, now refuses until the project records the version of the surface it is written for, in `.ai-factory/orchestrator-surface`. For a project that has run on an earlier release: make the steps of every entry below this one that is newer than the release you ran, oldest first, then run `orchestrator adopt /path/to/project` and commit the file it writes with the rest of the project's memory. For a new project that has never run: run `orchestrator adopt /path/to/project` and commit the file. The command takes no version and writes the install's value, `0.21.0`.
- **project** — If something of yours starts runs with `orchestrator-launch`: a launch on a project whose value does not match is refused by the launcher itself, before anything is started.

**What changed**

- **A project holds the version of the surface it is written for.** The file is one line, `X.Y.Z`. The install carries one value of the same form, the last release that asked something of a project, and every command that takes a project, `orchestrator adopt` aside and the run-data commands included, compares the two before it reads anything else: equal runs; the project's older is refused, naming both values and this changelog; the project's newer is refused, naming the install as the one to move; a project with no file is refused and told what to do, since no version is assumed. A release that asks nothing of a project leaves the value, so the install then moves without any project's file changing. The values are compared as three integers, never as text.
- **`orchestrator adopt PROJECT`** is the one command that writes the file. It writes where the project holds none or an older value, writes nothing where the two are equal, and refuses to lower a newer one. It creates no `.ai-factory`. No run writes the file.
- **This changelog.** `CHANGELOG.md` holds every release from v0.15.0 in one form, and a release's text on GitHub is its entry here.
- **A role is a name the calling engine gives.** The port every player is reached through takes a role as a name, and the script engine's four roles are its own set. What a script-engine run does is unchanged: the messages each role is sent, the files of a head's exchange and a task's record read as before.
- **A task's base and its commit are shared services,** which both engines call. What a script-engine run does is unchanged.
- **Docs.** `docs/command-line.md` states the check and `adopt`; the target project's reference states the file's form; the README's install steps and `docs/workflow.md` name `adopt` as a project's first step. The head exchange's reference names the script engine's reviewer call as the code names it, `code_reviewer`.

## v0.20.0 — 2026-12-10

**What to do on upgrade**

Nothing to change. One behaviour to know before the next run:

- **project** — If anything of yours reads how a run ended at a usage threshold: the run now ends as a stop, after the task in progress, with the alert `stop`; it used to halt before the next task. The alert no longer names the window. The run's own output does, in the line `[usage: the five-hour window is at 91%, threshold 90%; requesting the stop]`.
- **machine** — Optional: the base may set `usage_interval_seconds`, the seconds between usage readings, a finite number above 0. The shipped value is `300`.

**What changed**

- **Usage is watched by a service of its own.** A watcher starts with the run, reads each runtime the run spends when the run first names it and then at the interval, and at a threshold requests the same stop a first Ctrl+C requests. Neither engine checks usage in its flow: the per-task check is gone from `orchestrator implement`, `orchestrator test` and the walk of `orchestrator run`. A run started at or over a threshold starts nothing.
- **A pending stop outranks an empty queue.** A run of `implement` or `test` that finds no open task while a stop is pending ends as a stop with the alert `stop`, and no longer prints "All tasks are done!".
- **A stop the watcher requested is not a press of yours.** Your first Ctrl+C after it is still a first press; a second force-quits as before. A launched run the watcher stops proves no success, as with any stop.
- **Every runtime the run spends is watched.** Claude and Codex wherever a role is played by them; a head counts as the runtime its address names, the heads a scenario's `close` step calls included. A Hermes instance carries no usage of its own.
- **A reading that fails does not end the watching.** It is logged and the watcher goes on. Exhausted quota a runtime reports in the middle of a call still halts the run at once.
- **A usage reading owns its own process.** It never takes the place of the run's active child, so a force quit ends a role's child and never a reading, and the run's exit ends a reading in flight.
- **`usage_interval_seconds`** is a common setting, the base's alone; a person's run settings that name it are refused at the start, naming the base.

## v0.19.0 — 2026-12-09

**What to do on upgrade**

- **project, then machine** — Look in each person's run settings, `.ai-factory/run-settings/<slug>.json`, for `usage_threshold_5h` and `usage_threshold_weekly`. They are refused there now. Move the two lines into the machine's base; do not only delete them. A file from which they were only removed starts without a word and watches the shipped `90` and `95`, whatever it used to say.
- **project** — Look in the run settings for `heads`. It is refused there. The heads a scenario calls are entries of `roles` in a file of the scenario engine's own, `.ai-factory/scenario-settings/<slug>.json`: `"builder": {"runtime": "head", "head": {…}}`. The shipped `implement` scenario calls `builder` and its peer and the shipped config holds neither, so `orchestrator run implement` is refused before any step until a scenario-settings file names them.
- **machine** — Look in the base for `heads` and for any key it does not hold. Both are refused, where an unknown key used to be dropped. A misspelled `telegram_chatid` used to leave the alerts off in silence and is now a startup error naming the key and the file.
- **project** — If a run settings file sets `max_iterations` and not `plan_review_iterations`, and relied on the plan review following it: set both. `plan_review_iterations` has a shipped `3` of its own now. Nothing refuses this one.
- **project** — Look in the run settings for a key set to `null`. It is a startup error naming the key and the file; `"roadmap_path": null` used to mean `ROADMAP.md`. Write the value, or remove the key to take the shipped one.

**What changed**

- **Three kinds of settings, each read by its own loader.** The common settings are the machine's base: the Hermes instances, the Telegram keys and the usage thresholds. The script engine's settings are a person's run settings. The scenario engine's settings are its own file, which holds `roles` alone; any other key in it is refused, and a scenario that names a role those settings do not hold is refused, naming the role and the file.
- **The defaults are shipped configs.** `orchestrator/configs/` holds one file for each kind, read beneath the person's file, and the code holds no default and no fallback. A key in a person's run settings replaces the shipped key whole, except `claude_agents` and `codex_agents`, which lie over the shipped block by role and by field. A person's `roles` in the scenario settings lie over the shipped four entry by entry.
- **A head may take the implementer** in the script engine's `roles`, as it takes every other role. It works in the run's tree, and what its turn leaves there, its own memory included, goes into the task's commit.
- **An unknown key's error** names the key and the file and never prints the value, which may be a credential.

## v0.18.0 — 2026-12-07

**What to do on upgrade**

- **project** — Look for `orchestrator run test … --roadmap ROADMAP.md` wherever the orchestrator is called. It used to walk `ROADMAP_TESTS.md`; it now walks `ROADMAP.md` itself in test mode, and nothing refuses it. Name the test roadmap: `--roadmap ROADMAP_TESTS.md`, or `roadmaps/<name>-tests.md` for a named one. `orchestrator test` is unchanged.
- **project** — Look for calls with no command or no project. A bare `orchestrator` no longer runs `implement` on the current directory. `implement`, `test` and `run` require the project path, and `show`, `rollback`, `sweep` and `dispose` require `--project-dir`.
- **project** — Look for `--roadmap my` and `--roadmap <slug>`. Both forms are gone. The value is the roadmap's path relative to `.ai-factory`: `ROADMAP.md`, `ROADMAP_TESTS.md` or a file directly in `roadmaps/`. `orchestrator run` and `orchestrator-launch run` require the option and no longer fall back to the settings.
- **project** — Look in each person's run settings for `roadmap_path`. It is a main roadmap, `ROADMAP.md` or `roadmaps/<name>.md`. `"my"`, a test roadmap and any other path are refused at the start. Rewrite `"my"` to the roadmap's path by hand.
- **project** — If something of yours writes deposits for `orchestrator dispose` or reads what the run-data commands print: the interface is version `3`, and `dispose` refuses a deposit that says `2`.

**What changed**

- **The command line names everything it works on.** A malformed call is refused in one line on standard error with exit status 1, before any configuration loads. The page `docs/command-line.md` states what the whole line requires.
- **`--roadmap` has one form,** normalized once where it is read, so `./ROADMAP.md` and `ROADMAP.md` are one roadmap. The owner-line check that went with `my` is gone.
- **`orchestrator run` walks the roadmap it is named** and derives no test roadmap from it.
- **`.coderabbit.yaml` ships,** telling the reviewer that `docs/` is the governing spec and runs ahead of the code.

## v0.17.1 — 2026-12-06

**What to do on upgrade**

Nothing. The code is the same as in v0.17.0.

**What changed**

- **Docs only.** The docs are the governing spec and in places run ahead of the code. This release states, ahead of the code: no defaults in the engines' code; a command line that names everything; the scenario engine's record of its own run and how a restart and a rollback read it; a phase's closure called by the scenario; stages and planning; escalation in a scenario; teams; and the launcher's pages and the head exchange's reference as part of the public docs. Later entries say when each was built.

## v0.17.0 — 2026-12-05

**What to do on upgrade**

- **project** — Look for calls of `orchestrator show`, `orchestrator rollback` and `orchestrator sweep`. Each requires `--roadmap` and is refused without it. Before, the option fell back on the run settings' `roadmap_path`, so a task number shared by two roadmaps could reach the wrong one with no signal. For the value's form, see v0.18.0, which changed it.
- **project** — If something of yours writes deposits for `orchestrator dispose`: the interface is version `2`, and a deposit that says `1` is refused.

**What changed**

- **Every read of a run's data names its roadmap.** The three commands no longer read either engine's settings.
- **The run-data interface is version 2.** Every object the commands print carries `"version": 2`.

## v0.16.0 — 2026-12-05

**What to do on upgrade**

Nothing.

**What changed**

- **A scenario run can be started in the background.** `orchestrator-launch run <scenario> <target>` starts `orchestrator run` detached, passes on `--roadmap` and every `--arg NAME=VALUE`, and prints where the run's evidence will lie. It takes no `--thread`: nothing is sent back to whoever started it, and its end is read from the evidence. `orchestrator-launch implement` and `orchestrator-launch test` work as before.
- **A launched scenario's proof** is SUCCESS when the scenario ran to its end and was not stopped, whether or not it walked a roadmap's tasks. For `implement` and `test` the proof still also requires that no task is left open.
- **The docs are rebuilt as the governing spec:** the orchestrator as two engines, the script engine and the scenario engine, over shared services, with three kinds of settings. In places they run ahead of the code.

## v0.15.0 — 2026-12-01

**What to do on upgrade**

Nothing.

**What changed**

- **`orchestrator run <scenario>` takes `--roadmap`.** The run resolves its roadmap once, and every step works on that one roadmap. For the value's form, see v0.18.0, which changed it.
- **A scenario declares its arguments.** A scenario file may hold a top-level `arguments` list of lowercase names. Each takes its value through `--arg NAME=VALUE`, checked at the start: a name the scenario does not declare, a name given twice, a declared name left with no value and a value that is not one path component are refused, and nothing runs. The declared names fill their `{name}` placeholders in a step's template, quoted for the shell.
- **A start with new argument values gets new deposits;** a scenario that declares no arguments keeps the place it had.
