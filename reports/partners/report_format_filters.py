"""The partner-text filters the committed report-format results ran under, frozen for scoring.

`report_format_eval.py` scores F3 ("text survives the production filter") with the filter each
row ran under, so later changes to `nackshop.partners.reporting.qualitative_text` don't rescore
committed rows:

- `K3`: the filter at fbd0a6e (any digit replaces the text), for the K3 rows (few, zero).
- `FIX_PASS`: the filter of the fix pass's run (code `91030bab`), for its 30 rows: a
  digit-bearing token found verbatim in an observed title passes, a bare number beside the same
  neighbouring word as in a title.

- `SHIPPED`: the filter of the shipped-version run (code `bd840858`), from
  `report_format_filter_shipped.py`: model-number-shaped title tokens only, a bare number only
  after a word in a phrase copied from one title, counting words and "www." refused.

- `F49`: the filter of F49 (code `082ca3a`, unchanged through `99e25bf`), from
  `report_format_filter_f49.py`: model identifiers from observed titles only, never a standalone
  number. Not the filter any committed row ran under: the current arm scores its replies with it
  as well, as the "before" of F88's title phrases and age marks, on the same replies.

Rows run on later code are scored with the current production filter. Copied verbatim from
those versions; never edit them.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass

import report_format_filter_f49 as f49
import report_format_filter_shipped as shipped

NUMBER = re.compile(
    r"\d|[$€£¥%]|\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"hundred|thousand|million|half|double|twice|both|all|each|every)\b",
    re.I,
)
FINANCIAL = re.compile(
    r"\b(?:price\w*|cost\w*|cheap\w*|lowest|highest|median|average|mean|minimum|maximum|"
    r"discount\w*|saving\w*|percent\w*|dollars?|euros?|pounds?|yen|free|USD|EUR|GBP|CAD|"
    r"JPY|CNY|INR|converted|conversion|exchange|rate|best\s+deal)\b",
    re.I,
)
_TOKEN = re.compile(r"[^\s/(),;:!?\"\[\]{}]+")
_EDGE = ".-'’‘\"“”*_+#&|"
_PURE_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


def _cores(text: str) -> list[tuple[int, int, str]]:
    cores = []
    for match in _TOKEN.finditer(text):
        token = re.sub(r"['’]s$", "", match[0], flags=re.I)
        core = token.lstrip(_EDGE)
        start = match.start() + len(token) - len(core)
        core = core.rstrip(_EDGE)
        if core:
            cores.append((start, start + len(core), core.casefold()))
    return cores


def _fix_pass_blank(text: str, titles: Iterable[str]) -> str:
    singles: set[str] = set()
    pairs: set[tuple[str, str]] = set()
    for title in titles:
        words = [core for _, _, core in _cores(title)]
        singles.update(words)
        pairs.update(zip(words, words[1:], strict=False))
    if not singles:
        return text
    cores = _cores(text)
    spans = []
    for index, (start, end, core) in enumerate(cores):
        if not any(ch.isdigit() for ch in core):
            continue
        if _PURE_NUMBER.fullmatch(core):
            before = cores[index - 1][2] if index else None
            after = cores[index + 1][2] if index + 1 < len(cores) else None
            allowed = (before, core) in pairs or (core, after) in pairs
        else:
            allowed = core in singles
        if allowed:
            spans.append((start, end))
    for start, end in reversed(spans):
        text = text[:start] + " " + text[end:]
    return text


def _no_titles(text: str, titles: Iterable[str]) -> str:
    return text


@dataclass(frozen=True)
class Filter:
    """One filter version: `blank` removes the digits it allows, `keep` is its verdict."""

    name: str
    blank: object
    number: re.Pattern = NUMBER
    financial: re.Pattern = FINANCIAL
    www: bool = False  # whether "www." also refuses the text (the shipped filter)

    def keep(self, text: str, titles: Iterable[str] = ()) -> bool:
        return not (
            not text.strip()
            or len(text) > 1500
            or self.number.search(self.blank(text, titles))
            or self.financial.search(text)
            or "http" in text.lower()
            or (self.www and "www." in text.lower())
            or any(label in text for label in ("same_new", "same_used", "not_comparable"))
        )


K3 = Filter("k3", _no_titles)
FIX_PASS = Filter("fix-pass", _fix_pass_blank)
FIX_PASS_CODE_SHA256 = "91030bab"  # prefix of the fix-pass rows' `code_sha256`
SHIPPED = Filter(
    "shipped", shipped._without_title_numbers, shipped._NUMBER, shipped._FINANCIAL, www=True
)
SHIPPED_CODE_SHA256 = "bd840858"  # prefix of the shipped rows' `code_sha256`
F49 = Filter("f49", f49._without_title_numbers, f49._NUMBER, f49._FINANCIAL, www=True)
