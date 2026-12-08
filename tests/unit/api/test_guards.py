from datetime import UTC, date, datetime, timedelta

from starlette.requests import Request

from nackshop.api.guards import BudgetFlag, RateLimiter, client_ip
from nackshop.contracts.ledger import LedgerEntry
from nackshop.ledger.store import InMemoryLedger

TZ = "America/Chicago"


def test_rate_limiter_windows_and_rejections_not_counted():
    rl = RateLimiter([(2, 10)])
    assert rl.allow("a", 0) and rl.allow("a", 1)
    assert not rl.allow("a", 2)
    assert rl.allow("b", 2)  # per key
    assert rl.allow("a", 10.5)  # the first hit left the window

    rl = RateLimiter([(2, 60), (3, 600), (4, 3600)])
    assert rl.allow("a", 0) and rl.allow("a", 1)
    assert not rl.allow("a", 2)  # the minute is full
    assert rl.allow("a", 61)  # a new minute; the 10 minutes now hold 3
    assert not rl.allow("a", 130)  # the minute has room, the 10 minutes do not
    assert rl.allow("a", 601)  # the first two hits left the 10 minutes; the hour holds 4
    assert not rl.allow("a", 1300)  # the hour is full
    assert rl.allow("a", 3601)  # the first hit left the hour

    rl = RateLimiter([(1, 60)])
    assert rl.allow("a", 0)
    assert not rl.allow("a", 30) and not rl.allow("a", 59)  # rejections are not counted
    assert rl.allow("a", 60.5)


def _spend(ledger: InMemoryLedger, day: date, usd: float) -> None:
    noon = datetime(day.year, day.month, day.day, 18, 0, tzinfo=UTC)  # noon in Chicago
    ledger.record(
        LedgerEntry(
            time=noon,
            who="agent",
            purpose="answer",
            provider="openrouter",
            model="m",
            request_id=None,
            cost_usd=usd,
            cost_source="provider",
        )
    )


def _flag() -> BudgetFlag:
    return BudgetFlag(daily_usd=5.0, weekly_usd=10.0, monthly_usd=15.0)


TUE = date(2026, 11, 3)  # weeks run Monday the 2nd to Sunday the 8th


def test_budget_flag_picks_the_longest_spent_period():
    ledger, flag = InMemoryLedger(), _flag()
    _spend(ledger, date(2026, 10, 31), 9.0)  # October does not count toward November
    _spend(ledger, date(2026, 11, 3), 4.99)
    flag.refresh(ledger, TUE, TZ)
    assert not flag.over and flag.period is None

    _spend(ledger, TUE, 0.02)  # the day is spent
    flag.refresh(ledger, TUE, TZ)
    assert flag.period == "day" and flag.over

    flag.refresh(ledger, TUE + timedelta(days=1), TZ)  # a new day reopens it
    assert flag.period is None

    ledger = InMemoryLedger()
    _spend(ledger, date(2026, 11, 1), 4.0)  # Sunday: last week
    _spend(ledger, date(2026, 11, 2), 4.0)  # Monday
    _spend(ledger, TUE, 4.0)
    flag.refresh(ledger, TUE, TZ)
    assert flag.period is None  # 8 this week, 12 this month
    _spend(ledger, TUE, 2.0)
    flag.refresh(ledger, TUE, TZ)
    assert flag.period == "week"
    flag.refresh(ledger, date(2026, 11, 9), TZ)  # the next Monday reopens the week
    assert flag.period is None

    ledger = InMemoryLedger()
    for day in (date(2026, 11, 1), date(2026, 11, 5), date(2026, 11, 12), date(2026, 11, 19)):
        _spend(ledger, day, 4.0)
    flag.refresh(ledger, date(2026, 11, 19), TZ)
    assert flag.period == "month"  # 16 this month; the day and the week are under
    _spend(ledger, date(2026, 11, 19), 6.0)  # every cap is spent: report the longest wait
    flag.refresh(ledger, date(2026, 11, 19), TZ)
    assert flag.period == "month"
    flag.refresh(ledger, date(2026, 12, 1), TZ)
    assert flag.period is None


def test_budget_flag_counts_a_prior_month_day_in_the_week_but_not_the_month():
    ledger, flag = InMemoryLedger(), _flag()
    wed = date(2026, 12, 2)  # the week began Monday, November 30
    _spend(ledger, date(2026, 11, 30), 9.5)
    _spend(ledger, date(2026, 12, 1), 0.6)
    flag.refresh(ledger, wed, TZ)
    assert flag.period == "week"  # 10.10 this week; December alone is 0.60

    flag = BudgetFlag(daily_usd=5.0, weekly_usd=100.0, monthly_usd=10.0)
    flag.refresh(ledger, wed, TZ)
    assert flag.period is None  # the same spend: November's 9.50 is not December's month


class _BrokenLedger:
    def record(self, entry) -> None: ...

    def spend_by_day(self, since, tz):
        raise RuntimeError("atlas is down")


def test_budget_flag_keeps_its_value_when_the_ledger_fails():
    ledger, flag = InMemoryLedger(), _flag()
    _spend(ledger, TUE, 6.0)
    flag.refresh(ledger, TUE, TZ)
    assert flag.period == "day"
    flag.refresh(_BrokenLedger(), TUE, TZ)
    assert flag.period == "day"


def _request(headers: dict[str, str], client: tuple[str, int] | None) -> Request:
    return Request(
        {
            "type": "http",
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
            "client": client,
        }
    )


def test_client_ip_takes_the_rightmost_forwarded_entry():
    assert client_ip(_request({"X-Forwarded-For": "6.6.6.6, 1.2.3.4"}, ("10.0.0.1", 5))) == (
        "1.2.3.4"
    )
    assert client_ip(_request({"X-Forwarded-For": " 9.9.9.9 "}, ("10.0.0.1", 5))) == "9.9.9.9"
    assert client_ip(_request({}, ("10.0.0.1", 5))) == "10.0.0.1"
    assert client_ip(_request({}, None)) == "unknown"
