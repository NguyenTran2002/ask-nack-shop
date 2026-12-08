"""Acceptance: the Catalogs seat's document builder, `render_document`.

The text it renders is what gets embedded, keyword-indexed and read by the model (ARCHITECTURE.md
4.3). Which fields go in by default (`DEFAULT_FIELDS`), and how each is written, is the seat's
(the field-combination study); these tests check only that it is deterministic, keeps the title,
never leaks missing values as "nan" or "None", reacts to `fields` (a field whose text the title
already contains may be left out), and shows a price with its listing year. Text is compared
after NFKC normalization and with whitespace collapsed. Skips with `STUB:` while `render_document`
is a stub.
"""

import re
import unicodedata
from datetime import UTC, datetime
from typing import get_args

import pytest

from nackshop.catalogs.document import DEFAULT_FIELDS, DocField, render_document
from nackshop.contracts.colors import ColorRecord
from nackshop.contracts.products import Age, Price, ProductRecord
from nackshop.testing import fixture_colors, fixture_records
from nackshop.testing.acceptance import skip_if_stub

ALL_FIELDS: tuple[DocField, ...] = get_args(DocField)
NAN_WORD = re.compile(r"\bnan\b", re.IGNORECASE)
NONE_WORD = re.compile(r"\bNone\b")
YEAR = re.compile(r"\b20\d\d\b")

# A record with every field set, and its color row (no field text repeats another's).
FULL = ProductRecord(
    id="B0TESTFULL",
    catalog="project-2020",
    title="Wooden Stacking Rings, 7 Pieces",
    category_path=["Toys & Games", "Baby & Toddler Toys", "Stacking Toys"],
    price=Price(low=33.81, high=33.81, raw="$33.81", listed_year=2020),
    age=Age(min_months=18, max_months=None, raw="18monthsandup"),
    brand="Maple Works",
    about="Seven smooth rings | Water-based paint",
    specs="ProductDimensions: 6 x 6 x 8 inches",
    description="A classic stacker for little hands.",
    main_image_url="https://images.example/full.jpg",
    source_url="https://store.example/dp/B0TESTFULL",
)
FULL_COLOR = ColorRecord(
    product_id=FULL.id,
    color_primary="red",
    color_secondary="blue",
    model="fixture",
    prompt_version="test",
    created_at=datetime(2026, 12, 7, tzinfo=UTC),
)

# Records with nothing but the required fields: every other field is missing.
SPARSE = [
    ProductRecord(id="B0TESTSPRS", catalog="project-2020", title="Plain Wooden Spinning Top"),
    ProductRecord(id="B0TESTSPRT", catalog="extended-2023", title="Felt Finger Puppet Set"),
]


def _squash(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split())


def _fixture_pairs() -> list[tuple[ProductRecord, ColorRecord]]:
    colors = {color.product_id: color for color in fixture_colors()}
    records = fixture_records("project-2020") + fixture_records("extended-2023")
    return [(record, colors[record.id]) for record in records]


def _has(record: ProductRecord, color: ColorRecord | None, field: DocField) -> bool:
    """Whether the record (or its color row) has a value for `field`."""
    if field == "color":
        return color is not None and color.color_primary is not None
    attribute = {"category": "category_path"}.get(field, field)
    return bool(getattr(record, attribute))


def _in_title(record: ProductRecord, field: DocField) -> bool:
    """Whether the field's text is already in the title (a renderer may leave it out)."""
    value = getattr(record, field) if field in ("brand", "about", "specs", "description") else None
    return isinstance(value, str) and _squash(value).casefold() in _squash(record.title).casefold()


def test_the_doc_fields_and_the_default():
    """The default mix is the field study's to set: any non-empty choice that keeps the title."""
    skip_if_stub(render_document)

    assert set(ALL_FIELDS) == {
        "title",
        "category",
        "about",
        "specs",
        "description",
        "price",
        "age",
        "brand",
        "color",
    }
    assert isinstance(DEFAULT_FIELDS, tuple) and DEFAULT_FIELDS
    assert set(DEFAULT_FIELDS) <= set(ALL_FIELDS)
    assert len(set(DEFAULT_FIELDS)) == len(DEFAULT_FIELDS)
    assert "title" in DEFAULT_FIELDS
    text = render_document(FULL, FULL_COLOR, DEFAULT_FIELDS)
    assert isinstance(text, str) and _squash(FULL.title) in _squash(text)


@pytest.mark.parametrize("fields", [DEFAULT_FIELDS, ALL_FIELDS, ("title",)], ids=str)
def test_same_input_same_text(fields):
    skip_if_stub(render_document)

    for record, color in [*_fixture_pairs(), (FULL, FULL_COLOR)]:
        text = render_document(record, color, fields)
        assert isinstance(text, str) and text.strip(), record.id
        assert render_document(record, color, fields) == text, record.id
        again = render_document(record.model_copy(deep=True), color.model_copy(), list(fields))
        assert again == text, record.id


def test_the_default_fields_are_default_fields():
    skip_if_stub(render_document)

    for record, color in _fixture_pairs():
        assert render_document(record, color) == render_document(record, color, DEFAULT_FIELDS)
        assert render_document(record) == render_document(record, None, DEFAULT_FIELDS)


@pytest.mark.parametrize("fields", [DEFAULT_FIELDS, ALL_FIELDS, ("title",)], ids=str)
def test_the_document_contains_the_title(fields):
    skip_if_stub(render_document)

    for record, color in [*_fixture_pairs(), (FULL, FULL_COLOR)]:
        text = render_document(record, color, fields)
        assert _squash(record.title) in _squash(text), record.id


def test_missing_values_never_read_nan_or_none():
    skip_if_stub(render_document)

    for record in SPARSE:
        cannot_tell = ColorRecord(  # the color pass couldn't tell
            product_id=record.id,
            color_primary=None,
            color_secondary=None,
            model="fixture",
            prompt_version="test",
            created_at=datetime(2026, 12, 7, tzinfo=UTC),
        )
        for color in (None, cannot_tell):
            for fields in (DEFAULT_FIELDS, ALL_FIELDS):
                text = render_document(record, color, fields)
                assert _squash(record.title) in _squash(text)
                assert not NAN_WORD.search(text), (record.id, fields, text)
                assert not NONE_WORD.search(text), (record.id, fields, text)
    for record, color in _fixture_pairs():  # real-looking records, every field asked for
        text = render_document(record, color, ALL_FIELDS)
        assert not NAN_WORD.search(text), record.id


def test_the_text_changes_when_fields_change():
    skip_if_stub(render_document)

    title_only = render_document(FULL, FULL_COLOR, ("title",))
    for field in ALL_FIELDS:
        if field != "title":
            with_field = render_document(FULL, FULL_COLOR, ("title", field))
            assert with_field != title_only, field
    for record, color in _fixture_pairs():  # each field the record has changes its text,
        title_only = render_document(record, color, ("title",))  # unless the title says it
        for field in ALL_FIELDS:
            if field != "title" and _has(record, color, field) and not _in_title(record, field):
                with_field = render_document(record, color, ("title", field))
                assert with_field != title_only, (record.id, field)


def test_a_price_is_shown_with_its_listing_year():
    """ARCHITECTURE.md 4.3: prices are always shown with their listing year."""
    skip_if_stub(render_document)
    assert not YEAR.search(FULL.title)

    text = render_document(FULL, FULL_COLOR, ("title", "price"))

    assert "33.81" in text
    assert "2020" in text


def test_the_color_field_names_the_colors():
    skip_if_stub(render_document)

    text = render_document(FULL, FULL_COLOR, ("title", "color")).lower()

    assert "red" in text
    assert "blue" in text
