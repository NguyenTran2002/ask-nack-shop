"""Frankfurter reference rates for approximate USD comparisons, never checkout prices (F37).

Frankfurter v2's default feed blends reference rates from many central banks and official
sources (frankfurter.dev, checked 2026-12-09), so a converted figure is credited to "Frankfurter
reference rates", never to one bank. A converted amount is approximate: wherever code writes one
for the main agent it is marked `≈USD 12.34` (`approx_usd`), and the agent's number checks take
marked figures out of the exact evidence (`split_approximate`), so an answer may state one only
as an approximation, next to the merchant's own price.
"""

import json
import logging
import math
import re
import time
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, DecimalException
from threading import Condition, Lock
from types import MappingProxyType

import httpx

log = logging.getLogger(__name__)

FRANKFURTER_URL = "https://api.frankfurter.dev/v2/rates"
RATE_SOURCE = "Frankfurter reference rates"
MAX_RESPONSE_BYTES = 512 * 1024  # a full USD table is a few tens of KB
_WAIT_GRACE_S = 1.0  # how much longer than a refresh's timeout another caller waits for it

_TableState = tuple[dict[str, "FxRate"], dict[str, str], str | None]  # rates, errors, failure

# The approximate-figure marker: a converted USD amount as code writes it, to the cent.
APPROX_USD_MARK = "≈USD "
_APPROX_USD = re.compile(r"≈USD (\d+\.\d{2})(?!\d)")
_CENT = Decimal("0.01")


def approx_usd(amount: Decimal | float) -> str:
    """A converted USD amount as code writes it for the main agent: `≈USD 33.33` (half up)."""
    value = Decimal(str(amount)).quantize(_CENT, rounding=ROUND_HALF_UP)
    return f"{APPROX_USD_MARK}{value}"


def split_approximate(text: str) -> tuple[str, list[Decimal]]:
    """`text` with every marked figure (`approx_usd`) blanked out, same length, and the marked
    amounts in order. Untrusted text that copies the mark can only turn its own number into
    approximate evidence, never add exact evidence."""
    values: list[Decimal] = []

    def blank(match: re.Match[str]) -> str:
        values.append(Decimal(match[1]))
        return " " * len(match[0])

    return _APPROX_USD.sub(blank, text), values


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
    currency making a filtered batch fail. A successful table serves the rest of its UTC day
    (the rates are daily reference rates), at most `cache_ttl_s`; expiry never overrides the
    rate-date gate. HTTP failures briefly cache a refusal; they never reuse an expired
    successful snapshot. `timeout_s` bounds the whole request with a hard wait (connect,
    headers and body; httpx also gets it per operation) and the body is capped at
    MAX_RESPONSE_BYTES, so a refresh fits well inside a tool's 15 s budget (F33). One refresh
    runs at a time, outside the lock; other callers wait for it, at most `timeout_s` plus a
    second, then fail closed.
    Inject an httpx.MockTransport client and a clock in offline tests. A supplied client stays
    caller-owned; otherwise the short-lived HTTP client is closed after each refresh.
    """

    def __init__(
        self,
        http: httpx.Client | None = None,
        *,
        timeout_s: float = 3,
        cache_ttl_s: float = 86_400,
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
        self._settled = Condition(self._lock)  # notified when a refresh ends
        self._refreshing = False

    def _now(self) -> datetime:
        now = self.clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("the FX clock must return a timezone-aware datetime")
        return now.astimezone(UTC)

    def get_rates(self, currencies: Iterable[str]) -> FxSnapshot:
        """Return validated foreign rates and explicit per-currency fallback reasons.

        USD requires no rate and makes no request. Unsupported currencies, stale/future dates,
        invalid rows and unavailable service all fail closed, independently of native USD.
        The timeout bounds one refresh request, not a whole partner-run deadline.
        """
        wanted = set(currencies)
        if any(not isinstance(c, str) or not re.fullmatch(r"[A-Z]{3}", c) for c in wanted):
            raise ValueError("currencies must be uppercase three-letter codes")
        wanted.discard("USD")
        if not wanted:
            return FxSnapshot(MappingProxyType({}), MappingProxyType({}))
        with self._settled:
            while self._refreshing:  # another caller's refresh is on the network
                if not self._settled.wait(timeout=self.timeout_s + _WAIT_GRACE_S):
                    unavailable = dict.fromkeys(sorted(wanted), "service_unavailable")
                    return FxSnapshot(MappingProxyType({}), MappingProxyType(unavailable))
            refresh = self._expired(self._now())
            if refresh:
                # Clear expired data first: a failed refresh cannot silently reuse old rates.
                self._rates, self._errors, self._failure = {}, {}, None
                self._refreshing = True
        if refresh:
            state: _TableState = ({}, {}, "service_unavailable")
            try:
                state = self._download()
            finally:
                with self._settled:
                    self._rates, self._errors, self._failure = state
                    self._fetched_at = self._now()
                    self._refreshing = False
                    self._settled.notify_all()
        with self._lock:
            return self._snapshot(wanted, self._now())

    def _expired(self, now: datetime) -> bool:
        ttl = self.failure_ttl_s if self._failure else self.cache_ttl_s
        age = (now - self._fetched_at).total_seconds() if self._fetched_at else None
        new_day = self._fetched_at is not None and self._fetched_at.date() != now.date()
        return age is None or not 0 <= age < ttl or (new_day and not self._failure)

    def _snapshot(self, wanted: set[str], now: datetime) -> FxSnapshot:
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

    def _download(self) -> _TableState:
        """One refresh, outside the lock: the table fetched on a worker of its own and waited for
        at most `timeout_s` in all (DNS, connect, headers and body), then validated. An abandoned
        fetch keeps its worker until httpx's per-operation timeouts end it."""
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="nack-fx")
        try:
            future = pool.submit(self._fetch_table)
            done, _ = wait([future], timeout=self.timeout_s)
            if not done:
                log.warning(
                    "FX rates: no answer within %g s; native USD offers only", self.timeout_s
                )
                return {}, {}, "service_unavailable"
            try:
                content = future.result()
            except (httpx.HTTPError, ImportError, TimeoutError) as error:
                # Missing optional proxy support is also an unavailable service, not a USD failure.
                # The type and status only: httpx's messages name the request URL.
                status = (
                    f", HTTP {error.response.status_code}"
                    if isinstance(error, httpx.HTTPStatusError)
                    else ""
                )
                log.warning(
                    "FX rates: request failed (%s%s); native USD offers only",
                    type(error).__name__,
                    status,
                )
                return {}, {}, "service_unavailable"
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        try:
            if content is None:
                raise ValueError("the rate table passed the size cap")
            rows = json.loads(content, parse_float=Decimal)
        except (ValueError, UnicodeError, DecimalException) as error:
            log.warning(
                "FX rates: unusable response (%s); native USD offers only", type(error).__name__
            )
            return {}, {}, "invalid_response"
        if not isinstance(rows, list) or not rows:
            log.warning("FX rates: unusable response (not a list of rates); native USD offers only")
            return {}, {}, "invalid_response"
        rates: dict[str, FxRate] = {}
        errors: dict[str, str] = {}
        self._parse_rows(rows, self._now(), rates, errors)
        if not rates:
            log.warning("FX rates: no valid rate in the response; native USD offers only")
        return rates, errors, None if rates else "invalid_response"

    def _fetch_table(self) -> bytes | None:
        if self.http is None:
            with httpx.Client() as http:
                return self._fetch(http)
        return self._fetch(self.http)

    def _fetch(self, http: httpx.Client) -> bytes | None:
        """The table's bytes, or None when it passes MAX_RESPONSE_BYTES. Each httpx operation
        gets `timeout_s`, and a body still arriving `timeout_s` after the start raises
        TimeoutError (so an abandoned worker stops soon too)."""
        started = time.monotonic()
        with http.stream(
            "GET",
            FRANKFURTER_URL,
            params={"base": "USD"},
            timeout=self.timeout_s,
            follow_redirects=False,
        ) as response:
            response.raise_for_status()
            body = bytearray()
            for chunk in response.iter_bytes():
                if time.monotonic() - started > self.timeout_s:
                    raise TimeoutError("the rate table was still arriving at the timeout")
                if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                    return None
                body.extend(chunk)
        return bytes(body)

    def _parse_rows(
        self, rows: list, fetched_at: datetime, rates: dict[str, FxRate], errors: dict[str, str]
    ) -> None:
        seen = set()
        for row in rows:
            if not isinstance(row, dict):
                continue
            currency = row.get("quote")
            if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
                continue
            if currency in seen:
                rates.pop(currency, None)
                errors[currency] = "duplicate_rate"
                continue
            seen.add(currency)
            value, day = row.get("rate"), row.get("date")
            if row.get("base") != "USD":
                errors[currency] = "wrong_base"
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
                errors[currency] = "invalid_rate"
                continue
            rate = Decimal(str(value))
            if not rate.is_finite() or rate <= 0:
                errors[currency] = "invalid_rate"
                continue
            try:
                if not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
                    raise ValueError("invalid date")
                rate_date = date.fromisoformat(day)
            except ValueError:
                errors[currency] = "invalid_date"
                continue
            rates[currency] = FxRate(currency, rate, rate_date, fetched_at)
