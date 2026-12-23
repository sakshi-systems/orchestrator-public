"""A review request's validated form and the refusals a sender branches
on."""

import pytest

from orchestrator.reviews import (
    ReviewAnswer,
    ReviewRefusal,
    ReviewRefused,
    ReviewRequest,
    parse_review_request,
    same_repository,
)

COMMIT = "abcdef0123456789abcdef0123456789abcdef12"


def _fields(**overrides: object) -> dict[str, object]:
    fields: dict[str, object] = {
        "repository": "owner/name",
        "number": 1,
        "head_commit": COMMIT,
        "head_repository": "owner/name",
    }
    fields.update(overrides)
    return fields


REFUSAL_VALUES = [
    (ReviewRefusal.INVALID_REQUEST, "invalid-request"),
    (ReviewRefusal.STOPPING, "stopping"),
]


@pytest.mark.parametrize(("member", "value"), REFUSAL_VALUES)
def test_refusal_value(member: ReviewRefusal, value: str) -> None:
    assert member.value == value
    assert str(member) == value
    # A sender branches on the raw string.
    assert member == value


def test_refused_carries_refusal_and_detail() -> None:
    error = ReviewRefused(ReviewRefusal.ROLES_INCOMPLETE,
                          "the settings name no musafir")
    assert error.refusal is ReviewRefusal.ROLES_INCOMPLETE
    assert error.detail == "the settings name no musafir"
    assert str(error) == "roles-incomplete: the settings name no musafir"


def test_the_answer_with_a_refusal_is_not_accepted() -> None:
    answer = ReviewAnswer(refusal=ReviewRefusal.REPOSITORY_NOT_REVIEWED)
    assert answer.refusal is ReviewRefusal.REPOSITORY_NOT_REVIEWED
    assert answer.accepted is False


def test_same_repository_folds_case() -> None:
    assert same_repository("Sakshi-Systems/Orchestrator",
                           "sakshi-systems/orchestrator") is True
    assert same_repository("sakshi-systems/orchestrator",
                           "sakshi-systems/other") is False


ACCEPTED = [
    ("sakshi-systems/orchestrator", 1, COMMIT, "sakshi-systems/orchestrator"),
    ("Owner/Name", 2147483647, COMMIT, "OWNER/name"),
]


@pytest.mark.parametrize(
    ("repository", "number", "head_commit", "head_repository"), ACCEPTED
)
def test_parse_reads_the_form_as_sent(
    repository: str,
    number: int,
    head_commit: str,
    head_repository: str,
) -> None:
    request = parse_review_request(
        _fields(repository=repository, number=number,
                head_commit=head_commit, head_repository=head_repository)
    )
    assert request == ReviewRequest(
        repository=repository,
        number=number,
        head_commit=head_commit,
        head_repository=head_repository,
    )
