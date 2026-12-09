"""The study's variants are valid, distinct and anchored on the default."""

from typing import get_args

from nackshop.catalogs.document import DEFAULT_FIELDS, DocField, render_document
from nackshop.catalogs.field_study import BASELINE, CHOSEN, VARIANTS
from nackshop.testing import fixture_colors, fixture_records


def test_every_variant_uses_real_fields_once_and_keeps_the_title():
    for name, fields in VARIANTS.items():
        assert set(fields) <= set(get_args(DocField)), name
        assert len(set(fields)) == len(fields), name
        assert "title" in fields, name


def test_the_variants_are_distinct_and_names_are_ordered():
    assert len({frozenset(fields) for fields in VARIANTS.values()}) == len(VARIANTS)
    assert list(VARIANTS) == sorted(VARIANTS)


def test_the_baseline_is_the_mix_the_study_began_with():
    assert VARIANTS[BASELINE] == ("title", "category", "about")


def test_the_default_mix_is_the_studys_pick():
    assert VARIANTS[CHOSEN] == DEFAULT_FIELDS


def test_every_variant_renders_every_fixture_product():
    colors = {color.product_id: color for color in fixture_colors()}
    for record in fixture_records("project-2020"):
        for name, fields in VARIANTS.items():
            text = render_document(record, colors.get(record.id), fields)
            assert text.startswith(record.title.strip()), (record.id, name)
