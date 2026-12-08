"""Abuse limits and the budget flag (ARCHITECTURE.md Section 9). Neither touches the network on
the request path: the rate limiter is in memory, and the budget flag is refreshed off-path."""

import logging
import threading
from collections import deque
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal

from starlette.requests import Request

from nackshop.contracts.ledger import Ledger

log = logging.getLogger(__name__)


class RateLimiter:
    """Sliding windows per key, in memory and per instance. A request is allowed only if every
    window has room: `limits` holds (count, window_s) pairs, such as 20 a minute and 200 an hour.
    Rejected requests are not counted."""

    def __init__(self, limits: list[tuple[int, float]]):
        if not limits:
            raise ValueError("RateLimiter needs at least one (count, window_s) limit")
        self.limits = sorted(limits, key=lambda lw: lw[1])
        self.horizon_s = self.limits[-1][1]
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()
        self._calls = 0

    def allow(self, key: str, now: float) -> bool:
        with self._lock:
            self._calls += 1
            if self._calls % 1000 == 0:
                self._sweep(now)
            q = self._hits.setdefault(key, deque())
            while q and q[0] <= now - self.horizon_s:
                q.popleft()
            for limit, window_s in self.limits:
                if sum(1 for t in q if t > now - window_s) >= limit:
                    return False
            q.append(now)
            return True

    def _sweep(self, now: float) -> None:
        stale = [k for k, q in self._hits.items() if not q or q[-1] <= now - self.horizon_s]
        for k in stale:
            del self._hits[k]


Period = Literal["day", "week", "month"]


@dataclass
class BudgetFlag:
    """`period` is the only thing a request reads: the longest period whose budget is spent, or
    None. `refresh` re-reads the spend of this day, this week (Monday to Sunday) and this month
    from the ledger, never on the request path; on a ledger error the flag keeps its last value."""

    daily_usd: float
    weekly_usd: float
    monthly_usd: float
    period: Period | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def over(self) -> bool:
        return self.period is not None

    def refresh(self, ledger: Ledger, today: date, tz: str) -> None:
        week_start = today - timedelta(days=today.weekday())
        month_start = today.replace(day=1)
        try:
            by_day = ledger.spend_by_day(min(week_start, month_start), tz)
        except Exception as e:
            log.warning("budget refresh failed, keeping last value: %s", e)
            return

        def spent(since: date) -> float:
            return sum(v for d, v in by_day.items() if since.isoformat() <= d <= today.isoformat())

        caps: list[tuple[Period, date, float]] = [
            ("month", month_start, self.monthly_usd),
            ("week", week_start, self.weekly_usd),
            ("day", today, self.daily_usd),
        ]
        period = next((p for p, since, cap in caps if spent(since) >= cap), None)
        with self._lock:
            self.period = period


def client_ip(request: Request) -> str:
    """The rightmost X-Forwarded-For entry, which the proxy appends; the rest is client-supplied."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"
