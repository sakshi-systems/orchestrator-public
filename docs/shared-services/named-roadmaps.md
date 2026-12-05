# Named roadmaps

## What it is

An optional per-developer roadmap, in place of the shared `ROADMAP.md`, so each developer's own task queue runs independently. A person can also run another's roadmap by its path, on their own subscription and in their own environment.

The script engine's setting `roadmap_path` selects which roadmap `orchestrator implement` and `orchestrator test` read ([The script engine's settings](../script-engine/settings.md#the-keys)); the scenario engine's `orchestrator run` takes its roadmap from its own option alone ([A run names its roadmap](#a-run-names-its-roadmap)), and neither reads the other's. Both name the roadmap by its path relative to `.ai-factory`: the shipped `roadmap_path` is `"ROADMAP.md"`, and a named roadmap is `roadmaps/alice.md`. The path is used in its normalized form, so `./ROADMAP.md` and `ROADMAP.md` are one roadmap and one artifact namespace. An absolute path, or a path containing a `..` segment, is a startup error naming the invalid value, and a file that does not exist halts the run naming the file it expected: the run never takes another roadmap in its place. A person's file that leaves `roadmap_path` out keeps the shipped value.

A person's own files are named by a slug: the settings files `run-settings/<slug>.json` and `scenario-settings/<slug>.json` ([the script engine's](../script-engine/settings.md), [the scenario engine's](../scenario-engine/settings.md)), and by the family's convention the person's roadmap `roadmaps/<slug>.md`. The slug is derived by the family's rule, whose home is [multiuser roadmaps](https://github.com/sakshi-systems/skills-public/blob/main/docs/philosophy/multiuser-roadmaps.md), from `git config user.email` and, where there is none, `user.name`. The orchestrator derives it in its own code, in the target project, so an installed orchestrator needs no skills package for it. Where neither yields a slug, the run halts naming both.

The test roadmap is always derived from the main one: `ROADMAP_TESTS.md` for the default roadmap, the same directory with a `-tests` suffix for a named one (`roadmaps/alice.md` becomes `roadmaps/alice-tests.md`). There is no separate setting for it.

## Where a roadmap's artifacts lie

A roadmap's artifacts lie under a name keyed by the roadmap file's stem. The default pair keeps `plans/`, `plan-reviews/`, `reviews/` and `test-runs/` flat. A named roadmap's artifacts move into a subdirectory of each, named by its stem: `roadmaps/john-doe.md` gives `plans/john-doe/` and `reviews/john-doe/`. The named pair's test sibling, `roadmaps/john-doe-tests.md`, keys off the same stem, so the pair shares one numbering axis, as the default pair shares its flat directories. Each developer's numbering therefore stays on its own axis, and merging branches never collides.

## A run names its roadmap

`orchestrator run` requires `--roadmap`, whose one value is the roadmap's path relative to `.ai-factory`, `ROADMAP.md` or `roadmaps/alice.md`, the value the commands over a run's data take too ([Addressing a task and a phase](run-data.md#addressing-a-task-and-a-phase)). The roadmap of a run comes from the option alone ([the command](../scenario-engine/reference.md#the-command)), and the path is used in its normalized form. A path whose file does not exist halts the run and names the file it expected. A run without the option is refused before any step starts, and so is an empty value, an absolute path or a path with a `..` segment ([Refusals](../scenario-engine/reference.md#refusals)).

A path to another person's roadmap runs it on one's own subscription and in one's own environment, so that one roadmap can run on two machines and the results can be compared. The run works in one's own clone and pushes after every task, as every run does, so a comparison run on another's roadmap belongs on a branch of its own. The test roadmap follows the chosen one: `orchestrator run test --roadmap roadmaps/alice.md` walks `roadmaps/alice-tests.md`, and the artifacts lie under the roadmap's stem, as for any named roadmap.

## Moving an existing project

1. **Run settings.** Create `<project>/.ai-factory/run-settings/<user-slug>.json`, your own file of the script engine's settings, committed with the project ([The script engine's settings](../script-engine/settings.md)):

   ```json
   { "roadmap_path": "roadmaps/<user-slug>.md" }
   ```

   Every key of the project's `.ai-factory/orchestrator.json` moves into this file, except the machine's keys, `telegram_alerts` among them, which move into the machine's base ([The common settings](settings.md)),; then that file is deleted: where it exists, the run stops at its start, naming it and the file its values move to.

   The scenario engine reads no `roadmap_path`: `orchestrator run SCENARIO --roadmap roadmaps/<user-slug>.md` names the personal roadmap.

2. **Roadmaps** move into `.ai-factory/roadmaps/`: `ROADMAP.md` becomes `roadmaps/<user-slug>.md` and `ROADMAP_TESTS.md` becomes `roadmaps/<user-slug>-tests.md`, each with `> Owner: <your git email>` as its first line.

3. **Specs** move into `.ai-factory/specs/<user-slug>/`, and the `Spec:` tags in the roadmap lines are rewritten to `specs/<user-slug>/…`.

4. **Test runs**, if any, move into `.ai-factory/test-runs/<user-slug>/`.

5. **Verify.** Run the script engine, `orchestrator implement`, against the project: it reads `roadmaps/<user-slug>.md` through the `roadmap_path` of step 1, and the artifact directories are created under `<user-slug>/` as the section above has them. The scenario engine names the same roadmap by `--roadmap roadmaps/<user-slug>.md`.
