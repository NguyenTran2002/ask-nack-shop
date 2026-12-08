"""Acceptance: the Catalogs seat's records, `build_project_records` (2020) and
`build_extended_records` (2023).

They run on the raw samples in fixtures/raw/ (`raw_2020_sample()`: 60 rows chosen to cover the
quirks, 59 product IDs; `raw_2023_sample()` with its manifest), never on the fixture records,
which are the lead's test data for the other seats. Cleaning decisions are the seat's; these tests
check only what the contracts and ARCHITECTURE.md fix. Each skips with `STUB:` while its target
is a stub.
"""

import copy
import re
from collections.abc import Iterator
from typing import Any

import pandas as pd

from nackshop.catalogs.extended import build_extended_records
from nackshop.catalogs.project import build_project_records
from nackshop.contracts.ids import (
    PLACEHOLDER_IMAGE_URLS,
    main_image_url,
    product_id_from_url,
    split_image_field,
)
from nackshop.contracts.products import ProductRecord
from nackshop.testing import fixture_manifest, raw_2020_sample, raw_2023_sample
from nackshop.testing.acceptance import skip_if_stub
from nackshop.testing.fixtures import QUIRKS_2020, QUIRKS_2023

UNIQUE_IDS_2020 = 59  # 60 raw rows; B07Y45KHTS is listed twice (rows 4218 and 9421)
DUPLICATE_ID = "B07Y45KHTS"
FIRST_ROW, SECOND_ROW = 4218, 9421

# Prices with only one reading: "$x.xx" (a single price) and "$a - $b" (a range).
SINGLE_PRICE = re.compile(r"\$(\d{1,3}(?:,\d{3})*\.\d{2})")
PRICE_RANGE = re.compile(r"\$(\d{1,3}(?:,\d{3})*\.\d{2}) - \$(\d{1,3}(?:,\d{3})*\.\d{2})")
NAN_WORD = re.compile(r"\bnan\b", re.IGNORECASE)


def _first_rows(raw: pd.DataFrame) -> dict[str, pd.Series]:
    """Each product ID's first raw row (the one its record keeps)."""
    rows: dict[str, pd.Series] = {}
    for _, row in raw.iterrows():
        rows.setdefault(product_id_from_url(row["Product Url"]), row)
    return rows


def _amount(text: str) -> float:
    return float(text.replace(",", ""))


def _strings(value: Any) -> Iterator[str]:
    """Every string inside a dumped record (fields, list items, dict keys and values)."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(key)
            yield from _strings(item)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _strings(item)


# --- 2020 -------------------------------------------------------------------------------------


def test_one_valid_record_per_2020_product_id():
    skip_if_stub(build_project_records)
    raw = raw_2020_sample()
    records = build_project_records(raw)

    ids = [record.id for record in records]
    assert len(ids) == len(set(ids)) == UNIQUE_IDS_2020
    assert set(ids) == set(_first_rows(raw))
    for record in records:
        assert isinstance(record, ProductRecord)
        assert ProductRecord.model_validate(record.model_dump()) == record  # validates for real
        assert record.catalog == "project-2020"


def test_the_duplicate_id_keeps_its_first_row():
    skip_if_stub(build_project_records)
    raw = raw_2020_sample()
    first, second = raw.loc[FIRST_ROW], raw.loc[SECOND_ROW]
    assert product_id_from_url(first["Product Url"]) == DUPLICATE_ID
    assert product_id_from_url(second["Product Url"]) == DUPLICATE_ID

    (record,) = [r for r in build_project_records(raw) if r.id == DUPLICATE_ID]

    # The two rows differ only in these fields: nothing from the second row may show up.
    texts = list(_strings(record.model_dump()))
    for column in ("Uniq Id", "Product Url", "Technical Details"):
        assert second[column] != first[column]
        assert not any(second[column] in text for text in texts), f"{column} of the second row"
    if record.source_url is not None:
        assert record.source_url == first["Product Url"]


def test_price_ranges_have_low_below_high():
    skip_if_stub(build_project_records)
    by_id = {record.id: record for record in build_project_records(raw_2020_sample())}

    for pid in QUIRKS_2020["price_range"]:
        price = by_id[pid].price
        assert price is not None, pid
        assert price.low < price.high, pid


def test_missing_prices_are_none():
    skip_if_stub(build_project_records)
    by_id = {record.id: record for record in build_project_records(raw_2020_sample())}

    for pid in QUIRKS_2020["missing_price"]:
        assert by_id[pid].price is None, pid


def test_every_price_is_a_2020_listing_with_its_raw_text():
    skip_if_stub(build_project_records)
    raw = raw_2020_sample()
    rows = _first_rows(raw)
    records = build_project_records(raw)

    priced = [record for record in records if record.price is not None]
    assert priced
    for record in priced:
        assert record.price.listed_year == 2020, record.id
        assert record.price.currency == "USD", record.id
        assert record.price.raw == rows[record.id]["Selling Price"], record.id  # verbatim


def test_plain_prices_and_ranges_parse_exactly():
    """A plain "$x.xx" or "$a - $b" has one reading; messier prices are the seat's call."""
    skip_if_stub(build_project_records)
    raw = raw_2020_sample()
    by_id = {record.id: record for record in build_project_records(raw)}

    checked = 0
    for pid, row in _first_rows(raw).items():
        text = row["Selling Price"]
        if not isinstance(text, str):
            continue
        if single := SINGLE_PRICE.fullmatch(text):
            low = high = _amount(single.group(1))
        elif price_range := PRICE_RANGE.fullmatch(text):
            low, high = _amount(price_range.group(1)), _amount(price_range.group(2))
        else:
            continue
        price = by_id[pid].price
        assert price is not None, pid
        assert (price.low, price.high) == (low, high), pid
        checked += 1
    assert checked >= 45  # the sample's plain prices and ranges


def test_no_main_photo_is_a_placeholder():
    skip_if_stub(build_project_records)
    records = build_project_records(raw_2020_sample())

    assert sum(record.main_image_url is not None for record in records) >= 50
    for record in records:
        assert record.main_image_url not in PLACEHOLDER_IMAGE_URLS, record.id


def test_main_photo_follows_the_2020_rule():
    """ARCHITECTURE.md 4.4: the first URL under /images/I/ that is not a placeholder, else
    none (the rule `nackshop.contracts.ids.main_image_url` implements)."""
    skip_if_stub(build_project_records)
    raw = raw_2020_sample()
    rows = _first_rows(raw)

    for record in build_project_records(raw):
        expected = main_image_url(split_image_field(rows[record.id]["Image"]))
        assert record.main_image_url == expected, record.id
    for pid in QUIRKS_2020["no_photo"]:
        assert main_image_url(split_image_field(rows[pid]["Image"])) is None


def test_the_raw_2020_frame_is_unchanged():
    skip_if_stub(build_project_records)
    raw = raw_2020_sample()
    before = raw.copy(deep=True)

    build_project_records(raw)

    pd.testing.assert_frame_equal(raw, before)


def test_no_2020_field_reads_nan():
    """Missing values arrive as NaN; none may turn into the text "nan"."""
    skip_if_stub(build_project_records)
    raw = raw_2020_sample()
    raw_texts = [value for value in raw.to_numpy().ravel() if isinstance(value, str)]
    assert not any(NAN_WORD.search(text) for text in raw_texts)  # no source text says "nan"

    for record in build_project_records(raw):
        for text in _strings(record.model_dump()):
            assert not NAN_WORD.search(text), (record.id, text[:80])


# --- 2023 -------------------------------------------------------------------------------------


def _extended() -> tuple[list[dict], pd.DataFrame, list[ProductRecord]]:
    raw = raw_2023_sample()
    manifest = fixture_manifest("extended-2023")
    return raw, manifest, build_extended_records(raw, manifest)


def _raw_by_id(raw: list[dict]) -> dict[str, dict]:
    return {item["parent_asin"]: item for item in raw}


def test_one_valid_record_per_manifest_product():
    skip_if_stub(build_extended_records)
    _, manifest, records = _extended()

    ids = [record.id for record in records]
    assert len(ids) == len(set(ids)) == len(manifest)
    assert set(ids) == set(manifest["product_id"])
    for record in records:
        assert isinstance(record, ProductRecord)
        assert ProductRecord.model_validate(record.model_dump()) == record
        assert record.catalog == "extended-2023"


def test_every_2023_price_is_a_2023_listing():
    skip_if_stub(build_extended_records)
    raw, _, records = _extended()
    source = _raw_by_id(raw)

    for record in records:
        value = source[record.id]["price"]
        if value is None:
            assert record.price is None, record.id
            continue
        amount = _amount(value.removeprefix("$")) if isinstance(value, str) else float(value)
        assert record.price is not None, record.id
        assert record.price.listed_year == 2023, record.id
        assert record.price.currency == "USD", record.id
        assert (record.price.low, record.price.high) == (amount, amount), record.id
    assert source[QUIRKS_2023["price_as_string"][0]]["price"] == "$43.99"


def test_rating_count_comes_from_rating_number():
    skip_if_stub(build_extended_records)
    raw, _, records = _extended()
    source = _raw_by_id(raw)

    for record in records:
        item = source[record.id]
        if item["rating_number"] is None:  # the missing-rating record
            assert record.rating is None, record.id
            assert record.rating_count in (None, 0), record.id
        else:
            assert record.rating_count == item["rating_number"], record.id
            assert record.rating == item["average_rating"], record.id
    assert source[QUIRKS_2023["missing_rating"][0]]["rating_number"] is None


def test_brand_is_the_store():
    skip_if_stub(build_extended_records)
    raw, _, records = _extended()
    source = _raw_by_id(raw)

    for record in records:
        assert record.brand == source[record.id]["store"].strip(), record.id


def test_2023_main_photo_is_the_manifests():
    skip_if_stub(build_extended_records)
    _, manifest, records = _extended()
    expected = dict(zip(manifest["product_id"], manifest["main_image_url"], strict=True))

    for record in records:
        assert record.main_image_url == expected[record.id], record.id


def test_the_2023_inputs_are_unchanged():
    skip_if_stub(build_extended_records)
    raw = raw_2023_sample()
    manifest = fixture_manifest("extended-2023")
    raw_before, manifest_before = copy.deepcopy(raw), manifest.copy(deep=True)

    build_extended_records(raw, manifest)

    assert raw == raw_before
    pd.testing.assert_frame_equal(manifest, manifest_before)
