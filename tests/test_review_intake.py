"""The review intake: what it refuses, what it records once per head
commit, and what it hands on."""

from pathlib import Path

from orchestrator.review_intake import (
    AcceptedReview,
    ReviewIntake,
    ReviewRecord,
    ReviewState,
)
from orchestrator.reviews import ReviewAnswer, ReviewRefusal, ReviewRequest
from orchestrator.sakshi_settings import (
    ReviewedRepository,
    ReviewTeam,
    RoleSettings,
    SakshiSettings,
)

COMMIT = "abcdef0123456789abcdef0123456789abcdef12"
OTHER_COMMIT = "0123456789abcdef0123456789abcdef01234567"

def _role() -> RoleSettings:
    return RoleSettings(seed=Path("/srv/seeds/architect"),
                        user="review_arch", model="claude-3",
                        effort="high", head="01")


def _team(*, roles: bool = True, musafir: bool = True) -> ReviewTeam:
    return ReviewTeam(
        memory=Path("/srv/memory/name"),
        deadline_seconds=30,
        roles={"architect": _role()} if roles else {},
        musafir=_role() if musafir else None,
    )


def _settings(key: str = "owner/name",
              team: ReviewTeam | None = None) -> SakshiSettings:
    return SakshiSettings(
        workspace_root=Path("/srv/sakshi"),
        repositories={key: ReviewedRepository(
            checkout=Path("/srv/checkouts/name"),
            team=team if team is not None else _team())},
    )


def _request(**overrides: object) -> ReviewRequest:
    fields: dict[str, object] = dict(repository="owner/name", number=1,
                                     head_commit=COMMIT,
                                     head_repository="owner/name")
    fields.update(overrides)
    return ReviewRequest(**fields)


def _record_file(tmp_path: Path, commit: str = COMMIT,
                 number: int = 1) -> Path:
    return (tmp_path / "reviews" / "owner" / "name" / str(number)
            / f"{commit}.json")


def _refused(tmp_path: Path, settings: SakshiSettings, request: ReviewRequest,
             refusal: ReviewRefusal) -> None:
    calls: list[AcceptedReview] = []
    intake = ReviewIntake(settings, tmp_path, calls.append)
    answer = intake.admit(request)
    assert answer == ReviewAnswer(refusal=refusal)
    assert calls == []
    assert not (tmp_path / "reviews").exists()


def test_an_unreviewed_repository_refuses(tmp_path: Path) -> None:
    _refused(tmp_path, _settings(), _request(repository="other/repo"),
             ReviewRefusal.REPOSITORY_NOT_REVIEWED)


def test_a_head_from_another_repository_refuses(tmp_path: Path) -> None:
    _refused(tmp_path, _settings(), _request(head_repository="other/fork"),
             ReviewRefusal.HEAD_FROM_ANOTHER_REPOSITORY)


def test_an_accepted_review_is_handed_on(tmp_path: Path) -> None:
    calls: list[AcceptedReview] = []
    intake = ReviewIntake(_settings(), tmp_path, calls.append)
    answer = intake.admit(_request())
    assert answer == ReviewAnswer(refusal=None)
    assert answer.accepted is True
    assert len(calls) == 1
    assert calls[0].request == _request()
    assert calls[0].team == _team()
    assert calls[0].checkout == Path("/srv/checkouts/name")


def test_a_repository_spelled_in_another_case_is_found(
        tmp_path: Path) -> None:
    calls: list[AcceptedReview] = []
    intake = ReviewIntake(_settings(key="Owner/Name"), tmp_path, calls.append)
    answer = intake.admit(_request())
    assert answer.accepted is True
    assert len(calls) == 1


def test_a_second_request_for_one_commit_raises_nothing_again(
        tmp_path: Path) -> None:
    calls: list[AcceptedReview] = []
    intake = ReviewIntake(_settings(), tmp_path, calls.append)
    assert intake.admit(_request()).accepted is True
    assert intake.admit(_request()).accepted is True
    assert len(calls) == 1


def test_another_commit_and_another_number_are_raised_again(
        tmp_path: Path) -> None:
    calls: list[AcceptedReview] = []
    intake = ReviewIntake(_settings(), tmp_path, calls.append)
    intake.admit(_request())
    intake.admit(_request(head_commit=OTHER_COMMIT))
    intake.admit(_request(number=2))
    assert len(calls) == 3
    files = sorted(path.name for path in
                   (tmp_path / "reviews" / "owner" / "name").rglob("*.json"))
    assert files == [f"{OTHER_COMMIT}.json", f"{COMMIT}.json",
                     f"{COMMIT}.json"]


def test_a_corrupt_record_still_claims_the_commit(tmp_path: Path) -> None:
    calls: list[AcceptedReview] = []
    intake = ReviewIntake(_settings(), tmp_path, calls.append)
    intake.admit(_request())
    _record_file(tmp_path).write_text("{corrupt")
    assert intake.record_of(_request()) is None
    assert intake.admit(_request()).accepted is True
    assert len(calls) == 1


def test_an_update_for_another_number_replaces_only_it(
        tmp_path: Path) -> None:
    calls: list[AcceptedReview] = []
    intake = ReviewIntake(_settings(), tmp_path, calls.append)
    intake.admit(_request(number=1))
    intake.admit(_request(number=2))
    replacement = ReviewRecord(state=ReviewState.FINISHED)
    intake.update(_request(number=2), replacement)
    assert intake.record_of(_request(number=2)) == replacement
    assert intake.record_of(_request(number=1)) == ReviewRecord(
        state=ReviewState.ACCEPTED)


def test_record_of_after_admit_and_update(tmp_path: Path) -> None:
    calls: list[AcceptedReview] = []
    intake = ReviewIntake(_settings(), tmp_path, calls.append)
    intake.admit(_request())
    assert intake.record_of(_request()) == ReviewRecord(
        state=ReviewState.ACCEPTED)
    replacement = ReviewRecord(state=ReviewState.RUNNING,
                               roles={"architect": "session-1"},
                               musafir="session-2")
    intake.update(_request(), replacement)
    assert intake.record_of(_request()) == replacement
    directory = _record_file(tmp_path).parent
    assert sorted(path.name for path in directory.iterdir()) == [
        f"{COMMIT}.json"]


def test_stopping_answers_before_each_other_refusal(tmp_path: Path) -> None:
    cases = [
        (_settings(), _request(repository="other/repo")),
        (_settings(), _request(head_repository="other/fork")),
        (_settings(team=_team(roles=False)), _request()),
    ]
    for index, (settings, asked) in enumerate(cases):
        calls: list[AcceptedReview] = []
        intake = ReviewIntake(settings, tmp_path / f"case{index}",
                              calls.append)
        intake.stop()
        answer = intake.admit(asked)
        assert answer.refusal is ReviewRefusal.STOPPING
        assert calls == []
        assert not (tmp_path / f"case{index}" / "reviews").exists()
    calls = []
    intake = ReviewIntake(_settings(), tmp_path / "recorded", calls.append)
    intake.admit(_request())
    intake.stop()
    assert intake.admit(_request()).refusal is ReviewRefusal.STOPPING
    assert len(calls) == 1
    assert (_record_file(tmp_path / "recorded")).is_file()
