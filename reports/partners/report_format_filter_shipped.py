"""The partner-text filter of the shipped-version run (code `bd840858`), frozen for scoring.

A verbatim copy of `nackshop.partners.reporting` at that code (`_NUMBER` through
`_without_title_numbers`), so later changes to the production filter don't rescore the shipped
rows. `report_format_filters.SHIPPED` wraps it with the same verdict as `qualitative_text`
(which also refuses "www."). Never edit it.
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
# "WH1000XM5/B" or "gid://shop/p/x-1" is one token, and no model-number shape.
_TOKEN = re.compile(r"[^\s(),;!?\"\[\]{}]+")
_EDGE = ".-'’‘\"“”*_+#&|:/"
# A model number: letters and digits, hyphens and dots only between them, at least one of each.
_MODEL = re.compile(r"[a-z0-9]+(?:[-.][a-z0-9]+)*")
# Letters that make a digit-bearing token a quantity ("3.5mm", "180ct", "64GB", "2x"), or a
# promotion ("SAVE20"), rather than a model number.
_UNITS = frozenset(
    "mm cm m in ft yd oz lb lbs g kg mg ml l qt gal ct pk pc pcs pack gb tb mb kb mah w kw v hz "
    "khz mhz ghz mp x".split()
)
_PROMO = frozenset("save off code promo sale deal deals coupon free bonus get".split())
# A bare number: an integer of up to four digits or one decimal place ("Pro 2", "Bluetooth
# 5.3"); never a price-shaped "1,299.00" or "29.99".
_BARE_NUMBER = re.compile(r"\d{1,4}|\d+\.\d")
_PURE_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
# Words that make the number after them a quantity or a stock claim, not a model's name.
_COUNT_LEAD = frozenset(
    "only just about around over under up to of for with and or the a an in on at by from than "
    "nearly almost approximately approx pack packs set sets count lot qty quantity x per each "
    "save off top no".split()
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


def _model_number(core: str) -> bool:
    """Whether a case-folded core is shaped like a model number ("wh-1000xm5", "sc-130", "xm5",
    "2nd"), not a quantity ("3.5mm", "180ct"), a promotion ("save20"), a phone number (no
    letter), an address ("www.x24.com") or anything with a currency sign, "%", "@", "/" or ":"."""
    letters = "".join(ch for ch in core if ch.isalpha())
    return (
        _MODEL.fullmatch(core) is not None
        and bool(letters)
        and any(ch.isdigit() for ch in core)
        and letters not in _UNITS
        and letters not in _PROMO
        and not re.search(rf"\d(?:{'|'.join(sorted(_UNITS))})$", core)
        and "www" not in core
        and not re.search(r"\.[a-z]{2,}$", core)
    )


def _title_tokens(titles: Iterable[str]) -> tuple[set[str], set[tuple[str, str]]]:
    """The titles' model-number tokens, and their (word, bare number) pairs: a word followed by
    a bare number with nothing but spaces between, case-folded."""
    models: set[str] = set()
    pairs: set[tuple[str, str]] = set()
    for title in titles:
        cores = _cores(title)
        models.update(core for _, _, core in cores if _model_number(core))
        for (_, end, left), (start, _, right) in zip(cores, cores[1:], strict=False):
            if title[end:start].isspace() and _BARE_NUMBER.fullmatch(right):
                pairs.add((left, right))
    return models, pairs


def _without_title_numbers(text: str, titles: Iterable[str]) -> str:
    """`text` with each model number copied from an observed title blanked out, so the number
    checks see only the digits the model wrote itself.

    A model-number token ("WH-1000XM5", "SC-130", "2nd") passes when some title has the same
    token (case-insensitive). A bare number passes only as the end of a two-word phrase copied
    from one title, within one sentence: a word, spaces only, the number ("AirPods Pro 2",
    "Gel Resolution 9"). "I found 2 console listings", "Pack of 3", "Only 3 left" and "Pro. 2
    merchants" stay counts. Currency signs, percent marks, units and codes are never blanked.
    """
    models, pairs = _title_tokens(titles)
    if not models and not pairs:
        return text
    cores = _cores(text)
    spans = []
    for index, (start, end, core) in enumerate(cores):
        if not any(ch.isdigit() for ch in core):
            continue
        if _PURE_NUMBER.fullmatch(core):
            _, left_end, left = cores[index - 1] if index else (0, 0, "")
            allowed = (
                bool(left)
                and text[left_end:start].isspace()
                and re.fullmatch(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", left) is not None
                and left not in _COUNT_LEAD
                and (left, core) in pairs
            )
        else:
            allowed = _model_number(core) and core in models
        if allowed:
            spans.append((start, end))
    for start, end in reversed(spans):
        text = text[:start] + " " + text[end:]
    return text
