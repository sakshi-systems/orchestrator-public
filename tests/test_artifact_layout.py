"""Tests for orchestrator.artifact_layout: the run's artifact names, held once."""

import pytest

from orchestrator import artifact_layout as layout
from orchestrator.artifact_layout import (
    IMPLEMENTER_ANSWER_SUFFIX,
    PLAN_REVIEW_SUFFIX,
    PLAN_REVIEWS_DIRNAME,
    PLAN_SUFFIX,
    PLANS_DIRNAME,
    REVIEW_SUFFIX,
    REVIEWS_DIRNAME,
    SIDECAR_SUFFIX,
    TEST_RUNS_DIRNAME,
    TEST_RUN_SUFFIX,
    ArtifactKind,
    artifact_dir,
    next_number,
    plan_groups,
    plan_name,
    plan_review_pattern,
    read_file_name,
    sidecar_path,
)

SEQ = "07"
SLUG = "fix-the-door"
STEM = "07-fix-the-door"


# ---------------------------------------------------------------------------
# --- the directory name of each artifact kind ---
# ---------------------------------------------------------------------------

def test_directory_names_are_pinned_by_value():
    assert PLANS_DIRNAME == "plans"
    assert PLAN_REVIEWS_DIRNAME == "plan-reviews"
    assert REVIEWS_DIRNAME == "reviews"
    assert TEST_RUNS_DIRNAME == "test-runs"
    assert layout.DISPOSITIONS_DIRNAME == "dispositions"


def test_suffix_templates_are_pinned_by_value():
    assert PLAN_SUFFIX == ".md"
    assert SIDECAR_SUFFIX == ".json"
    assert PLAN_REVIEW_SUFFIX == "-plan-review-{n}.md"
    assert IMPLEMENTER_ANSWER_SUFFIX == "-implementer-{n}.md"
    assert REVIEW_SUFFIX == "-review-{n}.md"
    assert TEST_RUN_SUFFIX == "-test-{n}.txt"


def test_artifact_kind_values_are_pinned():
    assert [kind.value for kind in ArtifactKind] == [
        "plan",
        "sidecar",
        "plan_review",
        "implementer_answer",
        "review",
        "test_run",
    ]


# ---------------------------------------------------------------------------
# --- the builders of a task's file names ---
# ---------------------------------------------------------------------------

def test_plan_name_is_pinned_by_value():
    assert plan_name(SEQ, SLUG) == f"{STEM}.md"


def test_sidecar_path_replaces_only_the_last_suffix(tmp_path):
    # A slug may carry a dot; the record still sits beside the plan it names.
    plan_path = tmp_path / "07-fix-1.2.md"
    assert sidecar_path(plan_path) == tmp_path / "07-fix-1.2.json"


def test_artifact_dir_carries_the_segment_below_the_kind(tmp_path):
    assert artifact_dir(tmp_path, PLANS_DIRNAME, "john-doe") == tmp_path / ".ai-factory" / "plans" / "john-doe"


# ---------------------------------------------------------------------------
# --- the patterns that list a task's files of each kind ---
# ---------------------------------------------------------------------------

def test_the_patterns_list_exactly_the_task_s_files(tmp_path):
    (tmp_path / f"{STEM}-plan-review-1.md").touch()
    (tmp_path / f"{STEM}-plan-review-2.md").touch()
    (tmp_path / "08-other-task-plan-review-9.md").touch()
    found = sorted(p.name for p in tmp_path.glob(plan_review_pattern(SEQ, SLUG)))
    assert found == [f"{STEM}-plan-review-1.md", f"{STEM}-plan-review-2.md"]


# ---------------------------------------------------------------------------
# --- the plans directory's groups ---
# ---------------------------------------------------------------------------

def test_plan_groups_take_every_numbered_pair_of_the_slug(tmp_path):
    (tmp_path / "01-neo-slug.md").touch()
    (tmp_path / "01-neo-slug.json").touch()
    (tmp_path / "02-neo-slug.md").touch()
    assert plan_groups(tmp_path, "neo-slug") == {
        "01-neo-slug": tmp_path / "01-neo-slug.md",
        "02-neo-slug": tmp_path / "02-neo-slug.md",
    }


# ---------------------------------------------------------------------------
# next_number: max-based numbering over well-formed files
# ---------------------------------------------------------------------------


def test_next_number_empty_directory_returns_one(tmp_path):
    """Should return 1 when the directory is empty (the `if not existing: return 1` branch)."""
    assert next_number(tmp_path) == 1


def test_next_number_gap_returns_one_past_highest(tmp_path):
    """Should return one past the highest number, not the count, when files exist with a gap
    (pinning max+1 vs. a naive count+1 that would return 4)."""
    (tmp_path / "01-a.md").write_text("")
    (tmp_path / "02-b.md").write_text("")
    (tmp_path / "05-c.md").write_text("")
    assert next_number(tmp_path) == 6


# ---------------------------------------------------------------------------
# next_number: double-digit rollover and the lexicographic-sort boundary
# ---------------------------------------------------------------------------


def test_next_number_mixed_width_resolves_numerically(tmp_path):
    """Should resolve a mixed-width set by numeric value, not string order: "9-a.md" and
    "10-b.md" yield max(9, 10) + 1 == 11, regardless of how the stems would sort as strings."""
    (tmp_path / "9-a.md").write_text("")
    (tmp_path / "10-b.md").write_text("")
    assert next_number(tmp_path) == 11


@pytest.mark.parametrize("suffix", [".md", ".json"])
def test_next_number_reserves_both_extensions_and_ignores_temporary_files(tmp_path, suffix):
    (tmp_path / f"9-closed{suffix}").write_text('{"step":"done"}')
    (tmp_path / "10-pending.json.tmp").write_text("temporary")
    (tmp_path / "20-pending.md.tmp").write_text("temporary")
    assert next_number(tmp_path) == 10


# ---------------------------------------------------------------------------
# --- the reading of a file name back into its kind and round ---
# ---------------------------------------------------------------------------

def test_every_written_name_reads_back_into_its_kind_and_round():
    assert read_file_name(f"{STEM}.md") == (ArtifactKind.PLAN, None)
    assert read_file_name(f"{STEM}.json") == (ArtifactKind.SIDECAR, None)
    assert read_file_name(f"{STEM}-plan-review-3.md") == (ArtifactKind.PLAN_REVIEW, 3)
    assert read_file_name(f"{STEM}-implementer-2.md") == (ArtifactKind.IMPLEMENTER_ANSWER, 2)
    assert read_file_name(f"{STEM}-review-4.md") == (ArtifactKind.REVIEW, 4)
    assert read_file_name(f"{STEM}-test-5.txt") == (ArtifactKind.TEST_RUN, 5)


def test_a_plan_review_never_reads_as_the_review_of_a_slug_ending_in_plan():
    # The name carries both infixes; the plan review is read first.
    name = f"{STEM}-plan-review-3.md"
    assert read_file_name(name) == (ArtifactKind.PLAN_REVIEW, 3)


def test_a_name_without_a_numbered_stem_reads_as_none():
    assert read_file_name("notes.md") is None
    assert read_file_name("notes.json") is None
    assert read_file_name("neo-slug.md") is None
    assert read_file_name("review-2.md") is None
