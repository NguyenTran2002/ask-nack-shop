"""`GET /api/products/{catalog}/{product_id}` (the product detail view's data, F54) and the
builder behind it, `nackshop.api.detail`: found in either catalog, refused as not found, limited
per client apart from chat, a clean error when the catalog can't be read, and nothing that
presents the store as Amazon or links to a source listing."""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pymongo.errors import ServerSelectionTimeoutError

from nackshop.api.app import DETAIL_CACHE, NOT_FOUND_TEXT, create_app, detail_limits
from nackshop.api.detail import age_text, build_detail, names_marketplace
from nackshop.api.guards import RateLimiter
from nackshop.api.sse import parse_sse
from nackshop.api.store import MemoryTraceStore
from nackshop.contracts.colors import ColorRecord
from nackshop.contracts.detail import ProductDetail, SpecRow
from nackshop.contracts.products import Age, Price, ProductRecord
from nackshop.testing.fixtures import fixture_records
from nackshop.testing.services import Kit, make_kit

LONGBOARD = "B07KMVJJK7"  # project-2020: a source URL, an ASIN line, a sales rank, the fit bullet
MOTHMAN = "B09X9XW42H"  # extended-2023: a rating, a brand, an age, a rank table in its specs


@pytest.fixture
def kit() -> Kit:
    return make_kit()


@pytest.fixture
def client(kit: Kit):
    app = create_app(settings=kit.settings, services=kit.services, traces=MemoryTraceStore())
    with TestClient(app) as client:
        yield client


def get(client: TestClient, catalog: str, product_id: str):
    return client.get(f"/api/products/{catalog}/{product_id}")


def refused(resp, status: int, code: str) -> str:
    """The response is one `error` event, the API's refusal shape; returns its message."""
    assert resp.status_code == status
    assert resp.headers["content-type"].startswith("text/event-stream")
    [event] = parse_sse(resp.text)
    assert event.type == "error" and event.code == code
    return event.message


def without_photo(body: dict) -> str:
    """The body as text, less the photo's URL (the one URL it may carry, on the catalog's CDN)."""
    return json.dumps({k: v for k, v in body.items() if k != "main_image_url"})


# --- the route -----------------------------------------------------------------------------------


def test_a_2020_product_is_found(client):
    resp = get(client, "project-2020", LONGBOARD)
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/json"
    assert resp.headers["cache-control"] == DETAIL_CACHE
    detail = ProductDetail.model_validate_json(resp.text)
    assert detail.product_id == LONGBOARD and detail.catalog == "project-2020"
    assert detail.listed_year == 2020
    assert detail.title.startswith("DB Longboards CoreFlex Crossbow")
    assert (detail.price_low, detail.price_high) == (237.68, 237.68)
    assert detail.category_path[-1] == "Longboards"
    assert (detail.color_primary, detail.color_secondary) == ("blue", "white")
    assert detail.about[0].startswith("RESPONSIVE FLEX")  # the fit bullet is gone
    assert detail.specs == [SpecRow(label="Shipping weight", value="10.7 pounds")]
    assert detail.rating is None and detail.brand is None


def test_a_2023_product_is_found(client):
    detail = ProductDetail.model_validate_json(get(client, "extended-2023", MOTHMAN).text)
    assert detail.catalog == "extended-2023" and detail.listed_year == 2023
    assert (detail.rating, detail.rating_count, detail.brand) == (1.3, 2, "Felicy")
    assert detail.age == "13 years and up"
    assert (detail.color_primary, detail.color_secondary) == ("brown", "silver")
    labels = [row.label for row in detail.specs]
    # The rank table and the age (shown on its own line) are left out; the rest keep their order.
    assert labels == ["Item weight", "Manufacturer"]
    assert detail.description and detail.description[0].startswith("🦋 Description:")


def test_an_unknown_product_is_not_found(client):
    assert refused(get(client, "project-2020", "B000000000"), 404, "not_found") == NOT_FOUND_TEXT


@pytest.mark.parametrize(
    ("catalog", "product_id"),
    [
        ("partner", LONGBOARD),  # not a catalog of ours
        ("project-2023", LONGBOARD),
        ("PROJECT-2020", LONGBOARD),
        ("extended-2023", LONGBOARD),  # in the other catalog
        ("project-2020", MOTHMAN),
        ("project-2020", "b07kmvjjk7"),  # not an ASIN
        ("project-2020", "B07KMVJJK7X"),
        ("project-2020", "B07KMVJJK7%0A"),  # a trailing newline is not an ASIN either
    ],
)
def test_a_bad_catalog_or_id_is_not_found(client, catalog, product_id):
    assert refused(get(client, catalog, product_id), 404, "not_found") == NOT_FOUND_TEXT


def test_details_have_their_own_limit_apart_from_chat(client):
    nack = client.app.state.nack
    nack.detail_limiter = RateLimiter([(3, 60)])
    for _ in range(3):
        assert get(client, "project-2020", LONGBOARD).status_code == 200
    refused(get(client, "project-2020", LONGBOARD), 429, "rate_limited")
    # Browsing never counts against chat: the chat limiter has seen nothing.
    assert nack.limiter._hits == {}


def test_the_detail_limits_are_the_settings(kit):
    kit.settings = kit.settings.model_copy(
        update={"detail_rate_per_minute": 2, "detail_rate_per_hour": 50, "detail_rate_per_day": 90}
    )
    app = create_app(settings=kit.settings, services=kit.services, traces=MemoryTraceStore())
    assert detail_limits(kit.settings) == [(2, 60), (50, 3600), (90, 86_400)]
    with TestClient(app) as client:
        assert client.app.state.nack.detail_limiter.limits == [(2, 60), (50, 3600), (90, 86_400)]
        for _ in range(2):
            assert get(client, "project-2020", LONGBOARD).status_code == 200
        refused(get(client, "project-2020", LONGBOARD), 429, "rate_limited")


def test_the_detail_limit_is_sized_for_browsing(client):
    nack = client.app.state.nack
    for _ in range(40):
        assert get(client, "extended-2023", MOTHMAN).status_code == 200
    per_minute = min(count for count, window in nack.detail_limiter.limits if window == 60)
    assert per_minute > client.app.state.nack.settings.rate_per_minute


def test_a_refused_id_is_not_counted(client):
    client.app.state.nack.detail_limiter = RateLimiter([(1, 60)])
    refused(get(client, "partner", LONGBOARD), 404, "not_found")
    assert get(client, "project-2020", LONGBOARD).status_code == 200


class FailingRetriever:
    def get_products(self, ids):
        raise ServerSelectionTimeoutError(
            "mongodb+srv://nack:hunter2@cluster-a.example.mongodb.net: timed out"
        )


def test_a_catalog_that_cannot_be_read_is_a_clean_error(kit, caplog):
    kit.services.retriever = FailingRetriever()
    app = create_app(settings=kit.settings, services=kit.services, traces=MemoryTraceStore())
    with TestClient(app) as client:
        resp = get(client, "project-2020", LONGBOARD)
    message = refused(resp, 503, "unavailable")
    assert message == "Product details are unavailable right now. Please try again shortly."
    for leak in ("hunter2", "mongodb", "cluster-a", "ServerSelection"):
        assert leak not in resp.text
        assert leak not in caplog.text or leak == "ServerSelection"  # the log names the type only
    assert "hunter2" not in caplog.text


def test_a_detail_without_a_color_table_has_no_colors(kit):
    kit.services.colors = None
    app = create_app(settings=kit.settings, services=kit.services, traces=MemoryTraceStore())
    with TestClient(app) as client:
        detail = ProductDetail.model_validate_json(get(client, "project-2020", LONGBOARD).text)
    assert detail.color_primary is None and detail.color_secondary is None


@pytest.mark.parametrize(
    ("catalog", "product_id"), [("project-2020", LONGBOARD), ("extended-2023", MOTHMAN)]
)
def test_the_body_never_says_amazon_nor_links_to_a_listing(client, catalog, product_id):
    resp = get(client, catalog, product_id)
    body = resp.json()
    text = without_photo(body)
    assert "amazon" not in text.lower()
    assert "http" not in text and "www." not in text
    assert "source_url" not in body and "extras" not in body
    assert "ASIN" not in text and "Best Sellers" not in text and "#474" not in text
    assert set(body) == set(ProductDetail.model_fields)


# --- the builder ---------------------------------------------------------------------------------


def record(**fields) -> ProductRecord:
    base: dict = {"id": "B000TEST01", "catalog": "project-2020", "title": "A test product"}
    return ProductRecord.model_validate({**base, **fields})


def test_marketplace_sentences_go_and_kept_names_stay():
    detail = build_detail(
        record(
            catalog="extended-2023",
            brand="Amazon Basics",
            about=(
                "An Amazon brand | Strong bags, 13 gallons. Ship in Amazon packaging at checkout. "
                "| Works with Amazon Alexa | Alexa voice shopping enabled: say “Alexa, reorder” "
                "| Visit www.example.com/help for help | Made in the USA"
            ),
            description=(
                "Product Description Amazon Basics bags hold more. Amazon.com Exclusive: buy here. "
                "Our size is different from amazon's. The Amazon parrot print is cute."
            ),
        ),
        None,
    )
    assert detail.about == [
        "Strong bags, 13 gallons.",
        "Works with Amazon Alexa",
        "Visit for help",
        "Made in the USA",
    ]
    assert detail.description == ["Amazon Basics bags hold more. The Amazon parrot print is cute."]
    assert detail.brand == "Amazon Basics"  # F41: brand names stay as written


def test_the_title_is_never_changed():
    title = "Amazon Basics 12-Pack AA Batteries"
    assert build_detail(record(title=title, brand="Amazon Basics"), None).title == title


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("Please contact us through Amazon", True),
        ("Sold by amazon.com", True),
        ("An Amazon brand", True),
        ("Send us an Amazon message", True),
        ("Alexa, reorder paper towels", True),
        ("Works with Amazon Alexa and Google Assistant", False),
        ("Folkmanis Amazon Parrot hand puppet", False),
        ("Explore the Amazon rainforest", False),
        ("AmazonBasics cable", False),
        ("Nothing about the store here", False),
    ],
)
def test_names_marketplace(text, names):
    assert names_marketplace(text) is names


def test_a_product_branded_amazon_loses_its_marketplace_sentences_but_keeps_title_and_brand():
    """The reviewer's cases: brand "Amazon" (80 products) and "Amazon Renewed" (42) earn no
    exemption; their devices and services stay named."""
    amazon = build_detail(
        record(
            catalog="extended-2023",
            title="Echo Dot (5th Gen) smart speaker with Alexa",
            brand="Amazon",
            about=(
                "An Amazon brand | Our best sounding Echo Dot yet. Enjoy Amazon Music and more. | "
                "Shop with your Amazon account and get it delivered with Prime"
            ),
            description="Product Description An Amazon Brand. View photos with Amazon Photos.",
        ),
        None,
    )
    assert (amazon.title, amazon.brand) == ("Echo Dot (5th Gen) smart speaker with Alexa", "Amazon")
    assert amazon.about == ["Our best sounding Echo Dot yet. Enjoy Amazon Music and more."]
    assert amazon.description == ["View photos with Amazon Photos."]
    renewed = build_detail(
        record(
            catalog="extended-2023",
            title="Apple iPhone XR, 64GB, Black (Renewed)",
            brand="Amazon Renewed",
            about=(
                "Tested for battery health. | How a product becomes part of Amazon Renewed, "
                "your destination for pre-owned, refurbished products. | "
                "It is eligible for replacement or refund under the Amazon Renewed Guarantee."
            ),
            specs="Brand: Amazon Renewed | Memory Storage Capacity: 64GB | Size: Level 2 (3m+)",
        ),
        None,
    )
    assert renewed.brand == "Amazon Renewed"
    assert renewed.about == ["Tested for battery health."]
    # A 2023 value is never respaced (only the 2020 file squeezed its rows).
    assert [(r.label, r.value) for r in renewed.specs] == [
        ("Memory storage capacity", "64GB"),
        ("Size", "Level 2 (3m+)"),
    ]


def test_the_2020_text_has_its_split_decimals_mended_and_a_lone_semicolon_space_dropped():
    detail = build_detail(
        record(
            about="Available in six sizes: XS fits 20. 1–20. 5 in (51–52 cm). Fun. 2 riders",
            specs="Product Dimensions: 10 x 8 x 7 inches ; 1 pounds",
        ),
        None,
    )
    assert detail.about == [
        "Available in six sizes: XS fits 20.1–20.5 in (51–52 cm). Fun. 2 riders"
    ]
    assert detail.specs == [
        SpecRow(label="Product dimensions", value="10 x 8 x 7 inches; 1 pounds")
    ]
    # The 2023 text keeps its own spacing.
    keep = build_detail(record(catalog="extended-2023", about="Fits 20. 1 in"), None)
    assert keep.about == ["Fits 20. 1 in"]


def test_a_sentence_break_between_two_numbers_is_not_mended_into_a_decimal():
    # Only a number followed by a unit, a range or a dimension is a decimal the file split.
    detail = build_detail(
        record(
            about=(
                "Includes a set of 2. 5 year warranty on every helmet. "
                "Holds 2. 5 in the box. Pack of 2. 5-star rated pads. "
                "Fits 2. 5 inches wide, 10. 5 x 8 in size and (3. 5-4. 5 in)."
            ),
            specs="Product Dimensions: 10. 5 x 8 x 7 inches ; 2. 5 pounds",
        ),
        None,
    )
    assert detail.about == [
        "Includes a set of 2. 5 year warranty on every helmet. Holds 2. 5 in the box. "
        "Pack of 2. 5-star rated pads. "
        "Fits 2.5 inches wide, 10.5 x 8 in size and (3.5-4.5 in)."
    ]
    assert [(r.label, r.value) for r in detail.specs] == [
        ("Product dimensions", "10.5 x 8 x 7 inches; 2.5 pounds"),
    ]


def test_squeezed_2020_details_are_spelled_out_and_the_apparatus_is_left_out():
    specs = (
        "ProductDimensions:8.5x11x2inches | ItemWeight:8.6ounces | "
        "ShippingWeight:8.6ounces(Viewshippingratesandpolicies) | "
        "DomesticShipping:ItemcanbeshippedwithinU.S. | "
        "InternationalShipping:ThisitemcanbeshippedtoselectcountriesoutsideoftheU.S.LearnMore | "
        "ASIN:B075K16PB6 | Itemmodelnumber:300988abc | Manufacturerrecommendedage:8-15years | "
        "DatefirstlistedonAmazon:May11,2015 | Batteries:1Lithiumionbatteriesrequired.(included) | "
        "Releasedate:May11,2015 | #60529 in Arts & Crafts Supplies"
    )
    age = Age(min_months=96, max_months=180, raw="8-15years")
    rows = build_detail(record(specs=specs, age=age), None).specs
    assert rows == [
        SpecRow(label="Product dimensions", value="8.5 x 11 x 2 inches"),
        SpecRow(label="Item weight", value="8.6 ounces"),
        SpecRow(label="Item model number", value="300988abc"),  # a code keeps its characters
        SpecRow(label="Release date", value="May 11, 2015"),
    ]


def test_spaced_details_keep_their_words_in_sentence_case():
    specs = (
        "Product Dimensions: 6.9 x 6.9 x 4.4 inches ; 3.96 pounds | Shipping Weight: 4.2 pounds "
        "(View shipping rates and policies) | ASIN: B01MF6X72F | Country of Origin: China | "
        "Item Dimensions LxWxH: 2 x 3 x 4 inches | Manufacturer: Amazon.com Services LLC | "
        "Compatible Devices: Amazon Echo | Brand: Acme | Best Sellers Rank: #5,699 in Home | "
        "material_composition: 100% Silicone"
    )
    rows = build_detail(record(specs=specs, brand="Acme"), None).specs
    assert rows == [
        SpecRow(label="Product dimensions", value="6.9 x 6.9 x 4.4 inches; 3.96 pounds"),
        SpecRow(label="Shipping weight", value="4.2 pounds"),  # no item weight to read instead
        SpecRow(label="Country of origin", value="China"),
        SpecRow(label="Item dimensions LxWxH", value="2 x 3 x 4 inches"),
        SpecRow(label="Compatible devices", value="Amazon Echo"),
        SpecRow(label="Material composition", value="100% Silicone"),
    ]


def test_the_shipping_weight_gives_way_to_the_item_weight():
    specs = "Item Weight: 3 pounds | Shipping Weight: 3.4 pounds"
    rows = build_detail(record(specs=specs), None).specs
    assert rows == [SpecRow(label="Item weight", value="3 pounds")]


def test_json_specs_skip_nested_values():
    specs = json.dumps({"Item Weight": "2 ounces", "Best Sellers Rank": {"Toys": 1}, "Pieces": 12})
    rows = build_detail(record(specs=specs), None).specs
    assert rows == [
        SpecRow(label="Item weight", value="2 ounces"),
        SpecRow(label="Pieces", value="12"),
    ]


def test_the_description_drops_its_label_and_a_lone_weight():
    detail = build_detail(
        record(
            description="1.12 ounces (View shipping rates and policies) | Description: A fine kit."
        ),
        None,
    )
    assert detail.description == ["A fine kit."]


def test_colors_come_from_the_products_own_row():
    color = ColorRecord(
        product_id="B000TEST01",
        color_primary="red",
        color_secondary=None,
        model="m",
        prompt_version="p",
        created_at=datetime(2026, 12, 7, tzinfo=UTC),
    )
    detail = build_detail(record(), color)
    assert (detail.color_primary, detail.color_secondary) == ("red", None)
    with pytest.raises(ValueError, match="not B000TEST02's"):
        build_detail(record(id="B000TEST02"), color)


def test_the_price_is_the_records():
    price = Price(low=5.0, high=12.5, raw="$5.00 - $12.50", listed_year=2020)
    detail = build_detail(record(price=price), None)
    assert (detail.price_low, detail.price_high) == (5.0, 12.5)
    assert build_detail(record(), None).price_low is None


@pytest.mark.parametrize(
    ("low", "high", "text"),
    [
        (36, 96, "3 to 8 years"),
        (18, 36, "18 months to 3 years"),
        (36, None, "3 years and up"),
        (None, 24, "up to 2 years"),
        (48, 48, "4 years"),
        (12, None, "1 year and up"),
        (3, 9, "3 to 9 months"),
    ],
)
def test_age_text(low, high, text):
    assert age_text(Age(min_months=low, max_months=high, raw="x")) == text


# --- the scripted demo's details -----------------------------------------------------------------

# The web's scripted demo opens its products offline from this file (web/src/demo/scripted.ts).
SCRIPTED_DETAILS = Path(__file__).resolve().parents[3] / "web/src/demo/details.json"


def built_details(ids) -> dict[str, dict]:
    """What the scripted demo's details must be: this builder on the same fixture records its cards
    copy, without colors: the fixture colors are synthetic, and beside the photo, under "judged by a
    model from the photo", they would read as a model's mistake."""
    records = {r.id: r for r in fixture_records("project-2020") + fixture_records("extended-2023")}
    return {pid: build_detail(records[pid], None).model_dump(mode="json") for pid in ids}


def test_the_scripted_demos_details_are_this_builder_on_the_fixture_records():
    held = json.loads(SCRIPTED_DETAILS.read_text(encoding="utf-8"))
    assert held, "the scripted demo has no details"
    assert held == built_details(held), (
        "web/src/demo/details.json is stale: run `uv run python -m tests.unit.api.test_detail`"
    )


if __name__ == "__main__":  # rewrites the scripted demo's details for the same products
    ids = json.loads(SCRIPTED_DETAILS.read_text(encoding="utf-8"))
    text = json.dumps(built_details(ids), indent=1, ensure_ascii=False) + "\n"
    SCRIPTED_DETAILS.write_text(text, encoding="utf-8")
    sys.stdout.write(f"wrote {len(ids)} details to {SCRIPTED_DETAILS}\n")
