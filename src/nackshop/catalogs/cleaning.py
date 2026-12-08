"""Mechanical text cleaning shared by both catalogs (decisions: reports/catalogs/2020-quirks.md).

Every function is pure and rule-based. No model rewrites listing text; anything a clear rule
can't clean stays as written.
"""

import html
import re

_ZERO_WIDTH = re.compile("[​‌‍﻿]")
_SPACES = re.compile(r"\s+")
_BULLET_SEPARATOR = re.compile(r"\s*\|\s*")


def clean_text(value: object) -> str | None:
    """A source string with HTML entities decoded, zero-width characters removed, every run of
    whitespace (non-breaking spaces included) made one space, and the ends trimmed. None for a
    missing value (NaN, None, non-text) or text that is empty after cleaning."""
    if not isinstance(value, str):
        return None
    text = _ZERO_WIDTH.sub("", html.unescape(value))
    text = _SPACES.sub(" ", text).strip()
    return text or None


def split_segments(value: object, separator: re.Pattern[str] = _BULLET_SEPARATOR) -> list[str]:
    """The cleaned, non-empty pieces of a `|`-joined field, in order."""
    if not isinstance(value, str):
        return []
    pieces = (clean_text(piece) for piece in separator.split(value))
    return [piece for piece in pieces if piece]
