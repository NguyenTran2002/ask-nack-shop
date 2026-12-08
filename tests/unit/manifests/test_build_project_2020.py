"""Tests for manifests/build_project_2020.py (no network; the module is loaded from its path)."""

import csv
import importlib.util
import io
import math
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "manifests" / "build_project_2020.py"


def _load():
    spec = importlib.util.spec_from_file_location("build_project_2020", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look the module up by name
    spec.loader.exec_module(module)
    return module


m = _load()

PIXEL = "https://images-na.ssl-images-amazon.com/images/G/01/x-locale/common/transparent-pixel.jpg"
NO_IMAGE = "https://images-na.ssl-images-amazon.com/images/I/01RmK%2BJ4pJL.jpg"
SIZE_CHART = "https://m.media-amazon.com/images/G/01/Merch/SizeChart/ATVPDKIKX0DER/HOUSEjpg"
A = "https://images-na.ssl-images-amazon.com/images/I/51j3fPQTQkL.jpg"
B = "https://images-na.ssl-images-amazon.com/images/I/31hKM3cSoSL.jpg"
MERCH = "https://m.media-amazon.com/images/I/41+7mCO2f4L.jpg"


def url(asin: str, slug: str = "Some-Product") -> str:
    return f"https://www.amazon.com/{slug}/dp/{asin}"


# --- product IDs ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("product_url", "expected"),
    [
        (url("B07KMVJJK7"), "B07KMVJJK7"),
        (url("0735336296"), "0735336296"),  # ISBN-style ASIN, all digits
        ("https://www.amazon.com/x/dp/B07KMVJJK7/ref=sr_1_1?k=v", "B07KMVJJK7"),
        ("https://www.amazon.com/x/dp/B07KMVJJK7?th=1", "B07KMVJJK7"),
        ("https://www.amazon.com/x/dp/B07KMVJJK7X", None),  # 11 characters: not an ASIN
        ("https://www.amazon.com/x/dp/b07kmvjjk7", None),  # ASINs are upper case
        ("https://www.amazon.com/gp/product/B07KMVJJK7", None),
        ("", None),
        (None, None),
        (math.nan, None),
    ],
)
def test_extract_product_id(product_url, expected):
    assert m.extract_product_id(product_url) == expected


# --- image fields --------------------------------------------------------------------------


def test_split_image_urls_keeps_order_and_drops_blanks():
    assert m.split_image_urls(f"{A}|{B}|{PIXEL}") == [A, B, PIXEL]
    assert m.split_image_urls(f" {A} || {B}|") == [A, B]


@pytest.mark.parametrize("missing", [math.nan, None, "", "   "])
def test_split_image_urls_missing(missing):
    assert m.split_image_urls(missing) == []


@pytest.mark.parametrize(
    ("candidate", "expected"),
    [
        (A, True),
        (MERCH, True),  # the other image host, with a literal "+"
        (PIXEL, False),  # the placeholder pixel
        (NO_IMAGE, False),  # "No image available" inside the photo store
        (SIZE_CHART, False),  # a site graphic under /images/G/
        ("https://images-na.ssl-images-amazon.com/images/G/01/Quarterdeck/enjpg", False),
    ],
)
def test_is_product_photo(candidate, expected):
    assert m.is_product_photo(candidate) is expected


def test_placeholders_are_exact_urls():
    assert m.PLACEHOLDER_URLS == {PIXEL, NO_IMAGE}


@pytest.mark.parametrize(
    ("image_field", "expected"),
    [
        (f"{A}|{B}|{PIXEL}", A),  # the usual shape: photos, then the pixel
        (f"{PIXEL}|{A}", A),  # the pixel first would be skipped
        (f"{NO_IMAGE}|{PIXEL}", ""),  # only the "No image available" graphic: no photo
        (f"{NO_IMAGE}|{B}", B),
        (f"{SIZE_CHART}|{B}", B),
        (A, A),  # 226 listings have no pixel at all
        (PIXEL, ""),
        (math.nan, ""),
        ("", ""),
    ],
)
def test_main_image_url(image_field, expected):
    assert m.main_image_url(image_field) == expected


# --- building rows -------------------------------------------------------------------------


def test_build_rows_keeps_first_duplicate_and_counts_no_photo():
    build = m.build_rows(
        [url("B000000001"), url("B000000002"), url("B000000001", "Other-Slug"), url("B000000003")],
        [f"{A}|{PIXEL}", math.nan, f"{B}|{PIXEL}", f"{NO_IMAGE}|{PIXEL}"],
    )
    assert build.rows_read == 4
    assert build.rows == [("B000000001", 0, A), ("B000000002", 1, ""), ("B000000003", 3, "")]
    assert build.duplicates == {"B000000001": [0, 2]}
    assert [row[0] for row in build.no_photo] == ["B000000002", "B000000003"]


def test_build_rows_records_every_extra_occurrence():
    build = m.build_rows([url("B000000001")] * 3, [A, B, A])
    assert build.rows == [("B000000001", 0, A)]
    assert build.duplicates == {"B000000001": [0, 1, 2]}


def test_build_rows_rejects_rows_without_an_id():
    with pytest.raises(ValueError, match="no /dp/<ASIN>"):
        m.build_rows([url("B000000001"), "https://www.amazon.com/nothing-here"], [A, B])


def test_build_rows_rejects_mismatched_lengths():
    with pytest.raises(ValueError, match="differ in length"):
        m.build_rows([url("B000000001")], [])


# --- CSV output ----------------------------------------------------------------------------


def test_to_csv_bytes_format():
    data = m.to_csv_bytes([("B000000002", 5, ""), ("B000000001", 2, A)])
    assert data == (
        b"product_id,source_row,main_image_url\nB000000001,2," + A.encode() + b"\nB000000002,5,\n"
    )
    assert b"\r" not in data


def test_to_csv_bytes_is_deterministic_and_round_trips():
    rows = [("B000000003", 9, MERCH), ("B000000001", 0, A), ("B000000002", 4, "")]
    first, second = m.to_csv_bytes(rows), m.to_csv_bytes(list(reversed(rows)))
    assert first == second
    parsed = list(csv.DictReader(io.StringIO(first.decode("utf-8"), newline="")))
    assert [(r["product_id"], int(r["source_row"]), r["main_image_url"]) for r in parsed] == sorted(
        rows, key=lambda row: row[1]
    )


# --- the real file, when it is on this machine ---------------------------------------------


@pytest.mark.skipif(not m.DEFAULT_PARQUET.exists(), reason="pinned 2020 Parquet not downloaded")
def test_pinned_file_measured_facts():
    import pandas as pd

    frame = pd.read_parquet(m.DEFAULT_PARQUET, columns=[m.URL_COLUMN, m.IMAGE_COLUMN])
    build = m.build_rows(frame[m.URL_COLUMN].tolist(), frame[m.IMAGE_COLUMN].tolist())
    assert build.rows_read == 10_002
    assert len(build.rows) == 10_001
    assert build.duplicates == {"B07Y45KHTS": [4218, 9421]}
    assert len(build.no_photo) == 12
    assert all(row[2] == "" or m.is_product_photo(row[2]) for row in build.rows)
