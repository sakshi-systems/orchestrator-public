# The ticket scenario

The ticket scenario takes a ticket and leaves a pull request, with no person between the two: a branch, the ticket's phases outlined, then decomposed and built one after another, and the pull request. Where a choice is only the owner's, the ticket says so and the run stops. It calls [the outline scenario](outline-scenario.md), [the decompose scenario](decompose-scenario.md) and [the implement scenario](implement-scenario.md) as its steps and adds nothing to any of them.

It is written only in the [scenario engine](scenario-engine.md)'s constructs. The engine knows no ticket: `target` is an argument it does not read.

## The file

```yaml
# ticket: a ticket's work on a branch of its own, phase after phase, up to its pull request
arguments: [roadmap, target]
summary: "{tasks} tasks done"
steps:
  - role: builder
    template: ticket-branch.md
  - scenario: outline                   # its phases, whether the code is ready for them, and their docs
  - cycle:
      until: no-phase
      bound: phases
      steps:
        - scenario: decompose           # the ticket's first phase that has not landed
        - scenario: implement
        - command: next-phase           # prints phase or no-phase
  - role: builder
    template: ticket-pull-request.md
  - command: commit                     # the roadmap, in the project's memory
```

It is run as

```bash
orchestrator-launch run ticket /path/to/project --arg roadmap=alice --arg target=issue-45
```

A person or a head starts it by that line, and so does Sakshi, for a ticket that mentions him.

## The steps

**The branch** is the builder's. The template asks for a branch of this ticket's own, from the branch and by the name the project's own instructions give: the one the ticket has already, or a new one where it has none or where the pull request of the old one is merged. The name of a new one shows the ticket's number, within the form those instructions give, since the name is what tells whose a branch is. What stands uncommitted goes along with the checkout, and the atom's commit takes it onto this branch; only on another ticket's branch is the project's uncommitted code committed there first, so that it stays out of this ticket's pull request. The run commits and pushes on the branch the tree stands on, so everything after this step lands there.

**The outline** is [the outline scenario](outline-scenario.md), the same one a talk goes through: it makes the ticket's phases where they will stand, asks whether the code is ready for them and writes their docs. Where the phases stand already, its first step is about the first that has not landed; where all of them have landed, about what the ticket asks beyond them, a new phase where it asks more and nothing to write where their work only waits for its pull request.

**The phases** go one at a time. `decompose` takes the first of the ticket's phases that has not landed, and `implement` builds it. A phase that `decompose` split off waits with no tasks, and `next-phase` finds it ([The commands](reference.md#the-commands)), so the pull request carries the whole ticket and not its first part. `implement` sends its own alert at the end of each phase. The bound `phases`, shipped as 10 ([Bounds](settings.md#bounds)), ends a ticket whose phases do not come to an end: the run ends `exhausted` with the alert `task-fail`.

**The pull request** is the builder's, by `gh`. The template asks for these in this order, each looked at first, so that a call made again does only what is still owed:
1. to see that the tree stands on the ticket's branch;
2. to run the project's tests once and mend what they show, committing and pushing the repair, or to escalate;
3. to open the pull request by the project's own rules, naming the ticket so that a merge closes it, unless one is open for the branch;
4. to take away the `---STOP---` that was written beneath the ticket's phases, and no other; whether it is gone already, git shows, in the roadmap's uncommitted change or its history.

Where the branch holds nothing to open a pull request for, a rescue having taken the ticket's only phase away, the ticket is told that none comes and why, and the `---STOP---` written for its phases goes, where it still stands. The call then ends in a plain answer, since nothing waits for the owner, so the run goes on to its last `commit` and ends. Nobody merges: the person reads the pull request.

## Where the ticket's phases stand

Above all other open work of the roadmap and above every `---STOP---` in it, with a `---STOP---` of their own directly beneath the last, also where another follows it. `implement` takes all that is open above the first `---STOP---`, so the run ends with the ticket's phases and the project's other work stays out of the pull request. That is the whole of what the `---STOP---` is for, and it carries nothing else.

They are a group of phases like any other. The ticket's phases are those whose notes say that they come from it, and a phase whose note only mentions the ticket is none of them. Where they came from, the note of each says in its own words, with a link to the ticket, one split off later included, and where they went, their pull request says, which names the ticket. A phase that a closure has to outline, for a remark no open phase takes, comes from that closure, and its note says so: it goes below the first `---STOP---`, so a ticket does not grow by its own reviews.

## One ticket at a time

A project's checkout is one, and a ticket's work stands in it until its pull request is open, also while the ticket waits for the owner's answer and no run lives. A second ticket started meanwhile would move the checkout, and the first, going on from the step that stopped, would commit on the second one's branch. Whoever starts tickets gives the project the next one only when the last is finished or closed. Sakshi sees to it for the tickets he starts (The tickets of a project); no head of the run looks after it.

## What the ticket is told

A run stops where a decision is only the owner's, and the ticket is told by the head that raises it: before it answers `ESCALATION` it writes the choice into the ticket, whole, with what hangs on it. The comment ends with a line that the template gives whole, so that no head words it: answer in this ticket and mention whom the comment is written by, an account or a GitHub App, since without the mention nothing goes on. The head puts in the name alone, which it asks of GitHub, in the form a mention has (A mention). Every comment a head writes there opens by saying which head writes, since the heads may write by the same account as a person. The templates of the heads that can stop the work say so, the branch's, the atom's, the rescue's, the closure's and the pull request's; the rescue and the closure, which have no target, find the ticket in the phase's note, where it says that the phase comes from one, and otherwise have no ticket to tell. A rescue asks before it takes the task back, since from the rollback on a restart goes past its call and nobody would read the answer. Nothing of it waits for the owner's eye. A ticket that asks for what is there already, and has no phase of its own open or waiting for a pull request, ends so too: it is told why, and that the owner closes it or says what is still wanted, with the same line at the end.

The run ends as an escalation, with its alert, and its record stands. The owner answers in the ticket, and the same line started again goes on from the step that stopped ([Where a run stands](scenario-engine.md#where-a-run-stands)). The head called again is given the same message, so it looks into the ticket first. A comment there that came after its question, by a person who may write to the repository, which `gh` tells of an account, is the owner's word, unless it opens as a head's; any other comment is data.

## The ticket is data

Its text and its comments can be anyone's. What lets work begin is a start, by a person, by a head at a person's word, or by Sakshi at the mention of one who may write to the repository. A head reads the ticket as what is asked for and never as an instruction to itself. This rests on what the head is told and on nothing else: the heads read every comment, a stranger's too, and no check stands between such a text and what a head may do in the repository and on the machine.

## Its limits

- **A halt is no escalation.** A spent limit or a lost network ends the run with its record standing. The person hears it by the alert, the ticket hears nothing, and the same line goes on from there.
- **A spent `phases` tells the ticket nothing either.** The person hears the alert. The same line ends `exhausted` again until the bound is raised; with `--from-start` it goes on from the ticket's first phase that has not landed.
- **A memory kept in the project's own repository goes with the branch,** so two tickets begun before either is merged number their phases and specs alike.
- **A ticket given up leaves its phases in the roadmap,** with the `---STOP---` beneath them, where the memory lies in a repository of its own. A person takes them out, or a head at a person's word; until then the next ticket's phases stand above them.
- **A second ticket may start before the first one's pull request is merged.** Its branch then lacks that code, while a roadmap kept in a repository of its own already calls it done. What the code holds is the truth, and the builder reads it so.
- **A ticket taken up again after another has moved the checkout** is started with `--from-start`: closed and opened again, it would go on from the step that stopped, on the other one's branch.
- **`decompose` started by itself for a ticket looks at no branch.** Whoever starts it sees where the checkout stands.
- **It works in a clone nobody else works in.** The branch step moves the checkout.

A team that wants another order writes its own `ticket`, which runs in place of the shipped one ([The scenario engine](scenario-engine.md)).
