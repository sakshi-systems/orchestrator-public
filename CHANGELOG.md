# Changelog

Every release of the orchestrator, newest first. Each entry has the same two parts. **What to do on upgrade** says what a release asks of whoever runs the orchestrator; it is always there, and says "Nothing" where a release asks nothing. **What changed** says what the release is.

Every step under "What to do on upgrade" is a list line that begins with one of three markers, exactly, saying where the step is made:
- `**machine**`: once on each machine, in the machine's base `~/.local/state/orchestrator/orchestrator.json` or in the install;
- `**project**`: in each project, in its `.ai-factory` or in whatever calls the orchestrator for it (a script, a skill, a habit);
- `**project, then machine**`: something that leaves a project's file and enters the machine's base.

The markers are fixed strings: the release's own check reads them, so an entry and that check change only together.

From v0.21.0 on a project records the version of the surface its files are written for, in `.ai-factory/orchestrator-surface`, one line. The install carries one such value of its own, the last release that asked something of a project, and every command that takes a project, `orchestrator adopt` aside, compares the two before anything else. Where the project's is older, the command refuses and points here: read from the entry after the project's value up to the install's, make the steps, then run `orchestrator adopt PROJECT`, which records the install's value. Where the project holds no file, a project that has run reads from the oldest entry up, and a new project that has never run only runs `orchestrator adopt PROJECT`. Where the project's is newer, the install is the one to move.

Each step says what to look for and what to make of it, so a step already made is found made and skipped. To cross several releases, read the entries from the one after yours up to the one you install, oldest first, and make their steps in that order.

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
