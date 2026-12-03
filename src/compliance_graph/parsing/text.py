"""Text normalisation. Deliberately minimal: quotes must stay verbatim against the source."""

from __future__ import annotations

import re

_WS = re.compile(r"[\s   ]+")
# Footnote references are removed from the text, which leaves "Council ( )" behind.
_EMPTY_PARENS = re.compile(r"\s?\(\s*\)")


def normalize(text: str) -> str:
    """Collapse whitespace (including non-breaking spaces) to single spaces and strip."""
    return _WS.sub(" ", text).strip()


def drop_empty_parens(text: str) -> str:
    return _EMPTY_PARENS.sub("", text)
