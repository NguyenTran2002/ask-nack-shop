"""PII redaction for text before it is logged (ARCHITECTURE.md Sections 8 and 9).

Only emails and phone numbers. Store facts (prices, product IDs, sizes, years) must survive, so
phone patterns need 10 digits in phone-like groups, or a leading + and at least 8 digits.
"""

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel

# Every part is bounded (RFC 5321: 64 characters locally, 63 per domain label), so a long run of
# address-like characters costs a bounded scan per position, not a quadratic one.
_EMAIL = re.compile(
    r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63}){0,8}\.[A-Za-z]{2,24}"
)
_PHONE_NANP = re.compile(
    r"(?<![\w$.,/-])(?:\+?1[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]?\d{3}[\s.-]?\d{4}(?![\w/-])"
)
_PHONE_INTL = re.compile(r"(?<![\w$])\+\d{1,3}(?:[\s.-]?\(?\d{1,4}\)?){2,5}(?![\w-])")

# Fields that hold identifiers, never free text. The 2020 catalog has ISBN-style product IDs
# ("1604189274") that read as phone numbers, so their strings are left alone. `citations` is the
# `ChatMessage` field, so it is in every logged history.
ID_KEYS = frozenset(
    {
        "product_id",
        "product_ids",
        "ids",
        "kept_ids",
        "partner_id",
        "partner_ids",
        "call_id",
        "trace_id",
        "conversation_id",
        "sha256",
        "tool_call_id",
        "citations",
    }
)


def _phone_or_keep(m: re.Match) -> str:
    digits = sum(ch.isdigit() for ch in m.group(0))
    return "[PHONE]" if digits >= 8 else m.group(0)


def redact_pii(text: str) -> str:
    text = _EMAIL.sub("[EMAIL]", text)
    text = _PHONE_INTL.sub(_phone_or_keep, text)
    return _PHONE_NANP.sub("[PHONE]", text)


def redact_obj(obj: Any, *, keep_keys: frozenset[str] = ID_KEYS) -> Any:
    """A copy of `obj` (dicts, lists and tuples, any depth) with every string redacted, except
    strings under a key in `keep_keys`, alone or in a list: those are identifiers. A pydantic
    model becomes its JSON-mode dict. Numbers, booleans, None, dates, datetimes, decimals and
    UUIDs can't carry PII and pass through; any other type raises `TypeError`, so a value
    redaction can't see into never reaches a log unredacted."""
    return _walk(obj, keep_keys, False)


def _walk(obj: Any, keep_keys: frozenset[str], keep: bool) -> Any:
    if isinstance(obj, str):
        return obj if keep else redact_pii(obj)
    if isinstance(obj, dict):
        return {k: _walk(v, keep_keys, k in keep_keys) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_walk(v, keep_keys, keep) for v in obj]
    if isinstance(obj, tuple):
        return tuple(_walk(v, keep_keys, keep) for v in obj)
    if isinstance(obj, BaseModel):
        return _walk(obj.model_dump(mode="json"), keep_keys, keep)
    if obj is None or isinstance(obj, bool | int | float | date | datetime | Decimal | UUID):
        return obj
    raise TypeError(f"redact_obj cannot redact a {type(obj).__name__}")
