"""Product cards, built in code from a search hit, a product record plus its color row, or a partner
product, and the color table that fills a record's colors (checkout backend plan, Task 2)."""

import threading
import time

import pytest

from nackshop.agent import cards as cards_module
from nackshop.agent.cards import (
    ColorTable,
    card_from_hit,
    card_from_partner,
    card_from_record,
    lowest_new_usd_offer,
)
from nackshop.contracts.partners import PartnerOffer, PartnerProduct
from nackshop.contracts.retrieval import Hit, SearchRequest
from nackshop.testing.fixtures import fixture_colors, fixture_records
from nackshop.testing.partners import fixture_partner_products
from nackshop.testing.services import fixture_retriever

COLORS = {color.product_id: color for color in fixture_colors()}


def record(product_id: str):
    records = fixture_records("project-2020") + fixture_records("extended-2023")
    return next(r for r in records if r.id == product_id)


def partner(partner_id: str) -> PartnerProduct:
    return next(p for p in fixture_partner_products() if p.partner_id == partner_id)


def offer(price: float, condition="new", currency="USD", merchant="M", **fields) -> PartnerOffer:
    return PartnerOffer(
        merchant=merchant,
        price=price,
        currency=currency,
        condition=condition,
        url="https://merchant.example/p",
        **fields,
    )


def product(*offers: PartnerOffer) -> PartnerProduct:
    return PartnerProduct(
        partner_id="fx-test", title="Test", image_url=None, offers=list(offers), source="shopify"
    )


def write_rows(path, *colors) -> None:
    path.write_text("".join(color.model_dump_json() + "\n" for color in colors), encoding="utf-8")


# --- catalog cards -----------------------------------------------------------------------------


def test_card_from_hit_copies_price_photo_and_colors():
    hits = fixture_retriever().search(SearchRequest(text="helmet"))
    hit = next(h for h in hits if h.product_id == "B01MYTOKV8")
    card = card_from_hit(hit)
    assert (card.source, card.price_low, card.price_high, card.listed_year) == (
        "project-2020",
        33.81,
        33.81,
        2020,
    )
    assert card.product_id == "B01MYTOKV8" and card.title == hit.title
    assert card.price_raw == hit.price.raw
    assert card.image_url == hit.main_image_url and card.color_primary == hit.color_primary
    assert card.color_secondary == hit.color_secondary
    assert card.merchant is None and card.inferred_fields == []


def test_card_from_hit_without_a_price_still_carries_its_listing_year():
    hit = Hit(product_id="B09X9XW42H", catalog="extended-2023", score=1.0, title="Mothman")
    card = card_from_hit(hit)
    assert card.price_low is None and card.price_raw is None and card.listed_year == 2023
    assert card.image_url is None and card.color_primary is None


def test_card_from_record_keeps_ranges_and_missing_prices():
    ranged = card_from_record(record("B07944PNH6"), None)
    assert (ranged.price_low, ranged.price_high) == (29.44, 49.99)
    assert ranged.price_raw == "$29.44 - $49.99"
    assert ranged.listed_year == 2020 and ranged.color_primary is None
    assert ranged.image_url == record("B07944PNH6").main_image_url
    bare = card_from_record(record("B07SPV6B1F"), None)
    assert bare.price_low is None and bare.price_raw is None and bare.listed_year == 2020
    mothman = card_from_record(record("B09X9XW42H"), COLORS["B09X9XW42H"])
    assert mothman.listed_year == 2023 and mothman.source == "extended-2023"
    assert mothman.color_primary == COLORS["B09X9XW42H"].color_primary
    assert mothman.color_secondary == COLORS["B09X9XW42H"].color_secondary


def test_card_from_record_refuses_another_products_colors():
    with pytest.raises(ValueError, match="B01MYTOKV8"):
        card_from_record(record("B07944PNH6"), COLORS["B01MYTOKV8"])


# --- partner cards -----------------------------------------------------------------------------


def test_lowest_new_usd_offer_ignores_other_conditions_and_currencies_and_keeps_the_first_tie():
    first, second = offer(30.0, merchant="First"), offer(30.0, merchant="Second")
    cheap_used, cheap_euro = offer(10.0, condition="used"), offer(9.0, currency="EUR")
    best = lowest_new_usd_offer(product(offer(31.0), cheap_used, first, cheap_euro, second))
    assert best is not None and best.merchant == "First"
    assert lowest_new_usd_offer(product(cheap_used, cheap_euro)) is None
    assert lowest_new_usd_offer(product()) is None


def test_card_from_partner_takes_the_lowest_new_usd_offer():
    card = card_from_partner(partner("fx-p1"))  # new 42.00 Skate Supply Co, used 24.50
    assert (card.price_low, card.merchant, card.condition, card.offer_count) == (
        42.0,
        "Skate Supply Co",
        "new",
        2,
    )
    assert card.price_high == 42.0 and card.price_raw is None
    assert card.listed_year is None and card.source == "partner" and card.product_id == "fx-p1"
    assert card.title == partner("fx-p1").title and card.image_url == partner("fx-p1").image_url
    assert card_from_partner(partner("fx-p7")).price_low == 59.99  # refurbished 41.00 ignored
    # The chosen offer's inferred fields, not another offer's (fx-p5's unknown-condition offer).
    assert card_from_partner(partner("fx-p5")).inferred_fields == []
    inferred = card_from_partner(product(offer(12.0, inferred_fields=["price"])))
    assert inferred.inferred_fields == ["price"]


def test_partner_card_without_a_new_usd_offer_has_no_price():
    card = card_from_partner(product(offer(24.50, condition="used"), offer(30.0, currency="EUR")))
    assert (card.price_low, card.price_high, card.merchant, card.condition) == (
        None,
        None,
        None,
        None,
    )
    assert card.offer_count == 2 and card.inferred_fields == [] and card.title == "Test"


# --- the color table ---------------------------------------------------------------------------


def test_color_table_from_records():
    table = ColorTable.from_records(fixture_colors())
    assert table.get("B09X9XW42H") == COLORS["B09X9XW42H"]
    assert table.get("B000000000") is None
    # Each get is a fresh record: changing one changes nothing in the table.
    table.get("B09X9XW42H").color_primary = None
    assert table.get("B09X9XW42H") == COLORS["B09X9XW42H"]


def test_color_table_from_files_reads_nothing_until_the_first_get(tmp_path, caplog):
    first, missing, second = tmp_path / "a.jsonl", tmp_path / "missing.jsonl", tmp_path / "b.jsonl"
    write_rows(first, COLORS["B01MYTOKV8"])
    table = ColorTable.from_files([first, missing, second])
    write_rows(second, COLORS["B09X9XW42H"])  # written after the table was made
    with caplog.at_level("WARNING"):
        assert table.get("B09X9XW42H") == COLORS["B09X9XW42H"]
    assert table.get("B01MYTOKV8") == COLORS["B01MYTOKV8"]
    assert table.get("B07944PNH6") is None
    assert "missing.jsonl" in caplog.text
    # Loaded once: a row written after the first get is not read.
    write_rows(first, COLORS["B01MYTOKV8"], COLORS["B07944PNH6"])
    assert table.get("B07944PNH6") is None


def test_color_table_loads_once_under_concurrent_gets(tmp_path, monkeypatch):
    path = tmp_path / "colors.jsonl"
    write_rows(path, COLORS["B01MYTOKV8"])
    reads = []
    real_read = cards_module._read_color_rows

    def slow_read(paths):
        reads.append(paths)
        time.sleep(0.05)  # widen the window for a second load
        return real_read(paths)

    monkeypatch.setattr(cards_module, "_read_color_rows", slow_read)
    table = ColorTable.from_files([path])
    found = []
    threads = [
        threading.Thread(target=lambda: found.append(table.get("B01MYTOKV8"))) for _ in range(8)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(reads) == 1 and found == [COLORS["B01MYTOKV8"]] * 8


def test_color_table_skips_bad_lines_and_never_raises_on_a_bad_row(tmp_path, caplog):
    path = tmp_path / "colors.jsonl"
    good = COLORS["B01MYTOKV8"].model_dump_json()
    bad_color = COLORS["B09X9XW42H"].model_dump_json().replace('"color_primary":', '"x":', 1)
    path.write_text(
        "\n".join(["", "not json", '{"color_primary": "red"}', "[1, 2]", good, bad_color]) + "\n",
        encoding="utf-8",
    )
    table = ColorTable.from_files([path])
    with caplog.at_level("WARNING"):
        assert table.get("B01MYTOKV8") == COLORS["B01MYTOKV8"]
        assert table.get("B09X9XW42H") is None  # a row that is not a ColorRecord
    assert "3 unreadable lines" in caplog.text and "B09X9XW42H" in caplog.text
