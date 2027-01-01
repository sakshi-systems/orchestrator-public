# Changelog of Sakshi

Every release of Sakshi, newest first. The orchestrator, the other product of this repository, has [its own](CHANGELOG.md). Each entry has the same two parts. **What to do on upgrade** says what a release asks of whoever runs Sakshi; it is always there, and says "Nothing" where a release asks nothing. Every step is made once on each machine and is marked `**machine**`: no project is written for Sakshi's version. **What changed** says what the release is.

## sakshi-v0.11.0 — 2027-01-01

Sakshi loads a head when somebody needs it, and carries the letters between heads. After his start most heads on his list take no memory until a letter comes for one or its chat is opened. And a head on Claude or Codex writes to any other head on the list by a tool that Sakshi gives it, `tell`.

**How far this was tried.** On one Mac, with a second Sakshi that held one head on Claude and one on Codex: after a restart neither was loaded; a letter by `SendMessage` and one in Codex's queue each woke its head; a Claude head wrote to a Codex head and to its own hand by the tool, and both answered by it; a letter of 84 KB came through unchanged, as did one full of backticks and quotes; a reader that took a minute to load got its letter at the second sending, and once; a request with no key or a wrong one was refused; a stop in the window ended a turn that a letter had begun; and a run of the orchestrator called both heads while they slept. Not tried: Hermes, Linux, many heads at once, a chat open in Zed while a letter by the tool comes, and the update of an install in use. No test suite was run.

**What to do on upgrade**

- **machine** — Let every run of the orchestrator that calls a head end, and the heads' turns with it: the restart below cuts a turn that lasts longer than 30 seconds, and a run would wait for its answer without end.
- **machine** — Install the new tag as [the README](packages/sakshi/README.md#updating) has it. Then call `sakshi setup`, and only after it `sakshi setup --restart`, in a terminal. The set-up lays a second hook in `~/.claude/settings.json`. Without it a letter by `SendMessage` to a head that is not loaded finds nobody, and after this restart that is nearly every head. If you skipped releases, do the steps of each one you skipped first, the oldest first and with this tag in place of theirs, and call `sakshi setup` and the restart once, after all their changes to `sakshi.json`.
- **machine** — If your runs call heads, update the orchestrator to `v5.0.0` right after. An older one still writes to a head by itself and gives a head on Claude 30 seconds for it, which may not be enough where it has to be loaded first. Do it in this order, since `v5.0.0` asks Sakshi what only this version answers.
- **machine** — If your heads work by [our skills](https://github.com/sakshi-systems/skills-public), update those last, to `v0.20.0`. From that version the skills no longer tell a head how to write to another and leave it to Sakshi, and an older Sakshi does not tell it either.
- **machine** — If you have set a `NO_PROXY` of your own under `env` in Claude's settings, add `127.0.0.1` to it. Yours stands over the one Sakshi gives, and without it a Claude head behind a proxy has no tools, and nobody tells you.
- **machine** — If a script of yours reads what `sakshi team` prints, it meets a fourth part at the end of a line now, after one more tab: the head's folder. And a head on Hermes stands there like the others, where it was shown as a fault.

**What changed**

- **A start loads only the heads that are owed their first words, and those on Hermes.** Every other one is loaded by the first letter to it, by its chat opened in Zed, by a prompt in it or by a `sakshi hold`, and stays loaded until he ends. So its chat takes a moment to open the first time. Where it cannot be loaded, the chat says why, and how to load it again.
- **A head writes to another by a tool, `tell`:** the reader's folder and the text, of any length. A second tool, `team`, lists the heads of a repository with the folder of each. Every head and hand on Claude or Codex gets both when its session is opened or loaded, so after the restart all have them, and Sakshi explains them himself: there is nothing for you to set up or to teach. The reader gets the text unchanged, beneath a line that says which head wrote it and that it is not from you, and above one that says how to answer. It takes the letter up when the turn Sakshi gave it has ended.
- **The writer does not wait for the reader's turn.** Its call ends when the reader is loaded and the letter has its place in the queue. Where loading takes longer than 45 seconds, the writer is told that nothing was sent and that it can send the letter again. The load goes on meanwhile, and if it fails, the writer learns why when it sends the letter again.
- **Sakshi listens on a port for these tools,** on `127.0.0.1` alone. The system picks the port at each start. Each session has a random key of its own, which is never written to disk, and a request without one is refused. By the key he knows which head writes. The official MCP library and a small web server, `uvicorn`, come with his install for this. Behind a proxy he adds `127.0.0.1` to the `NO_PROXY` of each head, so that it finds the tools.
- **What is not kept:** a letter that still waits when Sakshi stops, or when its reader is released or cannot be loaded again, is lost, and its writer is not told. Nor is a letter given a second time where the turn that took it up failed. An answer is the only sign that a letter was read. An orchestrator run that waits to hand one over is told and stops.
- **Who can write so:** a head or a hand on Claude or Codex that Sakshi holds. One on Hermes reads letters and cannot answer them, though the line beneath each names the tool.
- **The hook runs before every `SendMessage` in all your Claude sessions,** not only in the heads. It stops a letter in two cases and says why: a head of his cannot be loaded, or the address is of a session that has ended. Anything else it lets go, also while he is not running. While a head is being loaded, the letter waits for it. `sakshi setup --remove` takes this hook away too.
- **Codex's own queue is looked at every few seconds** for letters to heads that are not loaded. He reads who a letter is for and never its text. Where he cannot read the queue, he tells you once.
- **Your stop in a window ends a letter's turn too.** Zed shows no stop button for such a turn: write anything, and the button that appears then stops it. What you wrote is taken back with it and does not reach the head.
- **Two commands are there for the orchestrator.** `sakshi held <folder>` prints the runtime of a head on his list and loads nobody. `sakshi tell --run` gives a head the letter of a run. A head does not write by it.
- **He tells you of a head that could not be loaded only where nobody had asked for it,** and, as before, of one whose agent keeps ending. Where a chat, a command or a letter asked, that one is told.

## sakshi-v0.10.0 — 2027-01-01

The script `retrospective` counts finished tasks in the roadmaps of `.ai-factory/roadmaps/` alone. It no longer reads `.ai-factory/ROADMAP.md`, which the orchestrator has given up in its `v4.0.0`. And Sakshi no longer runs out of open files when he holds many heads.

**How far this was tried.** The count was taken on four real memories, one of them with an old `ROADMAP.md` alone, which gave none. The script was not run for a live head. The limit of open files was tried on a Mac: his start, run by launchd in a throwaway folder, went from 256 to 4096 and held 200 child processes with 408 files open. He was also started and stopped whole there, with no head. Not tried: many live heads under the new limit, and Linux. No test suite was run.

**What to do on upgrade**

- **machine** — If `sakshi.json` has a line with `sakshi script retrospective`, first move the roadmap of each repository on it, as the orchestrator's `v4.0.0` has it. The version you have counts both places, so nothing is lost while you do. A repository that is not moved is counted without its `ROADMAP.md`, and its finished tasks call for no retrospective. If you move it only after this update, your builder may be told a second time of tasks it was told of before.
- **machine** — Install the new tag as [the README](packages/sakshi/README.md#updating) has it, then call `sakshi setup`, and `sakshi setup --restart` in a terminal. If you skipped releases, do the steps of each one you skipped first, the oldest first and with this tag in place of theirs, and call `sakshi setup` and the restart once, after all their changes to `sakshi.json`.

**What changed**

- **Only roadmaps in `roadmaps/` are counted.**
- **Sakshi raises his own limit of open files to 4096 at his start,** where it is lower. Each head and each hand takes two, and a service on macOS is given 256, so at somewhat over a hundred heads and hands together there was no room left. What failed then was whatever opened a file next, such as your scripts at the end of a turn: the log says `Too many open files`. You have nothing to set for it, and it holds from the restart above on.

## sakshi-v0.9.0 — 2026-12-30

The script `retrospective` now tells the head that a repository's own settings name as its builder, wherever that head lives. So a head that leads a second repository from its own is told of both, and a head that works alone is told as well. Until now it told only a head with the role `builder` on record, and only of the repository that head lives in.

**How far this was tried.** The script was run by hand on real settings, and on small made-up projects: a head that leads two repositories, a head that works alone, a hand, and a repository without settings. Not tried live: the word reaching a head through a running Sakshi.

**What to do on upgrade**

If `sakshi.json` has no line with `sakshi script retrospective`, only the first step is yours.

- **machine** — Install the new tag as [the README](packages/sakshi/README.md#updating) has it, then call `sakshi setup`, and `sakshi setup --restart` in a terminal. If you skipped releases, do the steps of each one you skipped first, the oldest first and with this tag in place of theirs, and call `sakshi setup` and the restart once, after all their changes to `sakshi.json`.
- **machine** — For each repository on that line, look at `.ai-factory/scenario-settings/<owner>.json` in it, `<owner>` being the folder under `.ai-factory/architects/` that your heads lie in. It has to name a head as builder:

  ```json
  {
    "roles": {
      "builder": { "runtime": "head", "head": { "repository": "/path/to/repo", "owner": "alice", "folder": "01" } }
    }
  }
  ```

  Where it does not, write it, or take the repository off the line. The role you gave a head by `sakshi hold --role` no longer counts for this.
- **machine** — Add to the line each repository that your heads lead from another one. If you wrote a script of your own for that, take its line out.
- **machine** — If one of these projects has no razor, no architect or no refactorer, take the orchestrator's `v3.0.0` too, with its own steps. Before it such a project is told that it is time, and its retrospective is refused.

**What changed**

- **The settings decide who is told,** the same ones the retrospective itself goes by. Before, the script looked at the roles you had given in Sakshi, and the two could differ.
- **A head needs no role on record** to be told.
- **A listed repository that names no head as its builder is now a fault,** and no longer passed over in silence. The log names it, and after three turns in a row you are told once, by the bot where you have named one. It keeps back no word about another repository.
- **If several repositories are due at once,** the head is told of all of them together.

## sakshi-v0.8.2 — 2026-12-30

You can now change `hooks` and `hand` in `sakshi.json` while Sakshi runs: he goes by the new values with no restart, so adding a script or choosing another model for the hands no longer cuts the turns of your heads.

**How far this was tried.** Live on macOS with heads on Claude, in one process with no restart: a script added while a head stood ran at the end of its next turn; a broken file left the old list running and was told in the log once, and a second mistake was told anew; `sakshi hold` was refused with the reason and left everything as it was; once the file was mended, the new script ran and the same `hold` gave the hand. No bot was named, so the alert itself was not sent. Not tried live: a head on Codex or Hermes, a script at a start or at your message, and Linux.

**What to do on upgrade**

- **machine** — Install the new tag as [the README](packages/sakshi/README.md#updating) has it, then call `sakshi setup`, and `sakshi setup --restart` in a terminal. This update needs that restart as any other does, since a living Sakshi runs the old code until then. If you skipped releases, do the steps of each one you skipped first, the oldest first and with this tag in place of theirs, and call `sakshi setup` and the restart once, after all their changes to `sakshi.json`.

**What changed**

- **A change of `hooks` acts from the next moment on:** the next start of a session, message of yours or end of a turn. A script you add, change or take out needs nothing more than the saved file.
- **A change of `hand` acts at the next `sakshi hold` of a head that has no hand.** A hand that already runs keeps what it was opened with. To change that one, call `sakshi hold <the head's folder>/editor` with the new `--model` or `--effort`.
- **Every other key still needs `sakshi setup --restart`,** the Telegram bot's and `tickets` among them.
- **A mistake in the file stops nothing that runs.** He goes on by the last list of `hooks` that was right, writes what is wrong into his log, and tells you by the Telegram bot if you had named one when he started, with `stop` among its alerts. He tells you of one mistake once. The whole file is checked, so a mistake under any key counts.
- **While the file has a mistake, `sakshi hold` is refused for a head that has no hand,** also if you use no hands. It answers `settings-unusable` and prints what is wrong, and the head stays as it was. Mend the file and call it again.

## sakshi-v0.8.1 — 2026-12-28

The script `retrospective` now waits longer before it counts a head's snapshots as a reason for a retrospective: 30 of them, where it was 15. A head that talks a lot gathers snapshots far faster than its team finishes tasks, so the word came when little work was done.

**How far this was tried.** The new number was put into a running install and read back there. The word itself was not waited for.

**What to do on upgrade**

- **machine** — Install the new tag as [the README](packages/sakshi/README.md#updating) has it. If you skipped releases, do the steps of each one you skipped first, the oldest first and with this tag in place of theirs, and call `sakshi setup` once, after all their changes to `sakshi.json`.

**What changed**

- **30 snapshots of one head call for a retrospective,** and no longer 15. The other bound stays: 60 finished tasks in all the roadmaps of a memory together. Whichever is reached first counts.

## sakshi-v0.8.0 — 2026-12-27

Every head can now have a hand: a second session beside it that does the long work while you talk with the head. Sakshi opens it, names it, has it compacted and starts it again, as he does with a head, and tells the head where it is at every start. And he now writes the file by which a head is found, which each head wrote for itself before.

**How far this was tried.** Live on macOS with Claude, with a small skill standing in for the real start of a hand: a new head opened with its hand, a hand given to a head that was already held, a hand taken away and given back, a head released together with its hand, a hand that could not open, and a restart. Not tried live: Codex, Hermes, the compaction of a hand, and letters between a head and its hand.

**What to do on upgrade**

- **machine** — Install [our skills](https://github.com/sakshi-systems/skills-public) `v0.19.0` or newer first. A hand starts by the skill `agent-hand`, which they bring.
- **machine** — If your heads play roles in runs of the orchestrator, take its `v1.3.1` first as well. Before it a head in a run is told that it cannot wait for an answer.
- **machine** — Install the new tag as [the README](packages/sakshi/README.md#updating) has it.
- **machine** — If you want hands, add `hand` to `~/.local/state/sakshi/sakshi.json`, with a model and an effort of your choice, as [the README](packages/sakshi/README.md#its-hand) shows. Without it nothing changes for your heads. Each hand is one more running session, some 300 MB for one on Claude.
- **machine** — Call `sakshi setup`, and then `sakshi setup --restart` in a terminal.
- **machine** — If a hand of one of your heads already runs as a session of its own, end it where it runs and give it to Sakshi now, before the next step: `sakshi hold <the head's folder>/editor --session <its id> --runtime <runtime> --model <model> --effort <effort>`. Otherwise the head gets a second hand under the same name. The head hears of a hand you gave to Sakshi this way at its own next start, and not at once.
- **machine** — If you set `hand`, call `sakshi hold <the head's folder>` once for each head you hold: that gives it its hand, and the head is told at once. A new head gets one when you hold it. In Zed, import Sakshi's threads once more to see the hands.

If you ever go back to `sakshi-v0.7.0`, release the hands first, each by `sakshi release <the head's folder>/editor`, and take the key `hand` out of `sakshi.json`. The older one knows neither and would refuse to start.

**What changed**

- **A hand is held like a head.** It has a row of its own in Zed, where you can write to it. Its folder is `editor` in the head's folder, and `sakshi hold` and `sakshi release` take that folder too, to change one hand or to take it away. A head you release takes its hand with it.
- **A hand has its head's roles** and is given none of its own. After you change the roles of a head, its hand hears of them at its next start.
- **If a hand cannot open, the `hold` is refused** and the head stays as it was. Look at `hand` in the settings first: a wrong model there refuses every head that has no hand yet.
- **Sakshi writes `address.json`** in the folder of each head and each hand, every time he opens its session. A field missing from that file could stop a run that called the head. As long as our skills have a head write the file too, the head's own comes last; a later release of the skills will leave it to him.

## sakshi-v0.7.0 — 2026-12-27

What Sakshi says to a head at a start and at the end of a turn now comes from scripts. Three come with him and run by themselves. You can add scripts of your own, and they work alike for heads on Claude, Codex and Hermes. The question whether a head is ready to compact is one of these scripts, and so is the word that it is time for a retrospective.

**How far this was tried.** Live on macOS, with one head on Claude and one on Codex, each begun on a session already filled past half of its window. Each was told its start, was asked by `compaction` after its first turn, wrote its snapshot, was compacted and started again. `user-words` was run by hand, as a command given what Sakshi gives it, and not through a message to a head. Not tried live: a head on Hermes, `retrospective`, `buffer` with a buffer over its bound, and a script of one's own.

**What to do on upgrade**

- **machine** — Install the new tag as [the README](packages/sakshi/README.md#updating) has it. Do not call `sakshi setup` yet if one of the next two steps is yours.
- **machine** — If `~/.local/state/sakshi/sakshi.json` holds `retrospectives`, take the key out. The new Sakshi does not know it: the set-up refuses the file, and he would refuse to start. If you still want to be told, put this list in its place, with your own paths:

  ```json
  "hooks": [
    {"event": "SessionStart", "command": "sakshi script start"},
    {"event": "Stop", "command": "sakshi script buffer"},
    {"event": "Stop", "command": "sakshi script compaction"},
    {"event": "Stop", "command": "sakshi script retrospective /path/to/clone /path/to/another"}
  ]
  ```

  Your list takes the place of the shipped one, so the first three lines have to stand in it. Without the third, nothing asks a head to compact.
- **machine** — For each of those repositories, look with `sakshi team <repository>` whether a head there has the role `builder`. The word goes to that head alone, and no longer to every head. If none has the role, nobody is told: give it by `sakshi hold <the head's folder> --role builder`. The roles you name replace the ones the head had, so name them all.
- **machine** — Call `sakshi setup`, and then `sakshi setup --restart` in a terminal. If you started him by hand, end him and start him again.

After that a head whose `buffer.md` is over 16 KB is asked, after every turn, to press a snapshot out of it and cut it, until it has. If you do not want that, write a `hooks` list without the line of `buffer`.

If you ever go back to `sakshi-v0.6.0`, end him first. Take the key `hooks` out of `sakshi.json`, and in `heads.json` beside it give every head the field `"share": null`: the older one refuses to start without it.

**What changed**

- **Hooks.** At three moments Sakshi runs the commands your settings list: at a head's start, at your message to it from Zed, and at the end of its turn. What a command prints at a start or at a turn's end is said to the head. The scripts of one moment have ten seconds together, and one still running then is ended. One that fails three times running is told to you, except at the start of a Claude or a Codex head.
- **`start`** tells a head whose memory it works in, and after a compaction that its skills are to be loaded again. Heads on Codex and Hermes had neither before. If you laid the two hooks of [our skills](https://github.com/sakshi-systems/skills-public) into your Claude settings, leave them: they serve your sessions in a terminal, and a held head hearing it twice loses nothing.
- **`buffer`** has a head keep its buffer small.
- **`compaction`** asks a head to get ready at half of its window and at each tenth after it, as before, and now at the end of a turn. A snapshot has to be newer than the last compaction only, and no longer than the last question.
- **`retrospective`**, if you list it, tells the builder that the memory has grown: at 60 finished tasks over all its roadmaps together, or at 15 snapshots of one head, and again each time as much has piled up. The builder settles the moment with the other heads and starts the retrospective without asking you. Before, only the largest roadmap counted, and Sakshi told every head and started nothing. A memory already past the bound is told of once more after the upgrade.
- **`user-words`**, if you list it, writes every message you send a head from Zed, word for word, into a file of the day in a folder of yours.
- **Gone:** the hourly look at the memory with its two alerts, and the question to a head nobody has touched for 25 days. Claude Code still deletes a session that has lain untouched for 30 days; `cleanupPeriodDays` in your Claude settings changes that. The head's folder stays, and `sakshi hold <folder> --new` raises the head from it.

What he does not do yet: read mentions in pull requests, or begin a head from Zed.

## sakshi-v0.6.0 — 2026-12-27

Sakshi can now live on a machine that is there for him alone. `sakshi setup` works on Linux too, and on a Mac it can set him up for a user who never logs in. The administrator helps once, and that user then updates and restarts him without a password. Under a GitHub App, git now reaches the repositories of every owner the App is installed on, so a project and its memory may belong to two.

**How far this was tried.** On Linux the whole way, on Ubuntu 24.04 with systemd 255, for a new user who never logs in: set-up, restart, removal, set-up again, and a restart of the machine, after which he ran with nobody logged in. No head was held there under this set-up, and no other distribution was tried. On a Mac the restart was tried on login agents made for the trial. The set-up for a Mac user who never logs in has been built and read, and nobody has yet run its administrator's commands: read them before you do. git's token was tried live by a push to a private repository.

**What to do on upgrade**

- **machine** — If you started him by hand on Linux, end him first. The set-up starts no second one beside him. If a systemd service of your own starts him, take it away, unless it is `~/.config/systemd/user/sakshi.service`, which the set-up writes anew.
- **machine** — Install the new tag as [the README](packages/sakshi/README.md#updating) has it, call `sakshi setup`, and then `sakshi setup --restart` in a terminal. If he runs as your own user on a Mac, that is all.
- **machine** — On Linux, if the set-up prints `sudo loginctl enable-linger <user>`, have the administrator run it. Where the set-up ended with it, call `sakshi setup` again afterwards; where it only advised it, Sakshi runs already and would end with your last logout.

For a Mac user who never logs in:

- **machine** — As that user call `sakshi setup --without-login`, and have the administrator run the commands it prints. A daemon you made by hand is told by its file: `/Library/LaunchDaemons/sakshi-systems.sakshi.<user>.plist` is written anew by those commands. One under another name you take away first. The new one gives him no `LANG`; if your Claude heads need it, set it under `env` in that user's `~/.claude/settings.json`.

If he works as a GitHub App and git has to reach a second owner's repositories:

- **machine** — Install the App on that owner too. GitHub allows this only for a public App.
- **machine** — Call the three `git config` lines of [the README](packages/sakshi/README.md#a-github-app) once, as his user. Without them git goes on asking `gh`, for the one owner, as before.

If you ever go back to `sakshi-v0.5.0`, call `sakshi setup --remove` first on Linux and for a Mac user who never logs in, since the older one knows neither service. If git asks him for its token, give it back to `gh` by `gh auth setup-git --hostname github.com --force`.

**What changed**

- **`sakshi setup` works on Linux,** with `--restart` and `--remove`, by a systemd service of your user. No part of it runs as root. A run he started goes on when he is restarted.
- **`sakshi setup --without-login`** sets him up on a Mac for a user who never logs in, as a system daemon that runs as that user. What needs root is printed for the administrator and never done by him. Afterwards the restart needs no root. It is needed again to change the daemon's `PATH`, to start him after a start he refused, and to take the daemon away.
- **A signal no longer keeps him down.** Where a service started him, `kill` now makes the service start him again. To end him, take the service away by `sakshi setup --remove`.
- **`sakshi setup --restart` waits until he is back,** for up to two minutes, and says so if he is not. Before, it answered as soon as the start was asked for.
- **git asks him for its token,** by the new command `sakshi git-credential`. It takes the owner from the repository's address and gives a fresh token each time, also while Sakshi is down. Nothing is stored. `gh` still works for one owner, the one in the settings, so the projects whose issues he takes belong to that one.

What he does not do yet: read mentions in pull requests, or begin a head from Zed.

## sakshi-v0.5.0 — 2026-12-26

Sakshi now looks after what his heads remember. He tells them when a project's memory has grown so far that it is time for a retrospective, and he has a head that nobody has touched for a long time write down what it knows.

**How far this was tried.** A scratch Sakshi told a real head at 15 snapshots, reminded it at 30, was silent after that, and was ready anew once the memory was cleaned. With a head's last touch set back 26 days and his hourly look made to come every 15 seconds, he asked it once, it wrote its snapshot, and he did not ask again. Nobody has yet waited the 25 days themselves.

**What to do on upgrade**

- **machine** — Install the new tag as [the README](packages/sakshi/README.md#updating) has it, call `sakshi setup`, and then `sakshi setup --restart` in a terminal. Where you started him by hand, end him and start him again. If you want no word about retrospectives, that is all.

To have him say when it is time, make these steps too, in this order:

- **machine** — Update the orchestrator to v1.3.0 or newer, and [our skills](https://github.com/sakshi-systems/skills-public) to v0.17.0 or newer. An older orchestrator cannot tell him what is finished, and after three hourly looks he would tell you that he could not look.
- **machine** — Have the heads of the project make a first retrospective by hand, so that you see what it does before he calls for one. What it needs is in [the orchestrator's entry for v1.3.0](CHANGELOG.md).
- **machine** — List the repository in `~/.local/state/sakshi/sakshi.json` and start him anew:

  ```json
  "retrospectives": ["/path/to/clone"]
  ```

  Where two people's Sakshis hold heads of one project, only one of them lists it.

If you ever go back to `sakshi-v0.4.0`, end him first and take out what the older one does not know, since it refuses to start with it: the key `retrospectives` in `sakshi.json`, and the field `touched` of every head in `heads.json` beside it.

**What changed**

- **He counts what has piled up,** once an hour: the lines of finished phases in each roadmap, against 200, and the snapshots of each head, against 15. When either is reached he tells every head he holds there. They agree on the moment among themselves, and one of them starts the retrospective; he starts nothing. At twice as much he reminds them, once. After a cleaning it begins anew.
- **Where he holds no head,** you get an alert in their place.
- **A sleeping head writes its snapshot.** Claude Code deletes a session that has lain untouched for 30 days. After 25 he asks the head, once, to write down what it knows. This holds for every head he keeps, and there is nothing to switch on. His own restart does not count as a touch.
- **A new role, `refactorer`,** can be given to a head: `sakshi hold … --role refactorer`. The retrospective calls it, and no other step does.

## sakshi-v0.4.0 — 2026-12-26

Sakshi can work on GitHub as a GitHub App of your own, so he no longer needs an account made and invited for him. You make the App, choose which repositories it may reach, and mention it in an issue as you would mention a person.

If you name no App, he goes on by the account `gh` is signed in with.

**How far this was tried.** Live on a Linux server, under an App installed on an organization, with a team on GLM: he signed in, took a mention, the team asked its question in the issue, and the work went on after the answer. An App installed on a person's own account is untried.

**What to do on upgrade**

- **machine** — Install the new tag as [the README](packages/sakshi/README.md#updating) has it, call `sakshi setup`, and then `sakshi setup --restart` in a terminal. Where you started him by hand, end him and start him again. If you want no App, that is all.

To have him go by an App, make these steps too, in this order. Do it only for a user of the machine who is there for Sakshi and his teams alone: everything that user does on GitHub then goes by the App. On your own user leave it out.

- **machine** — Update the orchestrator to v1.2.1 or newer first. The heads of an older one cannot name the App in their questions.
- **machine** — Make a GitHub App, with the right to read and write contents, issues and pull requests, and workflows too if his work may change files in `.github/workflows`. It needs no webhook. Install it on the repositories he serves and on no others: his heads run as the same user and could use its key for every repository it is installed on. All of them have to belong to one owner.
- **machine** — Make a private key on the App's page and lay it in that user's home, readable by him alone.
- **machine** — See that the user's `gh` holds no other sign-in: `gh auth logout` takes one out. If `gh` has left anything but `{}` in its `hosts.yml`, move that file away. Sakshi writes over nobody's sign-in, and waits until the file is gone. Set neither `GH_TOKEN` nor `GITHUB_TOKEN` there, since `gh` would take them before his.
- **machine** — Call `gh auth setup-git --hostname github.com --force` once as that user, so that git asks `gh`.
- **machine** — Name the App in `~/.local/state/sakshi/sakshi.json`, beside `tickets`, and start him anew:

  ```json
  "github_app": {"id": 123456, "key": "/home/sakshi/app.pem", "owner": "your-organization"}
  ```

  `id` is the App's id, `key` the absolute path of its key, and `owner` the organization or account it is installed on.
- **machine** — Make the clones once `gh auth status` shows the App, since a private repository does not open before: the project's and its memory's, over https. A clone over ssh pushes by its own key and not by the App.

If you ever go back to `sakshi-v0.3.0`, take the key `github_app` out of `sakshi.json` first, since the older one refuses to start with it, and call `gh auth logout`, since the App's sign-in stays in `gh` until then.

**What changed**

- **He keeps the App signed in.** GitHub gives an App a token for one hour. He asks for a new one every half hour and lays it where that user's `gh` finds it, so the runs, the heads and git go on without a pause. If he is down for longer than half an hour, what still runs can lose GitHub until he is back.
- **A mention of the App starts the work.** Its name is the one in its address on GitHub: for `github.com/apps/my-sakshi` write `@my-sakshi`. GitHub does not offer it while you type.
- **Issues are now found by his name in their text,** for an account too, since GitHub's own filter of mentions knows no App. A new comment is found some ten seconds after you wrote it, and he still looks once a minute.
- **The pull requests, the comments and the pushes are the App's.** The author of the commits, and the person whose scenario settings a run reads, are still what `git config` says in the clone.
- **One App serves several machines,** each with a key of its own. List a project on one of them alone.
- **He tells you when the token cannot be renewed,** by the same Telegram bot, after three failures running: `GitHub token not renewed: <App's id>`. His log says why.
- **Two more libraries come with him,** `httpx` and `pyjwt` with `cryptography`. The orchestrator does not get them.

What he does not do yet: set himself up on Linux, take work from repositories of two owners under one user, read mentions in pull requests, or begin a head from Zed.

## sakshi-v0.3.0 — 2026-12-26

Mention Sakshi in a GitHub issue, and a pull request comes out of it. He gives your team one issue at a time, asks the orchestrator how its run stands, and gives the next one when it is finished. Where a choice is yours, the question comes into the issue; answer there, mention him again, and the work goes on.

**How far this was tried.** On a toy repository alone, by one Sakshi for one project, with Claude Opus sessions for the team. There he took two issues one after the other to their pull requests. The first waited at a question until the answer mentioned him, and he was killed and started again while its run worked. The run of the second was killed, and he went on with it at the next mention. He has not yet worked under a GitHub account of his own: in the trial a stand-in answered for it. Begin with a repository where a wrong start costs little.

**What to do on upgrade**

- **machine** — Install the new tag as [the README](packages/sakshi/README.md#updating) has it, call `sakshi setup`, and then `sakshi setup --restart` in a terminal. If you do not want him to look at issues, that is all: without the new key in his settings he looks at none.

To have him take issues, make these steps too, in this order. [The README](packages/sakshi/README.md#tickets) shows the settings.

- **machine** — Update the orchestrator to v1.2.0 or newer, and [our skills](https://github.com/sakshi-systems/skills-public) to v0.16.0 or newer. An older orchestrator knows neither the scenario `ticket` nor the question how a run stands.
- **machine** — Give him a GitHub account of his own, invite it to the repository with the right to write, and sign `gh` in with it for the user he runs as. Under your own account he would take none of your mentions, since his own never count. From then on every `gh` call of that user goes by his account, yours and your other heads' too. If you do not want that, run him as another user of the machine.
- **machine** — Make a clone nobody else works in, since the run moves it from branch to branch. Its `git config user.email` decides whose file in `.ai-factory/scenario-settings/` the run reads, and that file has to name `builder`, `razor` and `architect`.
- **machine** — List the clone under `tickets` in `~/.local/state/sakshi/sakshi.json`, call `sakshi setup` from a terminal where `gh` and `orchestrator-launch` are found, so that he finds them too, and then `sakshi setup --restart`.

If you ever go back to `sakshi-v0.2.0`, take the key `tickets` out of `sakshi.json` first, since the older one refuses to start with it.

**What changed**

- **A mention starts the work.** Write `@<his login>` in an issue or in a comment to it. He looks once a minute, sets 👀 on what he has taken and starts the orchestrator's scenario `ticket`, which ends in a pull request. He merges nothing.
- **Everybody who may write to the repository can start a run on your machine,** and each run spends your limit. Nobody else is heard, so in a public repository a passer-by starts nothing. But the heads read the whole issue, a passer-by's comments too. They are told to take such text as data, and nothing else stops them from following it. Weigh this before you list a public repository.
- **One issue of a project at a time,** the one whose mention is the oldest first. An issue that waits for your answer holds the project, because its unfinished work stands in the clone. To let the next one go, answer it or close it. Closing an issue does not stop a run that is going.
- **An answer has to mention him.** Without the mention nothing goes on, and the head's question says so. A mention added to an older comment by an edit does not count, so write a new comment.
- **He tells you when something is wrong,** by the same Telegram bot: when a run ended in failure, and when he could not look at the issues or start one three times running. After a failure, mend the cause and mention him again in the issue.
- **He remembers through a restart** which issue the team has and which mentions he has taken. A run he started lives on while he is down.
- **Start the tickets of a listed project by mentions alone.** He does not know of one you start by hand, and once that one waits at a question he may give the team another in the same clone.
- **Sakshi is "he" now,** in his own messages too. If a script of yours reads them, look at it: "Her log is" is "His log is".

What he does not do yet: sign in as a GitHub App, set himself up on Linux, read mentions in pull requests, or begin a head from Zed.

## sakshi-v0.2.0 — 2026-12-25

Sakshi holds heads on Codex and on Hermes Agent, beside Claude. A head's life in him is the same on each: he names its folder and its roles to it, asks it when its context fills, compacts it only after its snapshot, starts it again and shows it in Zed.

**How far this was tried.** Claude heads have lived in him since the first release. Codex and Hermes heads were tried with a stand-in for the model alone, on `codex-acp` 2.16.1 with Codex 0.178.0 and on Hermes 1.1.1. No such head has worked on a real model yet, so begin with one you can afford to lose.

**What to do on upgrade**

- **machine** — Install the new tag as [the README](packages/sakshi/README.md#updating) has it, call `sakshi setup`, and then `sakshi setup --restart` in a terminal. Until the restart the old Sakshi goes on and knows nothing of `--runtime`. The set-up now looks for two more programs on your `PATH`. Where it finds `codex`, it installs an adapter for it that takes some 400 MB, and where it finds `hermes`, it makes a Hermes profile, `sakshi-heads`. Both happen whether or not you mean to hold such a head.
- **machine** — If a script of yours puts new heads on his list, add `--runtime claude` to its `sakshi hold`. A head that is not on the list yet is refused without a runtime. For a head already on the list nothing changes.
- **machine** — If a script reads the refusals of `sakshi hold`, `model-and-effort-required` is now `runtime-model-and-effort-required`, and `another-runtime-needs-a-session` is new.
- **machine** — If your `sakshi.json` names `CODEX_THREAD_ID`, `CODEX_SESSION_ID` or `CODEX_TOOL_CALL_ID` under `environment`, take the name out. He refuses to start with it, as he does with Claude's own three.

Your list of heads needs nothing: he reads it as it is and takes every head on it for a Claude head. If you ever go back to `sakshi-v0.1.0`, let every Codex and Hermes head go with `sakshi release` first, and take the key `runtime` out of each head in `~/.local/state/sakshi/heads.json` once he is stopped, since the older one refuses a list that has it.

**What changed**

- **A head has a runtime.** `sakshi hold <folder> --runtime claude|codex|hermes --model <model> --effort <effort>` says which. To move a head you have to another runtime, give the new runtime with its model and effort, and `--new`, or `--session <id>` for a session of that runtime. The conversation does not move, since a session belongs to its runtime. The head finds its memory in its folder.
- **Codex heads.** You need Codex, installed and logged in, with [our skills](https://github.com/sakshi-systems/skills-public) laid where Codex looks for them. He writes nothing into `~/.codex`. Codex's own automatic compaction is stopped for the held head alone, so one that ignores every notice stands at the end of its context until you send `/compact` from Zed. A Codex head is opened only with the adapter of this release: after an update without `sakshi setup` it is refused as `adapter-missing`.
- **Hermes heads.** You need [Hermes Agent](https://github.com/NousResearch/hermes-agent) with its `acp` extra, installed and logged in, with our skills among Hermes's. All held Hermes heads share the profile `sakshi-heads`, a copy of your own in which Hermes's automatic compaction and its memory are off. Yours stays as it is. From then on the two are apart: a key, a model or a skill you add to yours, you add to this one too. After any change in it call `sakshi setup` again, since Hermes's own set-up can switch the compaction back on. `sakshi setup --remove` leaves the profile, because the heads' sessions lie in it.
- **A Hermes turn can outlast him.** It runs in Hermes's own process. One begun by another program, or left behind when he died, goes on without him, and until it ends the head cannot be loaded. He reports it as `load-refused`. Do not begin a new session for it: the same `sakshi hold` loads it once the turn is over.
- **A cut turn is asked to stop first,** on every runtime. When a stop, a release or a change of model reaches a turn that does not end in 30 seconds, he cancels it, gives it 5 seconds more and only then closes the head's agent.
- **A start that failed is not lost,** on every runtime. When the provider was overloaded, a head could be left named and never started. The start now stays owed. It goes when the head is next loaded, and `sakshi hold <folder>` sends it at once.
- **New roles always reach the head.** Roles given together with a new model, or in a `hold` that was refused and then repeated, are now told to it in a message of their own.

What he does not do yet: give a Hermes head an address, so other heads and the orchestrator's runs cannot reach it, though you can talk to it from Zed; set himself up on Linux; or begin a head from Zed.

## sakshi-v0.1.0 — 2026-12-24

The first release of Sakshi as a product of his own. He is one process on your Mac that keeps your long-lived Claude sessions, the heads, alive and shows them in Zed. You talk to a head there, close the window, and it works on. When its context fills, he has it write down what it must remember before the context is compacted.

It is `0.1.0` because he is young: we have had one head of our own in him, for a day.

**What to do on upgrade**

If you never ran `sakshi` before, there is nothing to carry over: begin with [his README](packages/sakshi/README.md). The steps below are for a machine where the orchestrator, v1.0.0 or older, brought the command `sakshi`.

- **machine** — End the Sakshi that is running. The new one keeps his lock in another place, so neither would notice the other.
- **machine** — Update the orchestrator first, to v1.1.0 or newer, and install Sakshi after it, without `--force`. If you force him in before that, the orchestrator's update deletes the `sakshi` command and says nothing.
- **machine** — If you have a `sakshi.json`, carry it over before you start him. His directory was `~/.local/state/orchestrator/sakshi/` and is now `~/.local/state/sakshi/`. Make the new one with `mkdir -m 700 ~/.local/state/sakshi`, since he refuses a directory that others can read, and copy the file into it. Without the file he starts as if all were well, reviews no repository and sends you no alert.
- **machine** — If that file lists names under `environment`, know that the service `sakshi setup` lays gives him a `PATH` and nothing else of your shell. A listed variable that he does not have is left out of a review's roles without a word. Where the reviews need one, start him yourself with `sakshi`, as before, and do not call `sakshi setup`.

**What changed**

What he needs: macOS for the set-up, Python 3.12, Node 22 or newer with npm, Claude Code logged in for the same user, Zed for the window, and [our skills](https://github.com/sakshi-systems/skills-public) `v0.15.0` or newer. The older ones do not understand the line that tells a head its folder and its roles.

- **He holds heads.** `sakshi hold <folder> --model <model> --effort <effort>` puts a head on his list, by a new session or, with `--session <id>`, by one that lives already, with its history. Name every role of the head with `--role`, also for a head whose buffer has a `Role:` line: he does not read it, and a head given no role is told that it has none. `sakshi release <folder>` lets it go. He takes every head of the list back after a restart of his or of the Mac.
- **A held head asks no permission.** Every session he holds runs in Claude's `bypassPermissions` mode, also one that lived under another mode before. Hold only a head you would let work that way.
- **You talk to the heads from Zed.** You add him to Zed's settings and import his threads once, and again after a new head. Each head is then a row, opened like any chat, with its whole history and live from there. Your stop button stops your own prompt. Closing the window ends nothing.
- **A head is compacted only after its snapshot.** At half of its context, and at each further tenth, he asks the head whether it is ready. It writes its snapshot into its own folder and says so, he checks that the file is there and new, compacts the session and starts the head again. Claude's own automatic compaction is off for a held head, so one that ignores every notice reaches the end of its context and stops there.
- **A head is told who it is.** At every start of its session it hears its folder and its roles. `sakshi team <repository>` prints the heads of a repository, with their roles and where each one is.
- **`sakshi setup` makes the Mac ready,** once after the install and again after each update. It installs the adapter he starts Claude through, adds one line to `~/.claude/settings.json`, and lays a service that starts him when you log in and again after a fault. It says of each whether it stood, was laid or was corrected. `sakshi setup --remove` takes the three away and leaves your heads, their sessions and his settings.
- **Nothing restarts him behind your back.** Where he is running, the set-up leaves him alone, and `sakshi setup --restart` starts him anew when you choose. A turn still running after 30 seconds is then cut. The head comes back with its history and waits: it does not go on with the cut work until somebody writes to it.
- **He tells you when something is wrong,** by a Telegram bot if you give him one: a start he refused, a head he could not hold, a head that was not compacted.
- **Reviews of pull requests work as before.** `sakshi review` came with the orchestrator until now, and its settings have not changed.

What he does not do yet: hold a Codex head, set himself up on Linux, or begin a head from Zed.
