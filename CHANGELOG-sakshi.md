# Changelog of Sakshi

Every release of Sakshi, newest first. The orchestrator, the other product of this repository, has [its own](CHANGELOG.md). Each entry has the same two parts. **What to do on upgrade** says what a release asks of whoever runs Sakshi; it is always there, and says "Nothing" where a release asks nothing. Every step is made once on each machine and is marked `**machine**`: no project is written for Sakshi's version. **What changed** says what the release is.

## sakshi-v0.1.0 — 2026-12-24

The first release of Sakshi as a product of her own. She is one process on your Mac that keeps your long-lived Claude sessions, the heads, alive and shows them in Zed. You talk to a head there, close the window, and it works on. When its context fills, she has it write down what it must remember before the context is compacted.

It is `0.1.0` because she is young: we have had one head of our own in her, for a day.

**What to do on upgrade**

If you never ran `sakshi` before, there is nothing to carry over: begin with [her README](packages/sakshi/README.md). The steps below are for a machine where the orchestrator, v1.0.0 or older, brought the command `sakshi`.

- **machine** — End the Sakshi that is running. The new one keeps her lock in another place, so neither would notice the other.
- **machine** — Update the orchestrator first, to v1.1.0 or newer, and install Sakshi after it, without `--force`. If you force her in before that, the orchestrator's update deletes the `sakshi` command and says nothing.
- **machine** — If you have a `sakshi.json`, carry it over before you start her. Her directory was `~/.local/state/orchestrator/sakshi/` and is now `~/.local/state/sakshi/`. Make the new one with `mkdir -m 700 ~/.local/state/sakshi`, since she refuses a directory that others can read, and copy the file into it. Without the file she starts as if all were well, reviews no repository and sends you no alert.
- **machine** — If that file lists names under `environment`, know that the service `sakshi setup` lays gives her a `PATH` and nothing else of your shell. A listed variable that she does not have is left out of a review's roles without a word. Where the reviews need one, start her yourself with `sakshi`, as before, and do not call `sakshi setup`.

**What changed**

What she needs: macOS for the set-up, Python 3.12, Node 22 or newer with npm, Claude Code logged in for the same user, Zed for the window, and [our skills](https://github.com/sakshi-systems/skills-public) `v0.15.0` or newer. The older ones do not understand the line that tells a head its folder and its roles.

- **She holds heads.** `sakshi hold <folder> --model <model> --effort <effort>` puts a head on her list, by a new session or, with `--session <id>`, by one that lives already, with its history. Name every role of the head with `--role`, also for a head whose buffer has a `Role:` line: she does not read it, and a head given no role is told that it has none. `sakshi release <folder>` lets it go. She takes every head of the list back after a restart of hers or of the Mac.
- **A held head asks no permission.** Every session she holds runs in Claude's `bypassPermissions` mode, also one that lived under another mode before. Hold only a head you would let work that way.
- **You talk to the heads from Zed.** You add her to Zed's settings and import her threads once, and again after a new head. Each head is then a row, opened like any chat, with its whole history and live from there. Your stop button stops your own prompt. Closing the window ends nothing.
- **A head is compacted only after its snapshot.** At half of its context, and at each further tenth, she asks the head whether it is ready. It writes its snapshot into its own folder and says so, she checks that the file is there and new, compacts the session and starts the head again. Claude's own automatic compaction is off for a held head, so one that ignores every notice reaches the end of its context and stops there.
- **A head is told who it is.** At every start of its session it hears its folder and its roles. `sakshi team <repository>` prints the heads of a repository, with their roles and where each one is.
- **`sakshi setup` makes the Mac ready,** once after the install and again after each update. It installs the adapter she starts Claude through, adds one line to `~/.claude/settings.json`, and lays a service that starts her when you log in and again after a fault. It says of each whether it stood, was laid or was corrected. `sakshi setup --remove` takes the three away and leaves your heads, their sessions and her settings.
- **Nothing restarts her behind your back.** Where she is running, the set-up leaves her alone, and `sakshi setup --restart` starts her anew when you choose. A turn still running after 30 seconds is then cut. The head comes back with its history and waits: it does not go on with the cut work until somebody writes to it.
- **She tells you when something is wrong,** by a Telegram bot if you give her one: a start she refused, a head she could not hold, a head that was not compacted.
- **Reviews of pull requests work as before.** `sakshi review` came with the orchestrator until now, and its settings have not changed.

What she does not do yet: hold a Codex head, set herself up on Linux, or begin a head from Zed.
