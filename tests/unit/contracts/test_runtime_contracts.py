"""Runtime contracts: retrieval, pricing, partners, tool inputs, events, ledger, the chat client."""

import json
from datetime import UTC, datetime
from typing import get_args

import pytest
from openai import OpenAI
from pydantic import ValidationError

from nackshop.contracts.cards import ProductCard
from nackshop.contracts.cart import Cart
from nackshop.contracts.chat import ChatMessage
from nackshop.contracts.events import (
    CartEvent,
    CitationEvent,
    DoneEvent,
    ErrorEvent,
    PartnerReportEvent,
    StateEvent,
    StepEvent,
    StoppedEvent,
    SuggestPartnersEvent,
    TextEvent,
    ToolCallEvent,
    ToolResultEvent,
    parse_event,
)
from nackshop.contracts.ledger import Ledger, LedgerEntry
from nackshop.contracts.llm import ChatClient
from nackshop.contracts.partners import (
    PartnerCatalog,
    PartnerLimits,
    PartnerOffer,
    PartnerProduct,
    PartnerReport,
    SignedPartnerReport,
)
from nackshop.contracts.pricing import (
    COMPARABLE_LABELS,
    MAX_JUDGE_CANDIDATES,
    MIN_COMPARABLES,
    ComparableLabel,
    Listing,
    PriceStats,
)
from nackshop.contracts.products import Age, Price
from nackshop.contracts.retrieval import (
    Embedder,
    Hit,
    Retriever,
    SearchFilters,
    SearchRequest,
)
from nackshop.contracts.tools import (
    CalculateInput,
    FacetsToolInput,
    GetProductsInput,
    SearchToolInput,
    tool_schema,
)

WHEN = datetime(2026, 12, 7, 18, 0, tzinfo=UTC)


def partner_product(n: int = 0) -> PartnerProduct:
    return PartnerProduct(
        partner_id=f"gid://shopify/p/{n}",
        title=f"Wooden Train Set {n}",
        image_url=None,
        offers=[PartnerOffer(merchant="Shop", price=24.99, url="https://shop.example/p")],
        source="shopify",
    )


def report(records: int = 1) -> PartnerReport:
    return PartnerReport(
        query_understood="a wooden train set under $30",
        records=[partner_product(n) for n in range(records)],
        text="Two shops carry it.",
        created_at=WHEN,
        catalog_calls=1,
    )


# --- retrieval -----------------------------------------------------------------------------


def test_search_filters_default_to_the_project_catalog_only():
    filters = SearchFilters()
    assert filters.catalogs == ["project-2020"] and filters.colors == []
    assert filters.category_prefix is None and filters.price_max is None


def test_search_filter_defaults_are_not_shared():
    SearchFilters().catalogs.append("extended-2023")
    assert SearchFilters().catalogs == ["project-2020"]


@pytest.mark.parametrize(
    "fields",
    [{"catalogs": []}, {"price_min": 20, "price_max": 10}, {"colors": ["teal"]}],
)
def test_search_filters_reject_impossible_values(fields):
    with pytest.raises(ValidationError):
        SearchFilters(**fields)


@pytest.mark.parametrize("fields", [{}, {"text": "   "}, {"image": b""}])
def test_search_request_needs_text_or_image(fields):
    with pytest.raises(ValidationError, match="text or an image"):
        SearchRequest(**fields)


@pytest.mark.parametrize("fields", [{"text": "train"}, {"image": b"\xff\xd8"}])
def test_search_request_with_text_or_image(fields):
    request = SearchRequest(**fields)
    assert request.k == 8 and request.sort == "relevance"
    assert request.filters.catalogs == ["project-2020"]


def test_search_request_repr_leaves_out_the_photo():
    photo = b"\xff\xd8\xff\xe0" + b"shopper-photo-bytes"
    request = SearchRequest(text="train", image=photo)
    for shown in (repr(request), str(request)):
        assert "shopper-photo-bytes" not in shown and "\\xff\\xd8" not in shown
    assert request.image == photo


@pytest.mark.parametrize("k", [0, 51])
def test_search_request_k_outside_1_to_50_raises(k):
    with pytest.raises(ValidationError):
        SearchRequest(text="train", k=k)


@pytest.mark.parametrize("k", [1, 50])
def test_search_request_k_bounds_are_inclusive(k):
    assert SearchRequest(text="train", k=k).k == k


def test_hit_price_year_must_match_its_catalog():
    price = Price(low=5, high=5, raw="$5.00", listed_year=2023)
    hit = Hit(product_id="B07ABCDEF1", catalog="extended-2023", score=0.9, title="X", price=price)
    assert hit.category_path == [] and hit.color_primary is None
    with pytest.raises(ValidationError, match="listed_year"):
        Hit(product_id="B07ABCDEF1", catalog="project-2020", score=0.9, title="X", price=price)


def test_a_hit_carries_its_listings_age_or_none():
    # F73: an age filter keeps products whose listing states no age, so a hit says which.
    hit = Hit(product_id="B07ABCDEF1", catalog="project-2020", score=0.9, title="X")
    assert hit.age is None
    age = Age(min_months=3, max_months=None, raw="3 months and up")
    assert (
        Hit(product_id="B07ABCDEF1", catalog="project-2020", score=1, title="X", age=age).age == age
    )


# --- pricing -------------------------------------------------------------------------------


def test_comparable_labels_are_the_eight_contract_values():
    assert (
        get_args(ComparableLabel)
        == COMPARABLE_LABELS
        == (
            "same_new",
            "same_used",
            "same_bundle",
            "comparable",
            "different_model",
            "accessory",
            "not_comparable",
            "unclear",
        )
    )
    assert MAX_JUDGE_CANDIDATES == 50 and MIN_COMPARABLES == 3


def listing(source: str, year: int | None) -> Listing:
    return Listing(listing_id="B07ABCDEF1", title="X", price=9.99, source=source, listed_year=year)


@pytest.mark.parametrize(
    ("source", "year"), [("project-2020", 2020), ("extended-2023", 2023), ("partner", None)]
)
def test_listing_carries_its_sources_listing_year(source, year):
    assert listing(source, year).listed_year == year


@pytest.mark.parametrize(
    ("source", "year"),
    [("project-2020", 2023), ("project-2020", None), ("extended-2023", 2020), ("partner", 2023)],
)
def test_listing_year_must_match_its_source(source, year):
    with pytest.raises(ValidationError, match="listed_year is"):
        listing(source, year)


def test_refused_price_stats_cannot_carry_numbers():
    with pytest.raises(ValidationError, match="refused"):
        PriceStats(
            basis="new",
            listed_year=2020,
            count=2,
            lowest=None,
            median=19.99,
            highest=None,
            kept_ids=["B07ABCDEF1", "B07ABCDEF2"],
            refused="fewer than 3 comparables",
        )


def test_refused_price_stats_without_numbers():
    stats = PriceStats(
        basis=None,
        listed_year=None,
        count=0,
        lowest=None,
        median=None,
        highest=None,
        kept_ids=[],
        refused="fewer than 3 comparables",
    )
    assert stats.median is None


def test_price_stats_need_numbers_and_three_comparables_unless_refused():
    ids = ["B07ABCDEF1", "B07ABCDEF2", "B07ABCDEF3"]
    good = PriceStats(
        basis="new",
        listed_year=2020,
        count=3,
        lowest=10,
        median=20,
        highest=30,
        kept_ids=ids,
        refused=None,
    )
    assert good.median == 20
    missing = good.model_dump() | {"median": None}
    too_few = good.model_dump() | {"count": 2, "kept_ids": ids[:2]}
    for fields in (missing, too_few):
        with pytest.raises(ValidationError):
            PriceStats(**fields)


@pytest.mark.parametrize("year", [2020, 2023, None])
def test_price_stats_carry_one_listing_year(year):
    stats = PriceStats(
        basis="used",
        listed_year=year,
        count=3,
        lowest=10,
        median=20,
        highest=30,
        kept_ids=["a", "b", "c"],
        refused=None,
    )
    assert stats.listed_year == year
    with pytest.raises(ValidationError, match="listed_year is"):
        PriceStats(**(stats.model_dump() | {"listed_year": 2021}))


# --- partners ------------------------------------------------------------------------------


def test_partner_report_holds_at_most_50_records():
    assert len(report(50).records) == 50
    with pytest.raises(ValidationError):
        report(51)


def test_a_partner_id_fits_in_a_citation():
    # ChatMessage citations are 1 to 200 characters, so a partner ID can always come back as one.
    product = partner_product()
    longest = PartnerProduct(**(product.model_dump() | {"partner_id": "p" * 200}))
    assert ChatMessage(role="assistant", content="a", citations=[longest.partner_id])
    with pytest.raises(ValidationError):
        PartnerProduct(**(product.model_dump() | {"partner_id": "p" * 201}))
    assert set(longest.model_dump()) == set(product.model_dump())  # the shape is unchanged


def test_partner_limits_defaults():
    limits = PartnerLimits()
    assert (limits.max_steps, limits.max_catalog_calls) == (16, 30)  # F84
    assert (limits.max_listings_per_call, limits.timeout_s) == (50, 150)
    with pytest.raises(ValidationError):
        PartnerLimits(max_listings_per_call=51)


# --- tool inputs ---------------------------------------------------------------------------


@pytest.mark.parametrize("count", [0, 11])
def test_get_products_takes_1_to_10_ids(count):
    ids = [f"B07ABCDE{n:02d}" for n in range(count)]
    with pytest.raises(ValidationError):
        GetProductsInput(ids=ids)


def test_get_products_takes_10_ids():
    assert len(GetProductsInput(ids=[f"B07ABCDE{n:02d}" for n in range(10)]).ids) == 10


def test_search_tool_needs_text_or_the_shopper_photo():
    with pytest.raises(ValidationError, match="text or the shopper's photo"):
        SearchToolInput(filters=SearchFilters())
    assert SearchToolInput(use_shopper_photo=True, filters=SearchFilters()).text is None


def test_tool_schema_lists_calculate_ops_as_an_enum():
    schema = tool_schema(CalculateInput)
    assert schema["type"] == "object"
    assert "sum" in schema["properties"]["op"]["enum"]
    assert len(schema["properties"]["op"]["enum"]) == 11


@pytest.mark.parametrize("model", [SearchToolInput, FacetsToolInput])
def test_tool_schema_inlines_nested_models(model):
    schema = tool_schema(model)
    text = json.dumps(schema)
    assert "$ref" not in text and "$defs" not in text and '"title"' not in text
    assert schema["additionalProperties"] is False and "filters" in schema["required"]
    filters = schema["properties"]["filters"]
    assert filters["type"] == "object" and filters["additionalProperties"] is False
    catalogs = filters["properties"]["catalogs"]
    assert "extended-2023" in catalogs["items"]["enum"]
    assert catalogs["default"] == ["project-2020"]


# --- events --------------------------------------------------------------------------------

CATALOG_CARD = ProductCard(
    product_id="B07ABCDEF1",
    source="project-2020",
    title="Wooden train set",
    price_low=24.99,
    price_high=24.99,
    price_raw="$24.99",
    listed_year=2020,
)
PARTNER_CARD = ProductCard(
    product_id="gid://shopify/p/1",
    source="partner",
    title="Wooden train set",
    price_low=27.5,
    price_high=27.5,
    merchant="Toy Depot",
    offer_count=1,
    condition="new",
)

EVENTS = [
    StepEvent(label="Searching the catalog"),
    ToolCallEvent(call_id="c1", name="search", arguments={"text": "train", "k": 8}),
    ToolResultEvent(call_id="c1", name="search", summary="8 hits", product_ids=["B07ABCDEF1"]),
    ToolResultEvent(
        call_id="c2",
        name="search",
        summary="2 products found",
        product_ids=["B07ABCDEF0", "B07ABCDEF1"],
        cards=[CATALOG_CARD],
    ),
    TextEvent(delta="We carry "),
    CitationEvent(product_id="B07ABCDEF1", catalog="project-2020", card=CATALOG_CARD),
    CitationEvent(product_id="gid://shopify/p/1", catalog="partner", card=PARTNER_CARD),
    SuggestPartnersEvent(reason="We don't carry that brand."),
    PartnerReportEvent(report=SignedPartnerReport(report=report(2), signature="sig")),
    CartEvent(cart=Cart()),
    StateEvent(state="tok"),
    DoneEvent(cost_usd=0.0031),
    ErrorEvent(message="The model timed out."),
    StoppedEvent(message="This chat has been stopped."),
]


@pytest.mark.parametrize("event", EVENTS, ids=lambda event: event.type)
def test_parse_event_round_trips(event):
    assert parse_event(event.model_dump()) == event
    assert parse_event(json.loads(event.model_dump_json())) == event


def test_every_event_type_is_covered():
    assert {event.type for event in EVENTS} == {
        "step",
        "tool_call",
        "tool_result",
        "text",
        "citation",
        "suggest_partners",
        "partner_report",
        "cart",
        "state",
        "done",
        "error",
        "stopped",
    }


def test_citation_card_must_match_the_citation():
    for bad in [
        dict(product_id="B07ABCDEF2", catalog="project-2020", card=CATALOG_CARD),
        dict(product_id="B07ABCDEF1", catalog="extended-2023", card=CATALOG_CARD),
        dict(product_id="B07ABCDEF1", catalog="partner", card=CATALOG_CARD),
        dict(product_id="gid://shopify/p/1", catalog="project-2020", card=PARTNER_CARD),
    ]:
        with pytest.raises(ValidationError):
            CitationEvent(**bad)
    with pytest.raises(ValidationError):  # the card is required
        CitationEvent(product_id="B07ABCDEF1", catalog="project-2020")
    with pytest.raises(ValidationError):  # and checked when read back
        good = CitationEvent(product_id="B07ABCDEF1", catalog="project-2020", card=CATALOG_CARD)
        parse_event(good.model_dump() | {"product_id": "B07ABCDEF2"})


def test_a_tool_result_carries_store_cards_of_its_own_ids_in_order():
    # The UI's contract (brief P item 2): cards default to none, so older recordings still read.
    plain = parse_event(
        {"type": "tool_result", "call_id": "c", "name": "search", "summary": "", "product_ids": []}
    )
    assert plain.cards == []
    other = CATALOG_CARD.model_copy(update={"product_id": "B07ABCDEF2"})
    ids = ["B07ABCDEF1", "B07ABCDEF2", "B07ABCDEF3"]
    ok = ToolResultEvent(
        call_id="c", name="search", summary="", product_ids=ids, cards=[CATALOG_CARD, other]
    )
    assert [card.product_id for card in ok.cards] == ids[:2]
    for cards, product_ids in [
        ([other, CATALOG_CARD], ids),  # out of order
        ([CATALOG_CARD], ["B07ABCDEF2"]),  # not one of the IDs
        ([CATALOG_CARD, CATALOG_CARD], ids),  # twice
        ([PARTNER_CARD], ["gid://shopify/p/1"]),  # a partner card: the report carries those
    ]:
        with pytest.raises(ValidationError):
            ToolResultEvent(call_id="c", name="x", summary="", product_ids=product_ids, cards=cards)


def test_a_repeated_id_orders_its_card_by_its_first_place():
    # The review's M13: `result_cards` orders cards by an ID's first occurrence; a repeated ID
    # must not fail a turn over a UI field.
    other = CATALOG_CARD.model_copy(update={"product_id": "B07ABCDEF2"})
    event = ToolResultEvent(
        call_id="c",
        name="search",
        summary="",
        product_ids=["B07ABCDEF1", "B07ABCDEF2", "B07ABCDEF1"],
        cards=[CATALOG_CARD, other],
    )
    assert [card.product_id for card in event.cards] == ["B07ABCDEF1", "B07ABCDEF2"]


def test_parse_event_rejects_an_unknown_type():
    with pytest.raises(ValidationError):
        parse_event({"type": "nope", "label": "x"})


def test_error_event_code_defaults_to_internal():
    assert ErrorEvent(message="x").code == "internal"
    with pytest.raises(ValidationError):
        ErrorEvent(message="x", code="nope")


def test_done_event_trace_id_is_optional():
    assert DoneEvent(cost_usd=0).trace_id is None


def test_state_event_needs_a_token():
    with pytest.raises(ValidationError):
        StateEvent(state="")


# --- ledger --------------------------------------------------------------------------------


def test_ledger_entry_defaults_and_free_calls_cost_nothing():
    fields = {
        "time": WHEN,
        "who": "agent",
        "purpose": "answer",
        "provider": "roar",
        "model": "gemma-4-26b",
        "request_id": None,
        "cost_usd": 0,
        "cost_source": "free",
    }
    entry = LedgerEntry(**fields)
    assert (entry.input_tokens, entry.output_tokens, entry.pixels) == (0, 0, 0)
    with pytest.raises(ValidationError, match="free"):
        LedgerEntry(**(fields | {"cost_usd": 0.01}))


def test_ledger_entry_trace_id_is_optional_and_ledger_is_structural():
    class _L:
        def record(self, entry): ...

        def spend_by_day(self, since, tz):
            return {}

    assert isinstance(_L(), Ledger)
    assert not isinstance(_Retriever(), Ledger)
    entry = LedgerEntry(
        time=WHEN,
        who="agent",
        purpose="answer",
        provider="roar",
        model="m",
        request_id=None,
        cost_usd=0,
        cost_source="free",
    )
    assert entry.trace_id is None


# --- protocols -----------------------------------------------------------------------------


class _Embedder:
    model = "fake"
    dim = 4

    def embed_documents(self, texts):
        return [[0.0] * 4 for _ in texts]

    def embed_images(self, images):
        return [[0.0] * 4 for _ in images]

    def embed_query(self, text):
        return [0.0] * 4


class _Retriever:
    def search(self, request):
        return []

    def facets(self, request):
        return []

    def get_products(self, ids):
        return []


class _PartnerCatalog:
    def search(self, query, *, image=None, price_max=None, limit=20):
        return []

    def get(self, partner_id):
        return None


def test_protocols_match_structurally():
    assert isinstance(_Embedder(), Embedder)
    assert isinstance(_Retriever(), Retriever)
    assert isinstance(_PartnerCatalog(), PartnerCatalog)
    assert not isinstance(_Retriever(), Embedder)


def test_the_openai_client_is_a_chat_client():
    # Built offline: constructing the client makes no request.
    assert isinstance(OpenAI(api_key="test", base_url="http://localhost:9/v1"), ChatClient)
    assert not isinstance(_Retriever(), ChatClient)
