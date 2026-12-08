"""The ledger stores: the same behavior in memory and on local Atlas (`make up`)."""

import uuid
from datetime import UTC, date, datetime

import pytest
from pymongo import MongoClient

from nackshop.config import get_settings
from nackshop.contracts.ledger import LedgerEntry
from nackshop.ledger.store import InMemoryLedger, MongoLedger


def entry(**overrides) -> LedgerEntry:
    values = {
        "time": datetime(2026, 12, 8, 12, 0, tzinfo=UTC),
        "who": "agent",
        "purpose": "answer",
        "provider": "openrouter",
        "model": "m",
        "request_id": "r1",
        "input_tokens": 10,
        "output_tokens": 5,
        "cost_usd": 0.01,
        "cost_source": "provider",
    }
    return LedgerEntry(**{**values, **overrides})


@pytest.fixture(
    params=["memory", pytest.param("mongo", marks=pytest.mark.atlas)],
)
def ledger(request):
    if request.param == "memory":
        yield InMemoryLedger()
        return
    client = MongoClient(get_settings().local_mongo_uri, tz_aware=True)
    name = f"ledger_test_{uuid.uuid4().hex[:8]}"
    try:
        yield MongoLedger(client[name])
    finally:
        client.drop_database(name)
        client.close()


def test_spend_by_day_groups_by_local_day(ledger):
    ledger.record(entry(time=datetime(2026, 12, 8, 5, 30, tzinfo=UTC), cost_usd=0.01))  # Dec 7
    ledger.record(entry(time=datetime(2026, 12, 8, 18, 0, tzinfo=UTC), cost_usd=0.02))
    assert ledger.spend_by_day(date(2026, 12, 7), "America/Chicago") == pytest.approx(
        {"2026-12-07": 0.01, "2026-12-08": 0.02}
    )
    assert ledger.spend_by_day(date(2026, 12, 8), "America/Chicago") == pytest.approx(
        {"2026-12-08": 0.02}
    )


def test_a_day_sums_all_its_entries(ledger):
    for cost in (0.01, 0.02, 0.03):
        ledger.record(entry(cost_usd=cost))
    assert ledger.spend_by_day(date(2026, 12, 8), "America/Chicago") == pytest.approx(
        {"2026-12-08": 0.06}
    )


def test_empty_ledger_spends_nothing(ledger):
    assert ledger.spend_by_day(date(2026, 12, 1), "America/Chicago") == {}
