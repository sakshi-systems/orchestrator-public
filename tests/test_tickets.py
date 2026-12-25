"""Tests for sakshi.tickets: one project's look over stand-ins for GitHub and
the launcher, which answer each call by its argv and remember what was started,
and over a real record on disk."""

from __future__ import annotations

import asyncio
import json
import sys
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import NamedTuple

import pytest

from foundation.outside_call import OutsideResult
from sakshi import tickets as tickets_module
from sakshi.sakshi_settings import PARENT_SESSION_NAMES
from sakshi.ticket_state import (
    FREE_PROJECT,
    ProjectRecord,
    ProjectState,
    read_record,
    record_path,
    write_record,
)
from sakshi.tickets import TicketLook

CHECKOUT = Path("/work/repo")
ROADMAP = "sakshi-someone"
LOGIN = "sakshi"
MENTION = f"@{LOGIN} please"
OLD_START = "11111111-1111-4111-8111-111111111111"

VIEW_FIELDS = "number,id,author,body,createdAt,comments"
STATE_QUERY = (
    "query($owner:String!,$name:String!,$number:Int!)"
    "{repository(owner:$owner,name:$name){issue(number:$number){state}}}")
REACTION_MUTATION = (
    "mutation($subject:ID!){addReaction(input:{subjectId:$subject,"
    "content:EYES}){reaction{content}}}")
NAME_QUERY = "{viewer{login}}"
NAME_FILTER = '.data.viewer.login | rtrimstr("[bot]")'

#: What ``gh`` prints of a ticket that is open, of a number that does not
#: exist and of a repository that does not exist.
OPEN_ISSUE = b'{"data":{"repository":{"issue":{"state":"OPEN"}}}}\n'
CLOSED_ISSUE = b'{"data":{"repository":{"issue":{"state":"CLOSED"}}}}\n'
NO_ISSUE = (
    b'{"data":{"repository":{"issue":null}},"errors":[{"type":"NOT_FOUND",'
    b'"path":["repository","issue"],"locations":[{"line":1,"column":86}],'
    b'"message":"Could not resolve to an Issue with the number of 99999."}]}')
NO_REPOSITORY = (
    b'{"data":{"repository":null},"errors":[{"type":"NOT_FOUND",'
    b'"path":["repository"]}]}')
NOT_A_USER = (
    b'{"message":"no-such-login is not a user","documentation_url":'
    b'"https://docs.github.com/rest/collaborators/collaborators'
    b'#get-repository-permissions-for-a-user","status":"404"}')


# ---------------------------------------------------------------------------
# Stand-ins
# ---------------------------------------------------------------------------


def at(minute: int) -> str:
    return f"2026-12-20T10:{minute:02d}:00Z"


def answered(output: bytes = b"", status: int = 0,
             errors: bytes = b"") -> OutsideResult:
    return OutsideResult(status, output, errors)


NOT_SIGNED_IN = OutsideResult(1, b"", b"not signed in")


class _Ended(Exception):
    """Raised by the stand-in sleep to end the loop."""


class _Death(BaseException):
    """Sakshi's death in the middle of a call: nothing catches it."""


class _UnknownCall(BaseException):
    """A call the stand-in does not know.  It fails the test itself, and
    cannot pass for a failed look."""


#: An answer that never comes.
_HANG = object()


class _Made(NamedTuple):
    kind: str
    value: object
    argv: list[str]
    cwd: Path
    environment: dict[str, str]
    bound: float


def _kind(argv: list[str]) -> tuple[str, object]:
    match argv:
        case ["gh", "api", "graphql", "-f", query, "--jq", names] \
                if query == f"query={NAME_QUERY}" and names == NAME_FILTER:
            return "login", None
        case ["gh", "issue", "list", "--search", search, "--state", "open",
              "--limit", "1000", "--json", "number"] \
                if search == f'"{LOGIN}"':
            return "list", LOGIN
        case ["gh", "issue", "view", number, "--json", fields] \
                if fields == VIEW_FIELDS:
            return "view", int(number)
        case ["gh", "api", path, "--jq", ".permission"] \
                if path.startswith("repos/{owner}/{repo}/collaborators/") \
                and path.endswith("/permission"):
            return "permission", path.split("/")[-2]
        case ["gh", "api", "graphql", "-F", "owner={owner}", "-F",
              "name={repo}", "-F", number, "-f", query] \
                if number.startswith("number=") \
                and query == f"query={STATE_QUERY}":
            return "open", int(number.removeprefix("number="))
        case ["gh", "api", "graphql", "-f", subject, "-f", query] \
                if subject.startswith("subject=") \
                and query == f"query={REACTION_MUTATION}":
            return "reaction", subject.removeprefix("subject=")
        case ["orchestrator-launch", "status", start]:
            return "status", start
        case ["orchestrator-launch", "run", "ticket", checkout,
              "--invocation-id", start, *flags, "--arg", roadmap, "--arg",
              target] \
                if checkout == str(CHECKOUT) \
                and flags in ([], ["--from-start"]) \
                and roadmap == f"roadmap={ROADMAP}" \
                and target.startswith("target=issue-"):
            return "launch", start
    raise _UnknownCall(argv)


class _Stand:
    """GitHub and the launcher, with a memory.

    A ticket is its texts, the first its own and the rest its comments.  The
    launcher says ``UNKNOWN`` of an id until a start by it was taken, then
    ``word``.  Any answer is replaced by a result or an error: once, in
    ``next``, or every time, in ``always``."""

    def __init__(self) -> None:
        self.tickets: dict[int, list[tuple[str, str, str]]] = {}
        self.closed: set[int] = set()
        self.rights = {"alice": "admin", "bob": "write", "mallory": "read"}
        self.word = "RUNNING"
        self.started: list[str] = []
        # Counted here and not in a loop, so no two loops over one stand make
        # the same id.
        self.ids_made = 0
        self.next: dict[str, list[object]] = {}
        self.always: dict[str, object] = {}
        self.notice = b""
        self.made: list[_Made] = []
        self.hanging = asyncio.Event()
        self.at_launch: Callable[[], None] = lambda: None

    def says(self, number: int, writer: str, minute: int,
             body: str = MENTION) -> None:
        self.tickets.setdefault(number, []).append((writer, at(minute), body))

    async def __call__(self, argv, *, cwd, environment,
                       bound) -> OutsideResult:
        kind, value = _kind(list(argv))
        self.made.append(_Made(
            kind, value, list(argv), cwd, dict(environment), bound))
        if kind == "launch":
            self.at_launch()
        queued = self.next.get(kind)
        replaced = queued.pop(0) if queued else self.always.get(kind)
        if replaced is _HANG:
            self.hanging.set()
            await asyncio.Event().wait()
        if isinstance(replaced, BaseException):
            raise replaced
        result = (replaced if replaced is not None
                  else self._answer(kind, value)._replace(errors=self.notice))
        if kind == "launch" and result.status == 0:
            self.started.append(value)
        return result

    def _answer(self, kind: str, value: object) -> OutsideResult:
        match kind:
            case "login":
                return answered(f"{LOGIN}\n".encode())
            case "list":
                return answered(json.dumps([
                    {"number": number}
                    for number, texts in self.tickets.items()
                    if number not in self.closed
                    and any(LOGIN in body for _, _, body in texts)
                ]).encode())
            case "view":
                return answered(self._view(value))
            case "permission":
                if value not in self.rights:
                    return answered(NOT_A_USER, status=1)
                return answered(f"{self.rights[value]}\n".encode())
            case "open":
                if value not in self.tickets:
                    return answered(NO_ISSUE, status=1)
                return answered(
                    CLOSED_ISSUE if value in self.closed else OPEN_ISSUE)
            case "reaction":
                return answered(b'{"data":{}}\n')
            case "status":
                word = self.word if value in self.started else "UNKNOWN"
                return answered(f"{word}\n".encode())
            case _:
                return answered()

    def _view(self, number: int) -> bytes:
        own, *comments = self.tickets[number]

        def text(text_id: str, entry: tuple[str, str, str]) -> dict:
            writer, moment, body = entry
            return {"id": text_id, "author": {"login": writer},
                    "body": body, "createdAt": moment}

        return json.dumps({
            "number": number,
            **text(f"I_{number}", own),
            "comments": [text(f"C_{number}_{position}", comment)
                         for position, comment in enumerate(comments, 1)],
        }).encode()

    def of(self, kind: str) -> list[_Made]:
        return [made for made in self.made if made.kind == kind]

    def values(self, kind: str) -> list[object]:
        return [made.value for made in self.of(kind)]

    @property
    def targets(self) -> list[str]:
        return [made.argv[-1] for made in self.of("launch")]


class _Loop:
    """One project's look over the stand, with its records in ``records``.
    Each ``run`` makes so many looks of the same ``TicketLook``."""

    def __init__(
            self, stand: _Stand, records: Path, *,
            parent_environment: Mapping[str, str] | None = None,
            report_not_looked_at: Callable[[Path], None] | None = None,
            report_not_started: Callable[[Path, int], None] | None = None,
            report_stopped: Callable[[Path, int], None] | None = None,
    ) -> None:
        self.stand = stand
        self.records = records
        self.slept: list[float] = []
        self.told: list[tuple] = []
        self._left = 0
        self.look = TicketLook(
            checkout=CHECKOUT,
            roadmap=ROADMAP,
            records=records,
            call=stand,
            fresh_start=self._fresh_start,
            report_not_looked_at=report_not_looked_at or (
                lambda checkout:
                    self.told.append(("not looked at", checkout))),
            report_not_started=report_not_started or (
                lambda checkout, number:
                    self.told.append(("not started", checkout, number))),
            report_stopped=report_stopped or (
                lambda checkout, number:
                    self.told.append(("stopped", checkout, number))),
            sleep=self._sleep,
            parent_environment=parent_environment or {},
        )

    def _fresh_start(self) -> str:
        self.stand.ids_made += 1
        return f"00000000-0000-4000-8000-{self.stand.ids_made:012d}"

    async def _sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self._left -= 1
        if not self._left:
            raise _Ended

    def run(self, looks: int = 1) -> None:
        self._left = looks
        with pytest.raises(_Ended):
            asyncio.run(self.look.run())

    @property
    def record(self) -> ProjectRecord:
        return read_record(self.records, CHECKOUT)


NOT_LOOKED_AT = ("not looked at", CHECKOUT)
NOT_STARTED = ("not started", CHECKOUT, 7)
STOPPED = ("stopped", CHECKOUT, 7)


@pytest.fixture
def stand() -> _Stand:
    return _Stand()


@pytest.fixture
def records(tmp_path: Path) -> Path:
    return tmp_path / "tickets"


def _seed(records: Path, state: ProjectState,
          from_start: bool = True) -> ProjectRecord:
    """A project that has ticket 7 in hand, with its mention of minute 1."""
    record = ProjectRecord(state=state, ticket=7, start=OLD_START,
                           from_start=from_start, taken={7: at(1)})
    write_record(records, CHECKOUT, record)
    return record


# ---------------------------------------------------------------------------
# He writes before he acts
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("state", [
    pytest.param(ProjectState.FREE, id="a-start-from-the-top"),
    pytest.param(ProjectState.WAITING, id="a-start-that-goes-on"),
])
def test_a_death_inside_the_start_is_made_good_by_the_same_id(
        stand, records, state):
    stand.says(7, "alice", 1)
    if state is ProjectState.WAITING:
        _seed(records, state)
        stand.says(7, "alice", 5)
    stand.next["launch"] = [_Death()]
    first = _Loop(stand, records)
    with pytest.raises(_Death):
        asyncio.run(first.look.run())

    _Loop(stand, records).run()

    cut, again = stand.of("launch")
    assert again.argv == cut.argv
    assert ("--from-start" in again.argv) is (state is ProjectState.FREE)
    assert stand.started == [cut.value]
    assert stand.of("reaction") == []


def test_the_record_says_the_act_before_it_is_done(stand, records):
    seen: list[ProjectState] = []
    stand.says(7, "alice", 1)

    def stopped(checkout: Path, number: int) -> None:
        seen.append(read_record(records, CHECKOUT).state)

    loop = _Loop(stand, records, report_stopped=stopped)
    stand.at_launch = lambda: seen.append(loop.record.state)
    loop.run()
    stand.word = "FAIL"
    loop.run()
    assert seen == [ProjectState.WORKING, ProjectState.WAITING]


# ---------------------------------------------------------------------------
# The states
# ---------------------------------------------------------------------------


def test_one_ticket_through_its_life_and_only_then_the_next(stand, records):
    stand.says(7, "alice", 1)
    stand.says(9, "alice", 2)
    loop = _Loop(stand, records)

    loop.run()
    first = loop.record
    assert (first.state, first.ticket) == (ProjectState.WORKING, 7)
    assert first.taken == {7: at(1)}
    assert "--from-start" in stand.of("launch")[0].argv

    loop.run()
    assert loop.record == first

    stand.word = "ESCALATION"
    loop.run()
    assert loop.record.state is ProjectState.WAITING

    stand.says(7, LOGIN, 3, f"@{LOGIN}: which of the two?")
    loop.run()
    assert loop.record.state is ProjectState.WAITING

    stand.says(7, "alice", 4)
    loop.run()
    gone_on = loop.record
    assert (gone_on.state, gone_on.ticket) == (ProjectState.WORKING, 7)
    assert gone_on.start != first.start
    assert gone_on.from_start is False
    assert gone_on.taken == {7: at(4)}
    assert "--from-start" not in stand.of("launch")[1].argv

    stand.word = "SUCCESS"
    loop.run()
    assert loop.record.state is ProjectState.FREE

    stand.word = "RUNNING"
    loop.run()
    assert loop.record.ticket == 9
    assert stand.targets == [
        "target=issue-7", "target=issue-7", "target=issue-9"]
    assert loop.told == []


def test_a_fail_is_told_once(stand, records):
    stand.says(7, "alice", 1)
    _seed(records, ProjectState.WORKING)
    stand.started.append(OLD_START)
    stand.word = "FAIL"
    loop = _Loop(stand, records)
    loop.run(4)
    assert loop.told == [STOPPED]
    assert loop.record.state is ProjectState.WAITING


@pytest.mark.parametrize("word", [
    "RUNNING", "SUCCESS", "ESCALATION", "FAIL"])
def test_a_working_project_asks_nothing_of_github(stand, records, word):
    _seed(records, ProjectState.WORKING)
    stand.started.append(OLD_START)
    stand.word = word
    _Loop(stand, records).run()
    assert [made.kind for made in stand.made] == ["status"]


def test_a_waiting_project_never_lists(stand, records):
    stand.says(7, "alice", 1)
    _seed(records, ProjectState.WAITING)
    _Loop(stand, records).run(3)
    assert stand.of("list") == []
    assert stand.of("launch") == []


@pytest.mark.parametrize("gone", [
    pytest.param(answered(CLOSED_ISSUE), id="closed"),
    pytest.param(answered(NO_ISSUE, status=1), id="no-such-ticket"),
])
def test_a_waiting_ticket_that_is_not_open_frees_the_project(
        stand, records, gone):
    _seed(records, ProjectState.WAITING)
    stand.always["open"] = gone
    loop = _Loop(stand, records)
    loop.run()
    assert loop.record == ProjectRecord(
        state=ProjectState.FREE, ticket=None, start=None, from_start=None,
        taken={7: at(1)})
    assert [made.kind for made in stand.made] == ["open"]


@pytest.mark.parametrize("bad", [
    pytest.param(answered(NO_REPOSITORY, status=1),
                 id="error-at-the-repository"),
    pytest.param(answered(
        b'{"data":{"repository":{"issue":null}},"errors":['
        b'{"type":"NOT_FOUND","path":["repository","issue"]},'
        b'{"type":"FORBIDDEN","path":["repository"]}]}', status=1),
        id="an-error-beside-the-not-found"),
    pytest.param(answered(b'{"data":{"repository":{"issue":null}}}'),
                 id="no-issue-with-status-0"),
    pytest.param(answered(OPEN_ISSUE, status=1), id="open-with-status-1"),
    pytest.param(answered(
        b'{"data":{"repository":{"issue":{"state":"MERGED"}}}}'),
        id="another-state"),
    pytest.param(answered(b"", status=4), id="another-status"),
])
def test_an_unclear_answer_on_the_ticket_moves_no_state(stand, records, bad):
    record = _seed(records, ProjectState.WAITING)
    stand.always["open"] = bad
    loop = _Loop(stand, records)
    loop.run(3)
    assert loop.record == record
    assert loop.told == [NOT_LOOKED_AT]


def test_an_unknown_start_of_a_closed_ticket_frees_the_project(
        stand, records):
    stand.says(7, "alice", 1)
    stand.closed.add(7)
    _seed(records, ProjectState.WORKING)
    loop = _Loop(stand, records)
    loop.run()
    assert loop.record.state is ProjectState.FREE
    assert stand.of("launch") == []


def test_a_name_without_the_at_lists_a_ticket_and_starts_nothing(
        stand, records):
    stand.says(7, "alice", 1, f"what does {LOGIN} do?")
    loop = _Loop(stand, records)
    loop.run()
    assert stand.values("view") == [7]
    assert stand.of("launch") == []
    assert stand.of("reaction") == []
    assert loop.record == FREE_PROJECT
    assert loop.told == []


# ---------------------------------------------------------------------------
# Who may write
# ---------------------------------------------------------------------------


def test_a_strangers_mention_starts_nothing_and_is_not_taken(stand, records):
    stand.says(7, "mallory", 1)
    loop = _Loop(stand, records)
    loop.run(2)
    assert stand.of("launch") == []
    assert stand.of("reaction") == []
    assert loop.record == FREE_PROJECT


def test_a_strangers_mentions_move_neither_the_choice_nor_the_moment(
        stand, records):
    stand.says(7, "mallory", 1)
    stand.says(7, "alice", 5)
    stand.says(7, "mallory", 9)
    stand.says(8, "alice", 3)
    loop = _Loop(stand, records)
    loop.run()
    assert loop.record.ticket == 8

    stand.word = "SUCCESS"
    loop.run()
    stand.word = "RUNNING"
    loop.run()
    assert loop.record.ticket == 7
    assert loop.record.taken[7] == at(5)
    assert stand.values("reaction") == ["I_8", "C_7_1"]


def test_a_writer_github_does_not_know_fails_no_look(stand, records):
    stand.says(7, "ghost", 1)
    loop = _Loop(stand, records)
    loop.run(3)
    assert loop.told == []
    assert stand.of("launch") == []


@pytest.mark.parametrize("bad", [
    pytest.param(answered(b'{"message":"Not Found","status":"404"}',
                          status=1), id="a-404-that-says-another-thing"),
    pytest.param(answered(b'{"message":"ghost is not a user","status":404}',
                          status=1), id="a-status-that-is-no-string"),
    pytest.param(answered(b"", status=1), id="status-1-with-no-answer"),
    pytest.param(answered(b"write\n", status=1), id="status-1-with-a-word"),
    pytest.param(answered(b""), id="no-word"),
    pytest.param(answered(b"admin write\n"), id="two-words"),
])
def test_a_bad_answer_on_the_right_to_write_is_a_failed_look(
        stand, records, bad):
    stand.says(7, "alice", 1)
    stand.always["permission"] = bad
    loop = _Loop(stand, records)
    loop.run(3)
    assert loop.told == [NOT_LOOKED_AT]
    assert stand.of("launch") == []


def test_each_writer_is_asked_about_once_in_a_look(stand, records):
    for number in (7, 8):
        stand.says(number, "alice", 1)
        stand.says(number, "mallory", 2)
        stand.says(number, "alice", 3)
        stand.says(number, "mallory", 4)
    _Loop(stand, records).run()
    assert sorted(stand.values("permission")) == ["alice", "mallory"]


def test_an_apps_text_is_not_asked_about_and_fails_nothing(stand, records):
    stand.says(6, "app/dependabot", 1)
    stand.says(7, "alice", 2)
    loop = _Loop(stand, records)
    loop.run()
    assert stand.values("permission") == ["alice"]
    assert loop.record.ticket == 7
    assert loop.told == []


# ---------------------------------------------------------------------------
# The reaction
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("start", [
    pytest.param(None, id="taken"),
    pytest.param(answered(status=3), id="trees-held"),
    pytest.param(answered(status=1), id="another-status"),
    pytest.param(TimeoutError("timed out after 30 seconds"), id="cut"),
])
def test_every_mention_taken_is_reacted_to_whatever_the_start_answers(
        stand, records, start):
    stand.says(7, "alice", 1)
    stand.says(7, "bob", 2)
    stand.says(8, "alice", 3)
    stand.next["launch"] = [start]
    _Loop(stand, records).run()
    assert stand.values("reaction") == ["I_7", "C_7_1"]
    assert stand.made[-3].kind == "launch"


@pytest.mark.parametrize("failure", [
    pytest.param(answered(status=1, errors=b"forbidden"), id="status"),
    pytest.param(TimeoutError("timed out after 30 seconds"), id="error"),
])
def test_a_reaction_that_fails_is_logged_and_counts_nothing(
        stand, records, failure, capsys):
    stand.says(7, "alice", 1)
    stand.says(7, "bob", 2)
    stand.next["login"] = [NOT_SIGNED_IN] * 2
    stand.always["reaction"] = failure
    loop = _Loop(stand, records)
    loop.run(3)
    assert stand.values("reaction") == ["I_7", "C_7_1"]
    assert loop.told == []
    assert "the reaction on #7" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# The record
# ---------------------------------------------------------------------------


def test_a_record_of_a_wrong_form_fails_the_look_and_stays(stand, records):
    path = record_path(records, CHECKOUT)
    path.parent.mkdir()
    path.write_bytes(b'{"state": "free"}')
    loop = _Loop(stand, records)
    loop.run(3)
    assert stand.made == []
    assert path.read_bytes() == b'{"state": "free"}'
    assert loop.told == [NOT_LOOKED_AT]


def test_a_record_that_cannot_be_written_starts_nothing(
        stand, records, monkeypatch):
    def refused(directory, checkout, record) -> None:
        raise OSError("the disk is full")

    monkeypatch.setattr(tickets_module, "write_record", refused)
    stand.says(7, "alice", 1)
    loop = _Loop(stand, records)
    loop.run(3)
    assert stand.of("launch") == []
    assert stand.of("reaction") == []
    assert loop.told == [NOT_LOOKED_AT]


# ---------------------------------------------------------------------------
# The calls
# ---------------------------------------------------------------------------


def test_each_call_carries_its_values(stand, records):
    parent = {name: "of the parent" for name in PARENT_SESSION_NAMES}
    parent["PATH"] = "/usr/bin"
    stand.says(7, "alice", 1)
    stand.next["launch"] = [answered(status=1)]
    loop = _Loop(stand, records, parent_environment=parent)
    loop.run(2)
    start = loop.record.start
    launch = [
        "orchestrator-launch", "run", "ticket", str(CHECKOUT),
        "--invocation-id", start, "--from-start",
        "--arg", f"roadmap={ROADMAP}", "--arg", "target=issue-7"]
    assert [made.argv for made in stand.made] == [
        ["gh", "api", "graphql", "-f", f"query={NAME_QUERY}",
         "--jq", NAME_FILTER],
        ["gh", "issue", "list", "--search", f'"{LOGIN}"', "--state", "open",
         "--limit", "1000", "--json", "number"],
        ["gh", "issue", "view", "7", "--json", VIEW_FIELDS],
        ["gh", "api", "repos/{owner}/{repo}/collaborators/alice/permission",
         "--jq", ".permission"],
        launch,
        ["gh", "api", "graphql", "-f", "subject=I_7",
         "-f", f"query={REACTION_MUTATION}"],
        ["orchestrator-launch", "status", start],
        ["gh", "api", "graphql", "-F", "owner={owner}", "-F", "name={repo}",
         "-F", "number=7", "-f", f"query={STATE_QUERY}"],
        launch,
    ]
    for made in stand.made:
        assert (made.cwd, made.bound) == (CHECKOUT, 30)
        expected = {"PATH": "/usr/bin"}
        if made.argv[0] == "gh":
            expected["GH_PROMPT_DISABLED"] = "1"
        assert made.environment == expected


def test_a_notice_beside_good_answers_changes_nothing(stand, records):
    stand.says(7, "alice", 1)
    stand.notice = b"a new release of gh"
    loop = _Loop(stand, records)
    loop.run(2)
    assert len(stand.of("launch")) == 1
    assert loop.record.state is ProjectState.WORKING
    assert loop.told == []


@pytest.mark.parametrize(("kind", "bad"), [
    pytest.param("login", answered(b"[]"), id="login-a-list"),
    pytest.param("login", answered(b""), id="login-empty"),
    pytest.param("login", answered(b"one\ntwo\n"), id="login-two-lines"),
    pytest.param("login", answered(b"sakshi\n", status=1),
                 id="login-non-zero-status"),
    pytest.param("login", answered(b"sakshi[bot]\n"),
                 id="login-still-with-bot"),
    pytest.param("list", answered(b"no tickets"), id="list-no-json"),
    pytest.param("list", answered(b'{"number": 7}'), id="list-an-object"),
    pytest.param("list", answered(b"[7]"), id="list-entry-no-object"),
    pytest.param("list", answered(b"[{}]"), id="list-missing-key"),
    pytest.param("list", answered(b'[{"number": true}]'), id="list-true"),
    pytest.param("list", answered(b'[{"number": 7.0}]'), id="list-float"),
    pytest.param("list", answered(b'[{"number": "7"}]'), id="list-string"),
    pytest.param("list", answered(b'[{"number": 7}, {"number": "8"}]'),
                 id="list-one-bad-entry-among-good"),
    pytest.param("list", answered(b'[{"number": 7}]', status=1),
                 id="list-non-zero-status"),
    pytest.param("view", answered(b"{}"), id="texts-not-in-form"),
])
def test_a_bad_answer_is_a_failed_look_that_starts_nothing(
        stand, records, kind, bad):
    stand.says(7, "alice", 1)
    stand.always[kind] = bad
    loop = _Loop(stand, records)
    loop.run(3)
    assert stand.of("launch") == []
    assert loop.told == [NOT_LOOKED_AT]
    assert loop.record == FREE_PROJECT


@pytest.mark.parametrize("bad", [
    pytest.param(answered(b""), id="empty"),
    pytest.param(answered(b"RUNNING"), id="no-newline"),
    pytest.param(answered(b"running\n"), id="another-case"),
    pytest.param(answered(b"RUNNING\nFAIL\n"), id="two-words"),
    pytest.param(answered(b"SUCCESS\n", status=1), id="non-zero-status"),
])
def test_a_bad_word_is_a_failed_look_that_moves_nothing(stand, records, bad):
    record = _seed(records, ProjectState.WORKING)
    stand.always["status"] = bad
    loop = _Loop(stand, records)
    loop.run(3)
    assert loop.record == record
    assert loop.told == [NOT_LOOKED_AT]
    assert stand.of("launch") == []


def test_his_login_is_asked_once_and_again_after_a_failed_look(
        stand, records):
    loop = _Loop(stand, records)
    loop.run(3)
    assert len(stand.of("login")) == 1
    stand.next["list"] = [NOT_SIGNED_IN]
    loop.run()
    assert len(stand.of("login")) == 1
    loop.run(2)
    assert len(stand.of("login")) == 2


# ---------------------------------------------------------------------------
# What counts
# ---------------------------------------------------------------------------


def test_held_trees_are_a_look_that_went_right_and_say_nothing(
        stand, records, capsys):
    stand.says(7, "alice", 1)
    stand.next["login"] = [NOT_SIGNED_IN] * 2
    stand.always["launch"] = answered(status=3, errors=b"the trees are held")
    loop = _Loop(stand, records)
    loop.run(5)
    assert len(stand.of("launch")) == 3
    assert loop.told == []
    # The first failed look and the move, and nothing of the held trees.
    assert capsys.readouterr().err.count("\n") == 2


@pytest.mark.parametrize("refusal", [
    pytest.param(answered(status=1, errors=b"no such scenario"),
                 id="another-status"),
    pytest.param(TimeoutError("timed out after 30 seconds"), id="cut"),
    pytest.param(FileNotFoundError("orchestrator-launch"), id="not-found"),
])
def test_a_refused_start_is_tried_again_by_its_id_and_told_at_the_third(
        stand, records, refusal):
    stand.says(7, "alice", 1)
    stand.next["launch"] = [refusal] * 3
    loop = _Loop(stand, records)
    loop.run(2)
    assert loop.told == []
    loop.run()
    assert loop.told == [NOT_STARTED]
    loop.run(2)
    assert loop.told == [NOT_STARTED]
    assert len(stand.of("launch")) == 4
    assert len(set(stand.values("launch"))) == 1


@pytest.mark.parametrize(("replaced", "told"), [
    pytest.param({"login": [NOT_SIGNED_IN], "launch": [answered(status=1)] * 2},
                 NOT_STARTED, id="third-a-refused-start"),
    pytest.param({"launch": [answered(status=1)] * 2,
                  "status": [None, NOT_SIGNED_IN]},
                 NOT_LOOKED_AT, id="third-a-failed-look"),
])
def test_failed_looks_and_refused_starts_share_one_count(
        stand, records, replaced, told):
    stand.says(7, "alice", 1)
    stand.next.update(
        {kind: list(entries) for kind, entries in replaced.items()})
    loop = _Loop(stand, records)
    loop.run(3)
    assert loop.told == [told]


def test_the_report_comes_once_until_a_look_goes_right(stand, records):
    loop = _Loop(stand, records)
    stand.always["list"] = NOT_SIGNED_IN
    loop.run(4)
    assert loop.told == [NOT_LOOKED_AT]
    del stand.always["list"]
    loop.run()
    stand.always["list"] = NOT_SIGNED_IN
    loop.run(2)
    assert loop.told == [NOT_LOOKED_AT]
    loop.run()
    assert loop.told == [NOT_LOOKED_AT] * 2


def test_an_unforeseen_error_is_counted(stand, records):
    stand.says(7, "alice", 1)
    stand.next["login"] = [RuntimeError("of gh's call")] * 2
    stand.next["launch"] = [RuntimeError("of the launcher's call")]
    loop = _Loop(stand, records)
    loop.run(3)
    assert loop.told == [NOT_STARTED]


class _UnwritableLog:
    def write(self, text: str) -> None:
        raise OSError("the log cannot be written")

    def flush(self) -> None:
        raise OSError("the log cannot be written")


def test_a_log_that_cannot_be_written_changes_no_count(
        stand, records, monkeypatch):
    monkeypatch.setattr(sys, "stderr", _UnwritableLog())
    stand.says(7, "alice", 1)
    stand.next["login"] = [NOT_SIGNED_IN] * 2
    stand.next["status"] = [
        NOT_SIGNED_IN, NOT_SIGNED_IN, None, *[NOT_SIGNED_IN] * 3]
    loop = _Loop(stand, records)
    loop.run(8)
    assert loop.told == []
    loop.run()
    assert loop.told == [NOT_LOOKED_AT]
    assert len(stand.of("launch")) == 1


# ---------------------------------------------------------------------------
# The reports and the log
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("report", [
    "report_not_looked_at", "report_not_started", "report_stopped"])
def test_a_report_runs_off_the_loops_thread_and_one_that_raises_ends_nothing(
        stand, records, report, capsys):
    told_on: list[int] = []

    def raising(*arguments: object) -> None:
        told_on.append(threading.get_ident())
        raise OSError("no network")

    stand.says(7, "alice", 1)
    match report:
        case "report_not_looked_at":
            stand.always["list"] = NOT_SIGNED_IN
        case "report_not_started":
            stand.always["launch"] = answered(status=1)
        case "report_stopped":
            _seed(records, ProjectState.WORKING)
            stand.started.append(OLD_START)
            stand.word = "FAIL"
            stand.next["status"] = [NOT_SIGNED_IN] * 2
    loop = _Loop(stand, records, **{report: raising})
    loop.run(4)
    assert len(told_on) == 1
    assert told_on[0] != threading.get_ident()
    # An unsent report is no wrong look of its own.
    assert loop.told == []
    assert "no network" in capsys.readouterr().err


def test_the_log_has_the_words_of_the_first_and_the_told(
        stand, records, capsys):
    stand.says(7, "alice", 1)
    stand.next["login"] = [
        answered(status=1, errors=b"first words"),
        answered(status=1, errors=b"second words")]
    stand.next["launch"] = [answered(status=1, errors=b"third words")]
    _Loop(stand, records).run(3)
    log = capsys.readouterr().err
    assert "first words" in log
    assert "second words" not in log
    assert "third words" in log


def test_the_log_has_every_move_and_every_start_taken(stand, records, capsys):
    stand.says(7, "alice", 1)
    stand.next["launch"] = [
        answered(status=1),
        answered(b"run at /runs/abc\n", errors=b"a warning")]
    loop = _Loop(stand, records)
    loop.run()
    start = loop.record.start

    def line(*parts: str) -> None:
        log = capsys.readouterr().err
        [found] = [entry for entry in log.splitlines() if parts[0] in entry]
        for part in (*parts, str(CHECKOUT), "#7", start):
            assert part in found

    line("free -> working")
    loop.run()
    line("Ticket started", "run at /runs/abc", "a warning")
    stand.word = "ESCALATION"
    loop.run()
    line("working -> waiting")
    stand.closed.add(7)
    loop.run()
    line("waiting -> free")


@pytest.mark.parametrize(("kind", "state", "failure", "words"), [
    pytest.param(
        "view", None, TimeoutError("timed out after 30 seconds"),
        "gh issue view 7: timed out after 30 seconds", id="a-cut-call"),
    pytest.param(
        "list", None, NOT_SIGNED_IN,
        "gh issue list: ended with status 1: not signed in",
        id="a-status"),
    pytest.param(
        "login", None, NOT_SIGNED_IN,
        "his name: ended with status 1: not signed in", id="login"),
    pytest.param(
        "permission", None, NOT_SIGNED_IN,
        "the right to write of alice: ended with status 1: not signed in",
        id="permission"),
    pytest.param(
        "open", ProjectState.WAITING, NOT_SIGNED_IN,
        "whether #7 is open: ended with status 1: not signed in", id="open"),
    pytest.param(
        "status", ProjectState.WORKING, TimeoutError(),
        "orchestrator-launch status: TimeoutError", id="an-error-of-no-words"),
])
def test_the_log_names_the_call_that_failed(
        stand, records, kind, state, failure, words, capsys):
    stand.says(7, "alice", 1)
    if state is not None:
        _seed(records, state)
    stand.next[kind] = [failure]
    _Loop(stand, records).run()
    assert words in capsys.readouterr().err


# ---------------------------------------------------------------------------
# The loop
# ---------------------------------------------------------------------------


def test_sixty_seconds_lie_between_two_looks(stand, records):
    loop = _Loop(stand, records)
    loop.run(2)
    assert loop.slept == [60, 60]


@pytest.mark.parametrize("kind", ["login", "reaction"])
def test_a_cancel_during_a_call_ends_the_loop_and_tells_nobody(
        stand, records, kind):
    stand.says(7, "alice", 1)
    stand.says(7, "bob", 2)
    # Two failed looks first, so that a cancel taken for a third would be
    # told.
    stand.next["login"] = [NOT_SIGNED_IN] * 2
    if kind == "login":
        stand.next["login"].append(_HANG)
    else:
        stand.next["reaction"] = [_HANG]
    loop = _Loop(stand, records)

    async def scenario() -> None:
        loop._left = 3
        running = asyncio.create_task(loop.look.run())
        await stand.hanging.wait()
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running

    asyncio.run(scenario())
    assert stand.made[-1].kind == kind
    assert loop.told == []
    assert len(loop.slept) == 2
