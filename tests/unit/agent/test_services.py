import openai
from pymongo import MongoClient

from nackshop.agent import services as services_module
from nackshop.agent.cards import ColorTable
from nackshop.agent.services import MONGO_OPTIONS, NoKeyChatClient, build_services
from nackshop.agent.state import ConversationState
from nackshop.contracts.llm import ChatClient
from nackshop.contracts.stub import is_stub, stub
from nackshop.ledger.store import InMemoryLedger, MongoLedger
from nackshop.partners import subagent
from nackshop.pricing import tool as pricing_tool
from nackshop.testing.fixtures import fixture_colors
from nackshop.testing.services import make_settings


def test_seat_functions_plug_in_only_when_real():
    services = build_services(make_settings())
    assert (services.price_stats is None) == is_stub(pricing_tool.price_stats)
    assert (services.partner_search is None) == is_stub(subagent.run_partner_search)
    assert services.retriever_kind == "fixture" and isinstance(services.chat, NoKeyChatClient)
    assert isinstance(services.ledger, InMemoryLedger)


def test_real_seat_code_is_used_once_its_stub_marker_is_gone(monkeypatch):
    def real_price_stats(*args, **kwargs): ...

    def real_partner_search(*args, **kwargs): ...

    class RealCatalog:
        def __init__(self, profile_url):
            self.profile_url = profile_url

    monkeypatch.setattr(services_module, "price_stats", real_price_stats)
    monkeypatch.setattr(services_module, "run_partner_search", real_partner_search)
    monkeypatch.setattr(services_module, "ShopifyCatalogClient", RealCatalog)

    services = build_services(make_settings(partner_profile_url="https://example.test/profile"))
    assert services.price_stats is real_price_stats
    assert services.partner_search is real_partner_search
    assert services.partner_catalog.profile_url == "https://example.test/profile"
    # No profile URL, no catalog, even when the class is real.
    assert build_services(make_settings()).partner_catalog is None


def test_a_stub_catalog_class_is_never_built(monkeypatch):
    # Its own stub class, so the test holds once the Partners seat makes ShopifyCatalogClient real.
    @stub
    class StubCatalog:
        def __init__(self, profile_url):
            raise AssertionError("a stub catalog class must never be built")

    monkeypatch.setattr(services_module, "ShopifyCatalogClient", StubCatalog)
    services = build_services(make_settings(partner_profile_url="https://example.test/profile"))
    assert services.partner_catalog is None


def test_no_key_chat_client_fails_with_the_missing_variable():
    client = NoKeyChatClient()
    assert isinstance(client, ChatClient)
    try:
        client.chat.completions.create(model="m", messages=[])
    except RuntimeError as error:
        assert str(error) == "OPENROUTER_API_KEY is not set"
    else:
        raise AssertionError("expected a RuntimeError")


def test_a_key_builds_the_openrouter_client():
    settings = make_settings(openrouter_api_key="sk-test", model_timeout_s=12.5)
    chat = build_services(settings).chat
    assert isinstance(chat, openai.OpenAI)
    assert str(chat.base_url).startswith(settings.openrouter_base_url)
    assert chat.timeout == 12.5
    assert chat.max_retries == 0  # OpenRouter's provider fallbacks retry; the SDK never does


def test_the_ledgers_mongo_client_fails_fast(monkeypatch):
    opened: list[tuple] = []

    class FakeClient:
        def __init__(self, uri, **kwargs):
            opened.append((uri, kwargs))

        def __getitem__(self, name):
            return {"ledger": f"{name}.ledger"}

    monkeypatch.setattr(services_module, "MongoClient", FakeClient)
    services = build_services(make_settings(mongo_uri_project="mongodb://ledger.invalid"))
    assert opened == [("mongodb://ledger.invalid", MONGO_OPTIONS)]
    assert isinstance(services.ledger, MongoLedger)


def test_the_mongo_options_are_pymongos_own():
    client = MongoClient("mongodb://ledger.invalid", connect=False, **MONGO_OPTIONS)
    try:
        assert client.options.codec_options.tz_aware
        assert client.options.server_selection_timeout == 3.0
        assert client.options.timeout == 5.0  # every operation, server selection included
    finally:
        client.close()


def test_the_signer_uses_the_state_secret_or_a_random_key(caplog):
    state = ConversationState()
    token = build_services(make_settings()).signer.sign_state(state)
    assert build_services(make_settings()).signer.verify_state(token, max_bytes=10_000) == state

    keyless = make_settings(state_secret=None)
    with caplog.at_level("WARNING"):
        first, second = build_services(keyless), build_services(keyless)
    assert "STATE_SECRET" in caplog.text
    assert first.signer.verify_state(first.signer.sign_state(state), max_bytes=10_000) == state
    assert first.signer.sign_state(state) != second.signer.sign_state(state)


def test_the_fallbacks_are_warned_about(caplog):
    with caplog.at_level("WARNING"):
        build_services(make_settings())
    for name in ("OPENROUTER_API_KEY", "MONGO_URI_PROJECT", "fixture"):
        assert name in caplog.text


def test_build_services_wires_the_color_tables(tmp_path, caplog):
    color = fixture_colors()[0]
    path, missing = tmp_path / "colors.jsonl", tmp_path / "missing.jsonl"
    path.write_text(color.model_dump_json() + "\n", encoding="utf-8")
    services = build_services(make_settings(color_tables=[missing, path]))
    assert isinstance(services.colors, ColorTable)
    assert services.colors.get(color.product_id) == color
    with caplog.at_level("WARNING"):
        assert build_services(make_settings(color_tables=[missing])).colors is None
    assert "missing.jsonl" in caplog.text


def test_an_unusable_profile_url_leaves_partners_off_with_a_warning(caplog):
    example = "https://shopify.dev/ucp/agent-profiles/examples/basic.json"
    for url in (example, "http://example.test/profile"):
        with caplog.at_level("WARNING"):
            services = build_services(make_settings(partner_profile_url=url))
        assert services.partner_catalog is None and not services.partners_wired
        assert "PARTNER_PROFILE_URL" in caplog.text and "partner search stays off" in caplog.text
        assert url not in caplog.text
        caplog.clear()
