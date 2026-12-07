# /// script
# requires-python = ">=3.12"
# dependencies = ["pandas>=2.2", "pyarrow>=17"]
# ///
"""Build the 2020 product list: one row per product with its main photo URL.

Usage (from the repo root):

    uv run manifests/build_project_2020.py [--parquet data/raw/2020/0000.parquet]
                                           [--out manifests/project-2020.csv]

Reads the pinned 2020 Parquet file (ARCHITECTURE.md 4.1; the raw file is never modified) and
writes `product_id,source_row,main_image_url` (UTF-8, `\\n` line endings, header row, sorted by
`source_row`, the 0-based row in the Parquet file). Same input, same bytes.

- Product ID: the ASIN in the `/dp/<ASIN>` part of `Product Url`. A repeated ID keeps its first
  row; the dropped rows are printed.
- Main photo (ARCHITECTURE.md 4.4): the first URL in `Image` that is a product photo. The rule,
  measured on the pinned file, is in `is_product_photo`. A product without one gets an empty
  `main_image_url`.
"""

import argparse
import csv
import hashlib
import io
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import pandas as pd

REPO = Path(__file__).resolve().parent.parent
DEFAULT_PARQUET = REPO / "data" / "raw" / "2020" / "0000.parquet"
DEFAULT_OUT = REPO / "manifests" / "project-2020.csv"
PINNED_SHA256 = "e35c8d88821860cbd3ddd8108f5f626265f68f475c56134df28f1767c62e4567"

HEADER = ("product_id", "source_row", "main_image_url")
URL_COLUMN = "Product Url"
IMAGE_COLUMN = "Image"
IMAGE_SEPARATOR = "|"

# The ASIN: ten upper-case letters or digits right after /dp/, ending the path segment.
ASIN_IN_URL = re.compile(r"/dp/([A-Z0-9]{10})(?=[/?#]|$)")

# Amazon serves listing photos from its per-image store, /images/I/<image id>.<ext>. Anything
# else in the Image field is a site graphic under /images/G/ (measured on the pinned file: the
# placeholder pixel, plus 25 size-chart and "Quarterdeck" links that return 404, never first).
PRODUCT_PHOTO_PATH = "/images/I/"

# URLs that are placeholders, not photos of the product (measured on the pinned file):
PLACEHOLDER_URLS = frozenset(
    {
        # 1 x 1 transparent GIF with a .jpg name. Last URL of 9,776 of the 10,002 listings.
        "https://images-na.ssl-images-amazon.com/images/G/01/x-locale/common/transparent-pixel.jpg",
        # 60 x 40 "No image available" graphic, inside the photo store. The only image of 12
        # unrelated listings (party favors, window signs), so they have no photo.
        "https://images-na.ssl-images-amazon.com/images/I/01RmK%2BJ4pJL.jpg",
    }
)


def extract_product_id(product_url: object) -> str | None:
    """The ASIN from a product URL's /dp/<ASIN> part, or None when there is none."""
    if not isinstance(product_url, str):
        return None
    match = ASIN_IN_URL.search(product_url)
    return match.group(1) if match else None


def split_image_urls(image_field: object) -> list[str]:
    """The URLs in an Image field, in order. Missing values (NaN, None, "") give []."""
    if not isinstance(image_field, str):
        return []
    return [url.strip() for url in image_field.split(IMAGE_SEPARATOR) if url.strip()]


def is_product_photo(url: str) -> bool:
    """True for a URL in Amazon's photo store that is not a known placeholder."""
    return url not in PLACEHOLDER_URLS and urlsplit(url).path.startswith(PRODUCT_PHOTO_PATH)


def main_image_url(image_field: object) -> str:
    """The first product photo in an Image field, or "" when there is none."""
    return next((url for url in split_image_urls(image_field) if is_product_photo(url)), "")


@dataclass
class Build:
    rows: list[tuple[str, int, str]] = field(default_factory=list)  # (product_id, source_row, url)
    rows_read: int = 0
    duplicates: dict[str, list[int]] = field(default_factory=dict)  # id -> [kept, dropped...]

    @property
    def no_photo(self) -> list[tuple[str, int, str]]:
        return [row for row in self.rows if not row[2]]


def build_rows(product_urls: list[object], image_fields: list[object]) -> Build:
    """One row per product ID, first occurrence kept, in source-row order.

    Raises ValueError if any row has no product ID: every row of the pinned file has one.
    """
    if len(product_urls) != len(image_fields):
        raise ValueError("product_urls and image_fields differ in length")
    build = Build(rows_read=len(product_urls))
    missing = []
    first_row: dict[str, int] = {}
    for source_row, (product_url, image_field) in enumerate(
        zip(product_urls, image_fields, strict=True)
    ):
        product_id = extract_product_id(product_url)
        if product_id is None:
            missing.append(source_row)
            continue
        if product_id in first_row:
            build.duplicates.setdefault(product_id, [first_row[product_id]]).append(source_row)
            continue
        first_row[product_id] = source_row
        build.rows.append((product_id, source_row, main_image_url(image_field)))
    if missing:
        raise ValueError(
            f"{len(missing)} rows have no /dp/<ASIN> in {URL_COLUMN!r}: {missing[:10]}"
        )
    return build


def to_csv_bytes(rows: list[tuple[str, int, str]]) -> bytes:
    """The manifest as UTF-8 CSV bytes: header row, \\n line endings, rows sorted by source_row."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(HEADER)
    writer.writerows(sorted(rows, key=lambda row: row[1]))
    return buffer.getvalue().encode("utf-8")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--parquet", type=Path, default=DEFAULT_PARQUET)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    if not args.parquet.exists():
        sys.exit(f"Missing {args.parquet}: download the pinned file first (ARCHITECTURE.md 4.1).")
    source_sha = sha256_file(args.parquet)
    if source_sha != PINNED_SHA256:
        sys.exit(f"{args.parquet} has sha256 {source_sha}, not the pinned {PINNED_SHA256}.")

    frame = pd.read_parquet(args.parquet, columns=[URL_COLUMN, IMAGE_COLUMN])
    build = build_rows(frame[URL_COLUMN].tolist(), frame[IMAGE_COLUMN].tolist())
    data = to_csv_bytes(build.rows)
    write_atomic(args.out, data)

    dropped = sum(len(rows) - 1 for rows in build.duplicates.values())
    print(f"Read {build.rows_read:,} rows from {args.parquet.name} (sha256 matches the pin).")
    print(f"Unique product IDs: {len(build.rows):,}; duplicate rows dropped: {dropped}.")
    for product_id, rows in build.duplicates.items():
        print(f"  {product_id}: kept row {rows[0]}, dropped row(s) {', '.join(map(str, rows[1:]))}")
    print(
        f"Products with a main photo: {len(build.rows) - len(build.no_photo):,}; "
        f"without: {len(build.no_photo)}."
    )
    for product_id, source_row, _ in build.no_photo:
        print(f"  no photo: {product_id} (row {source_row})")
    print(f"Wrote {args.out} ({len(data):,} bytes, sha256 {hashlib.sha256(data).hexdigest()}).")


if __name__ == "__main__":
    main()
