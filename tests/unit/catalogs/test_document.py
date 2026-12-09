"""Unit tests for the document layout (the acceptance tests check the contract)."""

from datetime import UTC, datetime

import pytest

from nackshop.catalogs.document import DEFAULT_FIELDS, render_document
from nackshop.contracts.colors import COLOR_PROVENANCE, ColorRecord
from nackshop.contracts.products import Age, Price, ProductRecord

RECORD = ProductRecord(
    id="B0TESTFULL",
    catalog="project-2020",
    title="Wooden Stacking Rings",
    category_path=["Toys & Games", "Baby & Toddler Toys", "Stacking Toys"],
    price=Price(low=24.99, high=29.99, raw="$24.99 - $29.99", listed_year=2020),
    age=Age(min_months=18, max_months=None, raw="18monthsandup"),
    brand="Maple Works",
    about="Seven smooth rings | Water-based paint",
    specs="ProductDimensions: 6 x 6 x 8 inches",
    description="A classic stacker.",
)
COLOR = ColorRecord(
    product_id="B0TESTFULL",
    color_primary="red",
    color_secondary="blue",
    model="fixture",
    prompt_version="test",
    created_at=datetime(2026, 12, 7, tzinfo=UTC),
)
ALL = ("title", "category", "about", "specs", "description", "price", "age", "brand", "color")


def test_every_field_has_one_labelled_line_in_a_fixed_order():
    text = render_document(RECORD, COLOR, ALL)

    assert text.split("\n") == [
        "Wooden Stacking Rings",
        "Brand: Maple Works",
        "Category: Toys & Games > Baby & Toddler Toys > Stacking Toys",
        "Price: $24.99 - $29.99 (2020 listing)",
        "Recommended age: 18 months and up",
        f"Color: red, blue ({COLOR_PROVENANCE})",
        "About: Seven smooth rings | Water-based paint",
        "Description: A classic stacker.",
        "Specs: ProductDimensions: 6 x 6 x 8 inches",
    ]


def test_the_order_of_fields_does_not_change_the_text():
    assert render_document(RECORD, COLOR, ALL) == render_document(RECORD, COLOR, reversed(ALL))
    assert render_document(RECORD, None, ["about", "title"]) == render_document(
        RECORD, None, ("title", "about")
    )


def test_the_default_is_the_field_studys_pick_every_field():
    assert set(DEFAULT_FIELDS) == set(ALL) and len(DEFAULT_FIELDS) == len(ALL)
    assert render_document(RECORD, COLOR) == render_document(RECORD, COLOR, ALL)
    assert render_document(RECORD, COLOR).split("\n") == [
        "Wooden Stacking Rings",
        "Brand: Maple Works",
        "Category: Toys & Games > Baby & Toddler Toys > Stacking Toys",
        "Price: $24.99 - $29.99 (2020 listing)",
        "Recommended age: 18 months and up",
        f"Color: red, blue ({COLOR_PROVENANCE})",
        "About: Seven smooth rings | Water-based paint",
        "Description: A classic stacker.",
        "Specs: ProductDimensions: 6 x 6 x 8 inches",
    ]


def test_the_title_is_always_there():
    assert render_document(RECORD, None, ("price",)).split("\n")[0] == "Wooden Stacking Rings"


@pytest.mark.parametrize(
    ("low", "high", "expected"),
    [
        (33.81, 33.81, "Price: $33.81 (2020 listing)"),
        (5332.0, 5332.0, "Price: $5,332.00 (2020 listing)"),
        (0.08, 0.08, "Price: $0.08 (2020 listing)"),
        (74.99, 249.99, "Price: $74.99 - $249.99 (2020 listing)"),
    ],
)
def test_prices_show_dollars_and_the_listing_year(low, high, expected):
    record = RECORD.model_copy(
        update={"price": Price(low=low, high=high, raw="x", listed_year=2020)}
    )

    assert render_document(record, None, ("title", "price")).split("\n")[1] == expected


@pytest.mark.parametrize(
    ("low", "high", "expected"),
    [
        (36, None, "3 years and up"),
        (18, None, "18 months and up"),
        (1, None, "1 month and up"),
        (12, None, "1 year and up"),
        (48, 144, "4 to 12 years"),
        (3, 10, "3 to 10 months"),
        (5, 12, "5 months to 1 year"),
        (36, 180, "3 to 15 years"),
        (0, None, "0 months and up"),
        (None, 24, "up to 2 years"),
        (60, 60, "5 years"),
    ],
)
def test_ages_read_naturally(low, high, expected):
    age = Age(min_months=low, max_months=high, raw="x")
    record = RECORD.model_copy(update={"age": age})

    assert render_document(record, None, ("title", "age")).endswith(f"Recommended age: {expected}")


def test_a_missing_field_leaves_no_line():
    bare = ProductRecord(id="B0TESTBARE", catalog="project-2020", title="Plain Top")

    assert render_document(bare, None, ALL) == "Plain Top"


def test_a_color_the_model_couldnt_tell_leaves_no_line():
    unknown = COLOR.model_copy(update={"color_primary": None, "color_secondary": None})

    assert "Color" not in render_document(RECORD, unknown, ALL)


def test_a_single_color_has_no_trailing_comma():
    single = COLOR.model_copy(update={"color_secondary": None})

    assert f"Color: red ({COLOR_PROVENANCE})" in render_document(RECORD, single, ALL)


def test_another_products_color_row_is_refused():
    other = COLOR.model_copy(update={"product_id": "B0TESTOTHR"})

    with pytest.raises(ValueError, match="B0TESTOTHR"):
        render_document(RECORD, other)


def test_text_is_one_line_per_field():
    messy = RECORD.model_copy(
        update={"about": "Line one\n\nline  two\u00a0here", "title": "  Wooden\tRings "}
    )

    lines = render_document(messy, None, ("title", "about")).split("\n")

    assert lines == ["Wooden Rings", "About: Line one line two here"]


@pytest.mark.parametrize("fields", [("title", "colour"), ("Title",), ("title", "category", "")])
def test_an_unknown_field_name_is_refused(fields):
    with pytest.raises(ValueError, match="unknown document field"):
        render_document(RECORD, COLOR, fields)


def test_the_documents_asin_line_always_names_the_record_itself():
    wrong = RECORD.model_copy(
        update={"specs": "ProductDimensions:9x1x2inches|ASIN:B0WRONG000|Itemmodelnumber:7"}
    )

    text = render_document(wrong, None, ("title", "specs"))

    assert text.split("\n")[1] == (
        "Specs: ProductDimensions:9x1x2inches | ASIN: B0TESTFULL | Itemmodelnumber:7"
    )
    assert "B0WRONG000" not in text
    assert wrong.specs is not None and "B0WRONG000" in wrong.specs  # the record is untouched


def test_specs_without_an_asin_line_are_left_alone():
    assert render_document(RECORD, None, ("title", "specs")).endswith(
        "Specs: ProductDimensions: 6 x 6 x 8 inches"
    )
