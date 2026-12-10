"""The product detail contract (`nackshop.contracts.detail`): what the detail view may receive."""

import pytest
from pydantic import ValidationError

from nackshop.contracts.detail import ProductDetail, SpecRow


def detail(**fields) -> ProductDetail:
    base: dict = {
        "product_id": "B01MYTOKV8",
        "catalog": "project-2020",
        "listed_year": 2020,
        "title": "Triple Eight Sweatsaver Liner Skateboarding Helmet",
    }
    return ProductDetail.model_validate({**base, **fields})


def test_a_minimal_detail_has_empty_lists_and_no_price():
    d = detail()
    assert (d.about, d.description, d.specs, d.category_path) == ([], [], [], [])
    assert d.price_low is None and d.main_image_url is None


def test_the_listing_year_matches_the_catalog():
    assert detail(catalog="extended-2023", listed_year=2023).listed_year == 2023
    with pytest.raises(ValidationError, match="listed_year is 2023"):
        detail(catalog="extended-2023", listed_year=2020)


@pytest.mark.parametrize(
    "fields",
    [
        {"catalog": "partner"},
        {"product_id": "fx-p1"},
        {"price_low": 5.0},  # without price_high
        {"price_low": 6.0, "price_high": 5.0},
        {"price_low": 0.0, "price_high": 0.0},
        {"rating": 5.5},
        {"rating_count": -1},
        {"color_secondary": "red"},  # without a primary
        {"color_primary": "teal"},
        {"title": ""},
        {"source_url": "https://example.com/p"},  # no other URLs, no extra fields
        {"extras": {}},
    ],
)
def test_invalid_details_are_refused(fields):
    with pytest.raises(ValidationError):
        detail(**fields)


def test_spec_rows_need_words():
    assert SpecRow(label="Item weight", value="8.6 ounces").value == "8.6 ounces"
    with pytest.raises(ValidationError):
        SpecRow(label="", value="x")
    with pytest.raises(ValidationError):
        SpecRow(label="Item weight", value="")
