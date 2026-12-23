# Target project requirements

## What to prepare

The orchestrator works with any project, provided it has a handful of files under `.ai-factory/` and an initialized git repository.

`ROADMAP.md` — the list of tasks as markdown checkboxes. The orchestrator reads them top to bottom and picks the first unchecked one. Completed ones are marked `[x]` automatically before the task's commit, which carries the mark and the task's time: ` [<m>m <s>s]`, or ` [<h>h <m>m <s>s]` from an hour up, appended to the line, the task's `elapsed` ([What the record holds](../resume.md#what-the-record-holds)).

`ROADMAP_TESTS.md` — the equivalent file for test tasks, in the same format, phases included, read only when tests are run: `orchestrator test` derives it from the roadmap, and `orchestrator run test` walks the one its scenario's declared `roadmap` argument names. A separate file keeps test tasks apart from the main roadmap.

A run's target can also be a named roadmap under `.ai-factory/roadmaps/` — a specific developer's personal queue instead of the shared `ROADMAP.md`. The script engine selects the roadmap by its `roadmap_path` setting, and the scenario engine by the `roadmap` argument its scenario declares ([Named roadmaps](../named-roadmaps.md#a-run-names-its-roadmap)).

`ARCHITECTURE.md` — an optional file describing module structure, layer boundaries, and dependency rules in detail. When present, both the planner and the implementer treat it as a hard requirement for file placement.

`RULES.md` — an optional file of short project rules. Every rule is treated by the agents as a mandatory requirement, not a suggestion.

`orchestrator-surface` — the version of the surface the project is written for, one line ([The surface version](#the-surface-version)). Every command that takes the project reads it first, and a project without it is refused.

## The surface version

The project records the version of the surface its files are written for in `.ai-factory/orchestrator-surface`; where `.ai-factory` is a link, in the folder it leads to, committed there with the rest of the project's memory. The file holds exactly one line: the value `X.Y.Z`, three integers, each `0|[1-9][0-9]*` in ASCII digits, joined by dots, then a newline. The value is the version of the last release that asked something of a project. Anything else is malformed, and every command that reads the file refuses, naming it. What the commands do with the value is [A project at the install's surface](../../command-line.md#a-project-at-the-installs-surface), and `orchestrator adopt` is what writes it.

The name says the surface and not the install: the value stays where it is while the install moves on, so it is not the version the install holds. It is also unrelated to the `version` the run-data commands print ([The JSON](run-data.md#the-json)), which numbers their own interface.

## Task format

A task line must look like this:

```
- [ ] **Name** — Description of what needs to be done
```

The name is used as the plan's title and the git commit message. The planner reads the description when composing the plan — the more specific it is, the better the result. A vague description like "improve performance" produces a vague plan. With planning off the task's spec is the plan, found by the contract line's `Spec:` tag, so the tag is required and a task without it halts the run ([The implement scenario](../../scenario-engine/implement-scenario.md#how-it-runs)).

A task is addressed by its number, `N.M` or a split child's `N.M.k`, or, with none, by its title, and an address names one line of the roadmap: where it stands on more than one, a number as a title, the command that took it refuses, naming the lines ([Addressing a task and a phase](../run-data.md#addressing-a-task-and-a-phase)).

## Phases

Tasks can be grouped into phases using `##` or `###` headings:

```markdown
## Phase 1 — Core types

- [ ] **Task A** — ...
- [ ] **Task B** — ...

## Phase 2 — Services

- [ ] **Task C** — ...
```

A heading is a phase's boundary for the planner's session. By default each task's planner has a session of its own; a planner kept across a phase continues one session across the tasks of a phase and starts afresh at the next heading, set by the script engine's `enable_phase_sessions` ([The keys](../../script-engine/settings.md#the-keys)).

Phases are optional. A roadmap without headings works normally, and with a planner kept across a phase its tasks then share one session. Adding phases is worth it once a roadmap has 5+ related tasks in a row, with a substantial context shift between groups.

## Breakpoint

To stop the orchestrator after a specific task, insert a `---STOP---` marker into `ROADMAP.md`:

```markdown
- [ ] **Task A** — ...
- [ ] **Task B** — ...

---STOP---

- [ ] **Task C** — ...
- [ ] **Task D** — ...
```

The orchestrator runs Task A and Task B, then stops. Task C and Task D are left untouched. On startup, the log prints a message that processing stopped at the breakpoint.

To continue, remove the marker from the file and run the orchestrator again.

## Git repository

The run's tree is the project's repository and, where `.ai-factory` resolves into a different git toplevel (a link into another repository, or a repository of its own), that repository too, unless it ignores the folder, as below. The folder `.ai-factory` resolves to is the project's memory: the roadmap, the specs, the run's artifacts and whatever the heads write there. Of the other repository the run takes only that folder, in the task's commit and in the iteration's: a file of its own in it is never staged or committed by this run, and a push publishes the branch's history whatever was staged. The run finds its tree at its start, from the tree on disk, and finds it the same way again at a resume; nothing records it. An `.ai-factory` that lies in no repository leaves the tree the project's repository alone, and so does one that the git of the repository it lies in ignores, a link into another repository's folder included: it counts as lying in no repository, and the project's memory commit has nothing to take there. A folder the project's git ignores that still holds tracked files is neither a memory of its own nor one of the project: it is tracked or ignored, not both, and a scenario's first start halts on it with git's own refusal. Where `.ai-factory` resolves into another git repository, that repository is the project's memory's own; a link that stays inside the project's own repository is one tree.

After each task the run commits and pushes in each repository of the tree, with the task's title as the commit message. In the project's repository it runs `git add -A`, commits, and `git push -u origin HEAD`; in the other it stages and commits only the folder `.ai-factory` resolves to, and pushes. The project's repository goes first and the other after it, so that a crash between the two leaves the code committed and the records (the roadmap's mark, the plan, the reviews, the sidecar) uncommitted in the folder, where the next task's commit takes them; the reverse order would leave a task marked done over uncommitted code. "Nothing to commit" is decided for each repository, and where there is nothing to commit the commits of the branch that the remote lacks are pushed all the same, a branch with no upstream counting as one the remote lacks, so a push that failed once is made again by the next commit or landing, a repeat of one included. A push that fails (no network) logs a warning for that repository and the run continues.

Each repository of the tree must be initialized, hold at least one commit and be free of conflicts before the run starts. The task's base in each repository is the commit the repository is at when the task starts: the run records it then, in the task's record ([What the record holds](../resume.md#what-the-record-holds)), and every reader of a base takes it from the record, whatever has been committed in the repository since: the iteration's commit, which takes it as its parent, and the code reviewer's message. A commit another actor makes in the repository `.ai-factory` links into moves none of them. After each implementer turn the run commits the tree's state on a ref of its own in each repository, `refs/orchestrator-iteration/<name>`, and does not push it; the ref is removed in each repository when the task ends ([How the code travels](../agent-runtime.md#how-the-code-travels)), as a rollback of the task to `start` and a sweep of its phase remove it ([A run's data is reached through commands](../run-data.md)). A repository need hold no `origin`: only a push reaches one, at a landing and wherever the scenario engine commits the project's memory ([The commands](../../scenario-engine/reference.md#the-commands)), and a push that fails logs a warning. `<name>` is the task's plan stem under its roadmap's artifact segment. That is the name in the project's repository. In the other repository, where the run stages only the folder `.ai-factory` resolves to, the ref's name carries that folder, the path `.ai-factory` resolves to inside it, in front of `<name>`: with the folder `ai-factory/project-a`, `refs/orchestrator-iteration/ai-factory/project-a/<name>`. Where `.ai-factory` is a repository of its own the folder is empty and its names are the project's repository's.

The run's own git calls run in the repositories of the tree whatever git environment the run was started in: the names that point git at another repository, such as `GIT_DIR` and `GIT_INDEX_FILE` from a hook, are not passed to it. Each call never waits for a credential and ends at a time bound, except the task's commit, which runs the target project's own hooks and takes none; a call that passes its bound ends with every process it started, an ssh process or a hook among them, as it fails.

The scenario engine checks the tree at a task's first start ([The implement scenario](../../scenario-engine/implement-scenario.md#how-it-runs)), and the script engine checks none ([The script engine](../../script-engine/flow.md#beside-the-implement-scenario)). In both engines `git add -A` stages everything indiscriminately, so an edit made by hand during a run rides along into the next task's commit, and in the script engine whatever the tree held at its start rides along too; the folder `.ai-factory` resolves to is staged whole in the same way, in the other repository too.
