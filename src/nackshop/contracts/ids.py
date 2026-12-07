"""Product IDs, the main photo rule, and where each product's photo is cached.

The 2020 rules here are the ones `manifests/build_project_2020.py` used to build the committed
product list (`manifests/project-2020.csv`); a test checks they reproduce it row for row.
"""

import re
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import urlsplit

from nackshop.contracts.products import PRODUCT_ID_PATTERN, Catalog

# The ASIN: ten upper-case letters or digits right after /dp/, ending the path segment.
_ASIN_IN_URL = re.compile(r"/dp/([A-Z0-9]{10})(?=[/?#]|$)")
_PRODUCT_ID = re.compile(PRODUCT_ID_PATTERN)

# Amazon serves listing photos from its per-image store, /images/I/<image id>.<ext>. Anything else
# in the 2020 Image field is a site graphic under /images/G/ (size charts, the placeholder pixel).
_PHOTO_PATH = "/images/I/"
_IMAGE_SEPARATOR = "|"

# URLs that are placeholders, not photos of the product (measured on the pinned 2020 file):
PLACEHOLDER_IMAGE_URLS: frozenset[str] = frozenset(
    {
        # 1 x 1 transparent GIF with a .jpg name: the last URL of 9,776 of the 10,002 listings.
        "https://images-na.ssl-images-amazon.com/images/G/01/x-locale/common/transparent-pixel.jpg",
        # 60 x 40 "No image available" graphic, inside the photo store: the only image of 12
        # listings, which therefore have no photo.
        "https://images-na.ssl-images-amazon.com/images/I/01RmK%2BJ4pJL.jpg",
    }
)

# Cache folder per catalog, under <data_dir>/images/ (git-ignored).
_IMAGE_FOLDER: dict[Catalog, str] = {"project-2020": "project", "extended-2023": "extended"}


def product_id_from_url(url: str) -> str | None:
    """The ASIN in a product URL's /dp/<ASIN> part, or None when there is none."""
    match = _ASIN_IN_URL.search(url)
    return match.group(1) if match else None


def split_image_field(value: str | float | None) -> list[str]:
    """The URLs in a 2020 `Image` field (`|`-separated), in order. Missing values (NaN, None,
    blank) give []."""
    if not isinstance(value, str):
        return []
    return [url.strip() for url in value.split(_IMAGE_SEPARATOR) if url.strip()]


def _is_product_photo(url: str) -> bool:
    return url not in PLACEHOLDER_IMAGE_URLS and urlsplit(url).path.startswith(_PHOTO_PATH)


def main_image_url(urls: Iterable[str]) -> str | None:
    """The main photo (ARCHITECTURE.md 4.4, the 2020 rule): the first URL under /images/I/ that
    is not a placeholder, or None when there is none."""
    return next((url for url in urls if _is_product_photo(url)), None)


def image_path(catalog: Catalog, product_id: str, data_dir: Path) -> Path:
    """Where a product's main photo is cached: <data_dir>/images/{project,extended}/<id>.jpg.

    Raises ValueError for anything but an ASIN, so an ID can never point outside the cache.
    """
    if not _PRODUCT_ID.fullmatch(product_id):
        raise ValueError(f"not a product ID: {product_id!r}")
    return data_dir / "images" / _IMAGE_FOLDER[catalog] / f"{product_id}.jpg"
