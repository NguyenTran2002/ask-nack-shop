"""The product detail view's data (`GET /api/products/{catalog}/{product_id}`): a product record
and its color row as a `ProductDetail`, cleaned for reading. Presentation only: the record itself
is never changed, and nothing here is shown to the model.

What it leaves out is the source store's listing apparatus, so the view never presents Flow as
Amazon (F1, F41) or promises shipping (F54):

- every URL (the record's `source_url`, links in the text), but the photo's `main_image_url`;
- in the bullets, the details and the description, any sentence that names Amazon as the place the
  product is sold (returns "through Amazon", "An Amazon brand", "Ship in Amazon packaging", gift
  cards, the "Amazon Renewed Guarantee"), whatever the product's brand: a product branded "Amazon"
  or "Amazon Renewed" loses those sentences too. Names that only contain the word stay as written:
  Amazon's brand lines ("Amazon Basics", F41 keeps brand names), its devices and services a product
  works with ("Amazon Alexa", "Amazon Music"), and the Amazon the place (a parrot, a rainforest); a
  sentence about reordering by voice goes too. The title and the brand field are never touched:
  the tags, the cart and the answer show the same title;
- among the details, the store's own codes and notes: the ASIN, sales ranks, review counts, the
  date first listed, shipping and pricing notes, the California notice and "discontinued" flags,
  plus a recommended age or brand already shown on their own lines. The 2020 details often come
  with their spaces squeezed out ("ShippingWeight:8.6ounces"): known labels are spelled out and
  numbers and units spaced again, and a value that is still a run of squeezed words is left out
  (2020 rows only: a 2023 value such as "Level 2 (3m+)" or "64GB" stays as written). The 2020 text
  also gets its split decimals mended ("20. 1 in" is "20.1 in"), but only where a unit, a range or a
  dimension follows the number: "a set of 2. 5 year warranty" is two sentences and stays as written.
"""

import json
import re
from collections.abc import Iterable

from nackshop.catalogs.cleaning import clean_text, split_segments
from nackshop.contracts.colors import ColorRecord
from nackshop.contracts.detail import ProductDetail, SpecRow
from nackshop.contracts.products import LISTED_YEAR, Age, ProductRecord

_AMAZON = re.compile(r"amazon", re.IGNORECASE)
# Names that contain "Amazon" without presenting the store as Amazon: Amazon's own brand lines,
# its devices, and the place.
_KEPT_NAMES = re.compile(
    r"\bamazon\s*(?:basics?|basic\s+care|essentials|elements|commercial|collection|kitchen|fresh|"
    r"alexa|echo|kindle|fire\b|eero|luna|halo|sidewalk|smart\s+(?:plug|thermostat)|music|photos|"
    r"kids|(?:rain\s*)?forest|river|jungle|basin|parrots?)",
    re.IGNORECASE,
)
# A decimal the 2020 text split with a space ("20. 1"), mended for reading. A digit, a full stop,
# a space and a digit also happen across a real sentence break ("a set of 2. 5 year warranty"), so
# the fragment is rejoined only where what follows reads as the rest of a measurement: a unit
# ("2. 5 inches"), a range ("20. 1–20. 5") or a dimension ("10. 5 x 8"). "in" counts as a unit only
# where nothing follows it but punctuation, since "5 in the box" is a sentence.
_UNITS = (
    r"in(?=\s*(?:[(),;:.\]]|$))|inch(?:es)?|cm|mm|m|km|ft|feet|foot|yd|yards?|oz|ounces?|lbs?|pounds?|"
    r"g|kg|grams?|ml|l|liters?|litres?|quarts?|gallons?|gal|v|volts?|w|watts?|mah|ah|hz|khz|mhz|ghz|"
    r"gb|mb|tb|mp|mph|rpm"
)
_SPLIT_DECIMAL = re.compile(
    rf"(?<=\d)\. (?=\d+(?:\s*[–\-×x]\s*\d|\s*(?:{_UNITS})\b))", re.IGNORECASE
)
_SPACE_BEFORE_SEMICOLON = re.compile(r"\s+;")
# Amazon's voice reordering ("Alexa, reorder ..."): its ordering, though it names only the brand.
_VOICE_ORDERING = re.compile(r"voice\s+shopping|alexa,?\s+reorder", re.IGNORECASE)
_URL = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
# A sentence ends at . ! or ? followed by a space and what starts a sentence.
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"“‘(\[【])")
_FIT_BOILERPLATE = "Make sure this fits by entering your model number."
_DESCRIPTION_LABEL = re.compile(r"^(?:product\s+description|description)\s*:?\s*", re.IGNORECASE)
# A paragraph that is only a weight (the 2020 description sometimes opens with the shipping one).
_JUST_A_WEIGHT = re.compile(r"^[\d.,]+\s*(?:ounces?|pounds?|oz|lbs?|grams?|kg)\.?$", re.IGNORECASE)
_SHIPPING_NOTE = re.compile(r"\(\s*View\s*shipping\s*rates\s*and\s*policies\s*\)", re.IGNORECASE)
_LEARN_MORE = re.compile(r"\s*Learn\s*More\s*$", re.IGNORECASE)
_SALES_RANK = re.compile(r"^#[\d,]+\s+in\s", re.IGNORECASE)
_SPEC = re.compile(r"^([^:]{1,60}?)\s*:\s*(.+)$")
_SQUEEZED_WORDS = re.compile(r"[A-Za-z]{16,}")
_SPACED_WORD = re.compile(r"^[A-Z][a-z]+$")

# Detail labels, squeezed and lowercased ("Item Weight" and "ItemWeight" are both "itemweight").
_SPEC_DROP = frozenset(
    {
        "asin",
        "bestsellersrank",
        "amazonbestsellersrank",
        "customerreviews",
        "datefirstavailable",
        "datefirstlistedonamazon",
        "domesticshipping",
        "internationalshipping",
        "shippingadvisory",
        "shippinginformation",
        "californiaresidents",
        "pricing",
        "isdiscontinuedbymanufacturer",
        "discontinuedbymanufacturer",
    }
)
_SPEC_AGE = frozenset({"manufacturerrecommendedage", "agerange(description)", "agerange"})
_SPEC_BRAND = frozenset({"brand", "brandname"})
# Codes keep their characters exactly: no respacing.
_SPEC_CODES = frozenset({"itemmodelnumber", "upc", "nationalstocknumber", "partnumber"})
_SPEC_LABELS: dict[str, str] = {
    "productdimensions": "Product dimensions",
    "packagedimensions": "Package dimensions",
    "itemweight": "Item weight",
    "shippingweight": "Shipping weight",
    "itemmodelnumber": "Item model number",
    "manufacturer": "Manufacturer",
    "batteries": "Batteries",
    "department": "Department",
    "upc": "UPC",
    "releasedate": "Release date",
    "language": "Language",
    "media": "Media",
    "nationalstocknumber": "National stock number",
}


def build_detail(record: ProductRecord, color: ColorRecord | None) -> ProductDetail:
    """The detail view's data for `record`, its colors from `color` (its row in the color table,
    or None)."""
    if color is not None and color.product_id != record.id:
        raise ValueError(f"the color row of {color.product_id} is not {record.id}'s")
    brand = clean_text(record.brand)
    is_2020 = record.catalog == "project-2020"  # squeezed details, split decimals
    return ProductDetail(
        product_id=record.id,
        catalog=record.catalog,
        listed_year=LISTED_YEAR[record.catalog],
        title=clean_text(record.title) or record.title,
        price_low=record.price.low if record.price else None,
        price_high=record.price.high if record.price else None,
        main_image_url=record.main_image_url,
        rating=record.rating,
        rating_count=record.rating_count,
        brand=brand,
        category_path=list(record.category_path),
        age=age_text(record.age) if record.age else None,
        about=_about(record.about, mend=is_2020),
        description=_description(record.description, mend=is_2020),
        specs=_specs(record.specs, brand=brand, has_age=record.age is not None, squeezed=is_2020),
        color_primary=color.color_primary if color else None,
        color_secondary=color.color_secondary if color else None,
    )


# --- the age -----------------------------------------------------------------------------------


def _bound(months: int) -> tuple[int, str]:
    """A bound as (number, unit): whole years from 12 months up, months otherwise."""
    if months >= 12 and months % 12 == 0:
        return months // 12, "year"
    return months, "month"


def _quantity(number: int, unit: str) -> str:
    return f"{number} {unit}" + ("" if number == 1 else "s")


def age_text(age: Age) -> str:
    """The recommended age in words: "3 to 8 years", "18 months to 3 years", "3 years and up",
    "up to 2 years", "4 years"."""
    low = _bound(age.min_months) if age.min_months is not None else None
    high = _bound(age.max_months) if age.max_months is not None else None
    if low is not None and high is None:
        return f"{_quantity(*low)} and up"
    if low is None and high is not None:
        return f"up to {_quantity(*high)}"
    assert low is not None and high is not None  # an Age has at least one bound
    if low == high:
        return _quantity(*low)
    if low[1] == high[1]:
        return f"{low[0]} to {_quantity(*high)}"
    return f"{_quantity(*low)} to {_quantity(*high)}"


# --- the text ----------------------------------------------------------------------------------


def names_marketplace(text: str) -> bool:
    """Whether `text` names Amazon other than as a kept name (the module docstring): an Amazon
    brand line, device or service, or the place. The product's own brand earns no exemption (a
    product branded "Amazon" would otherwise keep "An Amazon brand"). Amazon's voice reordering
    counts as naming it."""
    if _VOICE_ORDERING.search(text):
        return True
    return _AMAZON.search(_KEPT_NAMES.sub("", text)) is not None


def _readable(text: str, mend: bool) -> str | None:
    """`text` without its URLs and without the sentences that name the marketplace (`mend`: the
    2020 text's split decimals mended); None when nothing is left."""
    if mend:
        text = _SPLIT_DECIMAL.sub(".", text)
    sentences = [
        clean_text(_URL.sub("", sentence))
        for sentence in _SENTENCE_END.split(text)
        if not names_marketplace(sentence)
    ]
    kept = " ".join(s for s in sentences if s and any(c.isalnum() for c in s))
    return kept or None


def _about(value: str | None, mend: bool) -> list[str]:
    bullets = (b for b in split_segments(value) if b != _FIT_BOILERPLATE)
    return [kept for bullet in bullets if (kept := _readable(bullet, mend))]


def _description(value: str | None, mend: bool) -> list[str]:
    paragraphs: list[str] = []
    for piece in split_segments(value):
        piece = _DESCRIPTION_LABEL.sub("", _SHIPPING_NOTE.sub("", piece)).strip()
        if not piece or _JUST_A_WEIGHT.match(piece):
            continue
        if kept := _readable(piece, mend):
            paragraphs.append(kept)
    return paragraphs


# --- the details -------------------------------------------------------------------------------


def _pairs(specs: str) -> Iterable[tuple[str, str]]:
    """The (label, value) pairs of a specs text: a JSON object's string and number values, or
    `Label: value` segments joined by " | ". Segments without a label (sales ranks, stray text)
    and nested values (a rank table) are skipped."""
    try:
        parsed = json.loads(specs)
    except ValueError:
        parsed = None
    if isinstance(parsed, dict):
        for key, value in parsed.items():
            if isinstance(value, (str, int, float)) and not isinstance(value, bool):
                yield str(key), str(value)
        return
    for segment in split_segments(specs):
        if _SALES_RANK.match(segment):
            continue
        match = _SPEC.match(segment)
        if match:
            yield match.group(1), match.group(2)


def _label(key: str) -> str:
    """A label as the view writes it: a squeezed known label spelled out ("ShippingWeight" is
    "Shipping weight"); otherwise underscores as spaces, the first word capitalised and the words
    after it in lower case when they are plain capitalised words ("Country of Origin" is "Country of
    origin", "material_composition" is "Material composition"; "UPC" and "LxWxH" stay)."""
    squeezed = key.replace(" ", "").lower()
    if " " not in key.strip() and squeezed in _SPEC_LABELS:
        return _SPEC_LABELS[squeezed]
    words = key.replace("_", " ").split()
    if words and words[0].islower():
        words[0] = words[0].capitalize()  # "material_composition" is "Material composition"
    return " ".join([words[0], *(w.lower() if _SPACED_WORD.match(w) else w for w in words[1:])])


def _respaced(value: str) -> str:
    """A value whose spaces were squeezed out, spaced again around numbers, units and commas
    ("8.5x11x2inches" is "8.5 x 11 x 2 inches", "May11,2015" is "May 11, 2015")."""
    value = re.sub(r"(?<=\d)\s*x\s*(?=\d)", " x ", value)
    value = re.sub(r"(?<=\d)(?=[A-Za-z])", " ", value)
    value = re.sub(r"(?<=[a-z])(?=\d)", " ", value)
    value = re.sub(r"([,;])(?=\S)", r"\1 ", value)
    return value


def _specs(value: str | None, *, brand: str | None, has_age: bool, squeezed: bool) -> list[SpecRow]:
    """The details as rows (module docstring). `squeezed`: the 2020 file's, whose one-word labels
    mark rows that lost their spaces."""
    text = clean_text(value)
    if text is None:
        return []
    rows: list[SpecRow] = []
    seen: set[str] = set()
    for key, raw in _pairs(text):
        key = clean_text(key) or ""
        label_key = key.replace(" ", "").lower()
        if not key or label_key in _SPEC_DROP or names_marketplace(key):
            continue
        if has_age and label_key in _SPEC_AGE:
            continue
        item = clean_text(_LEARN_MORE.sub("", _SHIPPING_NOTE.sub("", _URL.sub("", raw))))
        if item and squeezed:
            item = _SPLIT_DECIMAL.sub(".", item)
        if item:
            item = _SPACE_BEFORE_SEMICOLON.sub(";", item)
        if not item or names_marketplace(item):
            continue
        if label_key in _SPEC_BRAND and brand and item.casefold() == brand.casefold():
            continue
        if squeezed and " " not in key and label_key not in _SPEC_CODES:  # a squeezed 2020 row
            item = _respaced(item)
            if _SQUEEZED_WORDS.search(item):
                continue
        if label_key in seen:
            continue
        seen.add(label_key)
        rows.append(SpecRow(label=_label(key), value=item))
    # The shipping weight only when there is no item weight: the item's own is the one to read.
    if "itemweight" in seen:
        rows = [row for row in rows if row.label.replace(" ", "").lower() != "shippingweight"]
    return rows
