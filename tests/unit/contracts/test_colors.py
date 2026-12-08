"""The color record: the fixed list, primary and secondary rules, provenance."""

from datetime import UTC, datetime
from typing import get_args

import pytest
from pydantic import ValidationError

from nackshop.contracts.colors import COLOR_PROVENANCE, COLORS, Color, ColorRecord

WHEN = datetime(2026, 12, 7, 18, 0, tzinfo=UTC)


def color_record(primary, secondary, **overrides) -> ColorRecord:
    fields = {
        "product_id": "B07ABCDEF1",
        "color_primary": primary,
        "color_secondary": secondary,
        "model": "gemma-4-26b",
        "prompt_version": "v1",
        "created_at": WHEN,
    }
    return ColorRecord(**(fields | overrides))


def test_the_sixteen_colors_in_order():
    assert COLORS == (
        "black",
        "white",
        "gray",
        "silver",
        "red",
        "pink",
        "orange",
        "yellow",
        "gold",
        "green",
        "blue",
        "purple",
        "brown",
        "beige",
        "clear",
        "multicolor",
    )
    assert len(COLORS) == 16
    assert get_args(Color) == COLORS


def test_provenance_label():
    assert COLOR_PROVENANCE == "judged by a model from the photo"


@pytest.mark.parametrize(
    ("primary", "secondary"),
    [("red", None), ("red", "white"), ("multicolor", "gold"), (None, None)],
)
def test_valid_records(primary, secondary):
    record = color_record(primary, secondary)
    assert (record.color_primary, record.color_secondary) == (primary, secondary)


def test_secondary_without_primary_raises():
    with pytest.raises(ValidationError, match="color_primary"):
        color_record(None, "red")


def test_secondary_equal_to_primary_raises():
    with pytest.raises(ValidationError, match="color_secondary"):
        color_record("red", "red")


@pytest.mark.parametrize(("primary", "secondary"), [("teal", None), ("red", "teal"), ("Red", None)])
def test_color_outside_the_list_raises(primary, secondary):
    with pytest.raises(ValidationError):
        color_record(primary, secondary)


@pytest.mark.parametrize(
    "overrides",
    [{"product_id": "b07abcdef1"}, {"model": ""}, {"prompt_version": ""}, {"note": "x"}],
)
def test_bad_stamps_raise(overrides):
    with pytest.raises(ValidationError):
        color_record("red", None, **overrides)
