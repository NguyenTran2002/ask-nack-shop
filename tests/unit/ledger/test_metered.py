import logging
from datetime import UTC, date, datetime, timedelta
from email.utils import format_datetime

import httpx
import openai
import pytest
from openai.types import CompletionUsage
from openai.types.chat import ChatCompletion

from nackshop.contracts.ledger import LedgerEntry
from nackshop.ledger.metered import Meter, MeteredChatClient, openrouter_routing
from nackshop.ledger.store import InMemoryLedger
from nackshop.testing import ScriptedLLM, ScriptedReply
from nackshop.testing.services import make_settings

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)


def _client(llm, ledger, trace_id="t1", **kw) -> MeteredChatClient:
    settings = make_settings(**kw.pop("settings", {}))
    params = {
        "who": "agent",
        "purpose": "answer",
        "provider": "openrouter",
        "routing": openrouter_routing(settings),
        "list_prices": {"m": (0.06, 0.36)},
        "clock": lambda: NOW,
    }
    return MeteredChatClient(llm, ledger, Meter(trace_id), **{**params, **kw})


def test_routing_forces_zdr_on_every_call():
    llm = ScriptedLLM([ScriptedReply(content="hi")])
    client = _client(llm, InMemoryLedger(), settings={"openrouter_provider_order": []})
    client.chat.completions.create(model="m", messages=[])
    assert llm.requests[0]["extra_body"]["provider"] == {
        "zdr": True,
        "data_collection": "deny",
        "allow_fallbacks": True,
        "quantizations": ["fp8", "bf16"],
    }


def test_require_parameters_is_sent_only_on_forced_json_calls():
    llm = ScriptedLLM([ScriptedReply(content="a"), ScriptedReply(content="b")])
    client = _client(llm, InMemoryLedger())
    client.chat.completions.create(model="m", messages=[], tools=[], tool_choice="auto")
    client.chat.completions.create(
        model="m", messages=[], response_format={"type": "json_schema", "json_schema": {}}
    )
    plain, forced = (r["extra_body"]["provider"] for r in llm.requests)
    assert "require_parameters" not in plain
    assert forced["require_parameters"] is True
    assert forced["zdr"] is True and plain["zdr"] is True


def test_the_setting_switches_require_parameters_off_for_forced_json_too():
    llm = ScriptedLLM([ScriptedReply(content="a")])
    client = _client(llm, InMemoryLedger(), settings={"openrouter_require_parameters": False})
    client.chat.completions.create(model="m", messages=[], response_format={"type": "json_object"})
    assert llm.requests[0]["extra_body"]["provider"]["require_parameters"] is False


def test_measured_order_is_sent_without_fallbacks():
    llm = ScriptedLLM([ScriptedReply(content="hi")])
    client = _client(
        llm,
        InMemoryLedger(),
        settings={"openrouter_provider_order": ["a", "b"], "openrouter_allow_fallbacks": False},
    )
    client.chat.completions.create(model="m", messages=[])
    provider = llm.requests[0]["extra_body"]["provider"]
    assert provider["order"] == ["a", "b"]
    assert provider["only"] == ["a", "b"]
    assert provider["allow_fallbacks"] is False


def test_routing_never_sends_service_tier_or_seed():
    routing = openrouter_routing(make_settings())
    assert "service_tier" not in routing
    assert "seed" not in routing


def test_caller_extra_body_is_kept_and_zdr_cannot_be_turned_off():
    llm = ScriptedLLM([ScriptedReply(content="hi")])
    _client(llm, InMemoryLedger()).chat.completions.create(
        model="m",
        messages=[],
        extra_body={"reasoning": {"effort": "low"}, "provider": {"zdr": False, "sort": "price"}},
    )
    body = llm.requests[0]["extra_body"]
    assert body["reasoning"] == {"effort": "low"}
    assert body["provider"]["zdr"] is True
    assert body["provider"]["sort"] == "price"


def test_one_ledger_entry_per_call_at_list_price():
    llm = ScriptedLLM([ScriptedReply(content="hi", prompt_tokens=10, completion_tokens=5)])
    ledger = InMemoryLedger()
    client = _client(llm, ledger, trace_id="trace-9")
    client.chat.completions.create(model="m", messages=[])
    (entry,) = ledger.entries
    assert client.meter.entries == [entry]
    assert entry.request_id == "scripted-0"
    assert (entry.who, entry.purpose, entry.provider, entry.model) == (
        "agent",
        "answer",
        "openrouter",
        "m",
    )
    assert entry.trace_id == "trace-9"
    assert entry.time == NOW
    assert (entry.input_tokens, entry.output_tokens) == (10, 5)
    assert entry.cost_source == "list_price"
    assert entry.cost_usd == pytest.approx((10 * 0.06 + 5 * 0.36) / 1e6)


class _Inner:
    """A fake inner client returning one completion with a custom usage block."""

    def __init__(self, usage: CompletionUsage | None):
        self.usage = usage
        self.chat = self
        self.completions = self

    def create(self, **kwargs):
        return ChatCompletion(
            id="gen-1",
            object="chat.completion",
            created=0,
            model=kwargs["model"],
            choices=[],
            usage=self.usage,
        )


def test_provider_reported_cost_wins():
    usage = CompletionUsage.model_validate(
        {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15, "cost": 0.00042}
    )
    ledger = InMemoryLedger()
    _client(_Inner(usage), ledger).chat.completions.create(model="m", messages=[])
    (entry,) = ledger.entries
    assert entry.cost_source == "provider"
    assert entry.cost_usd == 0.00042
    assert entry.request_id == "gen-1"


def test_missing_usage_records_zero_tokens():
    ledger = InMemoryLedger()
    _client(_Inner(None), ledger).chat.completions.create(model="m", messages=[])
    (entry,) = ledger.entries
    assert (entry.input_tokens, entry.output_tokens, entry.cost_usd) == (0, 0, 0)


def test_unknown_model_costs_zero_and_warns(caplog):
    llm = ScriptedLLM([ScriptedReply(content="hi")])
    ledger = InMemoryLedger()
    with caplog.at_level(logging.WARNING):
        _client(llm, ledger).chat.completions.create(model="mystery", messages=[])
    assert ledger.entries[0].cost_usd == 0
    assert ledger.entries[0].cost_source == "list_price"
    assert "mystery" in caplog.text


def test_scoped_clients_share_the_meter():
    llm = ScriptedLLM([ScriptedReply(content="a"), ScriptedReply(content="b")])
    ledger = InMemoryLedger()
    client = _client(llm, ledger)
    pricing = client.scoped(who="pricing", purpose="price_stats")
    assert pricing.meter is client.meter
    client.chat.completions.create(model="m", messages=[])
    pricing.chat.completions.create(model="m", messages=[])
    assert len(client.meter.entries) == 2
    assert {e.who for e in client.meter.entries} == {"agent", "pricing"}
    assert client.meter.cost_usd == pytest.approx(sum(e.cost_usd for e in client.meter.entries))
    assert len(ledger.entries) == 2
    # the scoped client sends the same routing
    assert llm.requests[1]["extra_body"]["provider"]["zdr"] is True


class _BrokenLedger:
    def record(self, entry: LedgerEntry) -> None:
        raise RuntimeError("database down")

    def spend_by_day(self, since: date, tz: str) -> dict[str, float]:
        return {}


def test_a_failing_ledger_never_breaks_the_call(caplog):
    llm = ScriptedLLM([ScriptedReply(content="hi")])
    client = _client(llm, _BrokenLedger())
    with caplog.at_level(logging.WARNING):
        completion = client.chat.completions.create(model="m", messages=[])
    assert completion.choices[0].message.content == "hi"
    assert len(client.meter.entries) == 1
    assert "database down" in caplog.text


def test_inner_errors_propagate_and_record_nothing():
    llm = ScriptedLLM([])  # running out of replies raises AssertionError
    ledger = InMemoryLedger()
    client = _client(llm, ledger)
    with pytest.raises(AssertionError):
        client.chat.completions.create(model="m", messages=[])
    assert ledger.entries == []
    assert client.meter.entries == []


def test_meter_defaults():
    meter = Meter(None)
    assert meter.entries == []
    assert meter.cost_usd == 0


@pytest.mark.parametrize("routing", [None, {}, {"zdr": False}, {"data_collection": "deny"}])
def test_an_openrouter_client_cannot_be_built_without_zdr(routing):
    with pytest.raises(ValueError, match="zdr"):
        _client(ScriptedLLM([]), InMemoryLedger(), routing=routing)


def test_a_local_client_needs_no_routing():
    llm = ScriptedLLM([ScriptedReply(content="hi")])
    client = _client(llm, InMemoryLedger(), provider="roar", routing=None)
    client.chat.completions.create(model="m", messages=[])
    assert "extra_body" not in llm.requests[0]


@pytest.mark.parametrize("bad_cost", [-0.5, float("nan"), float("inf"), "oops"])
def test_an_invalid_provider_cost_falls_back_to_list_price(bad_cost, caplog):
    usage = CompletionUsage.model_validate(
        {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15, "cost": bad_cost}
    )
    ledger = InMemoryLedger()
    with caplog.at_level(logging.WARNING):
        completion = _client(_Inner(usage), ledger).chat.completions.create(model="m", messages=[])
    assert completion.id == "gen-1"
    (entry,) = ledger.entries
    assert entry.cost_source == "list_price"
    assert entry.cost_usd == pytest.approx((10 * 0.06 + 5 * 0.36) / 1e6)
    assert "invalid provider cost" in caplog.text


# --- deadlines (a tool's budget carried by its scoped client) -----------------------------------


def test_no_deadline_adds_no_timeout_and_reports_no_budget():
    llm = ScriptedLLM([ScriptedReply(content="a")])
    client = _client(llm, InMemoryLedger())
    assert client.remaining_s() is None
    client.chat.completions.create(model="m", messages=[])
    assert "timeout" not in llm.requests[0]


def test_a_scoped_deadline_caps_each_calls_timeout(monkeypatch):
    from nackshop.ledger import metered

    now = [100.0]
    monkeypatch.setattr(metered, "_monotonic", lambda: now[0])
    llm = ScriptedLLM([ScriptedReply(content="a"), ScriptedReply(content="b")])
    root = _client(llm, InMemoryLedger())
    pricing = root.scoped(who="pricing", purpose="price_stats", deadline=115.0)
    assert pricing.remaining_s() == 15.0 and root.remaining_s() is None
    pricing.chat.completions.create(model="m", messages=[], timeout=60)
    now[0] = 110.0
    pricing.chat.completions.create(model="m", messages=[])
    assert [r["timeout"] for r in llm.requests] == [15.0, 5.0]


def test_a_shorter_requested_timeout_is_kept_and_children_never_outlive_parents(monkeypatch):
    from nackshop.ledger import metered

    monkeypatch.setattr(metered, "_monotonic", lambda: 0.0)
    llm = ScriptedLLM([ScriptedReply(content="a")])
    parent = _client(llm, InMemoryLedger()).scoped(who="partners", purpose="p", deadline=60.0)
    assert parent.scoped(who="partners", purpose="judge").remaining_s() == 60.0
    assert parent.scoped(who="partners", purpose="judge", deadline=99.0).remaining_s() == 60.0
    child = parent.scoped(who="partners", purpose="judge", deadline=8.0)
    assert child.remaining_s() == 8.0
    child.chat.completions.create(model="m", messages=[], timeout=3)
    assert llm.requests[0]["timeout"] == 3


def test_a_passed_deadline_makes_no_call_and_records_nothing(monkeypatch):
    from nackshop.ledger import metered

    monkeypatch.setattr(metered, "_monotonic", lambda: 20.0)
    llm, ledger = ScriptedLLM([]), InMemoryLedger()
    client = _client(llm, ledger).scoped(who="pricing", purpose="price_stats", deadline=20.0)
    with pytest.raises(metered.DeadlinePassed) as caught:
        client.chat.completions.create(model="m", messages=[])
    assert isinstance(caught.value, TimeoutError)
    assert not llm.requests and not ledger.entries and not client.meter.entries


# --- retries (a provider's 429 or 5xx inside the call's own time) --------------------------------


def _status_error(status: int, headers: dict | None = None) -> openai.APIStatusError:
    request = httpx.Request("POST", "https://openrouter.test/api/v1/chat/completions")
    response = httpx.Response(status, headers=headers or {}, request=request)
    cls = {
        400: openai.BadRequestError,
        429: openai.RateLimitError,
        503: openai.InternalServerError,
    }[status]
    return cls("provider said no", response=response, body=None)


class _Flaky:
    """An inner client that plays back errors and completions in order."""

    def __init__(self, outcomes: list):
        self.outcomes = list(outcomes)
        self.requests: list[dict] = []
        self.chat = self
        self.completions = self

    def create(self, **kwargs):
        self.requests.append(kwargs)
        outcome = self.outcomes[len(self.requests) - 1]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _completion(cost: float | None = 0.00042) -> ChatCompletion:
    usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    if cost is not None:
        usage["cost"] = cost
    return ChatCompletion(
        id="gen-ok",
        object="chat.completion",
        created=0,
        model="m",
        choices=[],
        usage=CompletionUsage.model_validate(usage),
    )


@pytest.fixture
def clock(monkeypatch):
    """A frozen clock that the fake sleep advances; returns (now, sleeps)."""
    from nackshop.ledger import metered

    now, sleeps = [100.0], []
    monkeypatch.setattr(metered, "_monotonic", lambda: now[0])
    monkeypatch.setattr(metered, "_jitter", lambda low, high: 1.0)

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    monkeypatch.setattr(metered, "_sleep", sleep)
    return now, sleeps


def test_a_429_then_success_returns_the_answer_and_records_it_once(clock):
    _, sleeps = clock
    inner = _Flaky([_status_error(429), _completion()])
    ledger = InMemoryLedger()
    client = _client(inner, ledger)
    completion = client.chat.completions.create(model="m", messages=[])
    assert completion.id == "gen-ok"
    assert len(inner.requests) == 2
    assert sleeps == [1.0]
    (entry,) = ledger.entries
    assert client.meter.entries == [entry]
    assert (entry.cost_usd, entry.cost_source, entry.request_id) == (0.00042, "provider", "gen-ok")
    assert client.meter.cost_usd == 0.00042


def test_the_waits_double_and_a_third_refusal_is_raised_unrecorded(clock):
    _, sleeps = clock
    inner = _Flaky([_status_error(429)] * 3)
    ledger = InMemoryLedger()
    client = _client(inner, ledger)
    with pytest.raises(openai.RateLimitError):
        client.chat.completions.create(model="m", messages=[])
    assert len(inner.requests) == 3  # one call and two retries
    assert sleeps == [1.0, 2.0]
    assert ledger.entries == [] and client.meter.entries == []


def test_a_5xx_is_retried_like_a_429(clock):
    inner = _Flaky([_status_error(503), _completion()])
    ledger = InMemoryLedger()
    _client(inner, ledger).chat.completions.create(model="m", messages=[])
    assert len(inner.requests) == 2 and len(ledger.entries) == 1


def test_a_400_is_not_retried(clock):
    _, sleeps = clock
    inner = _Flaky([_status_error(400), _completion()])
    ledger = InMemoryLedger()
    with pytest.raises(openai.BadRequestError):
        _client(inner, ledger).chat.completions.create(model="m", messages=[])
    assert len(inner.requests) == 1 and sleeps == [] and ledger.entries == []


def test_retry_after_is_honoured(clock):
    _, sleeps = clock
    inner = _Flaky([_status_error(429, {"Retry-After": "4"}), _completion()])
    _client(inner, InMemoryLedger()).chat.completions.create(model="m", messages=[])
    assert sleeps == [4.0]


def test_an_http_date_retry_after_is_honoured(clock):
    _, sleeps = clock
    soon = format_datetime(datetime.now(UTC) + timedelta(seconds=5), usegmt=True)
    inner = _Flaky([_status_error(429, {"Retry-After": soon}), _completion()])
    _client(inner, InMemoryLedger()).chat.completions.create(model="m", messages=[])
    assert 3.0 <= sleeps[0] <= 5.0


def test_an_unusable_retry_after_falls_back_to_the_backoff(clock):
    _, sleeps = clock
    inner = _Flaky([_status_error(429, {"Retry-After": "soon"}), _completion()])
    _client(inner, InMemoryLedger()).chat.completions.create(model="m", messages=[])
    assert sleeps == [1.0]


def test_the_backoff_is_jittered(clock, monkeypatch):
    from nackshop.ledger import metered

    _, sleeps = clock
    seen = []

    def jitter(low, high):
        seen.append((low, high))
        return 1.2

    monkeypatch.setattr(metered, "_jitter", jitter)
    inner = _Flaky([_status_error(429), _status_error(429), _completion()])
    _client(inner, InMemoryLedger()).chat.completions.create(model="m", messages=[])
    assert seen == [(0.75, 1.25)] * 2
    assert sleeps == pytest.approx([1.2, 2.4])


def test_a_retry_never_waits_past_the_calls_time(clock):
    now, sleeps = clock
    inner = _Flaky([_status_error(429, {"Retry-After": "5"}), _completion()])
    ledger = InMemoryLedger()
    # 6 s left, a 5 s wait would leave 1 s: under MIN_RETRY_CALL_S, so the 429 is raised
    with pytest.raises(openai.RateLimitError):
        _client(inner, ledger).chat.completions.create(model="m", messages=[], timeout=6)
    assert len(inner.requests) == 1 and sleeps == [] and now[0] == 100.0
    assert ledger.entries == []


def test_a_scoped_deadline_also_stops_the_retries(clock):
    _, sleeps = clock
    inner = _Flaky([_status_error(429), _completion()])
    client = _client(inner, InMemoryLedger()).scoped(
        who="pricing", purpose="price_stats", deadline=102.0
    )
    with pytest.raises(openai.RateLimitError):
        client.chat.completions.create(model="m", messages=[])
    assert len(inner.requests) == 1 and sleeps == []


def test_a_retry_carries_only_the_time_that_is_left(clock):
    inner = _Flaky([_status_error(429, {"Retry-After": "2"}), _completion()])
    _client(inner, InMemoryLedger()).chat.completions.create(model="m", messages=[], timeout=20)
    assert [r["timeout"] for r in inner.requests] == [20, 18.0]


def test_a_huge_retry_after_is_not_waited_for(clock):
    _, sleeps = clock
    inner = _Flaky([_status_error(429, {"Retry-After": "600"}), _completion()])
    with pytest.raises(openai.RateLimitError):
        _client(inner, InMemoryLedger()).chat.completions.create(model="m", messages=[])
    assert sleeps == [] and len(inner.requests) == 1


def test_a_retried_call_sends_the_same_routing_each_time(clock):
    inner = _Flaky([_status_error(429), _completion()])
    _client(inner, InMemoryLedger()).chat.completions.create(model="m", messages=[])
    first, second = (r["extra_body"]["provider"] for r in inner.requests)
    assert first == second and second["zdr"] is True
