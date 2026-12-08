"""The product document: the one shared function that renders a record as plain text (Catalogs
seat). That text is what gets embedded, keyword-indexed and read by the model (ARCHITECTURE.md
4.3). The Retrieval seat's real index builds import `render_document`."""

from collections.abc import Sequence
from typing import Literal

from nackshop.contracts.colors import ColorRecord
from nackshop.contracts.products import ProductRecord
from nackshop.contracts.stub import stub

DocField = Literal[
    "title", "category", "about", "specs", "description", "price", "age", "brand", "color"
]
# The field-combination study (ARCHITECTURE.md Section 10) settles the final mix.
DEFAULT_FIELDS: tuple[DocField, ...] = ("title", "category", "about")


@stub
def render_document(
    record: ProductRecord,
    color: ColorRecord | None = None,
    fields: Sequence[DocField] = DEFAULT_FIELDS,
) -> str:
    """The record's document with the chosen `fields`: same input, same text; a field the record
    lacks is left out (never "nan" or "None"); a price is shown with its listing year.

    Acceptance test: tests/acceptance/catalogs/test_document.py.
    """
    raise NotImplementedError
