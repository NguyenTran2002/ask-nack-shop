import logging
from datetime import UTC, date, datetime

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
