"""The reading of a review's `## Deferred observations` section: each entry
with its target, its text and the disposition its markers give, and the
joining of one task's entries over the files that carry them."""

from __future__ import annotations

import hashlib

from orchestrator.observations import (
    Disposition,
    collect_entries,
    entry_id,
    read_entries,
)


def _review(section: str) -> str:
    """A review whose only content is the section as given."""
    return f"## Review\n\nSound.\n\n{section}"


def test_a_multi_line_entry_keeps_its_continuation_lines():
    text = _review(
        "## Deferred observations\n"
        "\n"
        "- Affects: Phase 2 — The doorway's width is a later phase's own concern.\n"
        "  The frame constant names it in one place.\n"
    )
    assert read_entries(text) == [
        ("Phase 2", "The doorway's width is a later phase's own concern.\n  The frame constant names it in one place.", None),
    ]


def test_each_live_marker_reads_as_its_disposition():
    rows = [
        ("[fixed]", Disposition("fixed", None)),
        ("[routed → .ai-factory/specs/trickster77777/0290-orchestrator-dispose-and-the-closure-deposit.md]",
         Disposition("routed", {"spec": ".ai-factory/specs/trickster77777/0290-orchestrator-dispose-and-the-closure-deposit.md"})),
        ("[routed → .ai-factory/roadmaps/trickster77777.md § Phase 7]",
         Disposition("routed", {"roadmap": ".ai-factory/roadmaps/trickster77777.md", "phase": 7})),
        ("[dismissed]", Disposition("dismissed", None)),
    ]
    for marker, disposition in rows:
        text = _review(f"## Deferred observations\n\n- Affects: unknown — A remark someone disposed of. {marker}\n")
        assert read_entries(text) == [("unknown", "A remark someone disposed of.", disposition)], marker


def test_two_files_carrying_an_identical_entry_are_one_entry():
    first = _review("## Deferred observations\n\n- Affects: unknown — The same remark, word for word.\n")
    second = _review("## Deferred observations\n\n- Affects: unknown — The same remark, word for word. [dismissed]\n")
    listed = collect_entries("dana", "01-1-1-alpha", [("plan-review", 2, first), ("review", 1, second)])
    assert len(listed) == 1
    assert listed[0]["affects"] == "unknown"
    assert listed[0]["text"] == "The same remark, word for word."
    assert listed[0]["sources"] == [
        {"step": "plan-review", "round": 2},
        {"step": "review", "round": 1},
    ]
    assert listed[0]["disposition"] == {"kind": "dismissed"}


def test_markers_accumulate_and_the_latest_gives_the_disposition():
    text = _review(
        "## Deferred observations\n"
        "\n"
        "- Affects: unknown — A remark handled twice. [fixed] [routed → .ai-factory/ROADMAP.md § Phase 3]\n"
    )
    assert read_entries(text) == [
        ("unknown", "A remark handled twice.", Disposition("routed", {"roadmap": ".ai-factory/ROADMAP.md", "phase": 3})),
    ]


def test_a_section_is_closed_by_the_answer_s_closing_signal():
    for signal in ("REVIEW_PASS", "PLAN_REVIEW_PASS", "ESCALATION"):
        text = _review(
            "## Deferred observations\n"
            "\n"
            "- Affects: unknown — The remark the reviewer deferred.\n"
            "\n"
            f"{signal}\n"
            "\n"
            "- Affects: unknown — A line after the answer closed, not an entry.\n"
        )
        assert read_entries(text) == [("unknown", "The remark the reviewer deferred.", None)], signal


def test_entry_id_is_the_digest_of_segment_stem_affects_and_text():
    expected = hashlib.sha256(
        "\0".join(("named", "01-7-1-eta", "unknown", "A remark.")).encode("utf-8")
    ).hexdigest()
    assert entry_id("named", "01-7-1-eta", "unknown", "A remark.") == expected
    assert entry_id("dana", "01-7-1-eta", "unknown", "A remark.") != expected
    assert entry_id("named", "02-1-2-beta", "unknown", "A remark.") != expected
    assert entry_id("named", "01-7-1-eta", "Phase 2", "A remark.") != expected
    assert entry_id("named", "01-7-1-eta", "unknown", "A remark, reworded.") != expected


def test_collect_entries_takes_the_latest_round_s_marker():
    unmarked = _review("## Deferred observations\n\n- Affects: unknown — A remark twice.\n")
    fixed = _review("## Deferred observations\n\n- Affects: unknown — A remark twice. [fixed]\n")
    dismissed = _review("## Deferred observations\n\n- Affects: unknown — A remark twice. [dismissed]\n")
    listed = collect_entries(
        "dana", "01-1-1-alpha", [("review", 1, fixed), ("review", 2, unmarked), ("review", 3, dismissed)],
    )
    assert len(listed) == 1
    assert listed[0]["disposition"] == {"kind": "dismissed"}
