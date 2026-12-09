"""Unit tests for the 2020 cleaning rules (decisions: reports/catalogs/2020-quirks.md)."""

import math

import pandas as pd
import pytest

from nackshop.catalogs.cleaning import clean_category_path, clean_text, split_segments
from nackshop.catalogs.project import (
    build_project_records,
    clean_about,
    clean_description,
    clean_specs,
    parse_age,
    parse_price,
)

RAW_COLUMNS = [
    "Uniq Id",
    "Product Name",
    "Category",
    "Upc Ean Code",
    "Selling Price",
    "Model Number",
    "About Product",
    "Product Specification",
    "Technical Details",
    "Shipping Weight",
    "Product Dimensions",
    "Image",
    "Variants",
    "Product Url",
    "Is Amazon Seller",
]
PHOTO = "https://images-na.ssl-images-amazon.com/images/I/51j3fPQTQkL.jpg"
PIXEL = "https://images-na.ssl-images-amazon.com/images/G/01/x-locale/common/transparent-pixel.jpg"


def _row(**fields) -> dict:
    row = dict.fromkeys(RAW_COLUMNS, math.nan)
    row.update(
        {
            "Uniq Id": "0" * 32,
            "Product Name": "Wooden Train Set",
            "Product Url": "https://www.amazon.com/Train/dp/B000TEST01",
            "Image": f"{PHOTO}|{PIXEL}",
            "Is Amazon Seller": "Y",
        }
    )
    row.update(fields)
    return row


def _frame(*rows: dict) -> pd.DataFrame:
    return pd.DataFrame(list(rows), columns=RAW_COLUMNS)


# --- price -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "low", "high"),
    [
        ("$12.97", 12.97, 12.97),
        ("$5,332.00", 5332.0, 5332.0),
        ("$0.01", 0.01, 0.01),
        ("$74.99 - $249.99", 74.99, 249.99),
        ("$1,000.00 - $2,500.50", 1000.0, 2500.5),
        ("$6.94 $ 6 . 94", 6.94, 6.94),  # the price printed twice
        ("$24.99 $24.99", 24.99, 24.99),
        ("$8.99 $ 8", 8.99, 8.99),  # second copy truncated: the first is the safe one
        ("$ 12 63", 12.63, 12.63),  # dollars and cents split by a space
        (
            "$ 19 99 $39.95 #listPriceLegalMessageText { margin-left: 4px !important; }",
            19.99,
            19.99,
        ),
        ("$61.81 - $9,999.99", 61.81, 61.81),  # placeholder ceiling: only the lower end counts
    ],
)
def test_prices_parse(text, low, high):
    price = parse_price(text)

    assert price is not None
    assert (price.low, price.high) == (low, high)
    assert price.raw == text
    assert price.listed_year == 2020
    assert price.currency == "USD"


@pytest.mark.parametrize(
    "text",
    [
        math.nan,
        None,
        "Total price:",
        "from 2 sellers",
        "from 1 seller",
        "Currently unavailable.",
        "& FREE Shipping. Details",
        "FREE Shipping Get free shipping when you order $25.00 of eligible items sold by Amazon.",
        "",
        "$0.00",
    ],
)
def test_texts_without_an_amount_have_no_price(text):
    assert parse_price(text) is None


def test_a_range_keeps_low_below_high():
    price = parse_price("$10.00 - $20.00")

    assert price is not None
    assert price.low < price.high


# --- age ---------------------------------------------------------------------------------------


def _spec(age: str) -> str:
    return f"ProductDimensions:9x1x2inches|ASIN:B000TEST01|Manufacturerrecommendedage:{age}"


@pytest.mark.parametrize(
    ("text", "low", "high"),
    [
        ("3yearsandup", 36, None),
        ("4-12years", 48, 144),
        ("36months-15years", 36, 180),
        ("18monthsandup", 18, None),
        ("5month-1years", 5, 12),
        ("3-10months", 3, 10),
        ("1monthandup", 1, None),
        ("0monthsandup", 0, None),
        ("20-20years", 240, 240),
    ],
)
def test_the_seven_age_forms_parse(text, low, high):
    age, contradictory = parse_age(_spec(text))

    assert contradictory is None
    assert age is not None
    assert (age.min_months, age.max_months, age.raw) == (low, high, text)


def test_the_spaced_spec_format_parses_too():
    age, _ = parse_age("Shipping Weight: 1 pounds|Manufacturer recommended age: 3 years and up")

    assert age is not None
    assert (age.min_months, age.max_months) == (36, None)


@pytest.mark.parametrize("text", ["18-8years", "36-8months", "36month-1years", "14-1years"])
def test_a_contradictory_age_is_dropped_but_its_text_is_returned(text):
    age, contradictory = parse_age(_spec(text))

    assert age is None
    assert contradictory == text


@pytest.mark.parametrize("spec", [math.nan, None, "ASIN:B000TEST01", _spec("adults"), _spec("")])
def test_no_readable_age_gives_none(spec):
    assert parse_age(spec) == (None, None)


# --- text fields -------------------------------------------------------------------------------


def test_clean_text_fixes_characters_and_only_characters():
    assert clean_text("  Toy\u00a0Car\u200b  &amp; Truck  ") == "Toy Car & Truck"
    assert clean_text("5 &quot;tall&quot;") == '5 "tall"'
    assert clean_text("a&liquor;b") == "a&liquor;b"  # not a real entity: left as written
    assert clean_text(math.nan) is None
    assert clean_text("\u00a0 \u200b") is None


def test_an_entity_without_a_semicolon_is_decoded_except_not_before_a_space():
    assert clean_text("a&amp b &quot c &#9989") == 'a& b " c \u2705'
    assert clean_text("durable&not bend easily") == "durable&not bend easily"
    assert clean_text("a&not, b&not. c&nothing") == "a&not, b&not. c&nothing"
    assert clean_text("durable&not") == "durable&not"
    assert clean_text("a &not; b") == "a \u00ac b"
    assert clean_text("x &notin; y") == "x \u2209 y"


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        # renamed, at any level, by exact name
        (["Amazon Devices & Accessories", "Echo"], ["Devices & Accessories", "Echo"]),
        (["Electronics", "Amazon Devices"], ["Electronics", "Devices"]),
        (
            ["Electronics", "Amazon Device Accessories", "Cases"],
            ["Electronics", "Device Accessories", "Cases"],
        ),
        (
            ["Clothing", "Amazon Fashion Deals", "Deals for Men"],
            ["Clothing", "Fashion Deals", "Deals for Men"],
        ),
        # dropped: the levels below move up
        (["Grocery", "SNAP EBT on Amazon", "Snacks"], ["Grocery", "Snacks"]),
        (["Grocery", "Amazon Student Exclusive - 20% Off Groceries"], ["Grocery"]),
        (["Pet Supplies", "Top Selection from AmazonPets"], ["Pet Supplies"]),
        (["SNAP EBT on Amazon", "Snacks"], ["Snacks"]),
        # nothing left: an empty path (no category)
        (["Top Selection from AmazonPets"], []),
        ([], []),
        # kept: a brand line; and near misses are not touched
        (
            ["Electronics", "AmazonBasics Accessories", "Cables"],
            ["Electronics", "AmazonBasics Accessories", "Cables"],
        ),
        (
            ["Amazon Devices & Accessory", "amazon devices"],
            ["Amazon Devices & Accessory", "amazon devices"],
        ),
    ],
)
def test_category_levels_that_name_amazon_are_renamed_dropped_or_kept(path, expected):
    original = list(path)

    assert clean_category_path(path) == expected
    assert path == original  # the input list is not modified


def test_split_segments_drops_empty_pieces():
    assert split_segments("a | b |  | c") == ["a", "b", "c"]
    assert split_segments(math.nan) == []


def test_the_fit_boilerplate_is_dropped_and_the_rest_kept():
    about = "Make sure this fits by entering your model number. | Easy to use. | Fun for kids"

    assert clean_about(about) == "Easy to use. | Fun for kids"
    assert clean_about("Make sure this fits by entering your model number.") is None
    assert clean_about(math.nan) is None
    assert clean_about("100% Foam | Hand Wash") == "100% Foam | Hand Wash"


def test_the_return_policy_and_review_text_leave_the_description():
    tech = (
        "Go to your orders and start the return Select the ship method Ship it! | "
        "Go to Your Orders to start the return Print the return shipping label Ship it! | "
        "show up to 2 reviews by default A sturdy wooden train with 20 pieces. | 3.2 ounces"
    )

    assert clean_description(tech) == "A sturdy wooden train with 20 pieces. | 3.2 ounces"


def test_a_description_with_only_boilerplate_is_none():
    tech = "Go to your orders and start the return Select the ship method Ship it! | "

    assert clean_description(tech + tech) is None
    assert clean_description(math.nan) is None


def test_the_specs_keep_their_wording():
    spec = "ProductDimensions:9x1x2inches|  #474    in\u00a0Longboards |ASIN:B000TEST01"

    assert (
        clean_specs(spec) == "ProductDimensions:9x1x2inches | #474 in Longboards | ASIN:B000TEST01"
    )
    assert clean_specs(math.nan) is None


# --- records -----------------------------------------------------------------------------------


def test_a_full_row_becomes_a_full_record():
    row = _row(
        **{
            "Product Name": "Wooden\u00a0Train Set",
            "Category": "Toys & Games | Vehicles | Trains",
            "Selling Price": "$24.99 - $29.99",
            "Model Number": "TR-1\u00a0",
            "About Product": "Make sure this fits by entering your model number. | 20 pieces",
            "Product Specification": _spec("3yearsandup"),
            "Technical Details": "show up to 2 reviews by default Classic wooden train.",
        }
    )

    (record,) = build_project_records(_frame(row))

    assert record.id == "B000TEST01"
    assert record.catalog == "project-2020"
    assert record.title == "Wooden Train Set"
    assert record.category_path == ["Toys & Games", "Vehicles", "Trains"]
    assert record.price is not None and (record.price.low, record.price.high) == (24.99, 29.99)
    assert record.age is not None and record.age.min_months == 36
    assert record.brand is None and record.rating is None and record.rating_count is None
    assert record.about == "20 pieces"
    assert record.specs is not None and "Manufacturerrecommendedage:3yearsandup" in record.specs
    assert record.description == "Classic wooden train."
    assert record.main_image_url == PHOTO
    assert record.source_url == "https://www.amazon.com/Train/dp/B000TEST01"
    assert record.extras == {"model_number": "TR-1"}


def test_a_sparse_row_is_still_a_valid_record():
    (record,) = build_project_records(_frame(_row(Image=PIXEL)))

    assert record.title == "Wooden Train Set"
    assert record.category_path == []
    assert record.price is None and record.age is None
    assert record.about is None and record.specs is None and record.description is None
    assert record.main_image_url is None
    assert record.extras == {}


def test_a_contradictory_age_keeps_its_text_in_extras():
    row = _row(**{"Product Specification": _spec("18-8years")})

    (record,) = build_project_records(_frame(row))

    assert record.age is None
    assert record.extras == {"age_raw": "18-8years"}


def test_a_duplicate_id_keeps_its_first_row():
    first = _row(**{"Product Name": "First", "Selling Price": "$1.00"})
    second = _row(**{"Product Name": "Second", "Selling Price": "$2.00"})
    other = _row(
        **{"Product Name": "Other", "Product Url": "https://www.amazon.com/O/dp/B000TEST02"}
    )

    records = build_project_records(_frame(first, second, other))

    assert [r.id for r in records] == ["B000TEST01", "B000TEST02"]
    assert records[0].title == "First"


def test_rows_without_an_id_or_a_title_are_skipped():
    no_url = _row(**{"Product Url": "https://www.amazon.com/nothing-here"})
    no_title = _row(
        **{"Product Name": " \u00a0 ", "Product Url": "https://www.amazon.com/T/dp/B000TEST03"}
    )
    good = _row(**{"Product Url": "https://www.amazon.com/G/dp/B000TEST04"})

    records = build_project_records(_frame(no_url, no_title, good))

    assert [r.id for r in records] == ["B000TEST04"]


def test_the_raw_frame_is_never_modified():
    raw = _frame(_row(**{"About Product": "Make sure this fits by entering your model number."}))
    before = raw.copy(deep=True)

    build_project_records(raw)

    pd.testing.assert_frame_equal(raw, before)


def test_an_empty_frame_gives_no_records():
    assert build_project_records(_frame()) == []


def test_pandas_na_and_none_count_as_missing():
    row = _row(**{"Selling Price": pd.NA, "About Product": None, "Category": pd.NA})

    (record,) = build_project_records(_frame(row))

    assert record.price is None and record.about is None and record.category_path == []


def test_a_frame_with_only_some_columns_still_builds():
    raw = pd.DataFrame(
        {"Product Name": ["Top"], "Product Url": ["https://www.amazon.com/T/dp/B000TEST05"]}
    )

    (record,) = build_project_records(raw)

    assert (record.id, record.title, record.price, record.main_image_url) == (
        "B000TEST05",
        "Top",
        None,
        None,
    )


@pytest.mark.parametrize("text", ["$5.00 - $5.00", "$5.00-$9.00"])
def test_range_spellings(text):
    price = parse_price(text)

    assert price is not None and price.low <= price.high


@pytest.mark.parametrize(
    "invisible",
    ["\u200b", "\u200c", "\u200d", "\u200e", "\u200f", "\u2060", "\u2063", "\u00ad", "\ufeff"],
)
def test_invisible_characters_are_removed(invisible):
    assert clean_text(f"Model{invisible} 4125") == "Model 4125"
    assert clean_text(f"{invisible}Toy") == "Toy"
    assert clean_text(f"Mo{invisible}del") == "Model"


def test_a_2020_category_path_never_names_amazon_below_the_top():
    row = _row(**{"Category": "Pet Supplies | Top Selection from AmazonPets | Dogs"})

    (record,) = build_project_records(_frame(row))

    assert record.category_path == ["Pet Supplies", "Dogs"]
