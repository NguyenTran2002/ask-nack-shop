"""The fakes: FakeEmbedder, ScriptedLLM, FakePartnerCatalog, FixtureRetriever, simple_document
and skip_if_stub. They stand in for real services in every seat's tests, so they must satisfy the
contracts exactly."""

import json
import math
from datetime import UTC, datetime

import pytest
from openai.types.chat import ChatCompletion

from nackshop.contracts import STUB_SKIP_PREFIX, stub
from nackshop.contracts.colors import ColorRecord
from nackshop.contracts.llm import ChatClient
from nackshop.contracts.partners import PartnerCatalog, PartnerProduct
from nackshop.contracts.products import Price, ProductRecord
from nackshop.contracts.retrieval import (
    Embedder,
    FacetRequest,
    Retriever,
    SearchFilters,
    SearchRequest,
)
from nackshop.testing import (
    FakeEmbedder,
    FakePartnerCatalog,
    FixtureRetriever,
    ScriptedLLM,
    ScriptedReply,
    fixture_partner_products,
    simple_document,
)
from nackshop.testing.acceptance import skip_if_stub
from nackshop.testing.fixtures import (
    COMPARABLE_GROUP,
    QUIRKS_2020,
    fixture_colors,
    fixture_image,
    fixture_records,
)
from nackshop.testing.partners import SHARED_UNIVERSAL_PRODUCT, UNIVERSAL_PRODUCT_KEY
from nackshop.testing.retriever import UNKNOWN

BOTH = ["project-2020", "extended-2023"]

# --- FakeEmbedder -----------------------------------------------------------------------------


def _norm(vector: list[float]) -> float:
    return math.sqrt(sum(value * value for value in vector))


def test_fake_embedder_satisfies_the_contract():
    embedder = FakeEmbedder()
    assert isinstance(embedder, Embedder)
    assert embedder.model == "fake"
    assert embedder.dim == 1024
    assert FakeEmbedder(dim=8).dim == 8


def test_fake_embedder_is_deterministic_on_image_bytes():
    photo = fixture_image("project-2020", COMPARABLE_GROUP[0])
    first, second, other = FakeEmbedder().embed_images([photo, bytes(photo), b"another photo"])
    assert first == second
    assert first != other
    assert FakeEmbedder().embed_images([photo])[0] == first  # across instances too


def test_fake_embedder_vectors_are_unit_length_with_the_right_dimension():
    embedder = FakeEmbedder(dim=256)
    vectors = embedder.embed_documents(["red helmet", "blue helmet"])
    vectors += embedder.embed_images([b"\xff\xd8 not really a jpeg"])
    vectors.append(embedder.embed_query("helmet"))
    for vector in vectors:
        assert len(vector) == 256
        assert all(isinstance(value, float) for value in vector)
        assert abs(_norm(vector) - 1.0) < 1e-9


def test_fake_embedder_query_and_document_share_a_space():
    embedder = FakeEmbedder()
    assert embedder.embed_query("helmet") == embedder.embed_documents(["helmet"])[0]
    assert embedder.embed_query("helmet") != embedder.embed_query("Helmet")


def test_fake_embedder_counts_calls():
    embedder = FakeEmbedder()
    embedder.embed_documents(["a", "b", "c"])
    embedder.embed_images([b"x", b"y"])
    embedder.embed_query("q")
    assert embedder.calls == 3
    assert embedder.texts_embedded == 4
    assert embedder.images_embedded == 2


# --- ScriptedLLM ------------------------------------------------------------------------------


def test_scripted_llm_satisfies_the_contract():
    assert isinstance(ScriptedLLM([]), ChatClient)


def test_scripted_llm_returns_a_real_tool_call_completion():
    arguments = {"product_id": COMPARABLE_GROUP[0], "context": "for a 10-year-old"}
    llm = ScriptedLLM(
        [
            ScriptedReply(
                tool_calls=[("price_stats", arguments)], prompt_tokens=120, completion_tokens=7
            )
        ]
    )
    response = llm.chat.completions.create(model="m", messages=[{"role": "user", "content": "hi"}])
    assert isinstance(response, ChatCompletion)
    ChatCompletion.model_validate(response.model_dump())  # a well-formed completion
    choice = response.choices[0]
    assert choice.finish_reason == "tool_calls"
    assert choice.message.role == "assistant"
    (call,) = choice.message.tool_calls
    assert call.type == "function"
    assert call.function.name == "price_stats"
    assert isinstance(call.function.arguments, str)
    assert json.loads(call.function.arguments) == arguments
    assert call.id
    assert response.usage.prompt_tokens == 120
    assert response.usage.completion_tokens == 7
    assert response.usage.total_tokens == 127
    assert response.model == "m"


def test_scripted_llm_plays_text_and_several_tool_calls_in_order():
    llm = ScriptedLLM(
        [
            ScriptedReply(tool_calls=[("search", {"text": "a"}), ("search", {"text": "b"})]),
            ScriptedReply(content="Here you go."),
        ]
    )
    first = llm.chat.completions.create(model="m", messages=[])
    calls = first.choices[0].message.tool_calls
    assert [json.loads(call.function.arguments) for call in calls] == [{"text": "a"}, {"text": "b"}]
    assert len({call.id for call in calls}) == 2
    second = llm.chat.completions.create(model="m", messages=[])
    assert second.choices[0].message.content == "Here you go."
    assert second.choices[0].message.tool_calls is None
    assert second.choices[0].finish_reason == "stop"
    assert second.usage.prompt_tokens == 10 and second.usage.completion_tokens == 5


def test_scripted_llm_records_requests_as_copies():
    llm = ScriptedLLM([ScriptedReply(content="ok")])
    messages = [{"role": "user", "content": "first"}]
    llm.chat.completions.create(model="m", messages=messages, tools=[], temperature=0)
    messages.append({"role": "assistant", "content": "later"})
    assert llm.requests == [
        {
            "model": "m",
            "messages": [{"role": "user", "content": "first"}],
            "tools": [],
            "temperature": 0,
        }
    ]


def test_scripted_llm_raises_when_it_runs_out():
    llm = ScriptedLLM([ScriptedReply(content="only one")])
    llm.chat.completions.create(model="m", messages=[])
    with pytest.raises(AssertionError, match="ScriptedLLM ran out of replies"):
        llm.chat.completions.create(model="m", messages=[])


def test_scripted_llm_refuses_to_stream():
    llm = ScriptedLLM([ScriptedReply(content="ok")])
    with pytest.raises(AssertionError, match="stream"):
        llm.chat.completions.create(model="m", messages=[], stream=True)


# --- FakePartnerCatalog -----------------------------------------------------------------------


def test_fixture_partner_products():
    products = fixture_partner_products()
    assert len(products) == 8
    assert all(isinstance(product, PartnerProduct) for product in products)
    assert len({product.partner_id for product in products}) == 8
    shared = [
        product
        for product in products
        if product.attributes.get(UNIVERSAL_PRODUCT_KEY) == SHARED_UNIVERSAL_PRODUCT
    ]
    assert len(shared) == 2
    conditions = {offer.condition for product in shared for offer in product.offers}
    assert {"new", "used"} <= conditions


def test_fake_partner_catalog_satisfies_the_contract_and_counts_calls():
    catalog = FakePartnerCatalog(fixture_partner_products())
    assert isinstance(catalog, PartnerCatalog)
    assert catalog.calls == 0
    catalog.search("x")
    assert catalog.calls == 1
    catalog.search("helmet", price_max=30)
    catalog.get("nope")
    assert catalog.calls == 3
    assert [request["method"] for request in catalog.requests] == ["search", "search", "get"]
    assert catalog.requests[1]["query"] == "helmet"


def test_fake_partner_catalog_matches_title_substrings():
    catalog = FakePartnerCatalog(fixture_partner_products())
    hits = catalog.search("SWEATSAVER")
    assert hits and all("sweatsaver" in hit.title.lower() for hit in hits)
    assert catalog.search("no such product anywhere") == []
    assert len(catalog.search("", limit=3)) == 3


def test_fake_partner_catalog_price_max_keeps_products_with_a_cheap_enough_offer():
    catalog = FakePartnerCatalog(fixture_partner_products())
    hits = catalog.search("", price_max=20)
    assert hits
    assert all(min(offer.price for offer in hit.offers) <= 20 for hit in hits)


def test_fake_partner_catalog_get_returns_copies():
    products = fixture_partner_products()
    catalog = FakePartnerCatalog(products)
    found = catalog.get(products[0].partner_id)
    assert found == products[0]
    found.title = "changed"
    assert catalog.get(products[0].partner_id).title == products[0].title
    assert catalog.get("missing") is None


# --- FixtureRetriever -------------------------------------------------------------------------


@pytest.fixture(scope="module")
def records() -> list[ProductRecord]:
    return fixture_records("project-2020") + fixture_records("extended-2023")


@pytest.fixture(scope="module")
def images(records) -> dict[str, bytes]:
    return {record.id: fixture_image(record.catalog, record.id) for record in records}


@pytest.fixture(scope="module")
def retriever(records, images) -> FixtureRetriever:
    return FixtureRetriever(records, fixture_colors(), images)


def _search(retriever, text="helmet", *, image=None, sort="relevance", k=50, **filters):
    request = SearchRequest(
        text=text, image=image, filters=SearchFilters(**filters), sort=sort, k=k
    )
    return retriever.search(request)


def test_fixture_retriever_satisfies_the_contract(retriever):
    assert isinstance(retriever, Retriever)


def test_keyword_search_scores_by_word_overlap(retriever):
    hits = _search(retriever, "Triple Eight Sweatsaver helmet")
    assert hits
    assert {hit.product_id for hit in hits[: len(COMPARABLE_GROUP)]} == set(COMPARABLE_GROUP)
    scores = [hit.score for hit in hits]
    assert scores == sorted(scores, reverse=True)
    assert all(hit.score > 0 for hit in hits)
    tied = [hit.product_id for hit in hits if hit.score == hits[0].score]
    assert tied == sorted(tied)


def test_search_respects_k(retriever):
    assert len(_search(retriever, "helmet", k=2)) == 2


def test_hits_carry_record_and_color_fields(retriever, records):
    colors = {color.product_id: color for color in fixture_colors()}
    by_id = {record.id: record for record in records}
    for hit in _search(retriever, "helmet"):
        record = by_id[hit.product_id]
        assert hit.title == record.title
        assert hit.price == record.price
        assert hit.catalog == record.catalog
        assert hit.color_primary == colors[hit.product_id].color_primary


def test_default_filters_search_only_the_2020_catalog(retriever):
    hits = _search(retriever, "toys games puzzle")
    assert hits and {hit.catalog for hit in hits} == {"project-2020"}
    both = _search(retriever, "toys games puzzle", catalogs=BOTH)
    assert {hit.catalog for hit in both} == set(BOTH)
    only_2023 = _search(retriever, "toys games puzzle", catalogs=["extended-2023"])
    assert only_2023 and {hit.catalog for hit in only_2023} == {"extended-2023"}


def test_price_max_holds_on_every_hit(retriever):
    hits = _search(retriever, "helmet", price_max=35)
    assert hits
    assert all(hit.price is not None and hit.price.low <= 35 for hit in hits)
    # A range overlapping the bound is kept: $29.44 - $49.99 has a price at or under $35.
    assert "B07944PNH6" in {hit.product_id for hit in hits}


def test_price_min_keeps_ranges_reaching_it(retriever):
    hits = _search(retriever, "helmet", price_min=45)
    assert hits
    assert all(hit.price is not None and hit.price.high >= 45 for hit in hits)
    assert "B07944PNH6" in {hit.product_id for hit in hits}


def test_products_without_a_price_fail_any_price_filter(retriever):
    unpriced = set(QUIRKS_2020["missing_price"])
    hits = _search(retriever, "toys games", price_min=0, catalogs=BOTH)
    assert not unpriced & {hit.product_id for hit in hits}
    assert unpriced & {hit.product_id for hit in _search(retriever, "toys games", k=50)}


def test_colors_filter_matches_primary_or_secondary(retriever):
    for color in ("black", "red", "blue"):
        hits = _search(retriever, "helmet skateboarding toys games", colors=[color], catalogs=BOTH)
        assert hits
        assert all(color in (hit.color_primary, hit.color_secondary) for hit in hits)
    # A product whose secondary color is asked for is found by it.
    two_tone = next(color for color in fixture_colors() if color.color_secondary is not None)
    (record,) = retriever.get_products([two_tone.product_id])
    hits = _search(retriever, record.title, colors=[two_tone.color_secondary], catalogs=BOTH)
    assert two_tone.product_id in {hit.product_id for hit in hits}


def test_category_prefix_age_and_rating_filters(retriever):
    hits = _search(retriever, "toys games", category_prefix=["Toys & Games"], catalogs=BOTH)
    assert hits and all(hit.category_path[:1] == ["Toys & Games"] for hit in hits)
    deep = ["Toys & Games", "Puzzles"]
    hits = _search(retriever, "puzzle", category_prefix=deep, catalogs=BOTH)
    assert hits and all(hit.category_path[:2] == deep for hit in hits)

    hits = _search(retriever, "toys games", age_months=24, catalogs=BOTH)
    found = {hit.product_id for hit in hits}
    assert "B00TV3NLVW" in found  # 0 months and up: an open upper bound
    assert "B07DD1KVVY" not in found  # 3-10 months
    # A listing that states no age is kept (F23 amended by F73: "not stated" is not "doesn't
    # match"), and its hit says it has none.
    assert "B076QM9P5W" in found  # Littlest Pet Shop Cat Hideaway: no age
    ages = {hit.product_id: hit.age for hit in hits}
    assert ages["B076QM9P5W"] is None and ages["B00TV3NLVW"].raw == "0monthsandup"
    for product in retriever.get_products(sorted(found)):
        if product.age is None:
            continue
        low, high = product.age.min_months, product.age.max_months
        assert (low is None or low <= 24) and (high is None or 24 <= high)
    # Price and rating stay strict: a product without the field fails them.
    priced = _search(retriever, "toys games", price_max=1000, catalogs=BOTH)
    assert "B076QM9P5W" not in {hit.product_id for hit in priced}  # no price

    hits = _search(retriever, "toys games", min_rating=4.5, catalogs=BOTH)
    assert hits and all(hit.rating is not None and hit.rating >= 4.5 for hit in hits)


def test_sorts(retriever):
    asc = _search(retriever, "helmet", sort="price_asc")
    priced = [hit.price.low for hit in asc if hit.price is not None]
    assert priced == sorted(priced)
    assert all(hit.price is None for hit in asc[len(priced) :])  # unpriced last

    desc = _search(retriever, "helmet", sort="price_desc")
    priced = [hit.price.low for hit in desc if hit.price is not None]
    assert priced == sorted(priced, reverse=True)
    assert all(hit.price is None for hit in desc[len(priced) :])

    rated = _search(retriever, "toys games", sort="rating", catalogs=BOTH)
    ratings = [hit.rating for hit in rated if hit.rating is not None]
    assert ratings and ratings == sorted(ratings, reverse=True)
    assert all(hit.rating is None for hit in rated[len(ratings) :])


def _priced(pid: str, title: str, price: float | None, rating: float | None = None):
    return ProductRecord(
        id=pid,
        catalog="project-2020",
        title=title,
        price=Price(low=price, high=price, raw=f"${price:.2f}", listed_year=2020)
        if price
        else None,
        rating=rating,
    )


def test_sort_ties_go_by_product_id_not_relevance():
    retriever = FixtureRetriever(
        [
            _priced("B000000002", "tie thing extra words", 5.0, rating=4.0),  # score 4
            _priced("B000000001", "tie thing", 5.0, rating=4.0),  # score 2
            _priced("B000000004", "tie thing extra words", None),  # score 4
            _priced("B000000003", "tie thing", None),  # score 2
        ]
    )

    def order(sort):
        request = SearchRequest(text="tie thing extra words", sort=sort)
        return [hit.product_id for hit in retriever.search(request)]

    assert order("relevance") == ["B000000002", "B000000004", "B000000001", "B000000003"]
    by_id = ["B000000001", "B000000002", "B000000003", "B000000004"]
    assert order("price_asc") == by_id  # equal prices by ID, then unpriced by ID
    assert order("price_desc") == by_id
    assert order("rating") == by_id  # equal ratings by ID, then unrated by ID


@pytest.mark.parametrize("sort", ["price_asc", "price_desc", "rating"])
def test_k_is_applied_after_sorting(retriever, sort):
    text = "Triple Eight Sweatsaver Liner Skateboarding Helmet puzzle"
    every = _search(retriever, text, sort=sort, catalogs=BOTH, k=50)
    assert 2 < len(every) < 50  # k=50 saw every match
    top = _search(retriever, text, sort=sort, catalogs=BOTH, k=2)
    assert [hit.product_id for hit in top] == [hit.product_id for hit in every[:2]]
    most_relevant = {hit.product_id for hit in _search(retriever, text, catalogs=BOTH, k=2)}
    assert {hit.product_id for hit in top} != most_relevant  # truncating first would differ


def test_own_image_bytes_return_the_product_first(retriever, images):
    for product_id in (COMPARABLE_GROUP[0], "B01GINVN1W"):
        hits = _search(retriever, None, image=images[product_id], catalogs=BOTH)
        assert hits[0].product_id == product_id
        # With text too, the exact photo still wins.
        hits = _search(retriever, "helmet toys games", image=images[product_id], catalogs=BOTH)
        assert hits[0].product_id == product_id
    assert _search(retriever, None, image=b"a photo of something else", catalogs=BOTH) == []


def test_get_products_keeps_the_asked_order_and_drops_unknown_ids(retriever):
    ids = ["B01MYTOKV8", "B01GINVN1W", "B000000000", "B0039TJYSS"]  # not in sorted order
    assert ids[:2] + ids[3:] != sorted(ids[:2] + ids[3:])
    products = retriever.get_products(ids)
    assert [product.id for product in products] == [ids[0], ids[1], ids[3]]
    assert all(isinstance(product, ProductRecord) for product in products)
    products[0].title = "changed"
    assert retriever.get_products([ids[0]])[0].title != "changed"


def _assert_facet_order(counts):
    assert len({count.value for count in counts}) == len(counts)
    assert [(-c.count, c.value) for c in counts] == sorted((-c.count, c.value) for c in counts)


def test_single_valued_facets_count_each_matching_product_once(retriever):
    filters = SearchFilters(catalogs=BOTH, price_max=50)
    total = len(retriever.search(SearchRequest(text="toys games", filters=filters, k=50)))
    assert 0 < total < 50  # k=50 saw every match
    for field in ("category", "brand", "price_band"):
        counts = retriever.facets(FacetRequest(field=field, filters=filters, text="toys games"))
        assert sum(count.count for count in counts) == total, field
        _assert_facet_order(counts)


@pytest.mark.parametrize(
    ("text", "filters"),
    [
        ("helmet", {}),
        ("toys games helmet skateboarding", {"catalogs": BOTH}),
        ("toys games", {"catalogs": BOTH, "price_max": 50}),
    ],
)
def test_color_facet_counts_equal_color_filter_hits(retriever, text, filters):
    """A color's count is what filtering on that color returns under the same filters, so a
    two-tone product counts under both its colors (the `colors` filter matches either)."""
    counts = retriever.facets(
        FacetRequest(field="color", filters=SearchFilters(**filters), text=text)
    )
    _assert_facet_order(counts)
    matching = retriever.search(SearchRequest(text=text, filters=SearchFilters(**filters), k=50))
    assert 0 < len(matching) < 50  # k=50 saw every match
    two_tone = sum(1 for hit in matching if hit.color_secondary is not None)
    assert two_tone > 0
    assert sum(count.count for count in counts) == len(matching) + two_tone
    for count in counts:
        if count.value == UNKNOWN:  # not a color the filter can ask for
            continue
        request = SearchRequest(
            text=text, filters=SearchFilters(**filters, colors=[count.value]), k=50
        )
        assert len(retriever.search(request)) == count.count, count.value


def test_facets_without_text_count_every_filtered_product(retriever, records):
    counts = retriever.facets(FacetRequest(field="category", filters=SearchFilters(catalogs=BOTH)))
    assert sum(count.count for count in counts) == len(records)
    values = {count.value for count in counts}
    assert "Toys & Games" in values and UNKNOWN in values
    deeper = retriever.facets(
        FacetRequest(field="category", filters=SearchFilters(category_prefix=["Toys & Games"]))
    )
    assert "Puzzles" in {count.value for count in deeper}


def test_fixture_retriever_rejects_duplicate_ids(records):
    with pytest.raises(ValueError, match="duplicate"):
        FixtureRetriever([records[0], records[0]])


def test_fixture_retriever_works_without_colors_or_images(records):
    retriever = FixtureRetriever(records)
    hits = retriever.search(SearchRequest(text="helmet"))
    assert hits and all(hit.color_primary is None for hit in hits)
    hits = retriever.search(SearchRequest(text="helmet", filters=SearchFilters(colors=["black"])))
    assert hits == []


def test_price_overlap_rule_on_a_hand_made_range():
    record = ProductRecord(
        id="B000RANGE1",
        catalog="project-2020",
        title="Range thing",
        price=Price(low=10, high=20, raw="$10.00 - $20.00", listed_year=2020),
    )
    retriever = FixtureRetriever([record])

    def found(**filters):
        request = SearchRequest(text="range", filters=SearchFilters(**filters))
        return [hit.product_id for hit in retriever.search(request)]

    assert found(price_max=10) == ["B000RANGE1"]
    assert found(price_max=9.99) == []
    assert found(price_min=20) == ["B000RANGE1"]
    assert found(price_min=20.01) == []
    assert found(price_min=12, price_max=15) == ["B000RANGE1"]


# --- simple_document --------------------------------------------------------------------------


def test_simple_document_is_deterministic_and_has_title_category_and_colors():
    record = fixture_records("project-2020")[0]
    color = next(c for c in fixture_colors() if c.product_id == record.id)
    text = simple_document(record, color)
    assert text == simple_document(record, color)
    assert record.title in text
    assert " > ".join(record.category_path) in text
    assert color.color_primary in text
    assert simple_document(record) != text
    assert "nan" not in simple_document(record).lower().split()


def test_simple_document_refuses_another_products_color():
    record = fixture_records("project-2020")[0]
    other = ColorRecord(
        product_id="B000000000",
        color_primary="red",
        color_secondary=None,
        model="fixture",
        prompt_version="v",
        created_at=datetime(2026, 12, 7, tzinfo=UTC),
    )
    with pytest.raises(ValueError):
        simple_document(record, other)


# --- skip_if_stub -----------------------------------------------------------------------------


def test_skip_if_stub_skips_with_the_stub_prefix():
    @stub
    def unfinished():
        raise NotImplementedError

    with pytest.raises(pytest.skip.Exception, match=f"^{STUB_SKIP_PREFIX} unfinished"):
        skip_if_stub(len, unfinished)


def test_skip_if_stub_lets_real_code_through():
    def finished():
        return 1

    skip_if_stub(finished, FakeEmbedder())
