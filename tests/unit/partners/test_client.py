"""Synthetic catalog responses only; no real merchant records, keys, or network calls."""

import base64
import copy
import io
import json

import httpx
import pytest
from PIL import Image

from nackshop.contracts.partners import PartnerCatalog, PartnerProduct, PartnerReport
from nackshop.partners.client import ENDPOINT, CatalogError, ShopifyCatalogClient
from nackshop.partners.normalize import MINOR_EXPONENTS
from nackshop.partners.pricing import prepare_partner_listings

PROFILE = "https://agent.example/ucp/profile.json"
PRODUCT_ID = "gid://shopify/p/synthetic-product"


def variant(name="one", **updates):
    return {
        "id": f"gid://shopify/ProductVariant/{name}",
        "title": "Synthetic S100 blue 128 GB",
        "seller": {"id": f"gid://shopify/Shop/{name}", "name": f"Merchant {name}"},
        "price": {"amount": 12345, "currency": "USD"},
        "condition": ["new"],
        "url": f"https://merchant.example/{name}?variant={name}&shcgid=keep&shclid=also-keep",
        "source": "shopify",
        "availability": {"available": True},
        "options": [{"name": "Color", "label": "Blue"}, {"name": "Capacity", "label": "128 GB"}],
        **updates,
    }


def product(*variants, **updates):
    return {
        "id": PRODUCT_ID,
        "title": "Synthetic S100",
        "media": [{"type": "image", "url": "https://images.example/product.jpg"}],
        "variants": list(variants) if variants else [variant()],
        "options": [{"name": "Color", "values": [{"label": "Blue"}, {"label": "Red"}]}],
        "description": {"plain": "Synthetic description not needed in the shared record"},
        "metadata": {"top_features": ["Synthetic feature"]},
        **updates,
    }


def catalog(data=None, *, reply=None, status=200, headers=None):
    requests = []

    def handle(request):
        requests.append(request)
        if reply is not None:
            return reply(request)
        body = {
            "jsonrpc": "2.0",
            "id": json.loads(request.content)["id"],
            "result": {
                "structuredContent": data if data is not None else {"products": [product()]}
            },
        }
        return httpx.Response(status, json=body, headers=headers)

    http = httpx.Client(transport=httpx.MockTransport(handle), follow_redirects=True)
    return ShopifyCatalogClient(PROFILE, http), requests, http


def arguments(request):
    return json.loads(request.content)["params"]["arguments"]


def test_existing_protocol_profile_and_single_page_no_hidden_calls_or_mutation():
    raw = {"products": [product()], "pagination": {"has_next_page": True, "cursor": "opaque"}}
    before = copy.deepcopy(raw)
    client, calls, http = catalog(raw)
    result = client.search("synthetic blue device", limit=20)
    assert isinstance(client, PartnerCatalog)
    assert len(calls) == 1 and len(result) == 1 and isinstance(result[0], PartnerProduct)
    request = calls[0]
    assert str(request.url) == ENDPOINT and request.method == "POST"
    assert arguments(request) == {
        "meta": {"ucp-agent": {"profile": PROFILE}},
        "catalog": {
            "query": "synthetic blue device",
            "pagination": {"limit": 20},
            "sources": ["shopify", "external"],
        },
    }
    assert request.extensions["timeout"]["read"] == 10
    assert raw == before and not http.is_closed
    offer = result[0].offers[0]
    assert offer.price == 123.45 and offer.url == raw["products"][0]["variants"][0]["url"]
    assert offer.merchant == "Merchant one" and offer.condition == "new"
    assert offer.inferred_fields == ["condition", "options"]
    assert result[0].image_url == "https://images.example/product.jpg"
    assert result[0].attributes["inferred:offer:0:Color"] == "Blue"
    assert "Color" not in result[0].attributes and "description" not in result[0].attributes


def test_detail_expands_sellers_once_and_keeps_sources_conditions_and_currencies():
    raw = product(
        variant("one"),
        variant(
            "two",
            source="external",
            condition=["secondhand"],
            price={"amount": 12000, "currency": "JPY"},
        ),
    )
    client, calls, _ = catalog({"product": raw})
    detail = client.get(PRODUCT_ID)
    assert len(calls) == 1 and json.loads(calls[0].content)["params"]["name"] == "get_product"
    assert arguments(calls[0])["catalog"] == {"id": PRODUCT_ID}
    assert len(detail.offers) == 2 and detail.source == "external"
    assert [(o.currency, o.price, o.condition) for o in detail.offers] == [
        ("USD", 123.45, "new"),
        ("JPY", 12000, "used"),
    ]
    assert detail.attributes["offer:0:source"] == "shopify"
    assert detail.attributes["offer:1:source"] == "external"


@pytest.mark.parametrize(
    "currency,amount,expected",
    [
        ("USD", 12345, 123.45),
        ("JPY", 12345, 12345),
        ("KRW", 12345, 12345),
        ("JOD", 12345, 12.345),
        ("KWD", 12345, 12.345),
        ("CLF", 12345, 1.2345),
        ("MGA", 12345, 123.45),
        ("MRU", 12345, 123.45),
        ("UYU", 12345, 123.45),
    ],
)
def test_prices_use_currency_specific_minor_units(currency, amount, expected):
    client, _, _ = catalog(
        {"products": [product(variant(price={"amount": amount, "currency": currency}))]}
    )
    offer = client.search("x")[0].offers[0]
    assert (offer.price, offer.currency) == (expected, currency)


def test_observed_currencies_have_known_exponents_and_unassigned_codes_have_none():
    observed = "USD AUD BDT BND CAD DOP EUR GBP GEL INR JOD KES THB TZS UYU".split()
    assert all(c in MINOR_EXPONENTS for c in observed)
    assert all(c not in MINOR_EXPONENTS for c in ["ZZZ", "XAU", "XXX", "usd"])


@pytest.mark.parametrize(
    "money",
    [
        None,
        {},
        {"amount": 100},
        {"amount": 100, "currency": "ZZZ"},
        {"amount": 100, "currency": "XAU"},
        {"amount": 100, "currency": "usd"},
        {"amount": "100", "currency": "USD"},
        {"amount": 100.0, "currency": "USD"},
        {"amount": True, "currency": "USD"},
        {"amount": 0, "currency": "USD"},
        {"amount": -100, "currency": "USD"},
        {"amount": 10**1000, "currency": "USD"},
    ],
)
def test_unusable_prices_are_not_replaced_by_list_price_or_product_range(money):
    raw = product(
        variant(price=money, list_price={"amount": 100, "currency": "USD"}),
        price_range={"min": {"amount": 100, "currency": "USD"}},
    )
    client, calls, _ = catalog({"products": [raw]})
    assert client.search("x") == [] and len(calls) == 1


@pytest.mark.parametrize(
    "condition,expected",
    [
        (["new"], "new"),
        (["secondhand"], "used"),
        ([], "unknown"),
        (None, "unknown"),
        (["new", "secondhand"], "unknown"),
        (["refurbished"], "unknown"),
        ("new", "unknown"),
        (["new", "new"], "unknown"),
        (["secondhand", "bad"], "unknown"),
    ],
)
def test_condition_is_mapped_only_from_the_leads_exact_values(condition, expected):
    client, _, _ = catalog({"products": [product(variant(condition=condition))]})
    assert client.search("x")[0].offers[0].condition == expected


def test_absent_condition_is_unknown_and_no_stock_claim_or_condition_is_invented():
    raw = variant()
    del raw["condition"], raw["availability"], raw["source"], raw["options"]
    client, _, _ = catalog({"products": [product(raw)]})
    record = client.search("x")[0]
    assert record.offers[0].condition == "unknown" and not record.offers[0].inferred_fields
    assert record.source == "shopify"
    assert prepare_partner_listings([record], None).listings[0].condition_hint is None


def test_usd_budget_is_rechecked_per_offer_and_foreign_amount_is_not_compared_to_dollars():
    raw = product(
        variant("a", price={"amount": 1000, "currency": "USD"}),
        variant("b", price={"amount": 1001, "currency": "USD"}),
        variant("c", price={"amount": 1, "currency": "EUR"}),
    )
    client, calls, _ = catalog({"products": [raw]})
    record = client.search("x", price_max=10.009)[0]
    assert [o.merchant for o in record.offers] == ["Merchant a"]
    assert record.attributes["excluded_offer_count"] == "2"
    sent = arguments(calls[0])["catalog"]
    assert sent["context"] == {"currency": "USD"} and sent["filters"] == {"price": {"max": 1000}}
    assert not any(
        key in json.dumps(sent) for key in ["ships_to", "address", "postal", "ip", "attributes"]
    )


def test_offer_evidence_reaches_the_existing_listing_and_report_without_new_fields():
    from datetime import UTC, datetime

    from nackshop.agent.partners import compact_report

    raw = product(
        variant("invalid", price=None),
        variant("blue", title="S100 Blue", options=[{"name": "Color", "label": "Blue"}]),
        variant("red", title="S100 Red", options=[{"name": "Color", "label": "Red"}]),
    )
    client, _, _ = catalog({"products": [raw]})
    record = client.search("x")[0]
    prepared = prepare_partner_listings([record], None)
    assert "Blue" in prepared.listings[0].title and "Red" not in prepared.listings[0].title
    assert "Red" in prepared.listings[1].title and "Blue" not in prepared.listings[1].title
    assert "Shopify-inferred selected Color" in prepared.listings[0].title
    assert prepared.listings[0].condition_hint == "new (Shopify-inferred condition)"
    report = PartnerReport(
        query_understood="x",
        records=[record],
        text="Synthetic report",
        created_at=datetime.now(UTC),
        catalog_calls=1,
    )
    compact = compact_report(report)["records"][0]
    assert compact["attributes"]["inferred:offer:1:Color"] == "Red"
    assert compact["offers"][0]["inferred_fields"] == ["condition", "options"]


@pytest.mark.parametrize(
    "updates",
    [
        {"seller": None},
        {"seller": {"name": " "}},
        {"source": "unknown"},
        {"availability": {"available": False}},
        {"url": "javascript:alert(1)"},
        {"url": "https://user:secret@merchant.example/p"},
        {"url": "https://merchant.example/a b"},
        {"url": None},
    ],
)
def test_bad_offer_does_not_destroy_other_valid_offers(updates):
    client, _, _ = catalog({"products": [product(variant("bad", **updates), variant("good"))]})
    result = client.search("x")[0]
    assert len(result.offers) == 1 and result.offers[0].merchant == "Merchant good"
    assert result.attributes["excluded_offer_count"] == "1"


def test_missing_image_is_allowed_and_only_valid_image_media_are_used():
    client, _, _ = catalog(
        {"products": [product(media=[{"type": "video", "url": "https://images.example/v"}])]}
    )
    assert client.search("x")[0].image_url is None
    client, _, _ = catalog(
        {
            "products": [
                product(
                    variant(media=[{"type": "image", "url": "https://images.example/v.jpg"}]),
                    media=[],
                )
            ]
        }
    )
    assert client.search("x")[0].image_url == "https://images.example/v.jpg"


def test_product_ids_are_never_truncated_or_grouped_by_title():
    valid = product(id="x" * 200)
    client, _, _ = catalog({"products": [product(id="x" * 201), valid, product(id="other"), None]})
    records = client.search("x")
    assert [r.partner_id for r in records] == ["x" * 200, "other"]
    assert records[0].title == records[1].title


def test_exact_repeats_are_deduplicated_and_conflicting_group_ids_are_not_chosen_arbitrarily():
    item = variant()
    raw = product(item, copy.deepcopy(item))
    client, _, _ = catalog({"products": [raw, copy.deepcopy(raw)]})
    records = client.search("x")
    assert len(records) == len(records[0].offers) == 1
    assert records[0].attributes["duplicate_offer_count"] == "1"
    client, _, _ = catalog({"products": [product(), product(title="Conflicting product")]})
    assert client.search("x") == []


def test_limit_is_enforced_even_if_server_returns_too_many_and_zero_makes_no_call():
    client, calls, _ = catalog({"products": [product(id=str(i)) for i in range(4)]})
    assert len(client.search("x", limit=2)) == 2 and len(calls) == 1
    assert client.search("", limit=0) == [] and len(calls) == 1


@pytest.mark.parametrize("data", [{"product": None}, {"messages": [{"code": "not_found"}]}])
def test_detail_missing_product_returns_none(data):
    client, calls, _ = catalog(data)
    assert client.get(PRODUCT_ID) is None and len(calls) == 1


def test_detail_never_returns_another_product_and_never_substitutes_search():
    client, calls, _ = catalog({"product": product(id="unexpected")})
    with pytest.raises(CatalogError, match="different product ID"):
        client.get(PRODUCT_ID)
    assert len(calls) == 1


@pytest.mark.parametrize("status", [301, 302, 401, 403, 429, 500, 503])
def test_http_failures_and_redirects_raise_without_retry_or_false_empty_results(status):
    client, calls, _ = catalog(status=status, headers={"Location": "https://elsewhere.example"})
    with pytest.raises(CatalogError):
        client.search("x")
    assert len(calls) == 1


@pytest.mark.parametrize(
    "failure", ["rpc", "id", "version", "tool", "structured", "ucp", "products", "json"]
)
def test_malformed_envelopes_and_protocol_failures_are_visible(failure):
    def reply(request):
        if failure == "json":
            return httpx.Response(200, text="not JSON")
        body = {
            "jsonrpc": "2.0",
            "id": json.loads(request.content)["id"],
            "result": {"structuredContent": {"products": []}},
        }
        if failure == "rpc":
            body["error"] = {"code": -1, "message": "Untrusted secret error text"}
        elif failure == "id":
            body["id"] = "wrong"
        elif failure == "version":
            body["jsonrpc"] = "wrong"
        elif failure == "tool":
            body["result"]["isError"] = True
        elif failure == "structured":
            body["result"] = {"content": [{"type": "text", "text": '{"products":[]}'}]}
        elif failure == "ucp":
            body["result"]["structuredContent"]["ucp"] = {"status": "error"}
        else:
            body["result"]["structuredContent"]["products"] = {}
        return httpx.Response(200, json=body)

    client, calls, _ = catalog(reply=reply)
    with pytest.raises(CatalogError) as error:
        client.search("x")
    assert len(calls) == 1 and "Untrusted secret" not in str(error.value)


def test_duplicate_json_keys_are_rejected_and_empty_success_remains_distinguishable():
    client, _, _ = catalog(reply=lambda _: httpx.Response(200, text='{"result": {}, "result": {}}'))
    with pytest.raises(CatalogError):
        client.search("x")
    client, _, _ = catalog({"products": []})
    assert client.search("x") == []


def test_transport_failure_and_response_size_limit_are_bounded(monkeypatch):
    def timeout(request):
        raise httpx.ReadTimeout("synthetic failure", request=request)

    client, calls, _ = catalog(reply=timeout)
    with pytest.raises(CatalogError):
        client.search("x")
    assert len(calls) == 1
    monkeypatch.setattr("nackshop.partners.client.MAX_RESPONSE_BYTES", 8)
    client, calls, _ = catalog()
    with pytest.raises(CatalogError, match="size limit"):
        client.search("x")
    assert len(calls) == 1


@pytest.mark.parametrize(
    "kwargs",
    [
        {"limit": 51},
        {"limit": -1},
        {"limit": True},
        {"limit": 1.5},
        {"price_max": 0},
        {"price_max": -1},
        {"price_max": True},
        {"price_max": float("nan")},
        {"price_max": float("inf")},
        {"price_max": "20"},
        {"image": b"bad image"},
        {"image": b""},
    ],
)
def test_invalid_arguments_fail_before_network(kwargs):
    client, calls, _ = catalog()
    with pytest.raises(ValueError):
        client.search("x", **kwargs)
    assert calls == []


@pytest.mark.parametrize(
    "profile",
    [
        "",
        "http://agent.example/profile.json",
        "https://user:pw@agent.example/profile.json",
        "https://agent.example/profile.json#section",
        "not a URL",
        "https://shopify.dev/ucp/agent-profiles/examples/2026-08-25/valid-with-capabilities.json",
    ],
)
def test_a_configurable_hosted_profile_is_required(profile):
    with pytest.raises(ValueError):
        ShopifyCatalogClient(profile)


def test_invalid_ids_or_empty_search_do_not_send_requests():
    client, calls, _ = catalog()
    for partner_id in ["", " ", "x" * 201, None]:
        with pytest.raises(ValueError):
            client.get(partner_id)
    with pytest.raises(ValueError):
        client.search(" ")
    assert not calls


@pytest.mark.parametrize("query", ["", "blue synthetic device"])
def test_image_search_uses_inline_bytes_without_exif_or_location_and_one_call(query):
    image = Image.new("RGB", (1200, 600), "blue")
    exif = Image.Exif()
    exif[270] = "Private original metadata"
    original = io.BytesIO()
    image.save(original, format="JPEG", exif=exif)
    client, calls, _ = catalog()
    client.search(query, image=original.getvalue())
    sent = arguments(calls[0])["catalog"]
    assert len(calls) == 1 and ("query" in sent) == bool(query)
    assert "context" not in sent and "filters" not in sent
    payload = sent["like"][0]["image"]
    assert payload["content_type"] == "image/jpeg"
    with Image.open(io.BytesIO(base64.b64decode(payload["data"]))) as decoded:
        assert decoded.size == (1024, 512) and not decoded.getexif()


def test_default_http_client_is_lazy_and_closed_after_the_request(monkeypatch):
    client, calls, http = catalog()
    monkeypatch.setattr("nackshop.partners.client.httpx.Client", lambda: http)
    default = ShopifyCatalogClient(PROFILE)
    assert not calls and default.http is None
    assert default.search("x") and len(calls) == 1 and http.is_closed


def test_existing_service_builder_constructs_real_client_without_any_catalog_request():
    from nackshop.agent.services import build_services
    from nackshop.testing.services import make_settings

    services = build_services(make_settings(partner_profile_url=PROFILE))
    assert isinstance(services.partner_catalog, ShopifyCatalogClient)
    assert services.partner_catalog.profile_url == PROFILE
    assert services.partner_catalog.http is None


def test_existing_service_builder_still_skips_a_genuinely_stubbed_catalog(monkeypatch):
    from nackshop.agent import services as module
    from nackshop.contracts.stub import stub
    from nackshop.testing.services import make_settings

    @stub
    class UnfinishedCatalog:
        def __init__(self, *args):
            raise AssertionError("a stub must not be constructed")

    monkeypatch.setattr(module, "ShopifyCatalogClient", UnfinishedCatalog)
    assert module.build_services(make_settings(partner_profile_url=PROFILE)).partner_catalog is None


def test_product_option_values_are_not_misrepresented_as_a_selected_color():
    raw = product(variant(options=[]))
    client, _, _ = catalog({"products": [raw]})
    result = client.search("x")[0]
    assert not any(key.startswith("inferred:") for key in result.attributes)
    assert "options" not in result.offers[0].inferred_fields


def test_conflicting_selected_option_evidence_survives_for_the_judge():
    raw = product(
        variant(options=[{"name": "Color", "label": "Blue"}, {"name": "Color", "label": "Red"}])
    )
    client, _, _ = catalog({"products": [raw]})
    listing = prepare_partner_listings(client.search("x"), None).listings[0]
    assert "Blue / Red (conflicting labels)" in listing.title


def test_fx_exclusion_keeps_offer_configuration_aligned_to_the_correct_remaining_offer():
    raw = product(
        variant(
            "foreign",
            title="Foreign red",
            price={"amount": 1000, "currency": "EUR"},
            options=[{"name": "Color", "label": "Red"}],
        ),
        variant("usd", title="Native blue", options=[{"name": "Color", "label": "Blue"}]),
    )
    client, _, _ = catalog({"products": [raw]})
    prepared = prepare_partner_listings(client.search("x"), None)
    assert len(prepared.listings) == len(prepared.excluded) == 1
    assert "Native blue" in prepared.listings[0].title and "Red" not in prepared.listings[0].title


def test_a_plain_noninferred_condition_stays_plain():
    from nackshop.contracts.partners import PartnerOffer

    record = PartnerProduct(
        partner_id="synthetic",
        title="Synthetic item",
        image_url=None,
        source="shopify",
        offers=[
            PartnerOffer(
                merchant="Synthetic merchant",
                price=10,
                url="https://merchant.example/p",
                condition="new",
            )
        ],
    )
    listing = prepare_partner_listings([record], None).listings[0]
    assert listing.title == "Synthetic item" and listing.condition_hint == "new"
