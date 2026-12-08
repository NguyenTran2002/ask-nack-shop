"""The product record: sparse records, price and age shapes, IDs, listing years."""

import math

import pytest
from pydantic import ValidationError

from nackshop.contracts.products import LISTED_YEAR, Age, Price, ProductRecord


def price(low: float = 9.99, high: float | None = None, year: int = 2020) -> Price:
    return Price(low=low, high=low if high is None else high, raw=f"${low}", listed_year=year)


# --- the record ----------------------------------------------------------------------------


def test_sparse_record_validates():
    record = ProductRecord(id="B07ABCDEF1", catalog="project-2020", title="X")
    assert record.category_path == [] and record.extras == {}
    assert record.price is None and record.age is None and record.main_image_url is None


def test_full_record_validates():
    record = ProductRecord(
        id="B07ABCDEF1",
        catalog="extended-2023",
        title="Wooden Train Set",
        category_path=["Toys & Games", "Play Vehicles", "Trains"],
        price=price(24.99, year=2023),
        age=Age(min_months=36, max_months=None, raw="3 years and up"),
        brand="Acme",
        rating=4.6,
        rating_count=1_204,
        about="Forty pieces.",
        specs="Weight: 2 pounds",
        description="A train set.",
        main_image_url="https://m.media-amazon.com/images/I/51abcdefgL.jpg",
        source_url="https://www.amazon.com/dp/B07ABCDEF1",
        extras={"bought_together": None},
    )
    assert record.price.listed_year == 2023 and record.age.min_months == 36


def test_mutable_defaults_are_not_shared():
    first = ProductRecord(id="B07ABCDEF1", catalog="project-2020", title="X")
    first.category_path.append("Toys")
    first.extras["k"] = 1
    second = ProductRecord(id="B07ABCDEF2", catalog="project-2020", title="Y")
    assert second.category_path == [] and second.extras == {}


@pytest.mark.parametrize("product_id", ["B07ABCDEF1", "0735336296"])
def test_id_accepts_asins(product_id):
    assert ProductRecord(id=product_id, catalog="project-2020", title="X").id == product_id


@pytest.mark.parametrize(
    "product_id", ["", "B07ABCDEF", "B07ABCDEF12", "b07abcdef1", "B07ABCDEF!", " B07ABCDEF1"]
)
def test_id_must_be_an_asin(product_id):
    with pytest.raises(ValidationError):
        ProductRecord(id=product_id, catalog="project-2020", title="X")


@pytest.mark.parametrize("title", ["", "   "])
def test_blank_title_raises(title):
    with pytest.raises(ValidationError):
        ProductRecord(id="B07ABCDEF1", catalog="project-2020", title=title)


def test_unknown_catalog_raises():
    with pytest.raises(ValidationError):
        ProductRecord(id="B07ABCDEF1", catalog="project-2021", title="X")


def test_unknown_field_raises():
    with pytest.raises(ValidationError, match="extra"):
        ProductRecord(id="B07ABCDEF1", catalog="project-2020", title="X", colour="red")
    with pytest.raises(ValidationError, match="extra"):
        Price(low=1, high=1, raw="$1", listed_year=2020, tax=0)


@pytest.mark.parametrize(("rating", "count"), [(-0.1, None), (5.1, None), (None, -1)])
def test_rating_bounds(rating, count):
    with pytest.raises(ValidationError):
        ProductRecord(
            id="B07ABCDEF1", catalog="extended-2023", title="X", rating=rating, rating_count=count
        )


# --- listing years -------------------------------------------------------------------------


def test_listed_years():
    assert LISTED_YEAR == {"project-2020": 2020, "extended-2023": 2023}


def test_listing_year_must_match_the_catalog():
    with pytest.raises(ValidationError, match="listed_year"):
        ProductRecord(id="B07ABCDEF1", catalog="project-2020", title="X", price=price(year=2023))
    with pytest.raises(ValidationError, match="listed_year"):
        ProductRecord(id="B07ABCDEF1", catalog="extended-2023", title="X", price=price(year=2020))
    record = ProductRecord(
        id="B07ABCDEF1", catalog="extended-2023", title="X", price=price(year=2023)
    )
    assert record.price.listed_year == 2023


# --- prices --------------------------------------------------------------------------------


def test_single_price_and_range():
    single = Price(low=9.99, high=9.99, raw="$9.99", listed_year=2020)
    assert single.currency == "USD" and single.low == single.high
    assert Price(low=5, high=12.5, raw="$5.00 - $12.50", listed_year=2020).high == 12.5


@pytest.mark.parametrize(
    ("low", "high"),
    [(5, 3), (0, 0), (0, 3), (-1, 3), (-1, -1), (math.nan, 3), (3, math.nan), (3, math.inf)],
)
def test_bad_price_shapes_raise(low, high):
    with pytest.raises(ValidationError):
        Price(low=low, high=high, raw="?", listed_year=2020)


def test_currency_is_usd_only():
    with pytest.raises(ValidationError):
        Price(low=1, high=1, raw="1 EUR", listed_year=2020, currency="EUR")


# --- ages ----------------------------------------------------------------------------------


@pytest.mark.parametrize(("low", "high"), [(36, None), (None, 24), (0, None), (24, 36), (36, 36)])
def test_age_shapes(low, high):
    age = Age(min_months=low, max_months=high, raw="as listed")
    assert (age.min_months, age.max_months) == (low, high)


@pytest.mark.parametrize(("low", "high"), [(None, None), (36, 24), (-1, None), (None, -3)])
def test_bad_age_shapes_raise(low, high):
    with pytest.raises(ValidationError):
        Age(min_months=low, max_months=high, raw="")
