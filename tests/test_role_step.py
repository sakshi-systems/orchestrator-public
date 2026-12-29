from __future__ import annotations

import shlex
from pathlib import Path
from types import SimpleNamespace

import pytest

from foundation.locator import HeadIdentity
from orchestrator.errors import EmptyAnswerError, HaltError
from orchestrator.exchange import answer_copy, exchange_paths
from orchestrator.main import _SCENARIO_KINDS
from orchestrator.ports import RoleSession, RoleSessionsProtocol, RoundKeeperProtocol, StepCall, StepResult
from orchestrator.role_step import RoleStep
from orchestrator.run_record import RunRecord
from orchestrator.scenario_file import Scenario, ScenarioCall, Step, load_scenario
from orchestrator.scenario_lookup import SCENARIOS_DIR, TEMPLATES_DIR, ResolvedText
from orchestrator.scenario_run import ScenarioEnd, resolve_position, run_scenario, top_of
from tests.fakes import FakeAgentBackend

PLACE = ("0-cycle", "1", "0-reviewer")
NAME = "0-cycle/1/0-reviewer"
MESSAGE_ID = "0123456789abcdef0123456789abcdef"


class _RecordingRounds:
    """A round-keeper port that notes its acts and their arguments in `events`,
    and the seconds and the role each keep is handed in `seconds` and `roles`."""

    def __init__(self, events: list[tuple] | None = None) -> None:
        self.events: list[tuple] = [] if events is None else events
        self.seconds: list[float] = []
        self.roles: list[str] = []

    def check(self, named, word) -> None:
        self.events.append(("check", dict(named), word))

    def keep(self, named, *, word, place, text, seconds, role) -> None:
        self.events.append(("keep", dict(named), word, tuple(place), text))
        self.seconds.append(seconds)
        self.roles.append(role)


def _step(
    tmp_path: Path,
    answer: str,
    *,
    template_text: str = "Review.\n",
    project: Path | None = None,
    team: tuple[HeadIdentity, ...] = (),
    texts: dict[str, str] | None = None,
    arguments: dict[str, str] | None = None,
    sessions: RoleSessionsProtocol | None = None,
    session_keys: dict[str, str] | None = None,
    rounds: RoundKeeperProtocol | None = None,
) -> tuple[RoleStep, FakeAgentBackend]:
    template = tmp_path / "review.md"
    template.write_text(template_text, encoding="utf-8")
    backend = FakeAgentBackend(on_call=lambda call: answer)
    step = RoleStep(
        project_dir=project or tmp_path / "project",
        templates={"review.md": template},
        texts={name: ResolvedText(name, tmp_path / f"{name}.md", text) for name, text in (texts or {}).items()},
        player=backend,
        team=team,
        calls=tmp_path / "calls",
        arguments=arguments or {},
        sessions=RunRecord(tmp_path / "project", "s", ()) if sessions is None else sessions,
        session_keys=session_keys or {},
        rounds=_RecordingRounds() if rounds is None else rounds,
    )
    return step, backend


def _call(
    step: RoleStep, named: dict[str, str] | None = None, texts: tuple[str, ...] | None = None, *,
    place: tuple[str, ...] = PLACE, under: tuple[str, ...] = (), role: str = "reviewer",
    keeps: str | None = None, outcomes: tuple[str, ...] | None = None,
) -> StepResult:
    options: dict[str, str | tuple[str, ...]] = {"template": "review.md"}
    if texts is not None:
        options["texts"] = texts
    if keeps is not None:
        options["keeps"] = keeps
    if outcomes is not None:
        options["outcomes"] = outcomes
    return step(StepCall(role, options, place, named or {}, under))


@pytest.mark.parametrize("answer", [
    "Fine\n\nPLAN_REVIEW_PASS\n",
    "No findings.\n\nREVIEW_PASS\n",
    "Did the work.\n",
])
def test_a_step_that_declares_nothing_ends_done_and_the_answer_replaces_what_stood(tmp_path, answer):
    step, _ = _step(tmp_path, answer)
    deposited = answer_copy(tmp_path / "calls", NAME)
    deposited.parent.mkdir(parents=True)
    deposited.write_text("an older answer", encoding="utf-8")

    assert _call(step).outcome == "done"
    assert deposited.read_text(encoding="utf-8") == answer


_STUDY = ("CONSENSUS", "DISAGREEMENT")


@pytest.mark.parametrize(("declared", "answer", "outcome"), [
    (None, "Weighed.\n\nCONSENSUS\n", "done"),
    (_STUDY, "Weighed.\n\nCONSENSUS\n", "CONSENSUS"),
    (_STUDY, "CONSENSUS\nDISAGREEMENT\n", "DISAGREEMENT"),
    (_STUDY, "DISAGREEMENT\nCONSENSUS\n", "CONSENSUS"),
    (_STUDY, "Weighed.\n\nDISAGREEMENT\n\nThat is all.\n", "DISAGREEMENT"),
    (_STUDY, "CONSENSUS\nESCALATION\n", "ESCALATION"),
    (_STUDY, "ESCALATION\nCONSENSUS\n", "ESCALATION"),
    (("CONSENSUS", "done"), "Weighed.\n\nCONSENSUS\n", "CONSENSUS"),
    (("CONSENSUS", "done"), "CONSENSUS\ndone\n", "done"),
    (("CONSENSUS", "done"), "Weighed.\n", "done"),
    (("CONSENSUS", "done"), "Weighed.\n\nREVIEW_PASS\n", "done"),
], ids=[
    "none-declared", "a-declared-word", "the-second-declared-last", "the-first-declared-last",
    "stray-lines-below", "an-escalation-below", "an-escalation-above", "a-word-beside-a-declared-done",
    "a-declared-done-below-a-word", "no-word-and-a-declared-done", "an-undeclared-word-and-a-declared-done",
])
def test_the_outcome_is_the_last_declared_word_of_the_answers_last_lines(tmp_path, declared, answer, outcome):
    step, _ = _step(tmp_path, answer)

    assert _call(step, outcomes=declared).outcome == outcome
    assert answer_copy(tmp_path / "calls", NAME).read_text(encoding="utf-8") == answer


def test_an_escalation_is_returned_and_the_calls_files_stand(tmp_path):
    answer = "## Escalation\n\nWhich door?\n\nESCALATION\n"
    step, _ = _step(tmp_path, answer)
    paths = exchange_paths(tmp_path / "calls", NAME, MESSAGE_ID)
    copy = answer_copy(tmp_path / "calls", NAME)
    copy.parent.mkdir(parents=True)
    for path in (*paths, copy):
        path.write_text("laid before the call", encoding="utf-8")

    assert _call(step).outcome == "ESCALATION"
    assert copy.read_text(encoding="utf-8") == answer
    assert [path.read_text(encoding="utf-8") for path in paths] == ["laid before the call"] * 3


def test_the_team_is_filled_as_prose_in_order_and_the_project_is_quoted(tmp_path):
    project = tmp_path / "a project"
    team = (
        HeadIdentity(Path("/first repo"), "max", "razor"),
        HeadIdentity(Path("/second"), "max", "builder"),
    )
    step, backend = _step(
        tmp_path, "Done.\n", template_text="{team}\n{project}\n", project=project, team=team,
    )

    _call(step)

    (call,) = backend.calls
    assert call.prompt == (
        f"This is the reviewer turn of the project at {project}.\n\n"
        "repository: /first repo, owner: max, folder: razor; "
        "repository: /second, owner: max, folder: builder\n"
        f"{shlex.quote(str(project))}\n"
    )


def test_the_records_deposit_path_is_the_file_the_role_step_writes(tmp_path):
    record = RunRecord(tmp_path / "project", "s", ())
    record.calls = tmp_path / "calls"
    template = tmp_path / "review.md"
    template.write_text("Review.\n", encoding="utf-8")
    step = RoleStep(
        project_dir=tmp_path / "project",
        templates={"review.md": template},
        texts={},
        player=FakeAgentBackend(on_call=lambda call: "Did the work.\n"),
        team=(),
        calls=record.calls,
        arguments={},
        sessions=record,
        session_keys={},
        rounds=None,
    )

    _call(step)

    assert record.deposit_path(PLACE).read_text(encoding="utf-8") == "Did the work.\n"


def test_a_name_with_no_deposit_is_filled_as_a_quoted_empty_string(tmp_path):
    step, backend = _step(tmp_path, "Done.\n", template_text="cat {verdict}\n")

    _call(step, {"verdict": ""})

    (call,) = backend.calls
    assert call.prompt == f"This is the reviewer turn of the project at {tmp_path / 'project'}.\n\ncat ''\n"


def test_an_argument_is_filled_over_a_held_name_of_the_same_word(tmp_path):
    step, backend = _step(tmp_path, "Done.\n", template_text="{word}\n", arguments={"word": "argument"})

    _call(step, {"word": "held"})

    (call,) = backend.calls
    assert call.prompt == f"This is the reviewer turn of the project at {tmp_path / 'project'}.\n\nargument\n"


def test_the_texts_stand_under_their_names_in_order_between_the_opening_and_the_template(tmp_path):
    step, backend = _step(
        tmp_path, "Done.\n", texts={"first": "Read {project} first.\n", "second": "Then answer.\n"},
    )

    _call(step, texts=("first", "second"))

    (call,) = backend.calls
    assert call.prompt == (
        f"This is the reviewer turn of the project at {tmp_path / 'project'}."
        "\n\n---\n\n"
        "# first\n\nRead {project} first.\n"
        "\n\n---\n\n"
        "# second\n\nThen answer.\n"
        "\n\n---\n\n"
        "Review.\n"
    )


def test_an_entry_that_is_an_argument_lays_the_text_of_the_arguments_value(tmp_path):
    step, backend = _step(
        tmp_path, "Done.\n", texts={"planner": "Plan it.\n"}, arguments={"step": "planner"},
    )

    _call(step, texts=("{step}",))

    (call,) = backend.calls
    assert "# planner\n\nPlan it.\n" in call.prompt


_ESCALATION = "## Escalation\n\nWhich door?\n\nESCALATION\n"
_KEPT = RoleSession("kept-sid", "claude", ("0-reviewer",))


def _record(tmp_path: Path) -> RunRecord:
    return RunRecord(tmp_path / "project", "s", ())


def _handed(backend: FakeAgentBackend) -> list[str | None]:
    return [call.session_id for call in backend.calls]


def test_the_steps_of_a_role_in_one_call_share_the_session_the_player_returned_last(tmp_path):
    record = _record(tmp_path)
    step, backend = _step(tmp_path, "Done.\n", sessions=record, session_keys={"reviewer": "claude"})

    _call(step, place=("0-c", "0-reviewer"), under=("0-c",))
    _call(step, place=("0-c", "1-reviewer"), under=("0-c",))

    assert _handed(backend) == [None, "reviewer-sid-1"]
    assert record.session(("0-c",), "reviewer") == RoleSession(
        "reviewer-sid-2", "claude", ("0-c", "1-reviewer"),
    )


@pytest.mark.parametrize(("first", "second"), [
    (("0-c",), ("1-c",)),
    (("0-cycle", "1", "0-c"), ("0-cycle", "2", "0-c")),
], ids=["two-call-steps", "two-passes-of-an-outer-cycle"])
def test_two_calls_of_a_scenario_share_no_session(tmp_path, first, second):
    record = _record(tmp_path)
    step, backend = _step(tmp_path, "Done.\n", sessions=record, session_keys={"reviewer": "claude"})

    _call(step, place=(*first, "0-reviewer"), under=first)
    _call(step, place=(*second, "0-reviewer"), under=second)

    assert _handed(backend) == [None, None]
    assert [record.session(under, "reviewer") for under in (first, second)] == [
        RoleSession("reviewer-sid-1", "claude", (*first, "0-reviewer")),
        RoleSession("reviewer-sid-2", "claude", (*second, "0-reviewer")),
    ]


def test_an_escalation_ends_the_session_and_the_next_call_starts_anew(tmp_path):
    record = _record(tmp_path)
    step, backend = _step(tmp_path, "", sessions=record, session_keys={"reviewer": "claude"})
    answers = iter(["Done.\n", _ESCALATION, "Done.\n"])
    held: list[RoleSession | None] = []

    def answer(call):
        held.append(record.session((), "reviewer"))
        return next(answers)

    backend.on_call = answer
    for index in range(3):
        _call(step, place=(f"{index}-reviewer",))

    assert _handed(backend) == [None, "reviewer-sid-1", None]
    assert held == [None, RoleSession("reviewer-sid-1", "claude", ("0-reviewer",)), None]
    assert record.session((), "reviewer") == RoleSession("reviewer-sid-3", "claude", ("2-reviewer",))


def _role_step_of_a_scenario(on: dict[str, tuple[Step, ...]] | None = None) -> Step:
    return Step("role", "reviewer", {"template": "review.md"}, on=on or {})


def test_an_escalation_an_on_answers_leaves_the_answering_call_no_session(tmp_path):
    record = _record(tmp_path)
    step, backend = _step(tmp_path, "", sessions=record, session_keys={"reviewer": "claude"})
    answers = iter(["Done.\n", _ESCALATION, "Done.\n"])
    held: list[RoleSession | None] = []

    def answer(call):
        held.append(record.session((), "reviewer"))
        return next(answers)

    backend.on_call = answer
    scenario = Scenario(steps=(
        _role_step_of_a_scenario(),
        _role_step_of_a_scenario({"ESCALATION": (_role_step_of_a_scenario(),)}),
    ))

    end = run_scenario(scenario, {"role": step}, record, top_of(scenario), lambda: False)

    assert end is ScenarioEnd.FINISHED
    assert _handed(backend) == [None, "reviewer-sid-1", None]
    assert held == [None, RoleSession("reviewer-sid-1", "claude", ("0-reviewer",)), None]


def test_an_escalation_nothing_answers_leaves_the_restart_no_session(tmp_path):
    record = _record(tmp_path)
    step, backend = _step(tmp_path, "", sessions=record, session_keys={"reviewer": "claude"})
    answers = iter(["Done.\n", _ESCALATION, "Done.\n"])
    backend.on_call = lambda call: next(answers)
    scenario = Scenario(steps=(_role_step_of_a_scenario(), _role_step_of_a_scenario()))

    end = run_scenario(scenario, {"role": step}, record, top_of(scenario), lambda: False)

    assert end is ScenarioEnd.ESCALATED
    assert record.session((), "reviewer") is None

    position, _, _ = record.read()
    run_scenario(scenario, {"role": step}, record, resolve_position(scenario, position), lambda: False)

    assert _handed(backend) == [None, "reviewer-sid-1", None]


@pytest.mark.parametrize(("failure", "raised"), [
    (RuntimeError("the player failed"), RuntimeError),
    ("  \n", EmptyAnswerError),
], ids=["the-player-raises", "an-empty-answer"])
def test_a_call_that_raises_leaves_the_session_that_stood(tmp_path, failure, raised):
    record = _record(tmp_path)
    record.keep_session((), "reviewer", _KEPT)
    step, backend = _step(tmp_path, "", sessions=record, session_keys={"reviewer": "claude"})

    def fail(call):
        if isinstance(failure, Exception):
            raise failure
        return failure

    backend.on_call = fail
    with pytest.raises(raised):
        _call(step)

    assert _handed(backend) == ["kept-sid"]
    assert record.session((), "reviewer") == _KEPT


def test_an_answer_with_no_declared_outcome_halts_and_nothing_of_it_is_kept(tmp_path):
    answer = "Both readings stand.\n\ndone\n"
    record = _record(tmp_path)
    record.keep_session((), "reviewer", _KEPT)
    rounds = _RecordingRounds()
    step, backend = _step(
        tmp_path, answer, sessions=record, session_keys={"reviewer": "claude"}, rounds=rounds,
    )
    paths = exchange_paths(tmp_path / "calls", NAME, MESSAGE_ID)
    paths.message.parent.mkdir(parents=True)
    for path in paths:
        path.write_text("laid before the call", encoding="utf-8")

    with pytest.raises(HaltError) as caught:
        _call(step, keeps="review", outcomes=_STUDY)

    assert str(caught.value) == (
        "The role 'reviewer' ended in no outcome its step declares\n"
        "Step 0-cycle/1/0-reviewer\n"
        "Declared outcomes: ['CONSENSUS', 'DISAGREEMENT']\n"
        f"Answer:\n{answer}"
    )
    assert _handed(backend) == ["kept-sid"]
    assert not answer_copy(tmp_path / "calls", NAME).exists()
    assert [path.exists() for path in paths] == [False] * 3
    assert rounds.events == [("check", {}, "review")]
    assert rounds.seconds == []
    assert record.session((), "reviewer") == _KEPT


def test_a_session_kept_under_another_player_halts_before_the_call(tmp_path):
    record = _record(tmp_path)
    kept = RoleSession("kept-sid", "codex", ("0-reviewer",))
    record.keep_session((), "reviewer", kept)
    step, backend = _step(tmp_path, "Done.\n", sessions=record, session_keys={"reviewer": "claude"})

    with pytest.raises(HaltError) as caught:
        _call(step)

    first, rest = str(caught.value).split("\n", 1)
    assert first == "A role's session is kept under another player"
    assert [word in rest for word in ("'reviewer'", "'codex'", "'claude'", "--from-start")] == [True] * 4
    assert backend.calls == []
    assert not answer_copy(tmp_path / "calls", NAME).exists()
    assert record.session((), "reviewer") == kept


def test_a_step_built_anew_over_the_same_player_goes_on_in_the_kept_session(tmp_path):
    """A changed model or effort builds the run anew and leaves the player's
    key, so the session goes on."""
    record = _record(tmp_path)
    first, _ = _step(tmp_path, "Done.\n", sessions=record, session_keys={"reviewer": "claude"})
    _call(first)
    second, backend = _step(tmp_path, "Done.\n", sessions=record, session_keys={"reviewer": "claude"})
    backend.sid = "rebuilt-sid"

    _call(second)

    assert _handed(backend) == ["reviewer-sid-1"]
    assert record.session((), "reviewer") == RoleSession("rebuilt-sid", "claude", PLACE)


@pytest.mark.parametrize("answer", ["Done.\n", _ESCALATION], ids=["an-answer", "an-escalation"])
def test_a_role_whose_session_does_not_go_on_leaves_a_standing_entry_alone(tmp_path, answer):
    record = _record(tmp_path)
    kept = RoleSession("kept-sid", "codex", ("0-reviewer",))
    record.keep_session((), "reviewer", kept)
    step, backend = _step(tmp_path, answer, sessions=record, session_keys={"planner": "claude"})

    _call(step)

    assert _handed(backend) == [None]
    assert record.session((), "reviewer") == kept


class _WatchingSessions:
    """A sessions' port that holds no session and notes what the copy holds as
    each entry is kept or removed."""

    def __init__(self, copy: Path) -> None:
        self.copy = copy
        self.acts: list[tuple[str, str]] = []

    def session(self, place, role) -> None:
        return None

    def keep_session(self, place, role, session) -> None:
        self.acts.append(("keep", self.copy.read_text(encoding="utf-8")))

    def remove_session(self, place, role) -> None:
        self.acts.append(("remove", self.copy.read_text(encoding="utf-8")))


def test_the_deposit_stands_before_the_session_is_kept_or_removed(tmp_path):
    copy = answer_copy(tmp_path / "calls", NAME)
    sessions = _WatchingSessions(copy)
    step, backend = _step(tmp_path, "", sessions=sessions, session_keys={"reviewer": "claude"})
    answers = iter(["Done.\n", _ESCALATION])
    backend.on_call = lambda call: next(answers)

    _call(step)
    _call(step)

    assert sessions.acts == [("keep", "Done.\n"), ("remove", _ESCALATION)]


def test_the_round_is_checked_before_the_player_is_called(tmp_path):
    rounds = _RecordingRounds()
    step, backend = _step(tmp_path, "", rounds=rounds)

    def answer(call):
        rounds.events.append(("player",))
        return "Done.\n"

    backend.on_call = answer

    _call(step, keeps="review")

    assert [event[0] for event in rounds.events] == ["check", "player", "keep"]


def test_a_check_that_halts_leaves_the_player_uncalled(tmp_path):
    class Halting(_RecordingRounds):
        def check(self, named, word):
            raise HaltError("no record")

    rounds = Halting()
    step, backend = _step(tmp_path, "Done.\n", rounds=rounds)

    with pytest.raises(HaltError):
        _call(step, keeps="review")

    assert backend.calls == []
    assert rounds.events == []


def test_the_round_is_kept_after_the_copy_and_before_the_session(tmp_path):
    copy = answer_copy(tmp_path / "calls", NAME)
    sessions = _WatchingSessions(copy)

    class Watching(_RecordingRounds):
        def keep(self, named, *, word, place, text, seconds, role):
            sessions.acts.append(("round", copy.read_text(encoding="utf-8")))

    step, backend = _step(
        tmp_path, "", sessions=sessions, session_keys={"reviewer": "claude"}, rounds=Watching(),
    )
    answers = iter(["Done.\n", _ESCALATION])
    backend.on_call = lambda call: next(answers)

    _call(step, keeps="review")
    _call(step, keeps="review")

    assert sessions.acts == [
        ("round", "Done.\n"), ("keep", "Done.\n"),
        ("round", _ESCALATION), ("remove", _ESCALATION),
    ]


def test_the_keeper_receives_the_call_s_named_word_place_and_answer(tmp_path):
    rounds = _RecordingRounds()
    step, _ = _step(tmp_path, "Done.\n", rounds=rounds)

    _call(step, {"task": "1.2"}, keeps="plan-review")

    assert rounds.events == [
        ("check", {"task": "1.2"}, "plan-review"),
        ("keep", {"task": "1.2"}, "plan-review", PLACE, "Done.\n"),
    ]


def test_the_keeper_is_handed_the_role_the_step_names(tmp_path):
    rounds = _RecordingRounds()
    step, _ = _step(tmp_path, "Done.\n", rounds=rounds)

    _call(step, role="plan-reviewer", keeps="plan-review")

    assert rounds.roles == ["plan-reviewer"]


def test_the_keeper_is_handed_the_seconds_of_the_player_s_call_alone(tmp_path, monkeypatch):
    now = [100.0]
    monkeypatch.setattr("orchestrator.role_step.time", SimpleNamespace(monotonic=lambda: now[0]))

    class Slow(_RecordingRounds):
        def check(self, named, word):
            now[0] += 7.0

    def answer(call):
        now[0] += 12.5
        return "Done.\n"

    kept, unkept = Slow(), Slow()
    for rounds, keeps in ((kept, "review"), (unkept, None)):
        step, backend = _step(tmp_path, "", rounds=rounds)
        backend.on_call = answer
        _call(step, keeps=keeps)

    assert kept.seconds == [12.5]
    assert unkept.seconds == []


def test_an_escalated_answer_is_kept(tmp_path):
    rounds = _RecordingRounds()
    step, _ = _step(tmp_path, _ESCALATION, rounds=rounds)

    assert _call(step, keeps="review").outcome == "ESCALATION"
    assert rounds.events[-1] == ("keep", {}, "review", PLACE, _ESCALATION)


def test_an_empty_answer_is_checked_and_not_kept(tmp_path):
    rounds = _RecordingRounds()
    step, _ = _step(tmp_path, "  \n", rounds=rounds)

    with pytest.raises(EmptyAnswerError):
        _call(step, keeps="review")

    assert [event[0] for event in rounds.events] == ["check"]


def test_a_step_with_no_keeps_neither_checks_nor_keeps(tmp_path):
    rounds = _RecordingRounds()
    step, _ = _step(tmp_path, "Done.\n", rounds=rounds)

    _call(step)

    assert rounds.events == []


@pytest.mark.parametrize(("decision", "called", "mark"), [
    (
        "Nothing to write.\n\nPLAN_REVIEW_PASS\n",
        ["builder", "razor", "architect", "builder"],
        "PLAN_REVIEW_PASS",
    ),
    (
        "Write the line.\n",
        ["builder", "razor", "architect", "builder", "builder"],
        "done",
    ),
], ids=["nothing-to-write", "something-to-write"])
def test_the_shipped_atom_writes_only_a_decision_without_the_token(tmp_path, decision, called, mark):
    path = SCENARIOS_DIR / "atom.yaml"
    atom = load_scenario(path, _SCENARIO_KINDS)
    # No template holds this roadmap's name, so finding it in a prompt proves it was filled.
    arguments = {"step": "roadmap-outline", "roadmap": "sentinel-roadmap", "target": "phase-12"}
    answers = iter(["The brief.\n", "One reading.\n", "Another reading.\n", decision, "The files.\n"])
    backend = FakeAgentBackend(on_call=lambda call: next(answers))
    record = _record(tmp_path)
    record.calls = tmp_path / "calls"
    step = RoleStep(
        project_dir=tmp_path / "project",
        templates={
            name: TEMPLATES_DIR / name for name in ("brief.md", "reading.md", "reconcile.md", "write.md")
        },
        texts={},
        player=backend,
        team=(),
        calls=tmp_path / "calls",
        arguments=arguments,
        sessions=record,
        session_keys={},
        rounds=None,
    )
    marked: list[str] = []

    def mark_step(call: StepCall) -> StepResult:
        marked.append(call.value)
        return StepResult("ok")

    top = Scenario(steps=(
        Step(
            "scenario", "atom",
            call=ScenarioCall("atom", path, atom, arguments),
            on={outcome: (Step("mark", outcome),) for outcome in ("PLAN_REVIEW_PASS", "done")},
        ),
    ))

    end = run_scenario(top, {"role": step, "mark": mark_step}, record, top_of(top), lambda: False)

    assert end is ScenarioEnd.FINISHED
    assert [call.role for call in backend.calls] == called
    for call in backend.calls:
        assert "Use the skill `roadmap-outline`." in call.prompt
    assert marked == [mark]
    # The brief is the first call, and the write, where it is made, the last.
    told = [backend.calls[0], *backend.calls[4:]]
    for call in told:
        assert "of the roadmap `sentinel-roadmap`" in call.prompt
        assert "`.ai-factory/roadmaps/sentinel-roadmap.md`" in call.prompt
        assert "`phase-12`" in call.prompt


@pytest.mark.parametrize(("name", "passed", "one_round"), [
    ("planning", "PLAN_REVIEW_PASS", ["planner", "plan-reviewer"]),
    ("build", "REVIEW_PASS", ["implementer", "share-state", "code-reviewer"]),
])
def test_a_shipped_review_cycle_takes_another_round_until_the_pass(tmp_path, name, passed, one_round):
    path = SCENARIOS_DIR / f"{name}.yaml"
    scenario = load_scenario(path, _SCENARIO_KINDS)
    arguments = {"roadmap": "ROADMAP", "planner": "planner"}
    answers = iter(["The work.\n", "One finding.\n", "The work, mended.\n", f"No findings.\n\n{passed}\n"])
    ran: list[str] = []

    def play(call):
        ran.append(call.role)
        return next(answers)

    def stand_in(call: StepCall) -> StepResult:
        ran.append(call.value)
        return StepResult("ok", {"task": "1.2"} if call.value == "take" else {})

    record = _record(tmp_path)
    record.calls = tmp_path / "calls"
    step = RoleStep(
        project_dir=tmp_path / "project",
        templates={
            template: TEMPLATES_DIR / template
            for template in ("planner.md", "plan-review.md", "implementer.md", "reviewer.md")
        },
        texts={
            text: ResolvedText(text, tmp_path / f"{text}.md", f"The {text}.\n")
            for text in ("planner", "implementer", "reviewer")
        },
        player=FakeAgentBackend(on_call=play),
        team=(),
        calls=tmp_path / "calls",
        arguments=arguments,
        sessions=record,
        session_keys={},
        rounds=_RecordingRounds(),
    )
    top = Scenario(steps=(
        Step("mark", "take", name="plan", prints=("task",)),
        Step(
            "scenario", name,
            call=ScenarioCall(name, path, scenario, arguments),
            on={passed: (Step("mark", passed),)},
        ),
    ))

    end = run_scenario(
        top, {"role": step, "command": stand_in, "mark": stand_in}, record, top_of(top),
        lambda: False, bounds={"plan-review": 3, "build": 3},
    )

    assert end is ScenarioEnd.FINISHED
    assert ran == ["take", *one_round, *one_round, passed]
