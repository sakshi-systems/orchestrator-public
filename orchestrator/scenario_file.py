"""Loading a declared scenario file.

The file is one YAML 1.2 document. It is read with the safe loader and refused
whole, through ScenarioRefusal, when it does not fit; no value is converted.
The module holds no step kind of its own: the caller hands each kind's values,
or that its value is a list of words, the options a step of it reads, the
outcomes a step of it returns, the declared argument a step of it reads, the
names a step of it prints, which of those run on through the run and whether a
step of it leaves a deposit, which is what lets the step carry a `name`.
`cycle` is the engine's own key. The behaviour is
docs/scenario-engine/scenario-engine.md; the values live in
docs/scenario-engine/reference.md. The top level holds `steps`, an optional
`arguments` and an optional `summary`, one line over the declared arguments and
the values the commands print; the name grammar, the engine's own names and the
check of a text's placeholders come from scenario_lookup. A step's `name` and a
declared argument may take neither one of the engine's names nor a name a kind
prints. A step of any kind but a cycle may hold `on`, the engine's own key too: a
mapping from an outcome the step returns to the steps that answer it, none of
them a cycle.

`scenario` is the engine's own key as well, read only where the caller hands
the function that gives a name its file: such a step calls another scenario,
whose file is loaded where the step stands and checked as any file is. A name
is resolved and its file read once in a load, a call that comes back to a
scenario it is inside is refused, and a call whose argument neither the step
nor the calling scenario gives is refused by the last checks of the load. Two
functions read what is loaded: what can leave a sequence of steps, and the
names a scenario fills.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import NamedTuple

from ruamel.yaml import YAML
from ruamel.yaml.constructor import DuplicateKeyError
from ruamel.yaml.error import YAMLError

from foundation.locator import is_single_component

from .errors import ScenarioRefusal
from .ports import CLIMBING, EXHAUSTED
from .scenario_lookup import PLACEHOLDERS, check_placeholders, is_placeholder_name

_QUOTED_NAME = re.compile(r'"([^"]*)"')

# An outcome a step declares, matched whole.
_OUTCOME = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")

# The words a `cycle` is refused by at a place that may not hold one.
_NO_CYCLE_MEMBER = "a cycle may not hold a cycle"
_NO_CYCLE_ANSWER = "an answering step may not be a cycle"

# The engine's own kind key of a step that calls another scenario.
_CALL_KEY = "scenario"


@dataclass(frozen=True)
class StepOption:
    """A key a kind reads beside its kind key: the values it allows (`None`
    allows any word, as it does for `StepKind.values`) and whether every step
    of the kind must hold it. An option with `is_list` holds a list of words.

    An option with `is_outcomes` holds a non-empty list of outcomes the step
    declares, and its `values` is `None`. Each is an ASCII letter with ASCII
    letters, digits, `-` and `_` after it, and none is one of `CLIMBING`. The
    form is that narrow because an outcome an `on` answers becomes a segment of
    the answering steps' places: a `/` would make two segments of it, and a
    leading digit would read as a step's index."""

    values: tuple[str, ...] | None
    required: bool
    is_list: bool = False
    is_outcomes: bool = False


@dataclass(frozen=True)
class ScenarioCall:
    """What a step that calls a scenario calls: the name, the file it resolved
    to, the loaded scenario, and `arguments`, the values the step wrote and only
    those, each as written, empty where it wrote none."""

    name: str
    path: Path
    scenario: Scenario
    arguments: Mapping[str, str] = field(default_factory=dict, hash=False)


@dataclass(frozen=True)
class Step:
    """One step of a scenario: its kind, the value of that kind, its options
    (the keys the step has beside its kind key), the name its deposit is reached
    by, `None` where it carries none, the names it prints, `on`, the steps
    that answer each outcome it answers, in the file's order, and `call`, what
    a step of the kind `scenario` calls, `None` for any other step. The value
    of such a step is the called scenario's name. Where the kind's value is a
    list of words, `value` is the kind's key itself, and `options` holds the
    words too, under that key. `runs_on` holds those of `prints` that run on
    through the run."""

    kind: str
    value: str
    options: Mapping[str, str | tuple[str, ...]] = field(default_factory=dict, hash=False)
    name: str | None = None
    prints: tuple[str, ...] = ()
    on: Mapping[str, tuple[Step, ...]] = field(default_factory=dict, hash=False)
    call: ScenarioCall | None = None
    runs_on: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class StepKind:
    """What the caller hands for one kind key: the values it allows (`None`
    allows any word: a non-empty string with no whitespace), the options a
    step of it reads, the outcomes a step of it returns, the declared
    argument a step of it reads — the argument's name, `None` for a step that
    reads none — whether a step of it leaves a deposit (a step of such a kind
    may carry `name`), and the names a step prints, by the step's value; a value
    not held prints none. The value of a kind with `is_list` is a non-empty list
    of non-empty strings, each kept as written, and its `values`, which are of a
    one-word value, are `None`. `runs_on` holds which of the names its steps
    print run on through the run: the emptying a call begins with leaves such a
    value as it stands."""

    values: tuple[str, ...] | None
    options: Mapping[str, StepOption]
    outcomes: Callable[[Step], Collection[str]]
    argument: Callable[[Step], str | None] = lambda step: None
    leaves_deposit: bool = False
    prints: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    is_list: bool = False
    runs_on: Collection[str] = frozenset()


@dataclass(frozen=True)
class Cycle:
    """Steps repeated, from the first, until one of them returns `until`, which
    is neither `exhausted` nor `ESCALATION`. `bound` is the name of the
    settings' bound on its passes, `None` for an unbounded cycle."""

    until: str
    steps: tuple[Step, ...]
    bound: str | None = None


@dataclass(frozen=True)
class Scenario:
    """The steps and cycles of a scenario, in the file's order, the names of its
    declared arguments in declared order, and `summary`, the line it declares of
    what came of a run, its placeholders not filled, `None` where it declares
    none."""

    steps: tuple[Step | Cycle, ...]
    arguments: tuple[str, ...] = ()
    summary: str | None = None


def _with_answers(where: str, step: Step) -> Iterator[tuple[str, Step]]:
    """The `(where, step)` of `step` and then of every step its `on` holds."""
    yield where, step
    for outcome, answers in step.on.items():
        for i, answer in enumerate(answers):
            yield from _with_answers(f"{where}.on.{outcome}[{i}]", answer)


def placed_steps(steps: Sequence[Step | Cycle]) -> Iterator[tuple[str, Step]]:
    """The `(where, step)` of every step `steps` holds, cycle members and
    answering steps included, in the file's order; `where` is the step's place
    in the file. An answering step comes after the step it answers and before
    that step's next neighbour."""
    for i, item in enumerate(steps):
        if isinstance(item, Cycle):
            for j, member in enumerate(item.steps):
                yield from _with_answers(f"steps[{i}].cycle.steps[{j}]", member)
        else:
            yield from _with_answers(f"steps[{i}]", item)


def _returned(step: Step, kinds: Mapping[str, StepKind]) -> frozenset[str]:
    """The outcomes `step` returns: what can leave the called scenario's steps
    for a call, what its kind declares for any other step."""
    if step.call is not None:
        return leaving_outcomes(step.call.scenario.steps, kinds)
    return frozenset(kinds[step.kind].outcomes(step))


def leaving_outcomes(
    steps: Sequence[Step | Cycle], kinds: Mapping[str, StepKind]
) -> frozenset[str]:
    """The outcomes the sequence `steps` can end with.

    A step returns what its kind declares, and a call what can leave the called
    scenario's steps. An outcome a step's `on` names is replaced by what can
    leave the branch that answers it, which leaves the sequence from any step,
    since an answered step passes over the rest. An outcome no `on` names leaves
    from the last step, and one of `CLIMBING` from any step.

    A cycle's `until` leaves where the cycle is the last item. From any place
    leave `exhausted`, where the cycle has a bound; a member's unanswered
    outcome of `CLIMBING`; and whatever of `CLIMBING` leaves a member's branch.
    Every other outcome of a member or of its branches only continues the pass.
    """
    leaving: set[str] = set()
    for i, item in enumerate(steps):
        last = i == len(steps) - 1
        if isinstance(item, Cycle):
            if last:
                leaving.add(item.until)
            if item.bound is not None:
                leaving.add(EXHAUSTED)
            for member in item.steps:
                leaving.update(
                    outcome
                    for outcome in _returned(member, kinds) & CLIMBING
                    if outcome not in member.on
                )
                for branch in member.on.values():
                    leaving.update(leaving_outcomes(branch, kinds) & CLIMBING)
        else:
            leaving.update(
                outcome
                for outcome in _returned(item, kinds)
                if outcome not in item.on and (last or outcome in CLIMBING)
            )
            for branch in item.on.values():
                leaving.update(leaving_outcomes(branch, kinds))
    return frozenset(leaving)


class FilledNames(NamedTuple):
    """The names a scenario fills: `names`, those its steps carry, `printed`,
    those its steps print, and `runs_on`, those of `printed` that run on through
    the run. The first two stay apart, as a step's name is handed as a path and
    a printed name as its text."""

    names: tuple[str, ...]
    printed: tuple[str, ...]
    runs_on: tuple[str, ...]

    @property
    def emptied(self) -> tuple[str, ...]:
        """The names a call of the scenario begins by emptying: every one it
        fills but those that run on."""
        return (*self.names, *(name for name in self.printed if name not in self.runs_on))


def filled_names(scenario: Scenario) -> FilledNames:
    """The names the steps of `scenario` and of every scenario it calls carry
    and print, and which of the printed run on, each once, in the order first
    met; a scenario called more than once is read once."""
    names: dict[str, None] = {}
    printed: dict[str, None] = {}
    runs_on: dict[str, None] = {}
    visited: set[int] = set()

    def visit(current: Scenario) -> None:
        if id(current) in visited:
            return
        visited.add(id(current))
        for _, step in placed_steps(current.steps):
            if step.name is not None:
                names[step.name] = None
            printed.update(dict.fromkeys(step.prints))
            runs_on.update(dict.fromkeys(step.runs_on))
            if step.call is not None:
                visit(step.call.scenario)

    visit(scenario)
    return FilledNames(tuple(names), tuple(printed), tuple(runs_on))


def refusal(path: Path, concern: str, detail: str = "") -> ScenarioRefusal:
    """A refusal whose first line names the file and what it concerns."""
    message = f"The scenario file is refused: {path}: {concern}"
    if detail:
        message += f"\n{detail}"
    return ScenarioRefusal(message)


def _place(exc: YAMLError) -> str | None:
    """The 1-based line and column of a YAML error, when it carries a mark."""
    mark = getattr(exc, "problem_mark", None)
    if mark is None:
        return None
    return f"line {mark.line + 1}, column {mark.column + 1}"


def _load_document(path: Path) -> object:
    yaml = YAML(typ="safe")
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise refusal(
            path, "not one YAML document: the file is not UTF-8", str(exc)
        ) from exc
    try:
        data = yaml.load(text)
    except DuplicateKeyError as exc:
        problem = str(getattr(exc, "problem", "") or "")
        named = _QUOTED_NAME.search(problem)
        place = _place(exc)
        concern = named.group(1) if named else ""
        if place:
            concern = f"{concern} ({place})" if concern else place
        first = f"{concern}: duplicate key" if concern else "duplicate key"
        raise refusal(path, first, problem) from exc
    except YAMLError as exc:
        place = _place(exc)
        concern = f"{place}: not one YAML document" if place else "not one YAML document"
        raise refusal(path, concern, str(exc)) from exc
    if data is None:
        raise refusal(
            path, "not one YAML document: the document is empty or null"
        )
    return data


def _allowed(kind_keys: list[str], cycle_allowed: bool) -> str:
    names = list(kind_keys) + (["cycle"] if cycle_allowed else [])
    return ", ".join(repr(k) for k in names)


def _check_string(path: Path, where: str, value: object, allowed: tuple[str, ...]) -> str:
    """A string among `allowed`, or a refusal on `where`."""
    if type(value) is not str:
        raise refusal(
            path, f"{where}: a string is required, found {type(value).__name__}"
        )
    if value not in allowed:
        listed = ", ".join(repr(v) for v in allowed)
        raise refusal(path, f"{where}: {value!r} is not allowed; allowed: {listed}")
    return value


def _check_word(path: Path, where: str, value: object) -> str:
    """Any word — a non-empty string with no whitespace — or a refusal on `where`."""
    if type(value) is not str:
        raise refusal(
            path, f"{where}: a string is required, found {type(value).__name__}"
        )
    if not value or any(c.isspace() for c in value):
        raise refusal(
            path,
            f"{where}: {value!r} is not allowed; "
            "a non-empty word with no whitespace is required",
        )
    return value


def _check_words(path: Path, where: str, value: object) -> tuple[str, ...]:
    """A non-empty list of non-empty strings, each kept as written, whitespace
    in it included, or a refusal on `where`."""
    if not isinstance(value, list):
        raise refusal(path, f"{where}: a list is required, found {type(value).__name__}")
    if not value:
        raise refusal(path, f"{where}: empty")
    for i, entry in enumerate(value):
        if type(entry) is not str:
            raise refusal(
                path, f"{where}[{i}]: a string is required, found {type(entry).__name__}"
            )
        if not entry:
            raise refusal(
                path, f"{where}[{i}]: {entry!r} is not allowed; a non-empty string is required"
            )
    return tuple(value)


def _check_outcomes(path: Path, where: str, value: object) -> tuple[str, ...]:
    """A non-empty list of outcomes a step may declare, in the file's order, or
    a refusal on `where`."""
    if not isinstance(value, list):
        raise refusal(path, f"{where}: a list is required, found {type(value).__name__}")
    if not value:
        raise refusal(path, f"{where}: empty")
    for i, entry in enumerate(value):
        if type(entry) is not str or _OUTCOME.fullmatch(entry) is None:
            raise refusal(
                path,
                f"{where}[{i}]: {entry!r} is not allowed; an ASCII letter with "
                "ASCII letters, digits, '-' and '_' after it is required",
            )
        if entry in CLIMBING:
            raise refusal(
                path, f"{where}[{i}]: {entry!r} is not allowed; a step may not declare it"
            )
    return tuple(value)


def _printed_names(kinds: Mapping[str, StepKind]) -> frozenset[str]:
    """Every name the kinds print, whatever steps a file holds."""
    return frozenset(
        name for kind in kinds.values() for names in kind.prints.values() for name in names
    )


def _check_name(path: Path, where: str, value: object, printed: Collection[str]) -> str:
    """A step's name — lowercase letters only, none of the engine's placeholder
    names and none of the `printed` names — or a refusal on `where`."""
    if type(value) is not str:
        raise refusal(
            path, f"{where}: a string is required, found {type(value).__name__}"
        )
    if not is_placeholder_name(value):
        raise refusal(
            path,
            f"{where}: {value!r} is not allowed; lowercase letters only are required",
        )
    if value in PLACEHOLDERS:
        raise refusal(path, f"{where}: {value!r} is an engine placeholder name")
    if value in printed:
        raise refusal(path, f"{where}: {value!r} is a name a command prints")
    return value


@dataclass(frozen=True)
class _Calls:
    """What a load that may call scenarios carries from file to file:
    `resolve`, which gives a name its file; `loaded`, the file and scenario of
    each name already called, one mapping for the whole load; and `chain`, the
    names from the top scenario to the file being read."""

    resolve: Callable[[str], Path]
    loaded: dict[str, tuple[Path, Scenario]]
    chain: tuple[str, ...]


def _load_step(
    path: Path,
    raw: object,
    where: str,
    kinds: Mapping[str, StepKind],
    no_cycle: str | None,
    within: tuple[int, ...],
    calls: _Calls | None,
) -> Step | Cycle:
    """The step or cycle `raw` holds at `where`. `no_cycle` is the words a
    cycle is refused by at this place, `None` where a cycle may stand. `within`
    identifies the `on` mappings this place stands inside. `calls` is `None`
    where `scenario` is no kind key."""
    if not isinstance(raw, dict):
        raise refusal(
            path, f"{where}: a mapping is required, found {type(raw).__name__}"
        )
    step_keys = list(kinds) + ([_CALL_KEY] if calls is not None else [])
    allowed = _allowed(step_keys, no_cycle is None)
    if not raw:
        raise refusal(path, f"{where}: no kind key; allowed: {allowed}")
    if no_cycle is not None and "cycle" in raw:
        raise refusal(path, f"{where}.cycle: {no_cycle}")
    present = [
        k
        for k in raw
        if isinstance(k, str) and (k in step_keys or (no_cycle is None and k == "cycle"))
    ]
    if len(present) > 1:
        listed = ", ".join(repr(k) for k in present)
        raise refusal(path, f"{where}: two kind keys, found {listed}")
    if not present:
        first = next(iter(raw))
        raise refusal(path, f"{where}.{first}: not a kind key; allowed: {allowed}")
    kind = present[0]
    if kind == "cycle":
        return _load_cycle(path, raw, where, kinds, calls)

    if kind == _CALL_KEY and calls is not None:
        step = _load_call(path, raw, where, kinds, calls)
    else:
        step = _load_kind_step(path, raw, where, kind, kinds)
    if "on" not in raw:
        return step
    return replace(step, on=_load_on(path, raw["on"], where, step, kinds, within, calls))


def _load_kind_step(
    path: Path, raw: dict, where: str, kind: str, kinds: Mapping[str, StepKind]
) -> Step:
    """The step of the caller's kind `kind` that `raw` holds, its `on` not yet
    read."""
    spec = kinds[kind]
    value = raw[kind]
    options: dict[str, str | tuple[str, ...]] = {}
    if spec.is_list:
        options[kind] = _check_words(path, f"{where}.{kind}", value)
        value = kind
    elif spec.values is None:
        _check_word(path, f"{where}.{kind}", value)
    else:
        _check_string(path, f"{where}.{kind}", value, spec.values)
    name: str | None = None
    for key, option_value in raw.items():
        if key in (kind, "on"):
            continue
        if key == "name" and spec.leaves_deposit:
            name = _check_name(path, f"{where}.{key}", option_value, _printed_names(kinds))
            continue
        if not isinstance(key, str) or key not in spec.options:
            raise refusal(path, f"{where}.{key}: not read by {kind!r}")
        if spec.options[key].is_list:
            if not isinstance(option_value, list):
                raise refusal(
                    path,
                    f"{where}.{key}: a list is required, found {type(option_value).__name__}",
                )
            options[key] = tuple(
                _check_word(path, f"{where}.{key}[{i}]", entry)
                for i, entry in enumerate(option_value)
            )
            continue
        if spec.options[key].is_outcomes:
            options[key] = _check_outcomes(path, f"{where}.{key}", option_value)
            continue
        allowed_values = spec.options[key].values
        if allowed_values is None:
            options[key] = _check_word(path, f"{where}.{key}", option_value)
        else:
            options[key] = _check_string(
                path, f"{where}.{key}", option_value, allowed_values
            )
    for key, option in spec.options.items():
        if option.required and key not in options:
            raise refusal(path, f"{where}.{key}: missing")
    prints = spec.prints.get(value, ())
    return Step(
        kind, value, options, name, prints,
        runs_on=tuple(printed for printed in prints if printed in spec.runs_on),
    )


def _load_call(
    path: Path,
    raw: dict,
    where: str,
    kinds: Mapping[str, StepKind],
    calls: _Calls,
) -> Step:
    """The step that calls a scenario that `raw` holds, its `on` not yet read.
    The called file is loaded here, or taken as an earlier step of the load left
    it."""
    for key in raw:
        if key not in (_CALL_KEY, "arguments", "on"):
            raise refusal(path, f"{where}.{key}: not read by {_CALL_KEY!r}")
    name = raw[_CALL_KEY]
    here = f"{where}.{_CALL_KEY}"
    if type(name) is not str:
        raise refusal(path, f"{here}: a string is required, found {type(name).__name__}")
    if name in calls.chain:
        chain = " -> ".join(repr(n) for n in (*calls.chain, name))
        raise refusal(
            path, f"{here}: a call comes back to a scenario it is inside: {chain}"
        )
    if name not in calls.loaded:
        try:
            file = calls.resolve(name)
        except ScenarioRefusal as exc:
            raise refusal(path, f"{here}: {exc}") from exc
        inside = replace(calls, chain=(*calls.chain, name))
        calls.loaded[name] = (file, _load_file(file, kinds, inside))
    file, scenario = calls.loaded[name]

    written: dict[str, str] = {}
    if "arguments" in raw:
        given = raw["arguments"]
        here = f"{where}.arguments"
        if not isinstance(given, dict):
            raise refusal(
                path, f"{here}: a mapping is required, found {type(given).__name__}"
            )
        for key, value in given.items():
            if key not in scenario.arguments:
                declared = ", ".join(repr(a) for a in scenario.arguments)
                declares = f"it declares: {declared}" if declared else "it declares no argument"
                raise refusal(
                    path,
                    f"{here}.{key}: {key!r} is not declared by the scenario {name!r}; "
                    f"{declares}",
                )
            if type(value) is not str:
                raise refusal(
                    path,
                    f"{here}.{key}: a string is required, found {type(value).__name__}",
                )
            if not is_single_component(value):
                raise refusal(
                    path, f"{here}.{key}: {value!r} is not a single path component"
                )
            written[key] = value
    return Step(_CALL_KEY, name, call=ScenarioCall(name, file, scenario, written))


def _load_on(
    path: Path,
    raw: object,
    where: str,
    step: Step,
    kinds: Mapping[str, StepKind],
    within: tuple[int, ...],
    calls: _Calls | None,
) -> dict[str, tuple[Step, ...]]:
    """The answering steps of `step`, by the outcome each list answers. An
    alias may repeat an `on` elsewhere in the file, but not inside itself:
    that one would have no last step."""
    here = f"{where}.on"
    if not isinstance(raw, dict):
        raise refusal(path, f"{here}: a mapping is required, found {type(raw).__name__}")
    if id(raw) in within:
        raise refusal(path, f"{here}: an `on` may not hold itself")
    returned = _returned(step, kinds)
    on: dict[str, tuple[Step, ...]] = {}
    for outcome, raw_answers in raw.items():
        if outcome not in returned:
            listed = ", ".join(repr(o) for o in sorted(returned))
            raise refusal(
                path,
                f"{here}: {outcome!r} is not returned by the step; it returns: {listed}",
            )
        if not isinstance(raw_answers, list):
            raise refusal(
                path,
                f"{here}.{outcome}: a list is required, found {type(raw_answers).__name__}",
            )
        if not raw_answers:
            raise refusal(path, f"{here}.{outcome}: empty")
        answers: list[Step] = []
        for i, raw_answer in enumerate(raw_answers):
            answer = _load_step(
                path, raw_answer, f"{here}.{outcome}[{i}]", kinds, _NO_CYCLE_ANSWER,
                (*within, id(raw)), calls,
            )
            assert isinstance(answer, Step)
            answers.append(answer)
        on[outcome] = tuple(answers)
    return on


def _load_cycle(
    path: Path,
    raw: dict,
    where: str,
    kinds: Mapping[str, StepKind],
    calls: _Calls | None,
) -> Cycle:
    for key in raw:
        if key != "cycle":
            raise refusal(path, f"{where}.{key}: not read by 'cycle'")
    body = raw["cycle"]
    here = f"{where}.cycle"
    if not isinstance(body, dict):
        raise refusal(
            path, f"{here}: a mapping is required, found {type(body).__name__}"
        )
    for key in body:
        if key not in ("until", "steps", "bound"):
            raise refusal(path, f"{here}.{key}: not read by 'cycle'")
    if "until" not in body:
        raise refusal(path, f"{here}.until: missing")
    until = body["until"]
    if type(until) is not str:
        raise refusal(
            path, f"{here}.until: a string is required, found {type(until).__name__}"
        )
    if until in CLIMBING:
        raise refusal(
            path,
            f"{here}.until: {until!r} ends no cycle: an `on` answers it, or it ends the run",
        )
    if "steps" not in body:
        raise refusal(path, f"{here}.steps: missing")
    raw_members = body["steps"]
    if not isinstance(raw_members, list):
        raise refusal(
            path,
            f"{here}.steps: a list is required, found {type(raw_members).__name__}",
        )
    if not raw_members:
        raise refusal(path, f"{here}.steps: empty")
    members: list[Step] = []
    for j, raw_member in enumerate(raw_members):
        member = _load_step(
            path, raw_member, f"{here}.steps[{j}]", kinds, _NO_CYCLE_MEMBER, (), calls
        )
        assert isinstance(member, Step)
        members.append(member)
    if not any(until in _returned(m, kinds) for m in members):
        raise refusal(
            path, f"{here}.until: {until!r} is returned by none of its steps"
        )
    bound = _check_word(path, f"{here}.bound", body["bound"]) if "bound" in body else None
    return Cycle(until, tuple(members), bound)


def _load_arguments(path: Path, raw: object, printed: Collection[str]) -> tuple[str, ...]:
    if not isinstance(raw, list):
        raise refusal(path, f"arguments: a list is required, found {type(raw).__name__}")
    names: list[str] = []
    for i, name in enumerate(raw):
        where = f"arguments[{i}]"
        if type(name) is not str:
            raise refusal(
                path, f"{where}: a string is required, found {type(name).__name__}"
            )
        if not is_placeholder_name(name):
            raise refusal(
                path,
                f"{where}: {name!r} is not allowed; lowercase letters only are required",
            )
        if name in PLACEHOLDERS:
            raise refusal(path, f"{where}: {name!r} is an engine placeholder name")
        if name in printed:
            raise refusal(path, f"{where}: {name!r} is a name a command prints")
        if name in names:
            raise refusal(path, f"{where}: {name!r} is declared twice")
        names.append(name)
    return tuple(names)


def _check_kind_arguments(
    path: Path,
    steps: Sequence[Step | Cycle],
    arguments: tuple[str, ...],
    kinds: Mapping[str, StepKind],
) -> None:
    """Refuse a step that reads a declared argument the scenario does not
    declare, naming the step as the loader's other step refusals name it, and
    the argument by the name the kind's declaration gives for the step. A call
    is of no kind the caller hands and is passed over."""
    for where, step in placed_steps(steps):
        if step.call is not None:
            continue
        argument = kinds[step.kind].argument(step)
        if argument is not None and argument not in arguments:
            raise refusal(
                path, f"{where}.{step.kind}: the argument {argument!r} is not declared"
            )


def _check_call_arguments(
    path: Path,
    steps: Sequence[Step | Cycle],
    arguments: tuple[str, ...],
) -> None:
    """Refuse a call that leaves an argument of the called scenario with no
    value: the step writes none and the calling scenario declares none of that
    name."""
    for where, step in placed_steps(steps):
        if step.call is None:
            continue
        for argument in step.call.scenario.arguments:
            if argument not in step.call.arguments and argument not in arguments:
                raise refusal(
                    path,
                    f"{where}.{_CALL_KEY}: the argument {argument!r} of the scenario "
                    f"{step.call.name!r} is neither given by the step nor declared here",
                )


def _check_step_names(
    path: Path,
    steps: Sequence[Step | Cycle],
    arguments: tuple[str, ...],
) -> None:
    """Refuse a step's name that is a declared argument, or that an earlier step
    of the file carries, naming the step that carries it."""
    carried: set[str] = set()
    for where, step in placed_steps(steps):
        if step.name is None:
            continue
        if step.name in arguments:
            raise refusal(path, f"{where}.name: {step.name!r} is a declared argument")
        if step.name in carried:
            raise refusal(path, f"{where}.name: {step.name!r} is carried twice")
        carried.add(step.name)


def load_scenario(
    path: Path,
    kinds: Mapping[str, StepKind],
    resolve: Callable[[str], Path] | None = None,
) -> Scenario:
    """Load the scenario file at `path`, or raise ScenarioRefusal.

    `kinds` maps each kind key to its StepKind. `resolve` gives a scenario name
    its file, or raises ScenarioRefusal; where it is handed, `scenario` is a
    kind key and every file a step calls is loaded with this one, once for each
    name, the top scenario being named by its file's stem. Where it is not, the
    key is refused as any unknown one. The whole Scenario is returned only after
    every check of every file has passed.
    """
    calls = None if resolve is None else _Calls(resolve, {}, (path.stem,))
    return _load_file(path, kinds, calls)


def _load_summary(path: Path, raw: object, scenario: Scenario) -> str:
    """The line `raw` declares for `scenario`, a line break at its end not kept.
    Its placeholders are the scenario's declared arguments and the values the
    commands of this scenario or of one it calls, in turn, print. A step's name
    is none of them, since it gives a path."""
    if type(raw) is not str:
        raise refusal(path, f"summary: a string is required, found {type(raw).__name__}")
    lines = raw.splitlines()
    if len(lines) > 1:
        raise refusal(path, f"summary: one line is required, found {len(lines)}")
    if not lines or not lines[0]:
        raise refusal(path, "summary: empty")
    try:
        check_placeholders(lines[0], (*scenario.arguments, *filled_names(scenario).printed), "summary")
    except ScenarioRefusal as exc:
        raise refusal(path, str(exc)) from exc
    return lines[0]


def _load_file(
    path: Path, kinds: Mapping[str, StepKind], calls: _Calls | None
) -> Scenario:
    """The scenario of the one file at `path`, the top one's or a called one's.

    The checks that need the `arguments` loaded are made last — that of a step
    which reads a declared argument, that of a call's arguments, then that of
    the steps' names against the arguments and against one another — so every
    refusal a step's own keys or an `arguments` entry raise stands first. The
    check of `summary` comes after them all, since it needs both the arguments
    and the steps loaded.
    """
    data = _load_document(path)

    if not isinstance(data, dict):
        raise refusal(
            path, f"top level: a mapping is required, found {type(data).__name__}"
        )
    for key in data:
        if key not in ("steps", "arguments", "summary"):
            raise refusal(
                path,
                f"{key}: only `steps`, `arguments` and `summary` are allowed at the top level",
            )
    if "steps" not in data:
        raise refusal(path, "steps: missing")
    raw_steps = data["steps"]
    if not isinstance(raw_steps, list):
        raise refusal(
            path, f"steps: a list is required, found {type(raw_steps).__name__}"
        )
    if not raw_steps:
        raise refusal(path, "steps: empty")

    steps = [
        _load_step(path, raw, f"steps[{i}]", kinds, None, (), calls)
        for i, raw in enumerate(raw_steps)
    ]
    arguments = (
        _load_arguments(path, data["arguments"], _printed_names(kinds))
        if "arguments" in data else ()
    )
    _check_kind_arguments(path, steps, arguments, kinds)
    _check_call_arguments(path, steps, arguments)
    _check_step_names(path, steps, arguments)
    scenario = Scenario(steps=tuple(steps), arguments=arguments)
    if "summary" not in data:
        return scenario
    return replace(scenario, summary=_load_summary(path, data["summary"], scenario))
