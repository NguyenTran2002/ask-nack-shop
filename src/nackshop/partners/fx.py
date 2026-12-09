"""Frankfurter reference rates for approximate USD comparisons, never checkout prices."""

import json
import math
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, DecimalException
from threading import Lock
from types import MappingProxyType

import httpx

FRANKFURTER_URL = "https://api.frankfurter.dev/v2/rates"


@dataclass(frozen=True)
class FxRate:
    currency: str
    units_per_usd: Decimal
    rate_date: date
    fetched_at: datetime
    source: str = FRANKFURTER_URL


@dataclass(frozen=True)
class FxSnapshot:
    rates: Mapping[str, FxRate]
    unavailable: Mapping[str, str]


class FrankfurterClient:
    """Fetch one USD-base table, reused across currencies and comparison runs.

    No API key, shopper information, redirects or retries. A full table avoids one unsupported
    currency making a filtered batch fail. Cache expiry never overrides the rate-date gate.
    HTTP failures briefly cache a refusal; they never reuse an expired successful snapshot.
    Inject an httpx.MockTransport client and a clock in offline tests. A supplied client stays
    caller-owned; otherwise the short-lived HTTP client is closed after each refresh.
    """

    def __init__(
        self,
        http: httpx.Client | None = None,
        *,
        timeout_s: float = 5,
        cache_ttl_s: float = 3600,
        failure_ttl_s: float = 60,
        max_age_days: int = 3,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        for value in (timeout_s, cache_ttl_s, failure_ttl_s):
            if not math.isfinite(value) or value <= 0:
                raise ValueError("timeouts and cache lifetimes must be positive and finite")
        if isinstance(max_age_days, bool) or not isinstance(max_age_days, int) or max_age_days < 0:
            raise ValueError("max_age_days must be a nonnegative integer")
        self.http = http
        self.timeout_s = timeout_s
        self.cache_ttl_s = cache_ttl_s
        self.failure_ttl_s = failure_ttl_s
        self.max_age_days = max_age_days
        self.clock = clock
        self._fetched_at: datetime | None = None
        self._rates: dict[str, FxRate] = {}
        self._errors: dict[str, str] = {}
        self._failure: str | None = None
        self._lock = Lock()

    def _now(self) -> datetime:
        now = self.clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("the FX clock must return a timezone-aware datetime")
        return now.astimezone(UTC)

    def get_rates(self, currencies: Iterable[str]) -> FxSnapshot:
        """Return validated foreign rates and explicit per-currency fallback reasons.

        USD requires no rate and makes no request. Unsupported currencies, stale/future dates,
        invalid rows and unavailable service all fail closed, independently of native USD.
        The timeout is an httpx per-operation timeout, not a whole partner-run deadline.
        """
        wanted = set(currencies)
        if any(not isinstance(c, str) or not re.fullmatch(r"[A-Z]{3}", c) for c in wanted):
            raise ValueError("currencies must be uppercase three-letter codes")
        wanted.discard("USD")
        if not wanted:
            return FxSnapshot(MappingProxyType({}), MappingProxyType({}))
        with self._lock:
            return self._get_snapshot(wanted)

    def _get_snapshot(self, wanted: set[str]) -> FxSnapshot:
        now = self._now()
        ttl = self.failure_ttl_s if self._failure else self.cache_ttl_s
        age = (now - self._fetched_at).total_seconds() if self._fetched_at else None
        if age is None or not 0 <= age < ttl:
            self._refresh()
            now = self._now()
        rates, errors = {}, {}
        for currency in sorted(wanted):
            rate = self._rates.get(currency)
            if rate is None:
                errors[currency] = self._errors.get(currency, self._failure or "missing_rate")
                continue
            days = (now.date() - rate.rate_date).days
            if days < 0:
                errors[currency] = "future_rate"
            elif days > self.max_age_days:
                errors[currency] = "stale_rate"
            else:
                rates[currency] = rate
        return FxSnapshot(MappingProxyType(rates), MappingProxyType(errors))

    def _refresh(self) -> None:
        # Clear expired data first: a failed refresh cannot silently reuse old rates.
        self._rates, self._errors, self._failure = {}, {}, None
        try:
            kwargs = {
                "params": {"base": "USD"},
                "timeout": self.timeout_s,
                "follow_redirects": False,
            }
            if self.http is None:
                with httpx.Client() as http:
                    response = http.get(FRANKFURTER_URL, **kwargs)
            else:
                response = self.http.get(FRANKFURTER_URL, **kwargs)
            response.raise_for_status()
        except (httpx.HTTPError, ImportError):
            # Missing optional proxy support is also an unavailable service, not a USD failure.
            self._failure = "service_unavailable"
        else:
            try:
                rows = json.loads(response.content, parse_float=Decimal)
            except (ValueError, UnicodeError, DecimalException):
                self._failure = "invalid_response"
            else:
                if not isinstance(rows, list) or not rows:
                    self._failure = "invalid_response"
                else:
                    self._parse_rows(rows, self._now())
                    if not self._rates:
                        self._failure = "invalid_response"
        self._fetched_at = self._now()

    def _parse_rows(self, rows: list, fetched_at: datetime) -> None:
        seen = set()
        for row in rows:
            if not isinstance(row, dict):
                continue
            currency = row.get("quote")
            if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
                continue
            if currency in seen:
                self._rates.pop(currency, None)
                self._errors[currency] = "duplicate_rate"
                continue
            seen.add(currency)
            value, day = row.get("rate"), row.get("date")
            if row.get("base") != "USD":
                self._errors[currency] = "wrong_base"
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
                self._errors[currency] = "invalid_rate"
                continue
            rate = Decimal(str(value))
            if not rate.is_finite() or rate <= 0:
                self._errors[currency] = "invalid_rate"
                continue
            try:
                if not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
                    raise ValueError("invalid date")
                rate_date = date.fromisoformat(day)
            except ValueError:
                self._errors[currency] = "invalid_date"
                continue
            self._rates[currency] = FxRate(currency, rate, rate_date, fetched_at)
