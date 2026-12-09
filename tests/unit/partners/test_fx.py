"""Synthetic Frankfurter responses: coverage, freshness, cache and fail-closed behavior."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest

from nackshop.partners.fx import FRANKFURTER_URL, FrankfurterClient

NOW = datetime(2026, 12, 9, 2, 30, tzinfo=UTC)


def row(currency="EUR", rate=2, day="2026-12-08", **extra):
    return {"base": "USD", "quote": currency, "rate": rate, "date": day, **extra}


def client_for(payload, **kwargs):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(200, json=payload)

    http = httpx.Client(transport=httpx.MockTransport(respond))
    return FrankfurterClient(http, clock=lambda: NOW, **kwargs), calls, http


def test_one_keyless_request_covers_multiple_currencies_and_records_provenance():
    client, calls, http = client_for([row(), row("INR", 80)])
    snapshot = client.get_rates(["USD", "INR", "EUR", "EUR"])
    assert set(snapshot.rates) == {"EUR", "INR"} and not snapshot.unavailable
    eur = snapshot.rates["EUR"]
    assert eur.units_per_usd == Decimal("2")
    assert eur.rate_date.isoformat() == "2026-12-08" and eur.fetched_at == NOW
    assert eur.source == FRANKFURTER_URL
    assert len(calls) == 1
    assert str(calls[0].url) == FRANKFURTER_URL + "?base=USD"
    assert calls[0].method == "GET" and calls[0].content == b""
    assert "authorization" not in calls[0].headers
    assert not http.is_closed  # An injected client belongs to the caller.
    with pytest.raises(TypeError):
        snapshot.rates["EUR"] = eur


def test_usd_and_empty_requests_do_not_access_network_or_initialize_a_client():
    client, calls, _ = client_for([])
    assert not client.get_rates(["USD"]).rates
    assert not client.get_rates([]).unavailable
    assert calls == []
    assert not FrankfurterClient().get_rates(["USD"]).rates


def test_table_cache_handles_new_and_missing_currencies_without_more_calls():
    client, calls, _ = client_for([row(), row("CAD", 4)])
    client.get_rates(["EUR"])
    assert client.get_rates(["CAD"]).rates["CAD"].units_per_usd == 4
    assert client.get_rates(["ZZZ"]).unavailable == {"ZZZ": "missing_rate"}
    assert client.get_rates(["EUR"]).rates["EUR"].fetched_at == NOW
    assert len(calls) == 1


def test_cache_expiration_fetches_a_new_snapshot():
    clock = [NOW]
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(200, json=[row(rate=len(calls) + 1)])

    http = httpx.Client(transport=httpx.MockTransport(respond))
    client = FrankfurterClient(http, clock=lambda: clock[0], cache_ttl_s=60)
    first = client.get_rates(["EUR"]).rates["EUR"]
    clock[0] += timedelta(seconds=59)
    assert client.get_rates(["EUR"]).rates["EUR"] == first
    clock[0] += timedelta(seconds=1)
    second = client.get_rates(["EUR"]).rates["EUR"]
    assert second.units_per_usd == 3 and second.fetched_at == clock[0]
    assert len(calls) == 2 and first.units_per_usd == 2


def test_failed_refresh_does_not_reuse_expired_success_and_recovers_after_failure_ttl():
    clock = [NOW]
    calls = []

    def respond(request):
        calls.append(request)
        if len(calls) == 2:
            return httpx.Response(503)
        return httpx.Response(200, json=[row()])

    client = FrankfurterClient(
        httpx.Client(transport=httpx.MockTransport(respond)),
        clock=lambda: clock[0],
        cache_ttl_s=60,
        failure_ttl_s=10,
    )
    assert client.get_rates(["EUR"]).rates
    clock[0] += timedelta(seconds=60)
    assert client.get_rates(["EUR"]).unavailable == {"EUR": "service_unavailable"}
    clock[0] += timedelta(seconds=9)
    assert not client.get_rates(["EUR"]).rates and len(calls) == 2
    clock[0] += timedelta(seconds=1)
    assert client.get_rates(["EUR"]).rates and len(calls) == 3


@pytest.mark.parametrize(
    ("day", "reason"),
    [("2026-12-05", "stale_rate"), ("2026-12-10", "future_rate")],
)
def test_bad_rate_dates_are_excluded_without_losing_valid_currencies(day, reason):
    client, _, _ = client_for([row(day=day), row("CAD", day="2026-12-06")])
    snapshot = client.get_rates(["EUR", "CAD"])
    assert snapshot.unavailable == {"EUR": reason}
    assert set(snapshot.rates) == {"CAD"}  # Three-day boundary allows an ordinary weekend.


def test_cached_rows_are_rechecked_for_staleness_and_utc_dates():
    clock = [datetime(2026, 12, 9, 23, 59, tzinfo=UTC)]
    client, calls, _ = client_for([row(day="2026-12-06")], cache_ttl_s=3600)
    client.clock = lambda: clock[0]
    assert client.get_rates(["EUR"]).rates
    clock[0] += timedelta(minutes=2)
    assert client.get_rates(["EUR"]).unavailable == {"EUR": "stale_rate"}
    assert len(calls) == 1
    client.clock = lambda: NOW.astimezone(timezone(timedelta(hours=-6)))
    assert client.get_rates(["EUR"]).rates  # A clock rollback refreshes rather than extending TTL.
    assert len(calls) == 2


@pytest.mark.parametrize("rate", [0, -1, True, None, "2.5"])
def test_invalid_rate_values_never_enter_a_snapshot(rate):
    client, _, _ = client_for([row(rate=rate), row("CAD")])
    snapshot = client.get_rates(["EUR", "CAD"])
    assert snapshot.unavailable == {"EUR": "invalid_rate"}
    assert set(snapshot.rates) == {"CAD"}


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_nonfinite_json_numbers_are_not_rates(value):
    body = '[{"base":"USD","quote":"EUR","rate":' + value + ',"date":"2026-12-08"}]'
    http = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, text=body)))
    snapshot = FrankfurterClient(http, clock=lambda: NOW).get_rates(["EUR"])
    assert snapshot.unavailable == {"EUR": "invalid_rate"}


@pytest.mark.parametrize("day", [None, 20261208, "20261208", "2026-13-08", "2026-12-08T00:00Z"])
def test_malformed_dates_are_refused(day):
    client, _, _ = client_for([row(day=day)])
    assert client.get_rates(["EUR"]).unavailable == {"EUR": "invalid_date"}


def test_wrong_base_duplicate_rows_and_missing_currencies_are_independent_failures():
    payload = [row(base="GBP"), row("JPY"), row("JPY", 100), row("CAD"), None, {"quote": 1}]
    client, _, _ = client_for(payload)
    snapshot = client.get_rates(["EUR", "JPY", "CAD", "ZZZ"])
    assert set(snapshot.rates) == {"CAD"}
    assert snapshot.unavailable == {
        "EUR": "wrong_base",
        "JPY": "duplicate_rate",
        "ZZZ": "missing_rate",
    }


@pytest.mark.parametrize(
    "body",
    ["<html>unavailable</html>", "{}", "[]", "null", "[null]", "[1e999999999999999999999999999]"],
)
def test_malformed_or_empty_response_falls_back(body):
    http = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, text=body)))
    assert FrankfurterClient(http, clock=lambda: NOW).get_rates(["EUR"]).unavailable == {
        "EUR": "invalid_response"
    }


@pytest.mark.parametrize("status", [301, 401, 404, 429, 500])
def test_http_errors_and_redirects_do_not_retry(status):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(status, headers={"location": "https://elsewhere.example/"})

    http = httpx.Client(transport=httpx.MockTransport(respond), follow_redirects=True)
    client = FrankfurterClient(http, clock=lambda: NOW)
    assert client.get_rates(["EUR"]).unavailable == {"EUR": "service_unavailable"}
    assert len(calls) == 1


def test_timeout_is_bounded_and_fails_closed():
    calls = []

    def respond(request):
        calls.append(request)
        assert all(value == 0.25 for value in request.extensions["timeout"].values())
        raise httpx.ReadTimeout("synthetic timeout", request=request)

    http = httpx.Client(transport=httpx.MockTransport(respond))
    client = FrankfurterClient(http, clock=lambda: NOW, timeout_s=0.25)
    assert client.get_rates(["EUR"]).unavailable == {"EUR": "service_unavailable"}
    assert len(calls) == 1


def test_optional_proxy_initialization_failure_is_a_currency_fallback(monkeypatch):
    def unavailable():
        raise ImportError("synthetic missing proxy support")

    monkeypatch.setattr("nackshop.partners.fx.httpx.Client", unavailable)
    client = FrankfurterClient(clock=lambda: NOW)
    assert not client.get_rates(["USD"]).unavailable
    assert client.get_rates(["EUR"]).unavailable == {"EUR": "service_unavailable"}


def test_concurrent_callers_share_a_single_validated_table():
    client, calls, _ = client_for([row()])
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: client.get_rates(["EUR"]), range(8)))
    assert len(calls) == 1
    assert all(result.rates["EUR"].units_per_usd == 2 for result in results)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"timeout_s": 0},
        {"cache_ttl_s": -1},
        {"failure_ttl_s": float("inf")},
        {"max_age_days": -1},
        {"max_age_days": True},
    ],
)
def test_invalid_configuration_is_not_silently_used(kwargs):
    with pytest.raises(ValueError):
        FrankfurterClient(**kwargs)


def test_invalid_currency_codes_and_naive_clocks_fail_before_network():
    client, calls, _ = client_for([row()])
    with pytest.raises(ValueError, match="three-letter"):
        client.get_rates(["eur"])
    client.clock = lambda: NOW.replace(tzinfo=None)
    with pytest.raises(ValueError, match="timezone-aware"):
        client.get_rates(["EUR"])
    assert not calls
