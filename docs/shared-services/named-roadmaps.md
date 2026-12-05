# Named roadmaps

## What it is

An optional per-developer roadmap, in place of the shared `ROADMAP.md`, so each developer's own task queue runs independently. A person can also run another's roadmap by its slug, on their own subscription and in their own environment.

The script engine's setting `roadmap_path` selects which roadmap `orchestrator implement` and `orchestrator test` read ([The script engine's settings](../script-engine/settings.md#the-keys)); the scenario engine's `orchestrator run` takes its roadmap from its own option alone ([A run takes a roadmap by slug](#a-run-takes-a-roadmap-by-slug)). `roadmap_path` has three mutually exclusive states:

- **Absent, or an empty string** — `ROADMAP.md` is used, as when the setting does not exist.
- **The literal `"my"`** — the personal roadmap of this workstation's git identity, `.ai-factory/roadmaps/<user-slug>.md`. The user-slug is derived by the family's rule, whose home is [multiuser roadmaps](https://github.com/sakshi-systems/skills-public/blob/main/docs/philosophy/multiuser-roadmaps.md), from `git config user.email` and, where there is none, `user.name`. The orchestrator derives it in its own code, in the target project, so an installed orchestrator needs no skills package for it, and the same derivation names a person's settings file of either engine ([the script engine's](../script-engine/settings.md), [the scenario engine's](../scenario-engine/settings.md)). Where neither setting yields a slug, the run halts naming both. The file's first line must be `> Owner: <email>` (the git name when no email is set), matching the current git identity: a mismatch or an unrecognized first line halts the run naming the owner. A file that does not exist halts the run naming the file it expected, and the run never takes another roadmap in its place.
- **Any other value** — an explicit relative path under `.ai-factory/`, such as `roadmaps/alice.md`, used in its normalized form, so `./ROADMAP.md` and `ROADMAP.md` are one roadmap and one artifact namespace. An explicit value always wins and has no owner check.

An absolute path, or a path containing a `..` segment, is a startup error naming the invalid value.

The script engine takes the roadmap from `roadmap_path` alone, and the scenario engine takes it from `--roadmap` alone, with the default `ROADMAP.md` where the option is absent. The two pick a roadmap by the same values and by different means, and neither reads the other's.

The test roadmap is always derived from the main one: `ROADMAP_TESTS.md` for the default roadmap, the same directory with a `-tests` suffix for a named one (`roadmaps/alice.md` becomes `roadmaps/alice-tests.md`). There is no separate setting for it.

## Where a roadmap's artifacts lie

A roadmap's artifacts lie under a name keyed by the roadmap file's stem. The default pair keeps `plans/`, `plan-reviews/`, `reviews/` and `test-runs/` flat. A named roadmap's artifacts move into a subdirectory of each, named by its stem: `roadmaps/john-doe.md` gives `plans/john-doe/` and `reviews/john-doe/`. The named pair's test sibling, `roadmaps/john-doe-tests.md`, keys off the same stem, so the pair shares one numbering axis, as the default pair shares its flat directories. Each developer's numbering therefore stays on its own axis, and merging branches never collides.

## A run takes a roadmap by slug

`orchestrator run` takes an optional `--roadmap` with three values, and the roadmap of a run comes from the option alone ([the command](../scenario-engine/reference.md#the-command)):

- **Absent** — `ROADMAP.md`. No setting of the script engine is read for it.
- **`my`** — the personal roadmap, resolved by this page's own rule for both engines, the owner check and its halts included.
- **A slug** — `.ai-factory/roadmaps/<slug>.md`, run with no owner check. The check stays on `my`, where it catches an accidental second identity. A slug whose file does not exist halts the run and names the file it expected.

A slug is one path component. A value that is not one, an empty value included, is refused before any step starts ([Refusals](../scenario-engine/reference.md#refusals)).

A slug runs another person's roadmap on one's own subscription and in one's own environment, so that one roadmap can run on two machines and the results can be compared. The run works in one's own clone and pushes after every task, as every run does, so a comparison run on another's slug belongs on a branch of its own. The test roadmap follows the chosen one — `orchestrator run test --roadmap alice` walks `roadmaps/alice-tests.md` — and the artifacts lie under the slug's stem, as for any named roadmap.

The commands over a run's data take no slug: they require the option, have no default roadmap, and name the roadmap by `my` or by its path ([Addressing a task and a phase](run-data.md#addressing-a-task-and-a-phase)).

## Moving an existing project

1. **Run settings.** Create `<project>/.ai-factory/run-settings/<user-slug>.json`, your own file of the script engine's settings, committed with the project ([The script engine's settings](../script-engine/settings.md)):

   ```json
   { "roadmap_path": "my" }
   ```

   Every key of the project's `.ai-factory/orchestrator.json` moves into this file, except the machine's keys, `telegram_alerts` among them, which move into the machine's base ([The common settings](settings.md)); then that file is deleted: where it exists, the run stops at its start, naming it and the file its values move to.

   The scenario engine reads no `roadmap_path`: `orchestrator run SCENARIO --roadmap my` takes the personal roadmap.

2. **Roadmaps** move into `.ai-factory/roadmaps/`: `ROADMAP.md` becomes `roadmaps/<user-slug>.md` and `ROADMAP_TESTS.md` becomes `roadmaps/<user-slug>-tests.md`, each with `> Owner: <your git email>` as its first line.

3. **Specs** move into `.ai-factory/specs/<user-slug>/`, and the `Spec:` tags in the roadmap lines are rewritten to `specs/<user-slug>/…`.

4. **Test runs**, if any, move into `.ai-factory/test-runs/<user-slug>/`.

5. **Verify.** Run the orchestrator against the project: it resolves `roadmaps/<user-slug>.md` from your git identity, and the artifact directories are created under `<user-slug>/` as the section above has them.
