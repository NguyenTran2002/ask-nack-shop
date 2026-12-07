"""Product IDs from URLs, the 2020 Image field, the main photo rule, and image cache paths."""

import csv
import math
from pathlib import Path

import pytest

from nackshop.contracts.ids import (
    PLACEHOLDER_IMAGE_URLS,
    image_path,
    main_image_url,
    product_id_from_url,
    split_image_field,
)

REPO = Path(__file__).resolve().parents[3]
RAW_2020 = REPO / "data" / "raw" / "2020" / "0000.parquet"
MANIFEST_2020 = REPO / "manifests" / "project-2020.csv"

PIXEL = "https://images-na.ssl-images-amazon.com/images/G/01/x-locale/common/transparent-pixel.jpg"
NO_IMAGE = "https://images-na.ssl-images-amazon.com/images/I/01RmK%2BJ4pJL.jpg"
SIZE_CHART = "https://m.media-amazon.com/images/G/01/Merch/SizeChart/ATVPDKIKX0DER/HOUSEjpg"
A = "https://images-na.ssl-images-amazon.com/images/I/51j3fPQTQkL.jpg"
B = "https://images-na.ssl-images-amazon.com/images/I/31hKM3cSoSL.jpg"
MERCH = "https://m.media-amazon.com/images/I/41+7mCO2f4L.jpg"


# --- product IDs ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://www.amazon.com/Some-Name/dp/B07ABCDEF1", "B07ABCDEF1"),
        ("https://www.amazon.com/Some-Name/dp/0735336296", "0735336296"),  # all-digit ASIN
        ("https://www.amazon.com/x/dp/B07ABCDEF1/ref=sr_1_1?k=v", "B07ABCDEF1"),
        ("https://www.amazon.com/x/dp/B07ABCDEF1?th=1", "B07ABCDEF1"),
        ("https://www.amazon.com/x/dp/B07ABCDEF1#reviews", "B07ABCDEF1"),
        ("https://www.amazon.com/x/dp/B07ABCDEF1X", None),  # 11 characters: not an ASIN
        ("https://www.amazon.com/x/dp/b07abcdef1", None),  # ASINs are upper case
        ("https://www.amazon.com/gp/product/B07ABCDEF1", None),  # no /dp/
        ("https://www.amazon.com/Some-Name", None),
        ("", None),
    ],
)
def test_product_id_from_url(url, expected):
    assert product_id_from_url(url) == expected


# --- the Image field and the main photo ----------------------------------------------------


def test_split_image_field_keeps_order_and_drops_blanks():
    assert split_image_field(f"{A}|{B}|{PIXEL}") == [A, B, PIXEL]
    assert split_image_field(f" {A} || {B}|") == [A, B]


@pytest.mark.parametrize("missing", [math.nan, None, "", "   "])
def test_split_image_field_missing(missing):
    assert split_image_field(missing) == []


def test_placeholders_are_exact_urls():
    assert PLACEHOLDER_IMAGE_URLS == frozenset({PIXEL, NO_IMAGE})


@pytest.mark.parametrize(
    ("urls", "expected"),
    [
        ([PIXEL, A, B], A),  # the brief's case: a placeholder first is skipped
        ([A, B, PIXEL], A),  # the usual shape: photos, then the pixel
        ([NO_IMAGE, B], B),  # "No image available" sits in the photo store but is skipped
        ([SIZE_CHART, B], B),  # site graphics under /images/G/ are not photos
        ([MERCH, A], MERCH),  # the other image host
        ([PIXEL, NO_IMAGE], None),  # only placeholders
        ([SIZE_CHART], None),
        ([], None),
    ],
)
def test_main_image_url(urls, expected):
    assert main_image_url(urls) == expected


def test_main_image_url_takes_any_iterable():
    assert main_image_url(iter([PIXEL, B, A])) == B


# --- image cache paths ---------------------------------------------------------------------


def test_image_path():
    data = Path("data")
    assert image_path("extended-2023", "B07ABCDEF1", data) == Path(
        "data/images/extended/B07ABCDEF1.jpg"
    )
    assert image_path("project-2020", "0735336296", data) == Path(
        "data/images/project/0735336296.jpg"
    )


@pytest.mark.parametrize("product_id", ["../../etc/passwd", "B07ABCDEF1/x", "b07abcdef1", ""])
def test_image_path_rejects_anything_but_an_asin(product_id):
    with pytest.raises(ValueError, match="product ID"):
        image_path("project-2020", product_id, Path("data"))


# --- agreement with the committed 2020 product list, when the raw file is here --------------


@pytest.mark.skipif(
    not RAW_2020.exists(), reason="data/raw/2020/0000.parquet not downloaded (make raw-2020)"
)
def test_reproduces_the_2020_product_list():
    import pandas as pd

    frame = pd.read_parquet(RAW_2020, columns=["Product Url", "Image"])
    derived: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    for source_row, (url, field) in enumerate(
        zip(frame["Product Url"].tolist(), frame["Image"].tolist(), strict=True)
    ):
        product_id = product_id_from_url(url)
        assert product_id is not None, f"row {source_row} has no product ID"
        if product_id in seen:
            continue
        seen.add(product_id)
        photo = main_image_url(split_image_field(field)) or ""
        derived.append((product_id, str(source_row), photo))

    with MANIFEST_2020.open(encoding="utf-8", newline="") as handle:
        manifest = [tuple(row) for row in csv.reader(handle)][1:]
    assert len(derived) == 10_001
    assert derived == manifest
