# Measuring between two refs

Two commands measure a project at two refs and give both measurements and what changed between them: `measure-code` the shape of its code, `measure-prose` the prose of its docs. A [retrospective](../scenario-engine/retrospective-scenario.md) runs both over its range; anybody may run either.

**They give facts and judge nothing.** They name no mark and hold no threshold: how long a function may be is the reader's question, and a number is a pointer to where to read.

**They touch no working tree.** Each ref is read out of git into a temporary directory that is removed after, so they run beside a run in the same repository, and what is not committed is not measured.

**Every file under the paths is measured as the commit holds it,** and no config of the measured project changes its measure. A link, a submodule and a file that is no text are not measured and stand in no list.

**Nothing is taken for granted.** The project, both refs and the paths to measure are named on the call; a missing one is refused.

**Nothing is fetched while they run.** Their tools are installed on the machine beforehand ([Installing the tools](reference/measures.md#installing-the-tools)), and a missing one refuses the call, naming it.

What they print is JSON with a version, whose fields are in the [measures reference](reference/measures.md).

## The code

For each file its lines, its longest function and its most complex one, so that a giant that merely stands is seen too; for each function that changed, is new or is gone its length, its cyclomatic complexity and the number of its parameters; and the copies of code: at both refs, with the change. It reads every language its tools read and holds nothing of its own for any of them. A file they do not parse is counted by its lines alone. A complexity is compared within one language and never across two.

**A function is known by its file and the name its tool gives it.** Of several of one name in one file, those whose measures are equal at both refs are taken as the same first, and the rest are matched by their order. One that was renamed or moved is one gone and one new. The command guesses no identity, and following a function through a move is the reader's.

**A copy is a pair of places.** Code that stands in three places is told as two copies, so where one of the three goes, the two that stay can be told as a new one.

**What the numbers do not see** stays with the reading: a kind that is told by a string and a chain of conditions measures like any other code, and a short idiom repeated everywhere is under the size of a copy. A comment in the code that speaks to a tool can take functions out of the measure.

## The prose

For each Markdown file, with its count of words: the findings of a set of style rules for a thousand words, rule by rule, and their weighted density; the mean length of its sentences and how much it varies; and the variety of its words over a moving window. A surface's value is taken over all its measured files as one text, never as a mean over files, which would weigh a stub as it weighs a page.

- **What is prose in Markdown** are its paragraphs, list items and headings, and every value is taken over the words of these. Code blocks, tables and quotations are left out. A sentence ends at its mark, and at the end of its paragraph, list item or heading, so a heading is a short sentence. An abbreviation with a full stop ends one too.
- **A file too short to measure** is named as not measured and goes into no value.
- **The style rules know English alone.** A file most of whose prose is in Cyrillic letters is not run through them, and its density and rules are empty; a surface's density is that of its other files. The sentences and the variety of words are counted in every language that sets its words apart by spaces and ends its sentences by these marks.
- **The density is the tool's own,** weighed by its own weights, a fact of the tool and no mark of ours.
- **A trend is read within one surface.** Public docs, notes and skills differ by their kind, and a number across kinds says only that.

Splitting a page hardly changes these numbers: a split moves text and rewrites none.
