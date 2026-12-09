"""Unit tests for the 2023 conversion rules."""

import copy
import math

import pandas as pd
import pytest

from nackshop.catalogs.cleaning import parse_age_text
from nackshop.catalogs.extended import build_extended_records, parse_price, product_page_url

PHOTO = "https://m.media-amazon.com/images/I/41Zqm0xBTOL.jpg"


def _item(**fields) -> dict:
    item = {
        "main_category": "Toys & Games",
        "title": "Wooden Train Set",
        "average_rating": 4.5,
        "rating_number": 1200,
        "features": ["20 pieces", "Easy to use"],
        "description": ["A sturdy wooden train."],
        "price": 24.99,
        "images": [],
        "videos": [],
        "store": "Maple Works",
        "categories": ["Toys & Games", "Vehicles", "Trains"],
        "details": {"Manufacturer": "Maple", "Manufacturer recommended age": "3 years and up"},
        "parent_asin": "B000TEST01",
        "bought_together": None,
    }
    item.update(fields)
    return item


def _manifest(
    *ids: str, photo: str | None = PHOTO, departments: dict[str, str] | None = None
) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "product_id": list(ids),
            "department": [(departments or {}).get(i, "Toys_and_Games") for i in ids],
            "rating_number": 1,
            "main_image_url": photo,
        }
    )


# --- price -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "amount"),
    [
        (24.99, 24.99),
        (5, 5.0),
        ("$43.99", 43.99),
        ("1,299.00", 1299.0),
        ("$ 7.50", 7.5),
        (" $12 ", 12.0),
    ],
)
def test_prices_parse_as_2023_listings(value, amount):
    price = parse_price(value)

    assert price is not None
    assert (price.low, price.high, price.listed_year, price.currency) == (
        amount,
        amount,
        2023,
        "USD",
    )


@pytest.mark.parametrize(
    "value",
    [None, 0, -3.0, True, "None", "", "from $5.00", "$5.00 - $9.00", math.nan, math.inf, "—"],
)
def test_no_amount_gives_no_price(value):
    assert parse_price(value) is None


# --- age ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "low", "high"),
    [
        ("3 years and up", 36, None),
        ("6 months and up", 6, None),
        ("1 month and up", 1, None),
        ("6 months - 5 years", 6, 60),
        ("3 - 12 years", 36, 144),
        ("2 - 8 months", 2, 8),
        ("3yearsandup", 36, None),  # the 2020 spelling reads the same way
    ],
)
def test_age_texts_parse_spaced_or_not(text, low, high):
    age, bad = parse_age_text(text)

    assert bad is None
    assert age is not None
    assert (age.min_months, age.max_months, age.raw) == (low, high, text)


@pytest.mark.parametrize("text", ["Adult", "Kid", "All Ages", "6 to 12 months", None, math.nan, ""])
def test_unreadable_ages_give_none(text):
    assert parse_age_text(text) == (None, None)


# --- records -----------------------------------------------------------------------------------


def test_a_full_item_becomes_a_full_record():
    item = _item(
        title="Wooden Train &amp; Cars",
        features=["20 <b>pieces</b>", "", "Easy​ to use"],
        description=["A sturdy", "wooden train."],
        details={
            "Manufacturer": "Maple",
            "Best Sellers Rank": {"Toys & Games": 1234, "Trains": 5},
            "Manufacturer recommended age": "3 years and up",
        },
        subtitle="Deluxe",
    )

    (record,) = build_extended_records([item], _manifest("B000TEST01"))

    assert record.id == "B000TEST01"
    assert record.catalog == "extended-2023"
    assert record.title == "Wooden Train & Cars"
    assert record.category_path == ["Toys & Games", "Vehicles", "Trains"]
    assert record.price is not None and record.price.low == 24.99
    assert record.price.listed_year == 2023
    assert record.age is not None and record.age.min_months == 36
    assert (record.brand, record.rating, record.rating_count) == ("Maple Works", 4.5, 1200)
    assert record.about == "20 pieces | Easy to use"
    assert record.description == "A sturdy wooden train."
    assert record.specs == (
        "Manufacturer: Maple | Best Sellers Rank: #1,234 in Toys & Games; #5 in Trains"
        " | Manufacturer recommended age: 3 years and up"
    )
    assert record.main_image_url == PHOTO
    assert record.source_url is None  # the raw 2023 records have no URL; none is invented
    assert record.extras == {"main_category": "Toys & Games", "subtitle": "Deluxe"}


def test_a_sparse_item_is_still_a_valid_record():
    item = _item(
        price=None,
        store=None,
        features=[],
        description=[],
        categories=[],
        main_category=None,
        details={},
        average_rating=None,
        rating_number=None,
    )

    (record,) = build_extended_records([item], _manifest("B000TEST01", photo=None))

    assert record.price is None and record.age is None and record.brand is None
    assert record.rating is None and record.rating_count is None
    assert record.category_path == []
    assert record.about is None and record.specs is None and record.description is None
    assert record.main_image_url is None
    assert record.extras == {}


def test_a_blank_store_is_no_brand():
    (record,) = build_extended_records([_item(store="  ")], _manifest("B000TEST01"))

    assert record.brand is None


def test_the_product_page_url_is_built_only_on_request():
    assert product_page_url("B000TEST01") == "https://www.amazon.com/dp/B000TEST01"


def _fallback(items: list[dict], departments: dict[str, str] | None = None) -> dict[str, list[str]]:
    records = build_extended_records(
        items, _manifest(*[i["parent_asin"] for i in items], departments=departments)
    )
    return {r.id: r.category_path for r in records}


def _peer(asin: str, top: str) -> dict:
    return _item(parent_asin=asin, categories=[top, "Sub"])


def test_a_record_without_categories_takes_its_departments_most_common_top_level():
    items = [
        _peer("B000TEST01", "Toys & Games"),
        _peer("B000TEST02", "Toys & Games"),
        _peer("B000TEST03", "Hobbies"),
        _item(parent_asin="B000TEST04", categories=[], main_category="Toys & Games"),
    ]

    assert _fallback(items)["B000TEST04"] == ["Toys & Games"]


def test_a_tie_goes_to_the_alphabetically_first_name():
    items = [
        _peer("B000TEST01", "Zebra"),
        _peer("B000TEST02", "Apple"),
        _item(parent_asin="B000TEST03", categories=[]),
    ]

    assert _fallback(items)["B000TEST03"] == ["Apple"]


@pytest.mark.parametrize(
    ("department", "expected"),
    [
        ("Amazon_Fashion", "Clothing, Shoes & Jewelry"),
        ("All_Beauty", "Beauty & Personal Care"),
        ("Health_and_Personal_Care", "Health & Household"),
    ],
)
def test_departments_without_categorized_records_use_the_fixed_table(department, expected):
    item = _item(categories=[], main_category=department.upper().replace("_", " "))

    path = _fallback([item], {"B000TEST01": department})["B000TEST01"]

    assert path == [expected]


def test_a_department_nothing_is_known_about_gets_no_invented_path():
    path = _fallback([_item(categories=[], main_category="Amazon Home")])["B000TEST01"]

    assert path == []


def test_no_fallback_name_contains_amazon_even_when_the_neighbours_do():
    items = [
        _peer("B000TEST01", "Amazon Devices & Accessories"),
        _peer("B000TEST02", "Amazon Devices & Accessories"),
        _peer("B000TEST03", "Electronics"),
        _item(parent_asin="B000TEST04", categories=[], main_category="Amazon Devices"),
    ]

    assert _fallback(items)["B000TEST04"] == ["Electronics"]


def test_the_fallback_follows_the_manifest_department_not_the_source_main_category():
    items = [
        _peer("B000TEST01", "Home & Kitchen"),
        _item(parent_asin="B000TEST02", categories=[], main_category="Amazon Home"),
    ]

    paths = _fallback(items, {"B000TEST01": "Home_and_Kitchen", "B000TEST02": "Home_and_Kitchen"})

    assert paths["B000TEST02"] == ["Home & Kitchen"]


def test_a_description_that_repeats_the_title_is_dropped():
    item = _item(title="Elle 18 Kajal", description=["Elle 18  Kajal"])

    (record,) = build_extended_records([item], _manifest("B000TEST01"))

    assert record.description is None


def test_the_second_age_key_is_used_when_the_first_is_missing():
    item = _item(details={"Our Recommended age": "6 months and up"})

    (record,) = build_extended_records([item], _manifest("B000TEST01"))

    assert record.age is not None and record.age.min_months == 6


def test_only_manifest_products_are_converted_and_a_repeat_keeps_its_first():
    first = _item(title="First")
    second = _item(title="Second")
    other = _item(parent_asin="B000TEST02", title="Other")
    unselected = _item(parent_asin="B000TEST03", title="Not selected")

    records = build_extended_records(
        [first, second, other, unselected], _manifest("B000TEST01", "B000TEST02")
    )

    assert [(r.id, r.title) for r in records] == [("B000TEST01", "First"), ("B000TEST02", "Other")]


def test_an_item_without_a_title_is_skipped():
    assert build_extended_records([_item(title=" ")], _manifest("B000TEST01")) == []


def test_inputs_are_never_modified():
    raw = [_item()]
    manifest = _manifest("B000TEST01")
    raw_before, manifest_before = copy.deepcopy(raw), manifest.copy(deep=True)

    build_extended_records(raw, manifest)

    assert raw == raw_before
    pd.testing.assert_frame_equal(manifest, manifest_before)


def test_an_empty_input_gives_no_records():
    assert build_extended_records([], _manifest()) == []


@pytest.mark.parametrize(
    ("rating", "count", "expected"),
    [
        (4.5, 10, (4.5, 10)),
        (0, 0, (0.0, 0)),
        (5.2, 10, (None, 10)),  # out of the contract's 0..5 range: no rating, never a crash
        (-1.0, 10, (None, 10)),
        (math.nan, 10, (None, 10)),
        (True, 10, (None, 10)),
        ("4.5", 10, (None, 10)),
        (4.5, None, (None, None)),  # a rating needs its count
        (4.5, -3, (None, None)),
        (4.5, 7.5, (None, None)),
    ],
)
def test_bad_ratings_never_break_the_build(rating, count, expected):
    item = _item(average_rating=rating, rating_number=count)

    (record,) = build_extended_records([item], _manifest("B000TEST01"))

    assert (record.rating, record.rating_count) == expected


@pytest.mark.parametrize("categories", [None, "Toys & Games", 5, {"a": "b"}])
def test_categories_that_are_not_a_list_count_as_missing(categories):
    items = [
        _peer("B000TEST01", "Toys & Games"),
        _item(parent_asin="B000TEST02", categories=categories),
    ]

    assert _fallback(items)["B000TEST02"] == ["Toys & Games"]
