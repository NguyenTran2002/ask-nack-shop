"""Loaders for the committed test data in `fixtures/` (lead; read-only to seats), and the facts
about it that tests rely on: which products show which quirk, and the comparables group.

`fixtures/build_fixtures.py` made every file once; this module only reads them. Each loader
returns fresh objects, so a test can change what it gets without touching other tests.

- Raw samples: 60 rows of the pinned 2020 Parquet file and 20 raw 2023 item-metadata records,
  chosen to cover the quirks below. The Catalogs seat's tests run on these.
- Fixture records (50 + 20): built mechanically from the samples by the builder. They are test
  data for retrieval and pricing, not the Catalogs seat's cleaning. Every record has a photo.
- Colors and photos: synthetic. Each photo is a 64 x 64 JPEG filled with the product's fixture
  color (FIXTURE_COLOR_RGB; multicolor is four vertical stripes, MULTICOLOR_STRIPES) plus a
  shape keyed by its ID, and `fixtures/colors.jsonl` matches those fills (`model="fixture"`).
  No Amazon photo is in the repo.
"""

import json
from pathlib import Path

import pandas as pd

from nackshop.contracts.colors import ColorRecord
from nackshop.contracts.ids import image_path
from nackshop.contracts.products import Catalog, ProductRecord

ROOT = Path(__file__).resolve().parents[3]  # the repo root (src/nackshop/testing/ is 3 deep)
FIXTURES = ROOT / "fixtures"

RAW_2020_SAMPLE = FIXTURES / "raw" / "project-2020-sample.parquet"
RAW_2023_SAMPLE = FIXTURES / "raw" / "extended-2023-sample.jsonl"
COLORS_FILE = FIXTURES / "colors.jsonl"

# Five listings of one helmet in different colors and sizes, each with its own single price
# ($33.81, $38.13, $41.92, $44.99, $39.99): the comparables group for the pricing tests.
COMPARABLE_GROUP: tuple[str, ...] = (
    "B01MYTOKV8",  # Triple Eight Sweatsaver Liner Skateboarding Helmet, Zest Rubber, Small
    "B00M553N6G",  # ..., All Black Rubber, Small
    "B0039TJYSS",  # ..., Royal Blue Rubber, Small
    "B00M553S7U",  # ..., All Black Rubber, X-Large
    "B007CMDSFI",  # ..., Black Rubber w/ Red, X-Large
)

# Which raw 2020 rows show each quirk (ARCHITECTURE.md 4.1), by product ID. Products marked
# "raw only" are in the raw sample but have no fixture record.
QUIRKS_2020: dict[str, tuple[str, ...]] = {
    # "$a - $b"
    "price_range": ("B07944PNH6", "B01M7XK12R", "B0759QPP3J"),
    # NaN
    "missing_price": ("B07SPV6B1F", "B076QM9P5W"),
    # Neither "$x.xx" nor "$a - $b". The first has a record; the other seven are raw only:
    # "Total price:", "$24.99 $24.99", "Currently unavailable.", "from 2 sellers", page CSS,
    # "& FREE Shipping. Details", "$ 12 63".
    "messy_price": (
        "B0164GYRBG",  # "$16.99 $ 16 . 99"
        "B07X4JQ35K",
        "B07ZGDWV7C",
        "B00TXN6DNS",
        "B001VTDJCK",
        "B0793GS8NL",
        "B00001NTXM",
        "B07GX6P6F7",
    ),
    # "Manufacturerrecommendedage:" in the spec text, one per pattern (spaces lost).
    "age": (
        "B01N3AYU5J",  # 5yearsandup
        "B07MZDRXF4",  # 4-7years
        "B07PF1R8LS",  # 36months-10years
        "B003AP4JPE",  # 18monthsandup
        "B00TV3NLVW",  # 0monthsandup
        "B07DD1KVVY",  # 3-10months
        "B07GXMCWT5",  # 3month-2years
        "B07N26QYB6",  # 1monthandup
    ),
    # "36-8months": the lower bound is above the upper one, so it is not a valid Age.
    "age_min_above_max": ("B0024KUMKC",),
    # NaN category
    "no_category": ("B07PF1R8LS", "B074NCGNX2"),
    # "Make sure this fits by entering your model number." in About Product
    "boilerplate": ("B07KMVJJK7", "B01MYTOKV8", "B07PF1R8LS"),
    # "ProductDimensions:" and the like: spec keys that lost their spaces (most rows)
    "spec_keys_lost_spaces": ("B07PF1R8LS", "B07MZDRXF4"),
    # "Shipping Weight:": spec keys that kept them
    "spec_keys_with_spaces": ("B07KMVJJK7", "B01MYTOKV8"),
    # Rows 4218 and 9421: one record, from the first row
    "duplicate_id": ("B07Y45KHTS",),
    # No product photo: only the "No image available" picture (and the pixel). Raw only.
    "no_photo": ("B07Y3K6N33", "B082V6T6SF"),
}

# Which raw 2023 records show each quirk, by product ID.
QUIRKS_2023: dict[str, tuple[str, ...]] = {
    "main_image_not_first": ("B01GINVN1W",),  # variants MRKT, MAIN, ...
    "missing_rating": ("B0BGXFZDBH",),  # average_rating and rating_number null
    "price_as_string": ("B0771VXT74",),  # "$43.99"
    "no_price": ("B01GINVN1W",),  # price null: outside the selection rules, kept for the photo
    "no_category": ("B00061HJ66",),  # categories []
}

# Raw 2023 records the builder edited, because no streamed record showed the quirk (the edit is
# the only change; everything else is the record as published).
EDITED_2023: dict[str, str] = {
    "B0BGXFZDBH": "average_rating and rating_number set to null (missing rating)",
    "B0771VXT74": "price 43.99 written as the string '$43.99' (price as a string)",
}

# The fill of each fixture photo, by color. Multicolor is four vertical stripes of these colors.
FIXTURE_COLOR_RGB: dict[str, tuple[int, int, int]] = {
    "black": (20, 20, 20),
    "white": (250, 250, 250),
    "gray": (128, 128, 128),
    "silver": (192, 192, 200),
    "red": (220, 30, 30),
    "pink": (255, 150, 190),
    "orange": (255, 140, 0),
    "yellow": (250, 220, 30),
    "gold": (212, 175, 55),
    "green": (40, 160, 60),
    "blue": (30, 90, 220),
    "purple": (130, 50, 170),
    "brown": (120, 72, 30),
    "beige": (225, 205, 165),
    "clear": (236, 244, 248),
}
MULTICOLOR_STRIPES: tuple[str, ...] = ("red", "yellow", "green", "blue")


def raw_2020_sample() -> pd.DataFrame:
    """60 raw rows of the pinned 2020 file, unmodified, indexed by their row in that file
    (`source_row`, as in `manifests/project-2020.csv`). Same columns and dtypes as the file."""
    return pd.read_parquet(RAW_2020_SAMPLE)


def raw_2023_sample() -> list[dict]:
    """20 raw 2023 item-metadata records (two edited: EDITED_2023), one dict per record."""
    with RAW_2023_SAMPLE.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def fixture_records(catalog: Catalog) -> list[ProductRecord]:
    """The fixture catalog's records (50 for project-2020, 20 for extended-2023), validated."""
    path = FIXTURES / "records" / f"{catalog}.jsonl"
    with path.open(encoding="utf-8") as handle:
        return [ProductRecord.model_validate_json(line) for line in handle if line.strip()]


def fixture_colors() -> list[ColorRecord]:
    """One color row per fixture record (both catalogs), sorted by product ID."""
    with COLORS_FILE.open(encoding="utf-8") as handle:
        return [ColorRecord.model_validate_json(line) for line in handle if line.strip()]


def fixture_image(catalog: Catalog, product_id: str) -> bytes:
    """A fixture product's synthetic photo (JPEG bytes). Raises FileNotFoundError for a product
    without one and ValueError for anything but an ASIN."""
    return image_path(catalog, product_id, FIXTURES).read_bytes()


def fixture_manifest(catalog: Catalog) -> pd.DataFrame:
    """The fixture catalog's product list, in the real manifest's columns: project-2020
    `product_id, source_row, main_image_url`; extended-2023 `product_id, department,
    rating_number, main_image_url`. One row per fixture record, in record order."""
    path = FIXTURES / "manifests" / f"{catalog}.csv"
    return pd.read_csv(path, dtype={"product_id": str, "main_image_url": str})
