"""The one order over places: indexes and passes compare as numbers, an
outcome's word stands after every step at its depth, a place stands before what
is under it, and a step's segment is made and read back."""

from __future__ import annotations

import pytest

from orchestrator.places import is_outcome, place_key, segment, segment_value


def test_an_index_compares_by_its_number_and_not_as_text():
    assert place_key(("2-y",)) < place_key(("10-x",))


def test_a_pass_compares_by_its_number_and_not_as_text():
    assert place_key(("0-cycle", "2", "0-a")) < place_key(("0-cycle", "10", "0-a"))


def test_a_called_scenarios_steps_stand_before_the_calling_steps_branch():
    places = [("2-z",), ("1-task", "failed", "0-y"), ("1-task", "10-x"), ("1-task", "3-x")]

    assert sorted(places, key=place_key) == [
        ("1-task", "3-x"), ("1-task", "10-x"), ("1-task", "failed", "0-y"), ("2-z",),
    ]


def test_two_outcomes_of_one_step_sort_the_same_whichever_is_given_first():
    done, failed = ("1-task", "done", "0-y"), ("1-task", "failed", "0-y")

    assert sorted([done, failed], key=place_key) == [done, failed]
    assert sorted([failed, done], key=place_key) == [done, failed]


def test_a_place_stands_before_what_is_under_it_and_that_before_its_next_sibling():
    places = [("2-z",), ("1-task", "failed", "0-y"), ("1-task",), ("1-task", "0-x")]

    assert sorted(places, key=place_key) == [
        ("1-task",), ("1-task", "0-x"), ("1-task", "failed", "0-y"), ("2-z",),
    ]


@pytest.mark.parametrize("word", ["ESCALATION", "no-task", "done"])
def test_an_outcomes_word_is_told_as_an_outcome(word):
    assert is_outcome(word)


@pytest.mark.parametrize("part", ["3", "1-plan-reviewer"])
def test_a_pass_and_a_steps_segment_are_no_outcome(part):
    assert not is_outcome(part)


def test_a_steps_segment_is_made_and_read_back():
    made = segment(1, "plan-reviewer")

    assert made == "1-plan-reviewer"
    assert segment_value(made) == "plan-reviewer"
    assert not is_outcome(made)
