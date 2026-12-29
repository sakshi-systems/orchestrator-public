"""Finding the file a scenario name resolves to.

A name is looked up in the project's `.ai-factory/scenarios/` first and then
among the scenarios the orchestrator ships; the result says whether the
project's file shadows a shipped one. A name that is not a single path
component, or that matches no file, is refused through ScenarioRefusal. The
`--arg` values are checked the same way, each against the names the scenario
declares. The behaviour is docs/scenario-engine/scenario-engine.md; the values
live in docs/scenario-engine/reference.md.

A template is found the same way, by its name, the project's own copy in
`.ai-factory/scenarios/templates/` before the shipped one, and filled over the
closed set of placeholders its caller holds; a name that is not a single path
component, a missing file and a placeholder outside the set are refused through
ScenarioRefusal. One function checks the placeholders of a text and one fills
them, for a template, for a word of a program step and for a scenario's
`summary` alike. The quoting is the template's: each of its values is quoted for
the shell except the prose one, `team`, and a program's word and a `summary`
take each value as it is. The sets and their values are
docs/scenario-engine/reference.md#templates-and-placeholders. The placeholder
grammar and the engine's own names, which neither a declared argument nor a
step's `name` may take, live here, and the scenario loader reads them from here.

A text a step names is found by its name too: the project's
`.ai-factory/scenarios/texts/<name>.md`, then the shipped prompt of that name,
then `<name>/SKILL.md` in the skills folder. It is what the file holds without a
leading frontmatter block, of which nothing is read. It is no template: nothing
in it is filled and no placeholder in it is checked. A name that is not a single
path component, a name no place holds and a file that cannot be read are refused
through ScenarioRefusal.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from foundation.locator import HeadIdentity, is_single_component

from .errors import ScenarioRefusal
from .instructions import SHARED_PROMPTS_DIR

SCENARIOS_DIR = Path(__file__).parent / "scenarios"
TEMPLATES_DIR = SCENARIOS_DIR / "templates"

# The engine's own names, which neither a declared argument nor a step's name
# may take; the loader refuses the names the step kinds print as well. The
# closed set of a template, of a program's word and of a scenario's `summary` is
# its caller's own.
PLACEHOLDERS = ("phase", "project", "team")
# A template's placeholders filled as prose; every other one of a template
# stands inside a shell command.
_PROSE_PLACEHOLDERS = frozenset({"team"})
# The grammar of a placeholder name, written once: the placeholder regex and
# the name check share it.
_NAME_PATTERN = "[a-z]+"
_PLACEHOLDER_RE = re.compile(r"\{(" + _NAME_PATTERN + r")\}")


def is_placeholder_name(name: str) -> bool:
    """True when the whole of `name` is a placeholder name: lowercase letters only."""
    return re.fullmatch(_NAME_PATTERN, name) is not None


@dataclass(frozen=True)
class ResolvedScenario:
    """The file a name resolved to, and whether it shadows a shipped file."""

    path: Path
    shadows: bool


@dataclass(frozen=True)
class ResolvedText:
    """A text a step names: the name it resolved to, the file it came from and
    what that file holds without a leading frontmatter block."""

    name: str
    path: Path
    text: str


def check_arguments(
    scenario: str, declared: Sequence[str], texts: Sequence[str]
) -> dict[str, str]:
    """Check the `--arg` texts against the names `scenario` declares.

    Each text is `NAME=VALUE`, split at its first `=`, and is checked in
    command-line order; the first failing text raises ScenarioRefusal. A name
    the scenario does not declare, a name given twice, and a value that is not
    one path component (the empty value included) are refused, as is a declared
    name left with no value. The mapping returned follows the declared order,
    whatever order the command line used.
    """
    given: dict[str, str] = {}
    for text in texts:
        name, separator, value = text.partition("=")
        if not separator:
            raise ScenarioRefusal(f"The argument is refused: {text!r}: not NAME=VALUE")
        if name not in declared:
            raise ScenarioRefusal(
                f"The argument is refused: {name!r}: "
                f"the scenario {scenario!r} does not declare it"
            )
        if name in given:
            raise ScenarioRefusal(f"The argument is refused: {name!r}: given twice")
        if not is_single_component(value):
            raise ScenarioRefusal(
                f"The argument is refused: {name!r}: {value!r} is not a single path component"
            )
        given[name] = value
    for name in declared:
        if name not in given:
            raise ScenarioRefusal(
                f"The argument is refused: {name!r}: "
                f"declared by the scenario {scenario!r} and given no value"
            )
    return {name: given[name] for name in declared}


def resolve_scenario(name: str, project_dir: Path) -> ResolvedScenario:
    """Resolve `name` to a scenario file, or raise ScenarioRefusal.

    The project's file wins; `shadows` is True only when it wins over a
    shipped file of the same name.
    """
    if not is_single_component(name):
        raise ScenarioRefusal(
            f"The scenario name is refused: {name!r}: not a single path component"
        )
    project_file = project_dir / ".ai-factory" / "scenarios" / f"{name}.yaml"
    shipped_file = SCENARIOS_DIR / f"{name}.yaml"
    if project_file.is_file():
        return ResolvedScenario(project_file, shadows=shipped_file.is_file())
    if shipped_file.is_file():
        return ResolvedScenario(shipped_file, shadows=False)
    raise ScenarioRefusal(
        f"The scenario {name!r} resolves to no file: "
        f"looked in {project_file} and {shipped_file}"
    )


def resolve_template(project_dir: Path, name: str) -> Path:
    """Resolve the template `name`, or raise ScenarioRefusal.

    The name is used as written, suffix included, and is one path component.
    The project's `.ai-factory/scenarios/templates/<name>` wins over the
    shipped file.
    """
    if not is_single_component(name):
        raise ScenarioRefusal(
            f"The template name is refused: {name!r}: not a single path component"
        )
    project_file = project_dir / ".ai-factory" / "scenarios" / "templates" / name
    shipped_file = TEMPLATES_DIR / name
    if project_file.is_file():
        return project_file
    if shipped_file.is_file():
        return shipped_file
    raise ScenarioRefusal(
        f"The template {name!r} resolves to no file: "
        f"looked in {project_file} and {shipped_file}"
    )


def text_name(entry: str, arguments: Mapping[str, str]) -> str:
    """The name an entry of a step's `texts` stands for: the value of a declared
    argument where the whole entry is that argument in braces, else the entry
    as written."""
    match = _PLACEHOLDER_RE.fullmatch(entry)
    if match is not None and match.group(1) in arguments:
        return arguments[match.group(1)]
    return entry


def _without_frontmatter(text: str) -> str:
    """`text` without its leading frontmatter block: the first line `---` through
    the next line `---`. A text with no such first line, or one that never
    closes, is returned as it is."""
    lines = text.split("\n")
    if lines[0] != "---" or "---" not in lines[1:]:
        return text
    return "\n".join(lines[lines.index("---", 1) + 1 :])


def resolve_text(project_dir: Path, skills_folder: Path, name: str, where: str) -> ResolvedText:
    """Resolve the text `name` and read it, or raise ScenarioRefusal.

    The name is one path component. The first file that exists wins: the
    project's `.ai-factory/scenarios/texts/<name>.md`, the shipped prompt,
    `<skills_folder>/<name>/SKILL.md`. The text is what the file holds without a
    leading frontmatter block. `where` is the place of the entry that names it,
    and stands on the one line of every refusal.
    """
    if not is_single_component(name):
        raise ScenarioRefusal(f"{where}: the text {name!r} is not a single path component")
    project_file = project_dir / ".ai-factory" / "scenarios" / "texts" / f"{name}.md"
    shipped_file = SHARED_PROMPTS_DIR / f"{name}.md"
    skill_file = skills_folder / name / "SKILL.md"
    for path in (project_file, shipped_file, skill_file):
        try:
            if path.is_file():
                return ResolvedText(name, path, _without_frontmatter(path.read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError) as exc:
            raise ScenarioRefusal(
                f"{where}: the text {name!r} cannot be read from {path}: {exc}"
            ) from exc
    raise ScenarioRefusal(
        f"{where}: the text {name!r} resolves to no file: "
        f"looked in {project_file}, {shipped_file} and {skill_file}"
    )


def placeholder_names(text: str) -> tuple[str, ...]:
    """The names of the placeholders of `text`, in the order they stand, a name
    that stands twice given twice."""
    return tuple(match.group(1) for match in _PLACEHOLDER_RE.finditer(text))


def check_placeholders(text: str, closed_set: Collection[str], holder: str) -> None:
    """Refuse the first placeholder of `text` outside `closed_set`, the whole set
    the caller holds, through ScenarioRefusal.

    A placeholder is a lowercase word in braces; any other brace content is
    plain text. `holder` is what the refusal names as holding the placeholder.
    """
    for word in placeholder_names(text):
        if word not in closed_set:
            raise ScenarioRefusal(
                f"{holder} holds a placeholder outside the closed set: {{{word}}}"
            )


def fill_placeholders(text: str, values: Mapping[str, str]) -> str:
    """Fill the placeholders of `text` from `values`, each value put in as it is.

    The text is gone over once, so braces inside a value are not filled in turn.
    Nothing is checked here: every placeholder of the text is a key of `values`,
    which the caller has checked.
    """
    return _PLACEHOLDER_RE.sub(lambda match: values[match.group(1)], text)


def check_template(path: Path, closed_set: Collection[str]) -> str:
    """Read the template at `path` and return its text, or raise ScenarioRefusal
    where it holds a placeholder outside `closed_set`, as `check_placeholders`
    refuses it, naming the template's path."""
    text = path.read_text(encoding="utf-8")
    check_placeholders(text, closed_set, f"The template {path}")
    return text


def head_as_prose(identity: HeadIdentity) -> str:
    """A head's identity as a template holds it:
    `repository: <path>, owner: <owner>, folder: <folder>`."""
    return f"repository: {identity.repository}, owner: {identity.owner}, folder: {identity.folder}"


def fill_template(path: Path, values: Mapping[str, str]) -> str:
    """Read the template at `path` and fill its placeholders from `values`.

    The keys of `values` are the closed set: a word outside them is refused
    before anything is replaced, as `check_template` refuses it.

    Every value but a prose one is quoted for a POSIX shell with `shlex.quote`,
    because the template places it in a command the callee runs; an ordinary
    value comes out unchanged. `team` is prose and is filled as it stands.
    """
    text = check_template(path, values.keys())
    return fill_placeholders(text, {
        name: value if name in _PROSE_PLACEHOLDERS else shlex.quote(value)
        for name, value in values.items()
    })
