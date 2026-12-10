"""The partner-text filter of F49 (code `082ca3a`, unchanged through `99e25bf`), frozen for
scoring: the filter before F88's title phrases and age marks.

A verbatim copy of `nackshop.partners.reporting` at that code (`_NUMBER` through
`_without_title_numbers`), so the current arm's rows can be scored with the filter before F88
on the same replies (`report_format_filters.F49`), and later changes to the production filter
don't rescore anything. `report_format_filters.F49` wraps it with the same verdict as
`qualitative_text` (which also refuses "www."). Never edit it.
"""

import re
from collections.abc import Iterable

_NUMBER = re.compile(
    r"\d|[$€£¥%½¼¾⅓⅔⅛²³¹]|\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"hundred|thousand|million|half|double|twice|both|all|each|every|several|few|dozens?|"
    r"couple)\b",
    re.I,
)
_FINANCIAL = re.compile(
    r"\b(?:price\w*|cost\w*|cheap\w*|lowest|highest|median|average|mean|minimum|maximum|"
    r"discount\w*|saving\w*|percent\w*|dollars?|euros?|pounds?|yen|free|USD|EUR|GBP|CAD|"
    r"JPY|CNY|INR|converted|conversion|exchange|rate|best\s+deal)\b",
    re.I,
)
FALLBACK_TEXT = "Review the returned merchant listings and their configuration and condition."
# A token is a run of characters between spaces and these separators; its core drops edge
# punctuation and a possessive ("XM5's" -> "XM5"). "/" and ":" stay inside a token, so a title's
# "WH1000XM5/B" or "gid://shop/p/x-1" is one token, and no identifier.
_TOKEN = re.compile(r"[^\s(),;!?\"\[\]{}]+")
_EDGE = ".-'’‘\"“”*_+#&|:/"
# A model identifier: letters and digits, hyphens and dots only between them.
_MODEL = re.compile(r"[a-z0-9]+(?:[-.][a-z0-9]+)*")
# Units: a letter run of these right after digits makes a quantity ("3.5mm", "180ct", "64GB");
# before digits they name a model ("G502", "M2", "V8").
_UNITS = frozenset(
    "mm cm m in ft yd oz lb lbs g kg mg ml l qt gal ct pk pc pcs pack gb tb mb kb mah w kw v hz "
    "khz mhz ghz mp".split()
)
# Letter runs that make any token a price, count or promotion, wherever they sit ("USD199",
# "199bucks", "20percent", "6-count", "Only199", "SAVE20", "x2").
_DENY = frozenset(
    "usd eur gbp cad jpy inr aud dollars dollar bucks cents euro euros pounds percent pct count "
    "ct pack pk only sale off save code promo deal deals now left stock free each coupon bonus "
    "get x".split()
)


def _cores(text: str) -> list[tuple[int, int, str]]:
    """Each token's core: (start, end, case-folded text), in order; empty cores dropped."""
    cores = []
    for match in _TOKEN.finditer(text):
        token = re.sub(r"['’]s$", "", match[0], flags=re.I)
        core = token.lstrip(_EDGE)
        start = match.start() + len(token) - len(core)
        core = core.rstrip(_EDGE)
        if core:
            cores.append((start, start + len(core), core.casefold()))
    return cores


def _identifier(core: str) -> bool:
    """Whether a case-folded core is a model identifier ("wh-1000xm5", "sc-130", "xm5", "g502"):
    letters and digits together, hyphens and dots only between them; no letter run that is a
    price, count or promotion word, nor a unit right after digits; not two all-digit hyphen
    groups (a phone shape, "1-800-flowers"); no "www" or domain ending. Symbols ("$", "%", "@",
    "/", ":") never fit the shape."""
    if _MODEL.fullmatch(core) is None or "www" in core or re.search(r"\.[a-z]{2,}$", core):
        return False
    runs = re.findall(r"[a-z]+|\d+", core)
    letters = [run for run in runs if run.isalpha()]
    if not letters or len(letters) == len(runs):
        return False
    if any(run in _DENY for run in letters):
        return False
    if any(run in _UNITS and prev.isdigit() for prev, run in zip(runs, runs[1:], strict=False)):
        return False
    return sum(group.isdigit() for group in core.split("-")) < 2


def _without_title_numbers(text: str, titles: Iterable[str]) -> str:
    """`text` with each model identifier copied verbatim (case-insensitive) from an observed
    title blanked out, so the number checks see only the digits the model wrote itself. A
    standalone number never passes ("AirPods Pro 2" replaces the text): code-written records
    already show the full titles."""
    sources = {core for title in titles for _, _, core in _cores(title) if _identifier(core)}
    if not sources:
        return text
    for start, end, core in reversed(_cores(text)):
        if core in sources and _identifier(core):
            text = text[:start] + " " + text[end:]
    return text
