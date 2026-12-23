The task is `{task}` of the roadmap `{roadmap}`.

The plan, which your instructions call the plan in the message, is the file `{plan}`; read it whole, on every round.

The verdict on the work so far is `{verdict}`: the last review, or the last test run where a test command judges the work. It is what your instructions call the review.

- `''` in place of the verdict is a first round, with no verdict yet to read: implement the plan.
- A path there is a fix round: the work on the plan already stands in the tree. Read the verdict whole and apply every point of it; where it is a test run, fix what its output shows failing.

Your answer states what was done, and carries one `DEVIATION: <plan said / file showed / done>` line for each point where the file disagreed with the plan.
