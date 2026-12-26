"""The blocks of prose of Markdown pages, each as its text without its marker,
and, for pages that are not Cyrillic, the findings of the style rules.

This module alone imports slopometer, and only when it reads, so an install
without the extra `measures` runs everything else. Before it scores, it asks for
the package of the language model, because slopometer would fetch a missing one
in silence. The behaviour is docs/shared-services/measures.md.
"""

from __future__ import annotations

import importlib.util
import re
from collections.abc import Mapping
from typing import NamedTuple

from .errors import MeasureRefusal

# The expression slopometer's own count of words takes markers off by, so the
# two counts of words agree.
_MARKER = re.compile(r"^\s*(?:#{1,6}|[-*+]|\d+[.)])\s+")

# The package of the language model slopometer reads English by.
_MODEL_PACKAGE = "en_core_web_md"


class ProseFinding(NamedTuple):
    """One finding of a style rule."""

    rule: str
    weight: float


def _not_installed(what: str) -> MeasureRefusal:
    return MeasureRefusal(
        f"{what} is not installed: it comes with the orchestrator's extra `measures`")


def block_texts(pages: Mapping[str, str]) -> dict[str, tuple[str, ...]]:
    """The texts of the blocks of each page of `pages`, a page's text under its
    name, with an entry for every name."""
    try:
        from slopometer.segment import segment
    except ImportError:
        raise _not_installed("slopometer") from None

    return {name: tuple(_MARKER.sub("", block.txt) for block in segment(page))
            for name, page in pages.items()}


def page_findings(pages: Mapping[str, str]) -> dict[str, tuple[ProseFinding, ...]]:
    """The findings of the style rules over each page of `pages`, none of them
    Cyrillic, a page's whole text under its name, with an entry for every name.
    A missing model is refused, with no page too."""
    if importlib.util.find_spec(_MODEL_PACKAGE) is None:
        raise _not_installed(f"the language model {_MODEL_PACKAGE}")
    try:
        from slopometer.score import score_text
    except ImportError:
        raise _not_installed("slopometer") from None

    return {name: tuple(ProseFinding(finding.rule, finding.weight)
                        for finding in score_text(page).findings)
            for name, page in pages.items()}
