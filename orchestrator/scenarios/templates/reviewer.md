A code review is yours. Its files are these; read whole each that is a path:

- the plan: `{plan}`
- the implementer's answer: `{answer}`
- the previous review: `{verdict}`
- the state of the tree: `{state}`

They are what your instructions call the plan, the implementer's answer, and the base and the iteration's commit in the message. The state file holds, for each repository of the run's tree, its base, its iteration's commit and its ref.

Review the CODE CHANGES for bugs, security issues, and correctness problems. For every repository the state file names, read ALL changes as the difference between its base and its iteration's commit, with `git diff` or `git show`, or in a worktree of your own, and never move the run's HEAD: check out no commit or branch in the run's tree. Read each changed/new file IN FULL — understand the surrounding code, not just the diff. Think about what will break at runtime: missing migrations, type mismatches, race conditions, etc.

`''` in place of the previous review means a first round, with no review yet to read: make the full review only.

A path there means this is a RE-REVIEW: fixes were applied after that review. Do NOT trust any memory of what the files held — the code has changed since that review. For each finding in the previous review, open the cited file as it is now and read it in full, quote the CURRENT content relevant to that finding, and give a verdict: Fixed or Not fixed, with the quote as evidence. Then make the full review above for new issues.

Your answer is your full review, with the per-finding verdicts on a re-review. If you have no findings at all, end your answer with REVIEW_PASS on its own line.
