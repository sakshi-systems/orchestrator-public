"""Finding the file a scenario name resolves to.

A name is looked up in the project's `.ai-factory/scenarios/` first and then
among the scenarios the orchestrator ships; the result says whether the
project's file shadows a shipped one. A name that is not a single path
component, or that matches no file, is refused through ScenarioRefusal, as is
a `--roadmap` value that is not a single path component. The `--arg` values
are checked the same way, each against the names the scenario declares. The
behaviour is docs/features/scenario-engine.md; the values live in
docs/reference/scenario-engine.md.

The closure template is found the same way, the project's own copy in
`.ai-factory/scenarios/templates/` before the shipped one, and filled over the
closed set of placeholders, each value quoted for the shell except `peer`; a
missing file and a placeholder outside the set
are refused through ScenarioRefusal. One function checks the template, used
both at a run's start and at the fill. The set and its values are
docs/reference/scenario-engine.md, section "Templates and placeholders". The
placeholder grammar and the engine's own names live here, and the scenario
loader reads them from here.
"""

from __future__ import annotations

import os
import re
import shlex
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from .errors import ScenarioRefusal

SCENARIOS_DIR = Path(__file__).parent / "scenarios"
TEMPLATES_DIR = SCENARIOS_DIR / "templates"

PLACEHOLDERS = ("phase", "roadmap", "project", "peer")
# Placeholders filled as prose; every other one stands inside a shell command.
_PROSE_PLACEHOLDERS = frozenset({"peer"})
# The grammar of a placeholder name, written once: the template regex and the
# name check share it.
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


def _is_single_component(name: str) -> bool:
    if name in ("", ".", ".."):
        return False
    separators = {"/", os.sep}
    if os.altsep:
        separators.add(os.altsep)
    return not any(sep in name for sep in separators)


def check_roadmap_value(value: str) -> None:
    """Refuse a `--roadmap` value that is not one path component.

    The empty string is refused too. Whether the value names a roadmap that
    exists is the run's own halt, not this refusal.
    """
    if not _is_single_component(value):
        raise ScenarioRefusal(
            f"The roadmap value is refused: {value!r}: not a single path component"
        )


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
        if not _is_single_component(value):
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
    if not _is_single_component(name):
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


def resolve_template(project_dir: Path) -> Path:
    """Resolve the closure template, or raise ScenarioRefusal.

    The project's `.ai-factory/scenarios/templates/closure.md` wins over the
    shipped file.
    """
    project_file = (
        project_dir / ".ai-factory" / "scenarios" / "templates" / "closure.md"
    )
    shipped_file = TEMPLATES_DIR / "closure.md"
    if project_file.is_file():
        return project_file
    if shipped_file.is_file():
        return shipped_file
    raise ScenarioRefusal(
        f"The closure template resolves to no file: "
        f"looked in {project_file} and {shipped_file}"
    )


def check_template(path: Path, arguments: Sequence[str] = ()) -> str:
    """Read the template at `path` and return its text, or raise ScenarioRefusal.

    A placeholder is a lowercase word in braces; any other brace content is
    plain text. A word outside the closed set, the engine's four names plus
    the declared `arguments`, is refused, naming the word.
    """
    text = path.read_text(encoding="utf-8")
    allowed = (*PLACEHOLDERS, *arguments)
    for match in _PLACEHOLDER_RE.finditer(text):
        word = match.group(1)
        if word not in allowed:
            raise ScenarioRefusal(
                f"The closure template {path} holds a placeholder "
                f"outside the closed set: {{{word}}}"
            )
    return text


def fill_template(path: Path, values: Mapping[str, str]) -> str:
    """Read the template at `path` and fill its placeholders from `values`.

    A word outside the closed set is refused before anything is replaced, as
    `check_template` refuses it. `values` holds the four engine fields plus
    each declared argument, so its keys are exactly the closed set. The four
    engine fields:

    - `phase`: the phase's number;
    - `roadmap`: the roadmap's path relative to `.ai-factory`, such as
      `roadmaps/alice.md`;
    - `project`: the project's absolute path;
    - `peer`: `repository: <path>, owner: <owner>, folder: <folder>`.

    Every value but `peer` is quoted for a POSIX shell with `shlex.quote`,
    because the template places it in a command the head runs; an ordinary
    value comes out unchanged. `peer` is prose and is filled as it stands.

    A key missing from `values` is a caller's bug and raises KeyError.
    """
    text = check_template(path, tuple(values))

    def fill(match: re.Match[str]) -> str:
        word = match.group(1)
        value = values[word]
        return value if word in _PROSE_PLACEHOLDERS else shlex.quote(value)

    return _PLACEHOLDER_RE.sub(fill, text)
