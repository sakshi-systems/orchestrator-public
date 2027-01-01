# Sakshi

> The always-running process that holds your long-lived Claude, Codex and Hermes sessions and shows them in Zed.

Sakshi is the one process on your machine that holds your heads and shows them in Zed. A head is a long-lived session of Claude Code, Codex or Hermes Agent with a folder of memory in a repository, and a head is held when Sakshi runs its session and keeps it alive: a listed head's session runs from the first need of it, and is kept alive from then on. You see a head and talk with it in its window, a chat in Zed. A window that closes ends nothing: the head works on, and you find it as it is when you open it again. As a head's context fills, Sakshi asks it to write its snapshot, and compacts the context after that. He is installed and updated apart from the orchestrator, so an update of one leaves the other as it is.

## What he needs

- macOS, or Linux with systemd
- Python 3.12 or newer, [uv](https://docs.astral.sh/uv/) and git
- Node 22 or newer, with npm
- Claude Code, installed and logged in for the same user
- Codex, installed and logged in for the same user, where you want heads on it
- [Hermes Agent](https://github.com/NousResearch/hermes-agent) with its `acp` extra, installed and logged in for the same user, where you want heads on it; `hermes acp --check` says whether the extra is there, and `hermes pm install --extra acp` adds it
- [the family's skills](https://github.com/sakshi-systems/skills-public) `v0.19.0` or newer, since a head's hand needs them
- Zed, for the window
- [the orchestrator](https://github.com/sakshi-systems/orchestrator-public), v1.3.0 or newer, where he is to start the work of tickets, and [gh](https://cli.github.com) too, signed in for the same user or left to him to sign in as [a GitHub App](#a-github-app)

## Install

Sakshi is installed as a tool from a release tag of this repository, in an environment of his own:

```bash
uv tool install "git+https://github.com/sakshi-systems/orchestrator-public@sakshi-vX.Y.Z#subdirectory=packages/sakshi"
```

`sakshi-vX.Y.Z` is the tag of Sakshi's release to install; the repository's other tags are the orchestrator's. The quotes belong to the command, since `#` stands in it. Where the shell does not find `sakshi` afterwards, `uv tool update-shell` puts uv's commands on the `PATH`.

**If you have an older orchestrator, update it first.** An orchestrator installed before Sakshi was a package of his own has a command `sakshi` itself: `uv tool list` then shows `sakshi` among the commands of `orchestrator`. Update that orchestrator by [its own install](https://github.com/sakshi-systems/orchestrator-public#install) before you install Sakshi. uv refuses to install Sakshi over that command, and where it is forced, the orchestrator's next update deletes the command without a word.

## Set-up

For a Mac user who never logs in, start with [the dedicated call below](#a-user-who-never-logs-in). Otherwise open a new terminal and call this once as yourself. A call through `sudo` is refused.

```bash
sakshi setup
```

It lays these things, in this order, and says of each whether it `stood`, was `laid` or was `corrected`. A second call puts right what differs.

1. **The adapters,** at the versions this release names: `claude-agent-acp`, through which he starts Claude, in `~/.local/state/sakshi/adapter/`, and where `codex` is on your `PATH`, `codex-acp`, through which he starts Codex, in `~/.local/state/sakshi/codex-adapter/`. npm installs them, each with a harness of its own of some 400 MB, and the first install can take some minutes. If you install Codex later, call the set-up again.
2. **The heads' Hermes profile,** `sakshi-heads`, where `hermes` is on your `PATH`: a copy of your own profile with Hermes's own compaction and memory switched off in it, since Sakshi compacts a head himself, after its snapshot. Your own profile stays as it is. A key, a model or a skill you add to yours later, the family's skills among them, you add to this one too, by `hermes -p sakshi-heads`. After any change in it call `sakshi setup` again: Hermes's own `hermes setup` can switch the compaction back on. If you install Hermes later, call the set-up again.
3. **The head's line,** one `SessionStart` hook in `~/.claude/settings.json`. It tells a Claude head its folder and its roles, and says nothing in any other session. A Codex head hears them without a line in your settings: nothing is written into `~/.codex`. A Hermes head hears them from Sakshi. Your other settings in that file stay as they are, and a file that cannot be read as settings is refused and left.
4. **The letters' hook,** one `PreToolUse` hook in the same file, which runs before every `SendMessage` in all your Claude sessions. Where the letter is to a Claude head he holds, he first has that head's agent stand. It stops a letter, and says why, only where that head cannot be woken or where the address is of a session that has ended; otherwise it says nothing, also while he does not run.
5. **The service,** which starts him when you log in and again after a fault: `~/Library/LaunchAgents/sakshi-systems.sakshi.plist` on macOS, `~/.config/systemd/user/sakshi.service` on Linux. For a user who never logs in see [below](#a-user-who-never-logs-in).

Where no Sakshi runs, the set-up starts him or prints the administrator's commands for a daemon, described below. Where Node or npm is missing, the set-up names it and lays nothing. They are never installed for you.

**The `PATH` of your heads is the `PATH` of that terminal.** The set-up writes the `PATH` of the shell that calls it into the service, and that is what the commands of every head find: `sakshi`, `node`, `claude`, `git`, `uv`, `gh`. So call it again when your `PATH` has changed, and then call `sakshi setup --restart`; a daemon's is changed as said below. Nothing else of the shell is taken. Another variable the heads need, a proxy's address for one, stands under `env` in the Claude settings, `~/.claude/settings.json`. A `NO_PROXY` set there stands over the one Sakshi gives, so it has to hold `127.0.0.1`, where a head finds its tools.

### A user who never logs in

A user of the machine that is there for Sakshi and his heads alone, on a server or beside you on a Mac, never logs in, and nothing of his starts by itself. As that user, call this on a Mac, and plain `sakshi setup` on Linux:

```bash
sakshi setup --without-login
```

On macOS it lays everything that is the user's and prints the commands that lay and start a system daemon. Read them and run them in a terminal as the machine's administrator.

On Linux a user's service lives without a login only where the user is allowed to linger. Where he is not, the set-up lays the unit and ends with the command that allows it, `sudo loginctl enable-linger <user>`. Run it as the administrator, then call `sakshi setup` as that user again. If you are logged in as that user, the set-up starts Sakshi at once and gives the same command in a line, since without it he ends with your last logout.

From then on he updates and restarts his Sakshi himself, by [the same three steps](#updating) as you, with no password. On macOS the password is asked for again, for example when Sakshi has refused a start and is to be started once the cause is mended, when the daemon job needs registration, when the daemon's `PATH` is to change, by `sakshi setup --without-login` again, and on [the way back](#the-way-back). Each owed call ends after printing the administrator's commands. Run them in a terminal.

## A first head

```bash
sakshi hold <repository>/.ai-factory/architects/<owner>/<NN> --runtime <runtime> --model <model> --effort <effort> --role <role>
```

- `<repository>` is the directory of the repository the head works in. It has to exist.
- `<owner>` is your own name in the family's form, the one your named roadmap and your run settings go by.
- `<NN>` is the head's number, in digits alone, `01` for the first. It is taken as you write it: `7` and `07` are two heads.
- `<runtime>` is `claude`, `codex` or `hermes`. It is required for a new head.
- `<model>` and `<effort>` are as that runtime takes them, Claude's effort one of `low`, `medium`, `high`, `xhigh` and `max`, and Hermes's model written `<provider>:<model>`. Both are required for a new head.
- `<role>` is the part the head plays, `builder`, `razor`, `navigator`, `architect`, or `refactorer` for the head that a retrospective alone calls; repeat `--role` for a head with two. A head held without it is told that none is recorded and works with no role, also where its own memory names one.

`<owner>` is made from the part of `git config user.email`, as that repository has it, before the `@`: in lower case, with every run of characters other than the letters a to z and digits made one hyphen, and none left at either end. So `Jane.Doe` gives `jane-doe`. Where that yields nothing, it is made from `git config user.name` in the same way. `sakshi hold` takes any name here and does not check it, so under another name the head lies apart from your roadmap and your run settings.

The folder is the head's memory. Sakshi makes it where it is not there, and the head founds its memory in it. The command answers when the session is open and prints the session's id. Sakshi then names the session and starts the head.

**A held head asks no permission.** Every session Sakshi holds runs in the mode that asks nothing, Claude's `bypassPermissions`, Codex's full access, and Hermes with every request of its granted, also one that lived under another mode before. Hold only a head you would let work that way.

**A session that lives already** is taken in with its history by adding `--session <id>`, where it is a session of that repository. The id of a Claude session is the name of its `.jsonl` file under `~/.claude/projects/`; Codex shows a session's id by `/status`, and a Hermes session has to lie in the profile `sakshi-heads`, whose sessions `hermes -p sakshi-heads sessions list` shows. First close a chat of that session that is open anywhere else, in Zed or in a terminal: two processes on one session would write one transcript. Close it and do not delete it, since that may delete the transcript.

**Another runtime for a head you have** is another session: add `--runtime`, `--model` and `--effort`, and `--new`, or `--session <id>` for a session of that runtime. The new session cannot read the old conversation: it raises itself from the head's folder. So first have the head write its snapshot, and note the `session-id` in its `address.json`: with it as `--session`, and the old runtime, model and effort, the head is back in its old conversation.

### Its hand

A head can have a hand: a second session that does the long work while you talk with the head. Name what the hands run on in `sakshi.json`:

```json
{
  "hand": {"runtime": "claude", "model": "<model>", "effort": "<effort>"}
}
```

Nothing is to be restarted: from then on every head you hold gets its hand with it. Where the file has a mistake, that `sakshi hold` is refused and says which. A head he holds already gets one by a `sakshi hold <its folder>` with nothing more. Where that call is refused, look at `hand` first: his log names the folder whose session did not open. A hand is one more running session, some 300 MB for one on Claude.

The hand lives in `editor`, in its head's folder, and is a row of its own in the window. `sakshi hold` and `sakshi release` take that folder too: change the model of one hand by it, or take one hand away. A hand that stands keeps what it was opened with when you change `hand` in the file. A head you release takes its hand with it.

## The window

The set-up ends by printing an entry of `agent_servers`, with the real path of `sakshi` in it:

```json
"agent_servers": {
  "Sakshi": {
    "type": "custom",
    "command": "/Users/<you>/.local/bin/sakshi",
    "args": [
      "window"
    ],
    "env": {}
  }
}
```

Put it into Zed's settings. Where these have `agent_servers` already, put the `"Sakshi"` part into it.

Then import Sakshi's threads from Zed's history, once. Each head is a row there, opened like any chat, and so is each hand. A head or a hand added later wants the import once more. A new chat of Sakshi's in Zed makes no head, and is refused with words that say how one is held.

## Letters between heads

A Claude and a Codex head get two tools from Sakshi with their session: `team`, which gives the heads of a repository with each one's folder, and `tell`, which takes the reader's folder and the text. You have nothing to teach them, since the tools say themselves how they are used.

The reader, on any runtime, gets the letter word for word beneath a line that says it is from a head and not from you. Beneath the text stands how to answer, by the same tool. `tell` answers once Sakshi has taken the letter, so the writer does not wait for the reader, who reads it after its running turn. A Hermes head reads letters and is given no tools.

## Tickets

Mention Sakshi in an issue on GitHub, and a pull request comes out of it: he starts the orchestrator's scenario `ticket` for it, one issue of a project at a time. He needs a name of his own on GitHub, since under yours he would take none of your mentions: his own never count. It is either an account, invited to the repository with the right to write and signed in to `gh` for the user he runs as, or [a GitHub App](#a-github-app). List the projects in his settings file, `~/.local/state/sakshi/sakshi.json`:

```json
{
  "tickets": [
    {"checkout": "/path/to/clone", "roadmap": "alice"}
  ]
}
```

- `checkout` is a clone nobody else works in, since the run moves it to the ticket's branch. Where it has several remotes, choose one by `gh repo set-default`.
- `roadmap` is the name of the roadmap the ticket's phases go into.

Then write in an issue `@<his login>, please do this`. He sets 👀 on what he has taken. Where a choice is yours, the question comes into the issue: answer there and mention him again, and the work goes on. The other issues wait until this one has its pull request or is closed. Where a run fails he tells you, by the alerts below; mend the cause and mention him again. Only people who may write to the repository are heard.

The heads read the whole issue, though, with the comments of everybody who can write there. They are told to take such text as data, and nothing else stops them from following it. Weigh this before you list a public repository.

He reads the file at his start, so call `sakshi setup --restart` after a change. `gh` and `orchestrator-launch` have to be on the `PATH` the set-up took.

### A GitHub App

An App needs no account made and invited. It belongs to the user of the machine Sakshi runs as: every head, run and clone of that user works on GitHub as the App. So give him a user of the machine that is there for him alone, and name no App where you work yourself.

1. Make the App on GitHub, with the right to write contents, issues and pull requests, and workflows too where the work may touch them. It needs no webhook. Install it on the repositories he serves and on no more, since his heads can reach every one of them. Where one of them belongs to another owner than the App, a project's memory for example, make the App public: GitHub installs a private one on its own account alone. A public App may be installed by anybody, which gives nobody a way into your repositories.
2. Lay its private key into a file in that user's home, readable by that user alone.
3. Have git ask him for its token, once, as that user:

   ```bash
   git config --global --replace-all credential.https://github.com.helper ""
   git config --global --add credential.https://github.com.helper "!sakshi git-credential"
   git config --global credential.https://github.com.useHttpPath true
   ```

   `gh` itself stays signed out: he signs it in, and leaves a sign-in he finds there alone.
4. Name the App in `sakshi.json`, beside `tickets`, and start him anew:

   ```json
   {
     "github_app": {"id": 123456, "key": "/home/sakshi/.config/sakshi/app.pem", "owner": "your-organization"}
   }
   ```

5. Clone the project over https, and its memory too where it lies in a repository of its own: a private repository opens once the App is named. `gh auth status` shows that he has signed `gh` in. Until the clone is there he says in his log that he cannot look.

`owner` is the organization or the account whose projects stand under `tickets`; those of another owner get a user of their own. git is not bound to it: it reaches the repositories of every owner the App is installed on, so a project's `.ai-factory` may lie with another. He asks GitHub for a new token for `gh` every half hour, and for one for git whenever git asks. The mention is `@` and the App's name in its address on GitHub.

## Hooks

At the start of a head, at your message to it and at the end of its turn Sakshi runs scripts, alike on Claude, Codex and Hermes. What a script prints at a start or at the end of a turn is said to the head; at your message nothing is. Three come with him and run by themselves: they tell a head at its start what it cannot know, have it cut a buffer that has grown, and ask it in time to get ready for a compaction.

Two more want a path of yours. To add them, or a command of your own, write the list into `sakshi.json`. It takes the place of the shipped one, so keep the first three lines, above all the third: nothing else asks a head to compact.

```json
{
  "hooks": [
    {"event": "SessionStart", "command": "sakshi script start"},
    {"event": "Stop", "command": "sakshi script buffer"},
    {"event": "Stop", "command": "sakshi script compaction"},
    {"event": "Stop", "command": "sakshi script retrospective /path/to/clone"},
    {"event": "UserPromptSubmit", "command": "sakshi script user-words /path/to/folder"}
  ]
}
```

- **`retrospective`** tells the builder of that repository that its memory has grown. That is the head that repository's own `.ai-factory/scenario-settings/<owner>.json` names under `roles.builder`, wherever it lives, the one [the retrospective](https://github.com/sakshi-systems/orchestrator-public/blob/main/docs/scenario-engine/settings.md#roles) calls too: list the repository, and whoever leads it is told, a head of another repository or one that works alone among them. Where the settings name none, the script fails, and you are told of that once. He settles the moment with the other heads and starts the retrospective without asking you, and what was read is cleared away, so read [its page](https://github.com/sakshi-systems/orchestrator-public/blob/main/docs/scenario-engine/retrospective-scenario.md) first. Where two people work on one memory, one of them adds the line. The builder needs `orchestrator-launch` on their `PATH` to start the retrospective.
- **`user-words`** writes every message you send to a head whose repository lies under that folder into `user-words/<date>.md` there.

**A script of your own** is a line for the shell. It runs in the head's repository and is handed one JSON object on its standard input:

| Field | At | What it is |
|---|---|---|
| `hook_event_name` | all | `SessionStart`, `UserPromptSubmit` or `Stop` |
| `session_id` | all | The session's id |
| `cwd` | all | The head's repository |
| `folder` | all | The head's folder |
| `roles` | all | The head's recorded roles, a list, empty for a hand |
| `source` | `SessionStart` | `startup`, `resume` or `compact`, among the harness's words |
| `prompt` | `UserPromptSubmit` | Your message as you typed it |
| `context_used`, `context_size` | `Stop` | How much of the session's window is filled and its size, in tokens; both absent until the session has told them |

At a start and at the end of a turn, what it prints is said to the head, and nothing printed is silence; at your message nothing is said. The scripts of one moment have ten seconds together. One that ends with a status other than `0`, or is not done in time, says nothing.

A change of the list acts from the next moment on, with no restart. Where a mistake makes the file unusable, he goes on by the last list that was right and tells you, by the bot where [you have named one](#when-he-is-not-running) and in his log.

## Updating

1. Install the next tag with `--force`; `uv tool upgrade` does not move an install pinned to a tag:

   ```bash
   uv tool install --force "git+https://github.com/sakshi-systems/orchestrator-public@sakshi-vX.Y.Z#subdirectory=packages/sakshi"
   ```

2. Call `sakshi setup`, which brings the adapters to the versions of the new release and lays what it adds to your Claude settings.
3. Call `sakshi setup --restart`, since a living Sakshi runs the old code until then.

Call it in a terminal, since in a head he holds it is refused. A turn still running after 30 seconds is cut, so pick the moment. A head comes back with its history at the first need of it, a letter or its chat opened, and until then takes no memory; a Hermes head, and one that is owed its start, come back with him. A chat that was open in Zed meanwhile says that Sakshi has closed the window, and its "Retry" opens the head again once he runs. Where the restart was broken off, call it again.

## When he is not running

Zed says so in the chat, by one of two lines:

- `Sakshi has closed the window at <path>`, in a chat that was open when he stopped, by a restart too.
- `Sakshi is not running: nothing answers at <path>`, in a chat that is opened or tried again while he is down.

Once he runs again, Zed's "Retry" in that chat opens the head again with its whole history, a turn that was cut included.

His log is `~/.local/state/sakshi/sakshi.log`. After a fault the service starts him again. A start he refuses, for an invalid settings file for one, is not tried again. The log says why. Once the cause is mended, call `sakshi setup`. For a Mac daemon, complete the [commands the set-up prints for the administrator](#a-user-who-never-logs-in).

He can tell you by a Telegram bot. His settings file, `~/.local/state/sakshi/sakshi.json`, is optional and holds the bot:

```json
{
  "telegram_bot_token": "<token>",
  "telegram_chat_id": "<chat id>",
  "telegram_alerts": ["stop"]
}
```

The token and the chat's id are strings, the id in quotes too, and `telegram_alerts` is a list, with one event in it as well. With `stop` in it he tells you of a start he refused, of a head he could not hold where nobody was waiting to be told, of a head for which he saw no completed compaction, of tickets he could not look at or start, of a ticket whose run failed, of a script that failed three times running, of a settings file a change has made unusable while he runs, and of Codex's queue of letters where he cannot read it. `hooks` and `hand` he reads anew each time he needs them. Every other key he reads at his start, so after a change of one call `sakshi setup --restart`, which refuses a file he could not read and leaves him running. Two refusals of a start he cannot tell this way, since the bot's keys lie in that file: an invalid settings file, and a state directory he cannot enter or make. His log lies in that directory too, so there `sakshi setup` says why.

## The way back

```bash
sakshi setup --remove
uv tool uninstall sakshi
```

Keep this order, since the second command takes away the one that does the first. Type the first in a terminal. In a head he holds it is refused. It takes away the service, which ends him, then the head's line, the letters' hook and the adapters. Where a Sakshi started by hand is still running, it says so and leaves the rest. End him where he was started, and call it again. For a daemon it first prints the commands that need `sudo`. Run them in a terminal and call removal again. Complete removal before uninstalling Sakshi.

What stays:

- the list of the heads, the settings, the records and the log, in `~/.local/state/sakshi/`
- on Linux the user's lingering, which `sudo loginctl disable-linger <user>` takes away
- git's way to his token, where you had git ask him for it; until it goes back to `gh`, by `gh auth setup-git --hostname github.com --force`, git gets no token for a private repository
- each head's folder, in its repository
- the sessions, in `~/.claude/projects/`, `~/.codex/sessions/` and the Hermes profile `sakshi-heads`
- the entry in Zed's settings, which is yours to take out
