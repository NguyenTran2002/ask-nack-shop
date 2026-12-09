"""The builders on the real files: counts that must not drift. Each test skips when the file isn't
downloaded (`make raw-2020`, `make raw-2023`), so CI and fresh clones are unaffected."""

import gzip
import json
import re
from pathlib import Path

import pandas as pd
import pytest

from nackshop.catalogs.cleaning import _CATEGORY_DROPS, _CATEGORY_RENAMES, split_segments
from nackshop.catalogs.document import render_document
from nackshop.catalogs.extended import build_extended_records
from nackshop.catalogs.project import build_project_records
from nackshop.contracts.ids import image_path

ROOT = Path(__file__).resolve().parents[3]
RAW_2020 = ROOT / "data/raw/2020/0000.parquet"
RAW_2023 = ROOT / "data/raw/2023/extended-2023-raw.jsonl.gz"
ALL_FIELDS = ("title", "category", "about", "specs", "description", "price", "age", "brand")


@pytest.fixture(scope="module")
def records_2020():
    if not RAW_2020.exists():
        pytest.skip(f"{RAW_2020.relative_to(ROOT)} not downloaded (make raw-2020)")
    return build_project_records(pd.read_parquet(RAW_2020))


@pytest.fixture(scope="module")
def records_2023():
    if not RAW_2023.exists():
        pytest.skip(f"{RAW_2023.relative_to(ROOT)} not downloaded (make raw-2023)")
    with gzip.open(RAW_2023, "rt", encoding="utf-8") as handle:
        raw = [json.loads(line) for line in handle]
    return build_extended_records(raw, pd.read_csv(ROOT / "manifests/extended-2023.csv"))


def test_the_2020_records_match_the_committed_product_list(records_2020):
    manifest = pd.read_csv(ROOT / "manifests/project-2020.csv")

    assert [r.id for r in records_2020] == list(manifest["product_id"])
    photos = {r.id: r.main_image_url for r in records_2020}
    for product_id, url in zip(manifest["product_id"], manifest["main_image_url"], strict=True):
        assert photos[product_id] == (url if isinstance(url, str) else None), product_id


def test_the_2020_coverage_counts_hold(records_2020):
    assert len(records_2020) == 10_001
    assert sum(r.price is not None for r in records_2020) == 9_838
    assert sum(r.age is not None for r in records_2020) == 5_960
    assert sum("age_raw" in r.extras for r in records_2020) == 11
    assert sum(bool(r.category_path) for r in records_2020) == 9_171
    assert sum(r.main_image_url is not None for r in records_2020) == 9_989


def test_the_2023_records_match_the_manifest(records_2023):
    manifest = pd.read_csv(ROOT / "manifests/extended-2023.csv")

    assert [r.id for r in records_2023] == list(manifest["product_id"])
    for record, count, url in zip(
        records_2023, manifest["rating_number"], manifest["main_image_url"], strict=True
    ):
        assert record.rating_count == count
        assert record.main_image_url == url
        assert record.price is not None and record.price.listed_year == 2023


def test_the_two_catalogs_share_no_product(records_2020, records_2023):
    assert not {r.id for r in records_2020} & {r.id for r in records_2023}


def test_every_id_has_a_safe_photo_path(records_2020, records_2023):
    data_dir = Path("data")
    for record in [*records_2020[:2000], *records_2023[:2000]]:
        path = image_path(record.catalog, record.id, data_dir)
        assert path.name == f"{record.id}.jpg" and path.parent.parent == data_dir / "images"


def test_the_2023_category_fallback_names_match_the_categorized_records(records_2023):
    """Decision F29: a record with no category list gets a one-item path whose name the
    categorized records also use at the top level, and no such name says "Amazon"."""
    has_list: dict[str, bool] = {}
    with gzip.open(RAW_2023, "rt", encoding="utf-8") as handle:
        for item in map(json.loads, handle):
            # The builder keeps the first record of a repeated id, so this does too.
            has_list.setdefault(item["parent_asin"], bool(item["categories"]))
    categorized = {r.category_path[0] for r in records_2023 if has_list[r.id]}
    fallback = [r for r in records_2023 if not has_list[r.id]]

    assert len(fallback) == 2070
    assert all(len(r.category_path) == 1 for r in fallback)
    assert {r.category_path[0] for r in fallback} <= categorized
    assert not [r.id for r in fallback if "amazon" in r.category_path[0].casefold()]


def test_no_category_level_presents_the_store_as_amazon(records_2020, records_2023):
    """F1: the agent and the shopper see whole category paths. No level at any depth, in either
    catalog, says "Amazon", except the brand line "AmazonBasics Accessories". The 8 products whose
    source top level is "Amazon Devices & Accessories" are filed under "Devices & Accessories"."""
    for records in (records_2020, records_2023):
        assert not [
            (r.id, level)
            for r in records
            for level in r.category_path
            if "amazon" in level.casefold() and level != "AmazonBasics Accessories"
        ]
    devices = [r for r in records_2023 if r.category_path[:1] == ["Devices & Accessories"]]
    assert len(devices) == 8
    assert all(r.category_path[1:] for r in devices)  # the rest of each path is kept


def test_the_category_cleanup_changes_only_the_known_records(records_2020, records_2023):
    """2020: the 2 "Top Selection from AmazonPets" paths. 2023: 22 records (8 devices, 8 SNAP EBT,
    3 student-exclusive, 2 fashion deals, 1 pets). Dropping a level never empties a path."""
    names = set(_CATEGORY_RENAMES) | _CATEGORY_DROPS
    with gzip.open(RAW_2023, "rt", encoding="utf-8") as handle:
        raw: dict[str, list[str]] = {}
        for item in map(json.loads, handle):
            raw.setdefault(item["parent_asin"], item["categories"] or [])
    assert sum(any(level in names for level in raw[r.id]) for r in records_2023) == 22
    assert all(r.category_path for r in records_2023)
    frame = pd.read_parquet(RAW_2020)
    assert sum(any(level in names for level in split_segments(c)) for c in frame["Category"]) == 2
    assert all(r.category_path for r in records_2020 if r.id in {"B0041L7W8C", "B00JSMXLIY"})


_MISSING_WORD = re.compile(r"\bnan\b|\bNone\b|<NA>", re.IGNORECASE)


def _own_words(record) -> str:
    parts = [record.title, *record.category_path, record.about, record.specs, record.description]
    return " ".join(part for part in [*parts, record.brand] if part)


def test_no_real_document_leaks_a_missing_value(records_2020, records_2023):
    """A "nan"/"None" word is a leak only when the record's own text lacks it."""
    for record in [*records_2020[::7], *records_2023[::50], *records_2023[-300:]]:
        text = render_document(record, None, ALL_FIELDS)
        assert text.startswith(record.title), record.id
        if _MISSING_WORD.search(text):
            assert _MISSING_WORD.search(_own_words(record)), (record.id, text[:200])


def test_a_real_2023_record_that_says_nan_in_its_source_is_not_a_leak(records_2023):
    record = next(r for r in records_2023 if r.id == "B06XD1VYDB")

    assert "NaN" in _own_words(record)
    assert "NaN" in render_document(record, None, ALL_FIELDS)
