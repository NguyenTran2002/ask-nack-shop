"""The committed fixtures: raw samples, records, colors, manifests and synthetic photos agree with
each other, with the contracts, and with the quirks they are meant to cover."""

import csv
import io
import re

import pandas as pd
import pytest
from PIL import Image

from nackshop.contracts.colors import ColorRecord
from nackshop.contracts.ids import (
    PLACEHOLDER_IMAGE_URLS,
    main_image_url,
    product_id_from_url,
    split_image_field,
)
from nackshop.contracts.products import LISTED_YEAR, ProductRecord
from nackshop.testing.fixtures import (
    COMPARABLE_GROUP,
    EDITED_2023,
    FIXTURE_COLOR_RGB,
    FIXTURES,
    MULTICOLOR_STRIPES,
    QUIRKS_2020,
    QUIRKS_2023,
    ROOT,
    fixture_colors,
    fixture_image,
    fixture_manifest,
    fixture_records,
    raw_2020_sample,
    raw_2023_sample,
)

CATALOGS = ("project-2020", "extended-2023")
RECORD_COUNTS = {"project-2020": 50, "extended-2023": 20}
SINGLE_PRICE = re.compile(r"\$\d{1,3}(?:,\d{3})*(?:\.\d+)?|\$\d+(?:\.\d+)?")
RANGE_PRICE = re.compile(r"\$[\d,.]+ - \$[\d,.]+")
AGE = re.compile(r"(?i)manufacturer\s*recommended\s*age\s*:")


def _ids_from_urls(frame: pd.DataFrame) -> pd.Series:
    return frame["Product Url"].map(product_id_from_url)


def _row_for(frame: pd.DataFrame, product_id: str) -> pd.Series:
    rows = frame[_ids_from_urls(frame) == product_id]
    assert len(rows) >= 1, f"{product_id} is not in the raw 2020 sample"
    return rows.iloc[0]


def _raw_2023_by_id() -> dict[str, dict]:
    return {record["parent_asin"]: record for record in raw_2023_sample()}


# --- paths ------------------------------------------------------------------------------------


def test_paths_point_at_the_repo():
    assert (ROOT / "pyproject.toml").is_file()
    assert FIXTURES == ROOT / "fixtures"
    assert (FIXTURES / "build_fixtures.py").is_file()


def test_fixtures_stay_under_two_megabytes():
    total = sum(path.stat().st_size for path in FIXTURES.rglob("*") if path.is_file())
    assert total < 2 * 1024 * 1024, f"fixtures/ holds {total:,} bytes"


# --- records ----------------------------------------------------------------------------------


@pytest.mark.parametrize("catalog", CATALOGS)
def test_every_fixture_record_validates(catalog):
    path = FIXTURES / "records" / f"{catalog}.jsonl"
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == RECORD_COUNTS[catalog]
    for line in lines:
        record = ProductRecord.model_validate_json(line)
        assert record.catalog == catalog
    records = fixture_records(catalog)
    assert all(isinstance(record, ProductRecord) for record in records)
    assert len({record.id for record in records}) == len(records)


@pytest.mark.parametrize("catalog", CATALOGS)
def test_record_prices_carry_their_catalog_year(catalog):
    priced = [record for record in fixture_records(catalog) if record.price is not None]
    assert priced
    assert {record.price.listed_year for record in priced} == {LISTED_YEAR[catalog]}


def test_catalogs_share_no_product_id():
    project = {record.id for record in fixture_records("project-2020")}
    extended = {record.id for record in fixture_records("extended-2023")}
    assert not project & extended


def test_records_are_fresh_objects_each_call():
    first = fixture_records("project-2020")
    first[0].title = "changed"
    assert fixture_records("project-2020")[0].title != "changed"


# --- manifests --------------------------------------------------------------------------------


@pytest.mark.parametrize("catalog", CATALOGS)
def test_record_ids_equal_manifest_ids(catalog):
    manifest = fixture_manifest(catalog)
    records = fixture_records(catalog)
    assert list(manifest["product_id"]) == [record.id for record in records]
    by_id = dict(zip(manifest["product_id"], manifest["main_image_url"], strict=True))
    for record in records:
        assert record.main_image_url == by_id[record.id]


def test_manifest_ids_are_strings():
    manifest = fixture_manifest("project-2020")
    assert "1604189274" in set(manifest["product_id"])  # an all-digit ASIN keeps its form
    assert all(isinstance(value, str) for value in manifest["product_id"])


def test_project_manifest_rows_match_the_committed_product_list():
    with (ROOT / "manifests" / "project-2020.csv").open(encoding="utf-8", newline="") as handle:
        real = {row["product_id"]: row for row in csv.DictReader(handle)}
    manifest = fixture_manifest("project-2020")
    assert list(manifest.columns) == ["product_id", "source_row", "main_image_url"]
    for row in manifest.itertuples(index=False):
        assert real[row.product_id]["source_row"] == str(row.source_row)
        assert real[row.product_id]["main_image_url"] == row.main_image_url


def test_extended_manifest_follows_the_selection_rules():
    manifest = fixture_manifest("extended-2023")
    assert list(manifest.columns) == [
        "product_id",
        "department",
        "rating_number",
        "main_image_url",
    ]
    raw = _raw_2023_by_id()
    assert set(manifest["product_id"]) == set(raw)
    for row in manifest.itertuples(index=False):
        record = raw[row.product_id]
        images = record["images"]
        main = next((im for im in images if im.get("variant") == "MAIN"), images[0])
        assert row.main_image_url == main["large"]
        assert row.rating_number == (record.get("rating_number") or 0)


# --- photos and colors ------------------------------------------------------------------------


@pytest.mark.parametrize("catalog", CATALOGS)
def test_every_record_has_a_64_pixel_jpeg(catalog):
    for record in fixture_records(catalog):
        data = fixture_image(catalog, record.id)
        image = Image.open(io.BytesIO(data))
        assert image.format == "JPEG"
        assert image.size == (64, 64)


def test_image_bytes_are_unique():
    images = [
        fixture_image(catalog, record.id)
        for catalog in CATALOGS
        for record in fixture_records(catalog)
    ]
    assert len(set(images)) == len(images)


def test_fixture_image_rejects_an_unknown_product():
    with pytest.raises(FileNotFoundError):
        fixture_image("project-2020", "B000000000")
    with pytest.raises(ValueError):
        fixture_image("project-2020", "../secrets")


def test_one_color_row_per_record():
    colors = fixture_colors()
    assert all(isinstance(color, ColorRecord) for color in colors)
    record_ids = {record.id for catalog in CATALOGS for record in fixture_records(catalog)}
    assert [color.product_id for color in colors] == sorted(record_ids)
    assert {color.model for color in colors} == {"fixture"}
    assert all(color.color_primary is not None for color in colors)
    assert any(color.color_secondary is not None for color in colors)


def test_photo_fill_matches_the_color_row():
    catalog_of = {record.id: catalog for catalog in CATALOGS for record in fixture_records(catalog)}
    for color in fixture_colors():
        data = fixture_image(catalog_of[color.product_id], color.product_id)
        image = Image.open(io.BytesIO(data)).convert("RGB")
        if color.color_primary == "multicolor":  # four vertical stripes, 16 pixels each
            probes = [((16 * i + 2, 1), name) for i, name in enumerate(MULTICOLOR_STRIPES)]
        else:
            probes = [((1, 1), color.color_primary)]
        for point, name in probes:
            pixel, expected = image.getpixel(point), FIXTURE_COLOR_RGB[name]
            assert all(abs(a - b) <= 24 for a, b in zip(pixel, expected, strict=True)), (
                f"{color.product_id}: pixel {point} is {pixel}, not {name} {expected}"
            )


# --- the raw 2020 sample and its quirks --------------------------------------------------------


def test_raw_2020_sample_shape():
    raw = raw_2020_sample()
    assert len(raw) == 60
    assert raw.index.is_monotonic_increasing  # the row in the pinned file
    assert "Product Url" in raw.columns and "Selling Price" in raw.columns
    assert _ids_from_urls(raw).nunique() == 59  # one ID appears twice


def test_raw_2020_sample_ids_agree_with_the_product_list():
    with (ROOT / "manifests" / "project-2020.csv").open(encoding="utf-8", newline="") as handle:
        real = {int(row["source_row"]): row for row in csv.DictReader(handle)}
    raw = raw_2020_sample()
    for source_row, url, image in zip(raw.index, raw["Product Url"], raw["Image"], strict=True):
        if source_row in real:  # the duplicate's second row is not in the product list
            assert product_id_from_url(url) == real[source_row]["product_id"]
            expected = real[source_row]["main_image_url"] or None
            assert main_image_url(split_image_field(image)) == expected


def test_every_2020_record_comes_from_the_raw_sample():
    raw = raw_2020_sample()
    raw_ids = set(_ids_from_urls(raw))
    for record in fixture_records("project-2020"):
        assert record.id in raw_ids
        assert record.extras["source_row"] in raw.index


def test_raw_2020_quirks_hold():
    raw = raw_2020_sample()
    ids = _ids_from_urls(raw)
    for product_id in QUIRKS_2020["price_range"]:
        assert RANGE_PRICE.fullmatch(_row_for(raw, product_id)["Selling Price"])
    for product_id in QUIRKS_2020["missing_price"]:
        assert pd.isna(_row_for(raw, product_id)["Selling Price"])
    for product_id in QUIRKS_2020["messy_price"]:
        price = _row_for(raw, product_id)["Selling Price"]
        assert isinstance(price, str)
        assert not SINGLE_PRICE.fullmatch(price) and not RANGE_PRICE.fullmatch(price)
    for product_id in QUIRKS_2020["age"] + QUIRKS_2020["age_min_above_max"]:
        assert AGE.search(_row_for(raw, product_id)["Product Specification"])
    for product_id in QUIRKS_2020["no_category"]:
        assert pd.isna(_row_for(raw, product_id)["Category"])
    for product_id in QUIRKS_2020["boilerplate"]:
        assert "Make sure this fits" in _row_for(raw, product_id)["About Product"]
    for product_id in QUIRKS_2020["spec_keys_lost_spaces"]:
        assert "ProductDimensions:" in _row_for(raw, product_id)["Product Specification"]
    for product_id in QUIRKS_2020["spec_keys_with_spaces"]:
        assert "Shipping Weight:" in _row_for(raw, product_id)["Product Specification"]
    for product_id in QUIRKS_2020["duplicate_id"]:
        assert (ids == product_id).sum() == 2
    for product_id in QUIRKS_2020["no_photo"]:
        assert main_image_url(split_image_field(_row_for(raw, product_id)["Image"])) is None


def test_records_cover_the_quirks_they_should():
    records = {record.id: record for record in fixture_records("project-2020")}
    for product_id in QUIRKS_2020["price_range"]:
        assert records[product_id].price.low < records[product_id].price.high
    for product_id in QUIRKS_2020["missing_price"]:
        assert records[product_id].price is None
    assert any(product_id in records for product_id in QUIRKS_2020["messy_price"])
    for product_id in QUIRKS_2020["age"]:
        assert records[product_id].age is not None
    for product_id in QUIRKS_2020["no_category"]:
        assert records[product_id].category_path == []
    assert QUIRKS_2020["duplicate_id"][0] in records
    for product_id in QUIRKS_2020["no_photo"]:  # every fixture record has a photo
        assert product_id not in records
    for record in records.values():
        assert record.main_image_url is not None
        assert record.main_image_url not in PLACEHOLDER_IMAGE_URLS


def test_comparable_group():
    records = {record.id: record for record in fixture_records("project-2020")}
    assert len(COMPARABLE_GROUP) >= 4
    group = [records[product_id] for product_id in COMPARABLE_GROUP]
    prices = [record.price.low for record in group]
    assert all(record.price.low == record.price.high for record in group)
    assert len(set(prices)) == len(prices)
    stems = {record.title.split(",")[0] for record in group}
    assert len(stems) == 1  # near-identical titles: one product line in sizes and colors


# --- the raw 2023 sample and its quirks --------------------------------------------------------


def test_raw_2023_sample_shape():
    raw = raw_2023_sample()
    assert len(raw) == 20
    assert all(isinstance(record, dict) for record in raw)
    assert [record["parent_asin"] for record in raw] == [
        record.id for record in fixture_records("extended-2023")
    ]


def test_raw_2023_quirks_hold():
    raw = _raw_2023_by_id()
    for product_id in QUIRKS_2023["main_image_not_first"]:
        variants = [image.get("variant") for image in raw[product_id]["images"]]
        assert "MAIN" in variants and variants[0] != "MAIN"
    for product_id in QUIRKS_2023["missing_rating"]:
        assert raw[product_id]["average_rating"] is None
        assert raw[product_id]["rating_number"] is None
    for product_id in QUIRKS_2023["price_as_string"]:
        assert isinstance(raw[product_id]["price"], str)
    for product_id in QUIRKS_2023["no_price"]:
        assert raw[product_id]["price"] is None
    for product_id in QUIRKS_2023["no_category"]:
        assert raw[product_id]["categories"] == []
    assert set(EDITED_2023) <= set(raw)


def test_2023_records_follow_their_raw_records():
    raw = _raw_2023_by_id()
    for record in fixture_records("extended-2023"):
        source = raw[record.id]
        assert record.title == source["title"]
        assert record.rating_count == source["rating_number"]
        assert record.rating == source["average_rating"]
    records = {record.id: record for record in fixture_records("extended-2023")}
    for product_id in QUIRKS_2023["price_as_string"]:
        assert records[product_id].price is not None
        assert records[product_id].price.raw == raw[product_id]["price"]
    for product_id in QUIRKS_2023["missing_rating"]:
        assert records[product_id].rating is None and records[product_id].rating_count is None
