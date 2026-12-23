"""Unit tests for the user-slug derivation: the family's rule, pinned by value —
a wrong derivation would name another file with no signal."""

import subprocess

import pytest

from orchestrator import user_slug as user_slug_module
from orchestrator.user_slug import user_slug


def _identity(monkeypatch, email=None, name=None):
    """Patch the git config reads with one run_git_sync stand-in answering
    user.email and user.name as git would (exit 1 for a key that is not set)."""
    def _config(arguments, *, cwd, timeout=None):
        key = arguments[-1]
        value = email if key == "user.email" else name if key == "user.name" else None
        if value is None:
            return subprocess.CompletedProcess(["git", *arguments], 1, "", "")
        return subprocess.CompletedProcess(["git", *arguments], 0, value, "")

    monkeypatch.setattr(user_slug_module, "run_git_sync", _config)


@pytest.mark.parametrize(
    ("email", "name", "expected"),
    [
        # Upper case in the local part is lowered; the domain never enters the slug.
        ("John.Doe@Example.COM", None, "john-doe"),
        # Runs of separators collapse to one `-`.
        ("john...doe__x@example.com", None, "john-doe-x"),
        # Leading and trailing separators are stripped.
        ("._john.doe_.@example.com", None, "john-doe"),
        # An email that yields a slug wins; the name is never asked.
        ("jane.doe@example.com", "John Roe", "jane-doe"),
        # An email whose local part yields nothing falls back to the name.
        ("@example.com", "Jane Roe", "jane-roe"),
        # A name with spaces: the whole name, each space one separator in the run.
        (None, "Alice van der Berg", "alice-van-der-berg"),
        # İ (U+0130) is lowered never — it is outside ASCII A-Z, so it joins a
        # separator run; Unicode case mapping would read it as `i` plus a dot.
        ("İstanbul@example.com", None, "stanbul"),
        # Neither setting present: no slug.
        (None, None, None),
    ],
)
def test_user_slug_pins_the_rule_by_value(monkeypatch, tmp_path, email, name, expected):
    _identity(monkeypatch, email=email, name=name)
    assert user_slug(tmp_path) == expected
