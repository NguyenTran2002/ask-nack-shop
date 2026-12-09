"""The field-combination study's variants (ARCHITECTURE.md Section 10; seat guide "The
field-combination study, with Adi").

Which fields belong in the document text is settled by measurement: the Retrieval seat's Recall@k
harness scores each variant below, and the Catalogs seat picks the final `fields` from the
numbers. A variant is a tuple of `DocField`s for `render_document(record, color, fields)`; the
photo vector is a separate channel the harness always adds, so "photo" is not a variant here.

The variants are an ablation ladder (each step adds one field to the one before it), plus the two
filter-style fields (price, age) and the model-judged color, which only exist for some products.
Run them on the project catalog (2020): it is the graded one, and its documents are half as long
as the 2023 range's (the 2023 color table exists too, so the same variants could be run there).
There is no brand-only variant: the 2020 catalog has no brand, so it would equal the baseline.
"""

from nackshop.catalogs.document import DocField

VARIANTS: dict[str, tuple[DocField, ...]] = {
    "v01_title": ("title",),
    "v02_title_category": ("title", "category"),
    "v03_title_about": ("title", "about"),
    "v04_title_category_about": ("title", "category", "about"),
    "v05_plus_description": ("title", "category", "about", "description"),
    "v06_plus_specs": ("title", "category", "about", "specs"),
    "v07_plus_color": ("title", "category", "about", "color"),
    "v08_plus_price_age": ("title", "category", "about", "price", "age"),
    "v09_all": (
        "title",
        "category",
        "about",
        "description",
        "specs",
        "price",
        "age",
        "brand",
        "color",
    ),
    # A follow-up built after the nine were scored (reports/catalogs/field-study.md): the baseline
    # plus the two fields that helped, description and color, plus brand (empty in 2020), without
    # specs, price and age. Within noise of v09_all but post hoc: a candidate, to be re-scored on
    # the Retrieval seat's held-out queries before it replaces `CHOSEN`.
    "v10_plus_description_color": ("title", "category", "about", "description", "color", "brand"),
}

# The variant that equals the default mix when the study began: the baseline every other variant
# is compared to. (tests/unit/catalogs/test_field_study.py checks it and the study's pick.)
BASELINE = "v04_title_category_about"
CHOSEN = "v09_all"  # the study's pick under the plan's rule, equal to `DEFAULT_FIELDS`
