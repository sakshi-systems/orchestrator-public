# A role and who plays it

An engine calls roles: the script engine its four, the scenario engine those its scenarios name. Who plays each role is that engine's own setting ([the script engine's roles](../script-engine/settings.md#roles), [the scenario engine's](../scenario-engine/settings.md#roles)), and the engine reaches each player in its own way. The role does not change. This page, a shared service both engines use, states what every call to a role carries and returns, and then each kind of player:
- Claude and Codex, which the run starts as local processes;
- Hermes, an agent whose server runs on this machine;
- a head, a session with memory, reached through Sakshi.

## A player's shape

A player is named by its runtime and what that runtime needs to be reached. Both engines' settings name a player this way:

| Shape | The player |
|---|---|
| `{"runtime": "claude"}` or `{"runtime": "codex"}` | That local runtime |
| `{"runtime": "hermes", "instance": <name>}` | The named Hermes instance of the common settings ([Hermes instances](settings.md#hermes-instances)) |
| `{"runtime": "head", "head": {"repository": <absolute path>, "owner": <slug>, "folder": <NN>}}` | The head Sakshi holds by that folder |

A head's address is a path on one machine, written into a committed settings file: it names the person's directories and is public wherever that repository is public, a pitfall nothing refuses.

## What a call carries and returns

A call names its role, and a role is a name the calling engine gives: the script engine's four are its own, and a scenario writes the names its own roles carry. An adapter takes the name as it is and resolves what that engine's settings hold for it, the model and the effort among them; a name those settings do not hold is the calling engine's refusal, never the adapter's guess.

A call is one self-contained message, and every player is on the run's machine. It carries:
- **the role's instructions**, complete on every call, a continued one included: the shared execution instructions, then the role's own prompt, then the escalation instructions. A scenario's role step carries the shared execution and escalation instructions alone, for every role alike, how the role works being a skill its template names or a text its step lays into the assignment ([A role](../scenario-engine/scenario-engine.md#a-role)); the script engine's roles add their own prompt between them. A head, in either engine, is handed them without the shared execution instructions ([A head](#a-head));
- **the assignment.** That is the plan inline, or, where no plan was made, the task's spec laid as the plan. A fix round adds the review inline after the plan. The code reviewer's assignment adds the implementer's answer and the previous review. A scenario's role step opens its assignment with a sentence naming the role and the project, then the texts its step names, each under its name, and the filled template follows them ([A role](../scenario-engine/scenario-engine.md#a-role));
- **where the code is,** for the code reviewer. Each repository of the run's tree is named by what it is, with its base commit and the commit of the iteration it reads ([How the code travels](#how-the-code-travels)). Every other role finds the code in the run's tree;
- **the roadmap line,** where the role reads one. It is named by its path relative to the project's root, `.ai-factory/roadmaps/<slug>.md (line N)`, which holds in the tree and wherever the project lies. No message carries an absolute path of the run's tree, except to a player that works in that tree;
- **the grammar its answer takes,** ending with its token: in the script engine `PLAN_REVIEW_PASS`, `REVIEW_PASS` or `ESCALATION`, in a scenario a word its step declares or `ESCALATION` ([Completion signals](signals.md#completion-signals)).

Every call also carries its name, so that one round of one role is one call. How a call is named depends on the engine that makes it: a role of the script engine's task names its call by its role and the artifact its answer becomes, a path under `.ai-factory` without its extension whose file name the role prefixes, and a call of the scenario engine by its position in the run's record ([Head exchange reference — The files](reference/head-exchange.md#the-files)). A head's exchange is named by it, and a player that needs no name takes it and leaves it unused.

A role returns its result as its answer. The run writes the answer as the role's artifact, and no role writes an artifact itself. An empty answer is no result: it halts the run, and the resumed run repeats the call ([Fault handling](../concepts/fault-handling.md#the-known-faults)).

Every player of a model but a head receives the same shared execution instructions. Such a role works with the tools it has: it reads, searches, edits and runs commands. It finishes what it starts within its own turn, and promises nothing for later. A tool that returns a running operation has not completed it, so the role waits on it until it ends and reads its exit status before claiming completion. The implementer writes into the project's architecture document only what its task names.

## How the code travels

The code stays in the run's tree, and its state is handed to the reviewer as a commit in the run's repository, so every reviewer reads the same change whoever plays it.

1. **The base.** At the task's start the run records the commit each repository of its tree is at ([Git repository](reference/target-project.md#git-repository)). The code reviewer's messages of the task name those same bases.
2. **The iteration.** After the implementer's turn, the run writes the tree's state as a commit on a ref of its own in each repository and does not push it: `refs/orchestrator-iteration/<name>`. Its parent is the base, it never enters a branch's history, and the run removes it when the task ends.
3. **The review.** The code reviewer reads the change as the difference between each base and its iteration commit in the run's repository, with `git diff` or `git show` or in a worktree of its own. It never checks anything out in the run's tree, where a checkout would delete what the tree holds only in its working copy.

The plan reviewer reads before any code exists, so its message names no commit.

## Claude and Codex

The run starts Claude Code or Codex as one non-interactive process per call. The process ends when the role ends its turn, and nothing wakes it later. The runtime receives the role's identity apart from its instruction text, so its native policy never depends on recognising prose.

- **Claude.** The instructions go as the native system prompt, and a continued call resumes the session by its identity. The adapter limits no role's tools; it disallows only those that would let work outlive the turn.
- **Codex.** The instructions go in the developer layer on the first call, and the assignment on standard input. A continued call resumes the thread, which keeps its first instructions. The adapter keeps the project's guidance, the user's configuration and authentication, and removes the caller's own identity from the child's environment. Its command forms, the fields it reads from the stream, how it tells a fault and its retry limits are in [Codex runtime](reference/codex-runtime.md).

A runtime a role names that is not available halts the run at its start, before any task, and no other runtime is put in its place. The usage of each local runtime a role takes is watched by the usage watcher, which stops the engine at a threshold ([Usage limits](usage-limits.md)). A session is continued only by the runtime that holds it, so changing a role's runtime under a task in flight halts its resume ([Resume](resume.md)).

## Hermes

Hermes answers over his API and works in the run's tree on this machine, by the project's path his message names, as Claude and Codex do. His instance's address, how a call to him is sorted when it fails, and what the stand holds are in Hermes takes any role inside the run.

## A head

A head is a session with memory, such as the razor or the builder, named by its address: repository, owner and folder. In a run's settings it is always the head Sakshi holds by that folder, and the run reaches it through him alone. It plays a role as any other player does.

**The message.** The run writes the role's message to a file outside the project's tree. It then sends one short line through the [courier](courier.md) carrying the file's absolute path, so the text stays in the file whole and whoever reads the head's chat sees one line. The message carries:
- the role's instructions verbatim, the reviewer's strictness included, and without the shared execution instructions, which are for a session that ends with its turn. A head may write to its hand or to a peer, end its turn and go on when the answer comes, since the run waits for its deposit and not for its turn;
- the project's absolute path, where the head reads the code;
- whose choice the head is: the project's settings, in the file it names, name this head for the role;
- how to answer, and that an answer is owed in every case, a refusal being an answer that ends with `ESCALATION`.

The message's words, the file names and the directory are in the [head exchange reference](reference/head-exchange.md#the-message).

**The wait.** The run waits for the answer with no bound, no reminder and no timeout, because a head that works will answer. A turn the person stops in the head's window leaves the answer owed, and the run waits on, a resumed one too. A head that cannot be reached, a non-send, halts the run at once and tells the person. A message is sent at least once: a resume looks for the answer first, waits where the exchange holds that the message was sent, and sends again where it cannot tell whether a send went out: a head that receives a call it has already taken up does not do its work again, as the head exchange states ([The life of a call](reference/head-exchange.md#the-life-of-a-call)).

**The answer.** The head deposits its answer with the command `orchestrator-answer`, which the message names. Its reply in its own chat is not read. The first deposit wins, so the answer the run reads is whole, and the path is the message's own, so an answer to an old message is never taken for a new one's ([The life of a call](reference/head-exchange.md#the-life-of-a-call)).

**At the start.** When any role is played by a head, or a call's team names one, each engine asks Sakshi at its start, before any task or step, whether he holds each of those heads. A Sakshi that is not running and a head he does not hold halt the run there, and it names the head and the `sakshi hold` that puts it on his list. Nothing else is tried: with two ways to one head a letter can come twice. A run with no head asks nothing of Sakshi and works where he is not installed. That the answer command exists is checked there too. A head that meets a missing command says so in its own chat, which the run does not read.

A head may play any role, the implementer among them. An implementer head works in the run's tree, and what its turn leaves there, its own memory included, goes into the task's commit. A head that reviews is the building team's standing head, the razor being the intended one, and never a seed (Teams).

## No combination is refused

The call is the same for every role and every player, so an engine's settings may give one player several roles: the planner and the plan reviewer, or the implementer and the reviewer of its own code. What a combination costs is untested, and stated as such:
- **A head reviewing its own work** is assumed to lose the independence of a reading by another.
- **A fresh reader** is assumed to be worth its cost for a plan review, and possibly for a code review, since it reads with nothing of the work's making.
- **A head as implementer** keeps its memory across iterations and tasks. What that does to the code and to a task's cost is not measured.

## Where the run can go

A role played by a head or by Hermes is reached through the machine or its stand, so the run stays on that machine. A run in the cloud that meets such a role refuses to start, naming the setting, and never substitutes another player (A run in the cloud).
