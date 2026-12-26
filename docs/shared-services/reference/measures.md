# Measures reference

[Measuring between two refs](../measures.md) governs behaviour. This page holds the commands' arguments, the JSON they print, their tools and how those are installed.

## The commands

```text
orchestrator measure-code  --project-dir DIR --from REF --to REF PATH...
orchestrator measure-prose --project-dir DIR --from REF --to REF PATH...
```

`DIR` is the project, a git repository, which needs no `.ai-factory`. `REF` is anything git resolves to a commit there. `PATH` is a file or a directory inside the repository, relative to its top; at least one is given. `measure-prose` reads the files under its paths whose name ends in `.md`; a path that holds none gives no file and is no refusal.

Each command exits with status `0` and prints one JSON object on standard output. It exits with status `1`, prints one line on standard error and nothing on standard output where it refuses: a missing or malformed argument, a ref git does not resolve, a path that neither ref holds, a tool that is not installed or answers in a form the command does not know. A path only one ref holds is new or gone and no refusal.

## The JSON

Every object holds `version`, an integer, `1` at present, `from` and `to`, each the commit's full hash, and `paths` as given. The interface changes by version as [the run data's](run-data.md#the-json) does.

An entry that exists at one ref alone has `null` at the other. Lists are ordered by the size of the change, the largest first, whether it grew or shrank, and `files` holds what did not change after that. A side that is `null` counts as nothing.

**`measure-code`:**

| Field | What it holds |
|---|---|
| `totals` | At `from` and at `to`: `files`, `lines`, `functions`, `copies` and `copied_share`, the lines jscpd counts as copied over `lines`, as a fraction. It counts a line once for each copy it lies in, so very repetitive code can pass 1 |
| `files` | `path`, and at `from` and at `to` an object of `lines`, `longest` and `most_complex`, each of the two a function by `name`, `length` and `complexity`, or `null` for a file with none |
| `functions` | Those alone whose measures differ between the refs, the new and the gone among them: `path`, `name`, and at `from` and at `to` an object of `length`, `complexity` and `parameters` |
| `copies` | `lines`, and at `from` and at `to` an object of `first` and `second`, each a place by `path` and `line` |

A function's `length` runs from its first line to its last. The change that orders `files` is that of `lines`, and those with none stand by their lines, the longest first; `functions` stand by the change of `length` and then of `complexity`; `copies` hold the new first, then the gone and then those at both refs, each by `lines`. Equals stand by path and then by their place in the file, and of two equal functions `longest` and `most_complex` name the first. A copy is the same copy at both refs where its two files, in either order, and its text are the same; several of one identity are matched by their order.

**`measure-prose`:**

| Field | What it holds |
|---|---|
| `totals` | At `from` and at `to`: `files`, all of them, `measured`, how many were long enough, `words`, those of the measured ones, and each value over the measured files |
| `files` | `path`, and at `from` and at `to` an object of `words`, `measured`, which is `false` for a file of fewer than 150 words, and the values |

The values are `density`, the weights of the findings for 100 words; `rules`, an object from a rule's name to its findings for 1000 words, a rule that found nothing not being in it; `sentence_length`, the words over the sentences; `sentence_variation`, the standard deviation of the sentences' lengths over their mean; and `word_variety`. A surface's are taken over all the sentences and stretches of its measured files, and `density` and `rules` over the findings and the words of those that are not Cyrillic. These two are `null` for a Cyrillic file and for a surface with no other, and every value is `null` where nothing was measured. The change that orders `files` is that of `words`, and those with none stand by their words, the longest first; equals stand by path.

## The tools

| Tool | What is taken from it |
|---|---|
| lizard 1.26.1 | Each function's length, complexity and parameters |
| jscpd 5.4.3 | The copies, of 10 lines and 50 tokens or more |
| slopometer 0.0.8 | What is prose in a Markdown file and the count of its words, for every language; the rules' findings and the density, for a file that is not Cyrillic |

The sentences and the word variety are the command's own counts, for every language. A sentence ends at `.`, `!`, `?` or `…` before a space, with closing quotes, brackets and emphasis allowed between them, and at the end of its block. The word variety is the mean share of different words in each stretch of 50 words that follow one another; no stretch crosses from one file into another, and neither case nor the marks around a word make it a different one.

## Installing the tools

Two of the three are Python packages. They come with the orchestrator where it is installed with its extra `measures`, and so does the language model slopometer reads English by, which it would otherwise fetch at its first call. The third is a Node package:

```bash
uv tool install 'orchestrator[measures] @ git+https://github.com/sakshi-systems/orchestrator-public@vX.Y.Z'
npm install --global jscpd@5.4.3
```

An install without the extra runs everything but these two commands and the scenario's step `measure`. An update made without it takes the tools away again, so it is made by the same line.
