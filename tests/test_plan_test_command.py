"""The reading of a plan's `## Test Command`, and the pass line of the artifact
the script engine's test run writes."""

import pytest

from orchestrator.agents import TestRunner
from orchestrator.plan_test_command import extract_test_command
from orchestrator.protocol import TEST_PASS


def test_extract_test_command_backtick_wrapped(tmp_path):
    """Should return the command without backticks when the command line is wrapped in single backticks."""
    p = tmp_path / "plan.md"
    p.write_text("## Test Command\n`uv run pytest tests/ -v`")
    assert extract_test_command(p) == "uv run pytest tests/ -v"


def test_extract_test_command_no_heading(tmp_path):
    """Should return None when the plan has no Test Command heading."""
    p = tmp_path / "plan.md"
    p.write_text("# Some Plan\n## Other Section\nrun this")
    assert extract_test_command(p) is None


@pytest.mark.parametrize(("plan_text", "passed"), [
    ("## Test Command\n`true`\n", True),
    ("## Test Command\n`false`\n", False),
    ("# Some Plan\n", False),
], ids=["passing", "failing", "no-command"])
def test_the_artifact_ends_in_the_pass_line_only_where_the_command_passed(tmp_path, plan_text, passed):
    plan = tmp_path / "plan.md"
    plan.write_text(plan_text)
    out = tmp_path / "test-runs" / "run.txt"

    result = TestRunner(tmp_path).verify(plan, out, None, None, ())

    assert result is passed
    text = out.read_text(encoding="utf-8")
    lines = text.splitlines()
    assert lines.count(TEST_PASS) == (1 if passed else 0)
    if passed:
        assert lines[-1] == TEST_PASS
    if "## Test Command" not in plan_text:
        assert text == "ERROR: No '## Test Command' section found in plan.\n"
