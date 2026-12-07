"""`simple_document`: a fixed test renderer, so the Retrieval seat's tests never wait on the
Catalogs seat's `render_document`. Not the production document."""

from nackshop.contracts.colors import ColorRecord
from nackshop.contracts.products import ProductRecord


def simple_document(record: ProductRecord, color: ColorRecord | None = None) -> str:
    """The title, then `Category: a > b > c` (when there is one), then `Color: primary[,
    secondary]` (when a color row with a primary color is given), one per line. Same input, same
    text. Raises ValueError for another product's color row."""
    if color is not None and color.product_id != record.id:
        raise ValueError(f"color row is for {color.product_id}, not {record.id}")
    lines = [record.title.strip()]
    if record.category_path:
        lines.append("Category: " + " > ".join(record.category_path))
    if color is not None and color.color_primary is not None:
        named = [c for c in (color.color_primary, color.color_secondary) if c is not None]
        lines.append("Color: " + ", ".join(named))
    return "\n".join(lines)
